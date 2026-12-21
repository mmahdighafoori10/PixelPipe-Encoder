package io.pixelpipe.encoder;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.net.Uri;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.PowerManager;

import io.pixelpipe.encoder.core.SizePolicy;
import io.pixelpipe.encoder.media.CodecEngine;
import java.io.File;
import java.io.IOException;
import java.util.concurrent.CancellationException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.function.IntConsumer;

/** One user-started batch at a time; no automatic resurrection in the background. */
public final class EncodeService extends Service {
    private static final String CHANNEL = "encoding";
    private static final int NOTICE = 40;
    private static final String STOP = "io.pixelpipe.encoder.STOP";
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private final Handler main = new Handler(Looper.getMainLooper());
    private Batch run;
    private QueueStore store;
    private NotificationManager notifications;
    private PowerManager.WakeLock wakeLock;
    private long lastNotification;

    @Override public IBinder onBind(Intent intent) { return null; }

    @Override public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent != null && STOP.equals(intent.getAction())) {
            if (run != null) run.stopped = true;
            else stopSelf();
            return START_NOT_STICKY;
        }
        if (run != null) return START_NOT_STICKY;
        store = QueueStore.get(this);
        run = store.current();
        if (run == null) {
            stopSelf();
            return START_NOT_STICKY;
        }
        try {
            notifications = getSystemService(NotificationManager.class);
            notifications.createNotificationChannel(new NotificationChannel(
                    CHANNEL, getString(R.string.pp_run_active), NotificationManager.IMPORTANCE_LOW));
            int type = Build.VERSION.SDK_INT >= 35 ? ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROCESSING
                    : ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC;
            startForeground(NOTICE, notification(1, 0), type);
            wakeLock = getSystemService(PowerManager.class).newWakeLock(
                    PowerManager.PARTIAL_WAKE_LOCK, "PixelPipe:encoding");
            wakeLock.acquire(TimeUnit.HOURS.toMillis(6));
            worker.execute(this::process);
        } catch (RuntimeException error) {
            for (Batch.Entry entry : run.entries) {
                result(entry, "FAILED", "Android could not start the foreground service. Try again from the app.");
            }
            main.post(() -> store.finish(run, "Could not start foreground processing."));
            stopSelf();
        }
        return START_NOT_STICKY;
    }

    private Notification notification(int position, int percent) {
        PendingIntent open = PendingIntent.getActivity(this, 0, new Intent(this, MainActivity.class)
                .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP),
                PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        PendingIntent stop = PendingIntent.getService(this, 1, new Intent(this, EncodeService.class)
                .setAction(STOP), PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        return new Notification.Builder(this, CHANNEL)
                .setSmallIcon(R.drawable.ic_pipe_status)
                .setContentTitle("PixelPipe · " + position + " / " + run.entries.size())
                .setContentText(getString(R.string.pp_run_active) + " · " + percent + "%")
                .setContentIntent(open).setOngoing(true).setOnlyAlertOnce(true)
                .setProgress(100, percent, percent == 0)
                .addAction(new Notification.Action.Builder(null, getString(R.string.pp_cancel_batch), stop).build())
                .build();
    }

    private void process() {
        try {
            int position = 0;
            for (Batch.Entry entry : run.entries) {
                if (run.stopped || Thread.currentThread().isInterrupted()) break;
                run.select(entry.id());
                try {
                    execute(entry, ++position);
                } catch (CancellationException cancelled) {
                    result(entry, run.stopped ? "CANCELLED" : "SKIPPED", "");
                } catch (Exception error) {
                    if (run.cancelled()) result(entry, run.stopped ? "CANCELLED" : "SKIPPED", "");
                    else result(entry, "FAILED", describe(error));
                } finally {
                    run.select(null);
                }
            }
        } finally {
            main.post(() -> {
                stopForeground(STOP_FOREGROUND_REMOVE);
                stopSelf();
                store.finish(run, "Processing stopped before completion.");
            });
        }
    }

    private static String describe(Exception error) {
        if (error instanceof SecurityException)
            return "Video access was revoked. Remove the row and choose the file again.";
        String reason = error.getMessage();
        if (reason == null || reason.isEmpty()) reason = error.getClass().getSimpleName();
        return reason.substring(0, Math.min(300, reason.length()));
    }

    private void result(Batch.Entry entry, String state, String detail) {
        store.update(run, entry.id(), state, 0, 0, detail, null, 0);
    }

    private void execute(Batch.Entry entry, int position) throws Exception {
        String id = entry.id();
        Uri source = entry.source();
        store.update(run, id, "PROBING", 0, 0, "", null, 0);
        run.check();
        long bytes = MediaProbe.size(this, source);
        MediaProbe input = MediaProbe.read(this, source, null);
        SizePolicy.Plan plan = SizePolicy.plan(bytes, input.durationUs, input.width, input.height,
                input.fps, input.audioBps, run.edge, run.fps, run.reduction, run.mute, run.copy);
        run.check();
        if (!plan.keepReason.isEmpty()) {
            store.update(run, id, "KEPT", 0, bytes, plan.keepReason, null, 0);
            return;
        }
        File dir = OutputStore.scratchDir(this);
        if (!dir.isDirectory() && !dir.mkdirs()) throw new IOException("Cannot create temporary storage.");
        // Check real free blocks only; never ask Android to evict another app's cache.
        if (plan.limitBytes > Math.max(0,
                new android.os.StatFs(dir.getPath()).getAvailableBytes() - 8_388_608L))
            throw new IOException("Not enough free space for a temporary video.");
        IntConsumer progress = value -> {
            int percent = Math.max(0, Math.min(value, 98));
            store.update(run, id, "ENCODING", percent, bytes, "", null, 0);
            long now = android.os.SystemClock.elapsedRealtime();
            if (!run.stopped && (now - lastNotification > 750 || percent == 0)) {
                lastNotification = now;
                try { notifications.notify(NOTICE, notification(position, percent)); }
                catch (SecurityException ignored) { /* Progress remains available in the app. */ }
            }
        };
        int rate = plan.videoBps;
        for (int attempt = 0; attempt < 2; attempt++) {
            run.check();
            File scratch = File.createTempFile("encode-", ".mp4", dir);
            try {
                if (run.copy) CodecEngine.muteCopy(this, source, scratch, run::cancelled, progress);
                else CodecEngine.encode(this, source, scratch, plan.width, plan.height, rate,
                        run.fps, run.mute, run::cancelled, progress);
                run.check();
                store.update(run, id, "VERIFYING", 99, bytes, "", null, 0);
                input.verify(MediaProbe.read(this, null, scratch), plan.width, plan.height, run.copy, run.mute);
                long actual = scratch.length();
                if (actual == 0) throw new IOException("The encoder produced an empty file.");
                if (!plan.allows(actual)) {
                    int retry = attempt == 0 ? plan.retryFor(actual) : 0;
                    if (retry > 0) {
                        rate = retry;
                        continue;
                    }
                    result(entry, "KEPT", "The requested size was not reached. No copy was saved.");
                    return;
                }
                if (MediaProbe.size(this, source) != bytes)
                    throw new IOException("The source changed while processing. Select it again.");
                run.check();
                store.update(run, id, "SAVING", 99, bytes, "", null, 0);
                Uri output = OutputStore.publish(this, id, scratch, run);
                store.update(run, id, "DONE", 100, bytes, "Movies/PixelPipe", output, actual);
                return;
            } finally {
                scratch.delete();
            }
        }
    }

    @Override public void onTimeout(int startId, int type) {
        if (run != null) run.stopped = true;
        stopForeground(STOP_FOREGROUND_REMOVE);
        stopSelf();
    }

    @Override public void onDestroy() {
        if (run != null) run.stopped = true;
        worker.shutdownNow();
        if (wakeLock != null && wakeLock.isHeld()) wakeLock.release();
        super.onDestroy();
    }
}
