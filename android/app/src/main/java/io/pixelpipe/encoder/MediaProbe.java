package io.pixelpipe.encoder;

import android.content.Context;
import android.content.res.AssetFileDescriptor;
import android.media.MediaExtractor;
import android.media.MediaFormat;
import android.net.Uri;
import java.io.File;
import java.io.IOException;

/** Probe the stream, not its extension. Output must agree with the requested transformation. */
final class MediaProbe {
    int width, height, rotation, audioTracks, audioBps;
    long durationUs;
    double fps;
    String mime;

    static long size(Context context, Uri uri) throws IOException {
        try (AssetFileDescriptor fd = context.getContentResolver().openAssetFileDescriptor(uri, "r")) {
            if (fd == null) throw new IOException("Cannot read the selected video.");
            return Math.max(0, fd.getLength());
        }
    }

    static MediaProbe read(Context context, Uri source, File file) throws IOException {
        MediaExtractor extractor = new MediaExtractor();
        try {
            if (file != null) extractor.setDataSource(file.getAbsolutePath());
            else extractor.setDataSource(context, source, null);
            MediaProbe probe = new MediaProbe();
            int videoIndex = -1;
            for (int i = 0; i < extractor.getTrackCount(); i++) {
                MediaFormat track = extractor.getTrackFormat(i);
                String mime = track.getString(MediaFormat.KEY_MIME);
                if (mime == null) continue;
                if (mime.startsWith("video/") && videoIndex == -1) {
                    videoIndex = i;
                    probe.mime = mime;
                    probe.width = track.getInteger(MediaFormat.KEY_WIDTH, 0);
                    probe.height = track.getInteger(MediaFormat.KEY_HEIGHT, 0);
                    probe.rotation = Math.floorMod(track.getInteger(MediaFormat.KEY_ROTATION, 0), 360);
                    probe.durationUs = track.getLong(MediaFormat.KEY_DURATION, 0);
                    if (track.containsKey(MediaFormat.KEY_FRAME_RATE)) {
                        try { probe.fps = track.getInteger(MediaFormat.KEY_FRAME_RATE); }
                        catch (ClassCastException e) { probe.fps = track.getFloat(MediaFormat.KEY_FRAME_RATE); }
                    }
                } else if (mime.startsWith("audio/")) {
                    probe.audioTracks++;
                    int rate = track.getInteger(MediaFormat.KEY_BIT_RATE, -1);
                    probe.audioBps = rate <= 0 || probe.audioBps < 0 ? -1
                            : (int) Math.min(Integer.MAX_VALUE, (long) probe.audioBps + rate);
                }
            }
            if (videoIndex == -1) throw new IOException("No video track found.");
            extractor.selectTrack(videoIndex);
            if (extractor.getSampleSize() <= 0) throw new IOException("Empty video track.");
            return probe;
        } finally {
            extractor.release();
        }
    }

    void verify(MediaProbe out, int expectedWidth, int expectedHeight, boolean copy, boolean mute)
            throws IOException {
        String expectedMime = copy ? mime : MediaFormat.MIMETYPE_VIDEO_AVC;
        if (!expectedMime.equals(out.mime) || out.width != (copy ? width : expectedWidth)
                || out.height != (copy ? height : expectedHeight) || out.rotation != rotation)
            throw new IOException("Output video format, size or rotation did not match.");
        if (out.audioTracks != (mute ? 0 : audioTracks))
            throw new IOException("Unexpected audio tracks. The original was kept.");
        if (out.durationUs <= 0 || (durationUs > 0
                && Math.abs(out.durationUs - durationUs) > Math.max(250_000L, durationUs / 500)))
            throw new IOException("The output duration did not match the source.");
    }
}
