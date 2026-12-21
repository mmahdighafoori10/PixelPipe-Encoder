package io.pixelpipe.encoder;

import android.app.Activity;
import android.app.Instrumentation;
import android.content.Context;
import android.media.MediaExtractor;
import android.media.MediaFormat;
import android.net.Uri;
import android.os.Bundle;
import io.pixelpipe.encoder.media.CodecEngine;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.nio.ByteBuffer;
import java.security.MessageDigest;
import java.util.Arrays;
import java.util.concurrent.CancellationException;

/** Device-only codec probe. Uses APK test assets and private cache, never a user's library. */
public final class DeviceChecks extends Instrumentation {
    @Override public void onCreate(Bundle args) { super.onCreate(args); start(); }

    @Override public void onStart() {
        Bundle report = new Bundle();
        int result = Activity.RESULT_CANCELED;
        try {
            runChecks();
            report.putString("stream", "PixelPipe device checks PASS: AVC, AAC, cap, copy, cancel\n");
            result = Activity.RESULT_OK;
        } catch (Throwable failure) {
            report.putString("stream", "PixelPipe device checks FAILED: "
                    + android.util.Log.getStackTraceString(failure) + "\n");
        }
        finish(result, report);
    }

    private void runChecks() throws Exception {
        Context context = getTargetContext();
        File dir = context.getCacheDir();
        File source = File.createTempFile("device-in-", ".mp4", dir);
        File muted = File.createTempFile("device-muted-", ".mp4", dir);
        File compressed = File.createTempFile("device-encode-", ".mp4", dir);
        File stopped = File.createTempFile("device-stop-", ".mp4", dir);
        try {
            try (InputStream input = getContext().getAssets().open("fixture.mp4");
                    FileOutputStream out = new FileOutputStream(source)) {
                byte[] chunk = new byte[16384];
                for (int n; (n = input.read(chunk)) != -1;) out.write(chunk, 0, n);
            }
            Uri uri = Uri.fromFile(source);
            MediaProbe in = MediaProbe.read(context, uri, null);
            if (in.width != 640 || in.height != 360 || in.audioTracks != 1)
                throw new AssertionError("Unexpected input tracks");
            CodecEngine.muteCopy(context, uri, muted, () -> false, p -> {});
            in.verify(MediaProbe.read(context, null, muted), 640, 360, true, true);
            if (!Arrays.equals(video(source, 60), video(muted, 60)) || muted.length() >= source.length())
                throw new AssertionError("Mute did not preserve the compressed pictures");
            int[] progress = {-1};
            CodecEngine.encode(context, uri, compressed, 320, 180, 400_000, 25, false, () -> false,
                    p -> {
                        if (p < progress[0] || p > 100) throw new AssertionError("Invalid progress");
                        progress[0] = p;
                    });
            in.verify(MediaProbe.read(context, null, compressed), 320, 180, false, false);
            video(compressed, 50);
            if (progress[0] != 100) throw new AssertionError("Missing completion");
            try {
                CodecEngine.muteCopy(context, uri, stopped, () -> true, p -> {});
                throw new AssertionError("Cancellation ignored");
            } catch (CancellationException expected) {
                if (stopped.length() != 0) throw new AssertionError("Cancelled output was written");
            }
        } finally {
            source.delete();
            muted.delete();
            compressed.delete();
            stopped.delete();
        }
    }

    private static byte[] video(File file, int frames) throws Exception {
        MediaExtractor extractor = new MediaExtractor();
        try {
            extractor.setDataSource(file.getAbsolutePath());
            for (int i = 0; i < extractor.getTrackCount(); i++)
                if ("video/avc".equals(extractor.getTrackFormat(i).getString(MediaFormat.KEY_MIME))) {
                    extractor.selectTrack(i);
                    break;
                }
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            ByteBuffer packet = ByteBuffer.allocate(1024 * 1024);
            int count = 0;
            while (extractor.getSampleTrackIndex() >= 0) {
                packet.clear();
                int n = extractor.readSampleData(packet, 0);
                if (n <= 0) throw new AssertionError("Missing frame");
                digest.update(packet.array(), 0, n);
                count++;
                extractor.advance();
            }
            if (count != frames) throw new AssertionError(count + " frames, expected " + frames);
            return digest.digest();
        } finally { extractor.release(); }
    }
}
