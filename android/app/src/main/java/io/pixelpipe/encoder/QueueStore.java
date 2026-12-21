package io.pixelpipe.encoder;

import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.database.Cursor;
import android.net.Uri;
import android.os.Handler;
import android.os.Looper;
import android.provider.OpenableColumns;

import org.json.JSONArray;
import org.json.JSONException;

import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Single main-thread writer. Android services and activities share this process, never each other. */
public final class QueueStore {
    private final Context app;
    private final SharedPreferences storage;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final ExecutorService metadata = Executors.newSingleThreadExecutor();
    private final List<Job> rows = new ArrayList<>();
    private final Set<Runnable> observers = new HashSet<>();
    private Batch batch;
    private boolean recovering;

    public static QueueStore get(Context context) {
        return ((PixelPipeApp) context.getApplicationContext()).queue;
    }

    QueueStore(PixelPipeApp context) {
        app = context;
        storage = app.getSharedPreferences("queue-v1", Context.MODE_PRIVATE);
        try {
            JSONArray saved = new JSONArray(storage.getString("rows", "[]"));
            for (int i = 0; i < saved.length(); i++) {
                Job job = new Job(saved.getJSONObject(i));
                if ("content".equals(job.source.getScheme())) rows.add(job);
            }
        } catch (JSONException ignored) {
            // Recover complete rows if a previous format contained a malformed entry.
        }
        recovering = true;
        metadata.execute(() -> {
            try {
                OutputStore.recover(app, (id, uri, size) -> main.post(() -> {
                    Job job = find(id);
                    if (job != null) {
                        job.state = "DONE";
                        job.progress = 100;
                        job.detail = "";
                        job.output = uri;
                        job.outputBytes = size;
                    }
                }));
            } finally {
                main.post(() -> {
                    recovering = false;
                    changed(true);
                });
            }
        });
    }

    public void observe(Runnable listener) { observers.add(listener); }
    public void forget(Runnable listener) { observers.remove(listener); }
    public List<Job> jobs() { return Collections.unmodifiableList(rows); }
    public boolean isRunning() { return batch != null || recovering; }
    public boolean isRecovering() { return recovering; }

    private Job find(String id) {
        for (Job job : rows) if (job.id.equals(id)) return job;
        return null;
    }

    public void add(List<Uri> uris) {
        if (isRunning()) return;
        for (Uri uri : uris) {
            if (rows.size() >= 100 || uri == null || !"content".equals(uri.getScheme())) continue;
            boolean duplicate = false;
            for (Job j : rows) if (uri.equals(j.source)) duplicate = true;
            if (duplicate) continue;
            Job job = new Job(uri);
            rows.add(job);
            metadata.execute(() -> describe(job));
        }
        changed(true);
    }

    private void describe(Job job) {
        String[] columns = {OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE};
        try (Cursor cursor = app.getContentResolver().query(job.source, columns, null, null, null)) {
            if (cursor == null || !cursor.moveToFirst()) return;
            int title = cursor.getColumnIndex(columns[0]), size = cursor.getColumnIndex(columns[1]);
            String name = title < 0 ? null : cursor.getString(title);
            long bytes = size < 0 ? 0 : cursor.getLong(size);
            main.post(() -> {
                if (!rows.contains(job)) return;
                if (name != null && !name.isEmpty()) job.name = name.substring(0, Math.min(200, name.length()));
                if (bytes > 0 && job.bytes == 0) job.bytes = bytes;
                changed(true);
            });
        } catch (RuntimeException ignored) {
            // Metadata is optional here. The worker probes the real file again at start.
        }
    }

    public void remove(String id) {
        Job row = find(id);
        if (!isRunning() && row != null) {
            rows.remove(row);
            release(row);
            changed(true);
        }
    }

    public void clearFinished() {
        if (isRunning()) return;
        for (Job job : new ArrayList<>(rows)) {
            if (!job.waiting() && !job.active()) {
                rows.remove(job);
                release(job);
            }
        }
        changed(true);
    }

    public void retry(String id) {
        Job row = find(id);
        if (row == null || isRunning() || row.active() || row.output != null) return;
        row.state = "READY";
        row.progress = 0;
        row.detail = "";
        changed(true);
    }

    private void release(Job job) {
        try {
            app.getContentResolver().releasePersistableUriPermission(job.source,
                    Intent.FLAG_GRANT_READ_URI_PERMISSION);
        } catch (RuntimeException ignored) {
            // Provider already revoked the grant.
        }
        OutputStore.acknowledge(app, job.id);
    }

    public void start(Activity activity, int edge, int fps, int reduction, boolean mute, boolean copy) {
        if (isRunning()) return;
        Batch next = new Batch(rows, edge, fps, reduction, mute, copy);
        if (next.entries.isEmpty()) return;
        batch = next;
        try {
            activity.startForegroundService(new Intent(activity, EncodeService.class));
            changed(false);
        } catch (RuntimeException error) {
            batch = null;
            changed(false);
            throw error;
        }
    }

    Batch current() { return batch; }
    public void cancel() { if (batch != null) batch.stopped = true; }
    public void skip() {
        if (batch == null) return;
        for (Job row : rows) if (row.active()) batch.skip(row.id);
    }

    void update(Batch run, String id, String state, int progress, long bytes,
                String detail, Uri output, long outputBytes) {
        main.post(() -> {
            if (batch != run) return;
            Job row = find(id);
            if (row == null) return;
            boolean transition = !row.state.equals(state);
            row.state = state;
            row.progress = progress;
            row.detail = detail;
            if (bytes > 0) row.bytes = bytes;
            row.output = output;
            row.outputBytes = outputBytes;
            changed(transition);
        });
    }

    void finish(Batch run, String reason) {
        if (batch != run) return;
        for (Job row : rows) {
            if (row.active()) {
                row.state = "INTERRUPTED";
                row.detail = reason;
                row.progress = 0;
            }
        }
        batch = null;
        changed(true);
    }

    private void changed(boolean persist) {
        if (persist) {
            JSONArray items = new JSONArray();
            try {
                for (Job row : rows) items.put(row.json());
                storage.edit().putString("rows", items.toString()).apply();
            } catch (JSONException impossible) {
                throw new IllegalStateException(impossible);
            }
        }
        for (Runnable listener : new ArrayList<>(observers)) listener.run();
    }
}
