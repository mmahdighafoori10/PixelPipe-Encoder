package io.pixelpipe.encoder;

import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.content.SharedPreferences;
import android.database.Cursor;
import android.net.Uri;
import android.os.Environment;
import android.provider.MediaStore;
import android.provider.MediaStore.Video.Media;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.OutputStream;
import java.util.Map;
import java.util.UUID;

/** A private scratch file is copied to an invisible, newly allocated MediaStore row.
 * Keep a per-job receipt so a process death after publication does not create duplicates. */
final class OutputStore {
    private static final String DIRECTORY = Environment.DIRECTORY_MOVIES + "/PixelPipe/";
    private static final Uri VIDEOS = Media.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY);

    private static SharedPreferences receipts(Context c) {
        return c.getSharedPreferences("published-v1", Context.MODE_PRIVATE);
    }

    static void acknowledge(Context context, String id) {
        receipts(context).edit().remove(id).apply();
    }

    static File scratchDir(Context context) {
        return new File(context.getCacheDir(), "pixelpipe-encode");
    }

    static Uri publish(Context context, String id, File file, Batch batch) throws IOException {
        batch.check();
        ContentResolver resolver = context.getContentResolver();
        File shared = Environment.getExternalStorageDirectory();
        if (file.length() > Math.max(0,
                new android.os.StatFs(shared.getPath()).getAvailableBytes() - 8_388_608L))
            throw new IOException("Not enough free space for the final copy in Movies/PixelPipe.");
        ContentValues meta = new ContentValues();
        meta.put(Media.DISPLAY_NAME, "PixelPipe_" + UUID.randomUUID().toString().substring(0, 12) + ".mp4");
        meta.put(Media.MIME_TYPE, "video/mp4");
        meta.put(Media.RELATIVE_PATH, DIRECTORY);
        meta.put(Media.IS_PENDING, 1);
        Uri uri = resolver.insert(VIDEOS, meta);
        if (uri == null) throw new IOException("Cannot create a video in Movies/PixelPipe.");
        boolean published = false;
        try {
            if (!receipts(context).edit().putString(id, uri.toString()).commit())
                throw new IOException("Could not save an output receipt.");
            try (FileInputStream in = new FileInputStream(file);
                    OutputStream out = resolver.openOutputStream(uri, "w")) {
                if (out == null) throw new IOException("Cannot open the new output.");
                byte[] buffer = new byte[256 * 1024];
                int n;
                while ((n = in.read(buffer)) != -1) {
                    batch.check();
                    out.write(buffer, 0, n);
                }
            }
            if (MediaProbe.size(context, uri) != file.length())
                throw new IOException("The saved data did not match the verified file.");
            batch.check();
            ContentValues ready = new ContentValues();
            ready.put(Media.IS_PENDING, 0);
            if (resolver.update(uri, ready, null, null) != 1)
                throw new IOException("Could not publish the copy.");
            published = true;
            return uri;
        } finally {
            if (!published) removePending(context, id, uri);
        }
    }

    interface Recovery { void restored(String id, Uri output, long size); }

    static void recover(Context c, Recovery recovery) {
        File[] files = scratchDir(c).listFiles();
        if (files != null) for (File f : files) {
            if (f.isFile() && f.getName().startsWith("encode-") && f.getName().endsWith(".mp4"))
                f.delete();
        }
        for (Map.Entry<String, ?> entry : receipts(c).getAll().entrySet()) {
            String id = entry.getKey();
            Uri uri = Uri.parse(String.valueOf(entry.getValue()));
            if (!uri.toString().startsWith(VIDEOS.toString() + "/")) continue;
            try (Cursor row = c.getContentResolver().query(uri,
                    new String[]{ Media.IS_PENDING, Media.SIZE, Media.OWNER_PACKAGE_NAME }, null, null, null)) {
                if (row == null) continue;
                if (!row.moveToFirst()) {
                    acknowledge(c, id);
                } else if (row.getInt(0) == 0) {
                    recovery.restored(id, uri, row.getLong(1));
                } else if (c.getPackageName().equals(row.getString(2))) {
                    removePending(c, id, uri);
                }
            } catch (RuntimeException ignored) {
                // Storage may be offline. Never delete a row whose ownership/state is unknown.
            }
        }
    }

    private static void removePending(Context c, String id, Uri uri) {
        try {
            if (c.getContentResolver().delete(uri, Media.IS_PENDING + " = 1", null) == 1)
                acknowledge(c, id);
        } catch (RuntimeException ignored) {
            // Recover on next process start. MediaStore also expires stale pending rows.
        }
    }
}
