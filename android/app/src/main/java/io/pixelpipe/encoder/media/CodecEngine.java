package io.pixelpipe.encoder.media;

import android.content.Context;
import android.media.MediaCodec;
import android.media.MediaCodecInfo;
import android.media.MediaCodecList;
import android.media.MediaExtractor;
import android.media.MediaFormat;
import android.media.MediaMuxer;
import android.net.Uri;

import java.io.File;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.util.Objects;
import java.util.concurrent.CancellationException;
import java.util.concurrent.TimeUnit;
import java.util.function.BooleanSupplier;
import java.util.function.IntConsumer;

/**
 * Synchronous, worker-thread-only MP4 processing. The caller owns the scratch destination
 * and must discard it if this method throws. The input is never opened for writing.
 */
public final class CodecEngine {
    private static final String AVC = MediaFormat.MIMETYPE_VIDEO_AVC;
    private static final long WAIT_US = 10_000;
    private static final long STALL_NS = TimeUnit.SECONDS.toNanos(20);
    private static final int MAX_COPY_SAMPLE = 64 * 1024 * 1024;
    // The info size is zero; a real backing byte keeps the native address non-null.
    private static final ByteBuffer EMPTY_SAMPLE = ByteBuffer.allocateDirect(1);

    private CodecEngine() {}

    public static void encode(Context context, Uri source, File destination, int width, int height,
            int videoBps, int fpsCap, boolean mute, BooleanSupplier cancelled, IntConsumer progress)
            throws Exception {
        if (width < 2 || height < 2 || (width & 1) != 0 || (height & 1) != 0
                || videoBps <= 0 || fpsCap < 0) {
            throw new IllegalArgumentException("Invalid AVC dimensions, bitrate, or frame-rate cap");
        }
        verifyDestination(source, destination);
        Progress updates = new Progress(progress);
        checkCancelled(cancelled);
        updates.send(0);
        try (Input input = new Input(context, source)) {
            Track sourceVideo = videoTrack(input.extractor);
            MediaFormat sourceFormat = sourceVideo.format();
            rejectHdr(sourceFormat);
            int rotation = rotation(sourceFormat);
            long durationUs = duration(sourceFormat);
            int nominalFps = nominalFrameRate(sourceFormat, fpsCap);
            MediaFormat outputFormat = MediaFormat.createVideoFormat(AVC, width, height);
            outputFormat.setInteger(MediaFormat.KEY_COLOR_FORMAT,
                    MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface);
            outputFormat.setInteger(MediaFormat.KEY_BIT_RATE, videoBps);
            outputFormat.setInteger(MediaFormat.KEY_FRAME_RATE, nominalFps);
            outputFormat.setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, 2);
            outputFormat.setInteger(MediaFormat.KEY_MAX_B_FRAMES, 0);
            copyColorKey(sourceFormat, outputFormat, MediaFormat.KEY_COLOR_STANDARD);
            copyColorKey(sourceFormat, outputFormat, MediaFormat.KEY_COLOR_RANGE);
            copyColorKey(sourceFormat, outputFormat, MediaFormat.KEY_COLOR_TRANSFER);

            input.extractor.selectTrack(sourceVideo.index());
            // MediaCodec applies declared rotation when rendering to its output Surface.
            // Keep the pixels in raw frame orientation and write the source angle once, in MP4.
            sourceFormat.setInteger(MediaFormat.KEY_ROTATION, 0);
            if (android.os.Build.VERSION.SDK_INT >= 31) {
                sourceFormat.setInteger(MediaFormat.KEY_ALLOW_FRAME_DROP, 0);
            }

            try (AudioPackets audio = mute ? null : new AudioPackets(context, source);
                    Codec encoder = newEncoder(outputFormat, width, height, cancelled);
                    GlEncoderSurface encoderSurface = new GlEncoderSurface(
                            encoder.codec.createInputSurface());
                    GlDecoderTexture decoderTexture = new GlDecoderTexture();
                    Codec decoder = new Codec(MediaCodec.createDecoderByType(sourceVideo.mime()))) {
                decoder.codec.configure(sourceFormat, decoderTexture.surface(), null, 0);
                encoder.codec.start();
                decoder.codec.start();
                checkCancelled(cancelled);
                try (Output output = new Output(destination, rotation)) {
                    transcode(input.extractor, decoder.codec, encoder.codec, encoderSurface,
                            decoderTexture, output, audio, width, height, durationUs, fpsCap,
                            cancelled, updates);
                    checkCancelled(cancelled);
                    output.finish();
                }
            }
        } catch (MediaCodec.CodecException failure) {
            throw new IOException("Android could not transcode this video (" + failure.getDiagnosticInfo()
                    + ")", failure);
        }
        checkCancelled(cancelled);
        updates.send(100);
    }

    /** Removes audio without decoding or re-encoding the source's MP4-compatible video track. */
    public static void muteCopy(Context context, Uri source, File destination,
            BooleanSupplier cancelled, IntConsumer progress) throws Exception {
        verifyDestination(source, destination);
        Progress updates = new Progress(progress);
        checkCancelled(cancelled);
        updates.send(0);
        try (Input input = new Input(context, source)) {
            Track video = videoTrack(input.extractor);
            input.extractor.selectTrack(video.index());
            if (input.extractor.getSampleTrackIndex() < 0) {
                throw new IOException("The source video track is empty");
            }
            try (Output output = new Output(destination, rotation(video.format()))) {
                int track;
                try {
                    track = output.muxer.addTrack(video.format());
                    output.muxer.start();
                } catch (IllegalArgumentException | IllegalStateException unsupported) {
                    throw new IOException("This video cannot be copied into an MP4. Use video "
                            + "encoding with audio disabled instead.", unsupported);
                }
                SampleBuffer samples = new SampleBuffer();
                long firstUs = checkTimestamp(input.extractor.getSampleTime());
                long durationUs = duration(video.format());
                long lastUs = firstUs;
                while (input.extractor.getSampleTrackIndex() >= 0) {
                    checkCancelled(cancelled);
                    long writtenUs = samples.copy(input.extractor, output.muxer, track);
                    lastUs = Math.max(lastUs, writtenUs);
                    updates.fromTime(firstUs, lastUs, durationUs);
                }
                writeTrackEnd(output.muxer, track, firstUs, lastUs, durationUs);
                checkCancelled(cancelled);
                output.finish();
            }
        }
        checkCancelled(cancelled);
        updates.send(100);
    }

    private static void transcode(MediaExtractor input, MediaCodec decoder, MediaCodec encoder,
            GlEncoderSurface encoderSurface, GlDecoderTexture decoderTexture, Output output,
            AudioPackets audio, int width, int height, long durationUs, int fpsCap,
            BooleanSupplier cancelled, Progress updates) throws IOException {
        boolean inputEnded = false;
        boolean decoderEnded = false;
        boolean encoderEnded = false;
        int muxVideo = -1;
        long firstFrameUs = -1;
        long lastFrameUs = -1;
        long lastBucket = -1;
        long firstOutputUs = -1;
        long lastOutputUs = -1;
        long lastActivity = System.nanoTime();
        MediaCodec.BufferInfo encoded = new MediaCodec.BufferInfo();
        MediaCodec.BufferInfo decoded = new MediaCodec.BufferInfo();

        while (!encoderEnded) {
            checkCancelled(cancelled);
            boolean activity = false;
            // Drain the encoder before queuing another EGL buffer so its input queue stays free.
            long waitForEncoder = decoderEnded ? WAIT_US : 0;
            while (true) {
                checkCancelled(cancelled);
                int index = encoder.dequeueOutputBuffer(encoded, waitForEncoder);
                waitForEncoder = 0;
                if (index == MediaCodec.INFO_TRY_AGAIN_LATER) {
                    break;
                }
                if (index == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                    if (muxVideo >= 0) {
                        throw new IOException("The AVC encoder changed format after output started");
                    }
                    muxVideo = output.muxer.addTrack(encoder.getOutputFormat());
                    if (audio != null) {
                        audio.addTracks(output.muxer);
                    }
                    output.muxer.start();
                    activity = true;
                } else if (index == MediaCodec.INFO_OUTPUT_BUFFERS_CHANGED) {
                    activity = true; // Access is via getOutputBuffer(), not a cached array.
                } else if (index >= 0) {
                    try {
                        encoderEnded = (encoded.flags & MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0;
                        if (encoded.size > 0
                                && (encoded.flags & MediaCodec.BUFFER_FLAG_CODEC_CONFIG) == 0) {
                            if (muxVideo < 0) {
                                throw new IOException("The AVC encoder returned no output format");
                            }
                            long timeUs = checkTimestamp(encoded.presentationTimeUs);
                            if (timeUs < lastOutputUs) {
                                throw new IOException("The AVC encoder returned out-of-order frames");
                            }
                            if (audio != null) {
                                audio.writeThrough(output.muxer, timeUs, cancelled);
                            }
                            ByteBuffer packet = requireBuffer(encoder.getOutputBuffer(index));
                            packet.position(encoded.offset);
                            packet.limit(encoded.offset + encoded.size);
                            encoded.flags &= ~MediaCodec.BUFFER_FLAG_END_OF_STREAM;
                            output.muxer.writeSampleData(muxVideo, packet, encoded);
                            if (firstOutputUs < 0) {
                                firstOutputUs = timeUs;
                            }
                            lastOutputUs = timeUs;
                        }
                    } finally {
                        encoder.releaseOutputBuffer(index, false);
                    }
                    activity = true;
                    if (encoderEnded) {
                        break;
                    }
                } else {
                    throw new IOException("Unexpected AVC encoder status: " + index);
                }
            }
            if (encoderEnded) {
                break;
            }

            if (!inputEnded) {
                int index = decoder.dequeueInputBuffer(0);
                if (index >= 0) {
                    inputEnded = queueDecoderInput(input, decoder, index);
                    activity = true;
                }
            }
            if (!decoderEnded) {
                int index = decoder.dequeueOutputBuffer(decoded, activity ? 0 : WAIT_US);
                if (index == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                    rejectHdr(decoder.getOutputFormat());
                    activity = true;
                } else if (index == MediaCodec.INFO_OUTPUT_BUFFERS_CHANGED) {
                    activity = true;
                } else if (index >= 0) {
                    decoderEnded = (decoded.flags & MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0;
                    boolean hasFrame = decoded.size > 0
                            && (decoded.flags & MediaCodec.BUFFER_FLAG_CODEC_CONFIG) == 0;
                    boolean render = false;
                    long frameUs = decoded.presentationTimeUs;
                    try {
                        if (hasFrame) {
                            checkTimestamp(frameUs);
                            if (frameUs < lastFrameUs) {
                                throw new IOException("The decoder returned out-of-order video frames");
                            }
                            if (firstFrameUs < 0) {
                                firstFrameUs = frameUs;
                            }
                            lastFrameUs = frameUs;
                            // Keep at most one original frame per frame-rate interval; never
                            // synthesize frames or change the timestamps of the retained frames.
                            long bucket = fpsCap > 0 ? frameBucket(frameUs - firstFrameUs, fpsCap) : 0;
                            render = fpsCap == 0 || bucket > lastBucket;
                            if (render) {
                                lastBucket = bucket;
                            }
                        }
                    } finally {
                        decoder.releaseOutputBuffer(index, render);
                    }
                    if (render) {
                        decoderTexture.drawFrame(width, height, cancelled);
                        encoderSurface.submit(frameUs);
                    }
                    if (hasFrame) {
                        updates.fromTime(firstFrameUs, frameUs, durationUs);
                    }
                    if (decoderEnded) {
                        if (firstFrameUs < 0) {
                            throw new IOException("The source did not contain decodable video frames");
                        }
                        encoder.signalEndOfInputStream();
                    }
                    activity = true;
                } else if (index != MediaCodec.INFO_TRY_AGAIN_LATER) {
                    throw new IOException("Unexpected video decoder status: " + index);
                }
            }
            if (activity) {
                lastActivity = System.nanoTime();
            } else if (System.nanoTime() - lastActivity > STALL_NS) {
                throw new IOException("Timed out waiting for the Android video codecs");
            }
        }
        if (muxVideo < 0 || firstOutputUs < 0) {
            throw new IOException("The AVC encoder did not produce any video samples");
        }
        writeTrackEnd(output.muxer, muxVideo, firstOutputUs, lastOutputUs, durationUs);
        if (audio != null) {
            audio.writeThrough(output.muxer, Long.MAX_VALUE, cancelled);
        }
    }

    private static boolean queueDecoderInput(MediaExtractor extractor, MediaCodec decoder, int index)
            throws IOException {
        if (extractor.getSampleTrackIndex() < 0) {
            decoder.queueInputBuffer(index, 0, 0, 0, MediaCodec.BUFFER_FLAG_END_OF_STREAM);
            return true;
        }
        int sourceFlags = extractor.getSampleFlags();
        rejectEncrypted(sourceFlags);
        ByteBuffer target = requireBuffer(decoder.getInputBuffer(index));
        target.clear();
        long sampleSize = extractor.getSampleSize();
        if (sampleSize < 0 || sampleSize > target.remaining()) {
            throw new IOException("A source video packet exceeds the decoder's input capacity");
        }
        int read = extractor.readSampleData(target, 0);
        if (read != sampleSize) {
            throw new IOException("Could not read the entire source video packet");
        }
        int flags = syncFlag(sourceFlags);
        if ((sourceFlags & MediaExtractor.SAMPLE_FLAG_PARTIAL_FRAME) != 0) {
            flags |= MediaCodec.BUFFER_FLAG_PARTIAL_FRAME;
        }
        decoder.queueInputBuffer(index, 0, read, checkTimestamp(extractor.getSampleTime()), flags);
        extractor.advance();
        return false;
    }

    private static Codec newEncoder(MediaFormat format, int width, int height,
            BooleanSupplier cancelled) throws IOException {
        IOException unavailable = new IOException(
                "No Android AVC encoder accepted " + width + " × " + height
                + " at the requested bitrate and frame rate on this device");
        for (MediaCodecInfo info : new MediaCodecList(MediaCodecList.REGULAR_CODECS).getCodecInfos()) {
            checkCancelled(cancelled);
            if (!info.isEncoder() || info.isAlias()) {
                continue;
            }
            MediaCodecInfo.CodecCapabilities capabilities;
            try {
                capabilities = info.getCapabilitiesForType(AVC);
            } catch (IllegalArgumentException notAvc) {
                continue;
            }
            boolean surfaceInput = false;
            for (int color : capabilities.colorFormats) {
                surfaceInput |= color == MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface;
            }
            if (!surfaceInput || !capabilities.getVideoCapabilities().isSizeSupported(width, height)) {
                continue;
            }
            try {
                Codec candidate = new Codec(MediaCodec.createByCodecName(info.getName()));
                boolean configured = false;
                try {
                    candidate.codec.configure(format, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE);
                    configured = true;
                    return candidate;
                } finally {
                    if (!configured) {
                        candidate.close();
                    }
                }
            } catch (IOException | RuntimeException failure) {
                unavailable.addSuppressed(failure);
            }
        }
        throw unavailable;
    }

    private static long frameBucket(long elapsedUs, int fpsCap) {
        // Timestamp quantization alone should not drop a frame exactly on a boundary.
        return (elapsedUs / 1_000_000L) * fpsCap
                + ((elapsedUs % 1_000_000L) * fpsCap + fpsCap) / 1_000_000L;
    }

    private static void writeTrackEnd(MediaMuxer muxer, int track, long firstUs, long lastUs,
            long durationUs) {
        if (durationUs > 0 && firstUs <= Long.MAX_VALUE - durationUs) {
            long endUs = firstUs + durationUs;
            if (endUs > lastUs) {
                MediaCodec.BufferInfo end = new MediaCodec.BufferInfo();
                end.set(0, 0, endUs, MediaCodec.BUFFER_FLAG_END_OF_STREAM);
                muxer.writeSampleData(track, EMPTY_SAMPLE.duplicate(), end);
            }
        }
    }

    private static void verifyDestination(Uri source, File destination) throws IOException {
        Objects.requireNonNull(source, "source");
        Objects.requireNonNull(destination, "destination");
        if ("file".equals(source.getScheme()) && source.getPath() != null
                && new File(source.getPath()).getCanonicalFile().equals(destination.getCanonicalFile())) {
            throw new IOException("The source video cannot be used as the output file");
        }
        if (destination.exists() && (!destination.isFile() || destination.length() != 0)) {
            throw new IOException("The scratch output file is not empty");
        }
    }

    static void checkCancelled(BooleanSupplier cancelled) {
        if (Thread.currentThread().isInterrupted() || cancelled.getAsBoolean()) {
            throw new CancellationException("Video processing canceled");
        }
    }

    private static int syncFlag(int extractorFlags) {
        return (extractorFlags & MediaExtractor.SAMPLE_FLAG_SYNC) != 0
                ? MediaCodec.BUFFER_FLAG_KEY_FRAME : 0;
    }

    private static void rejectEncrypted(int flags) throws IOException {
        if ((flags & MediaExtractor.SAMPLE_FLAG_ENCRYPTED) != 0) {
            throw new IOException("Encrypted or protected input is not supported");
        }
    }

    private static ByteBuffer requireBuffer(ByteBuffer buffer) throws IOException {
        if (buffer == null) {
            throw new IOException("Android did not provide an expected codec buffer");
        }
        return buffer;
    }

    private static long checkTimestamp(long timeUs) throws IOException {
        if (timeUs < 0) {
            throw new IOException("The source or codec provided a negative media timestamp");
        }
        return timeUs;
    }

    private static Track videoTrack(MediaExtractor extractor) throws IOException {
        for (int index = 0; index < extractor.getTrackCount(); index++) {
            MediaFormat format = extractor.getTrackFormat(index);
            String mime = format.getString(MediaFormat.KEY_MIME);
            if (mime != null && mime.startsWith("video/")) {
                return new Track(index, format, mime);
            }
        }
        throw new IOException("No video track was found in the selected file");
    }

    private static int rotation(MediaFormat format) throws IOException {
        int rotation = format.getInteger(MediaFormat.KEY_ROTATION, 0);
        int normalized = Math.floorMod(rotation, 360);
        if (normalized % 90 != 0) {
            throw new IOException("The source rotation cannot be represented in the output MP4");
        }
        return normalized;
    }

    private static long duration(MediaFormat format) {
        return format.getLong(MediaFormat.KEY_DURATION, 0);
    }

    private static int nominalFrameRate(MediaFormat format, int fpsCap) {
        float rate = 0;
        if (format.containsKey(MediaFormat.KEY_FRAME_RATE)) {
            try {
                rate = format.getInteger(MediaFormat.KEY_FRAME_RATE);
            } catch (ClassCastException floatingPointRate) {
                rate = format.getFloat(MediaFormat.KEY_FRAME_RATE);
            }
        }
        int nominal = Float.isFinite(rate) && rate > 0 ? Math.max(1, Math.round(rate)) : 30;
        return fpsCap > 0 ? Math.min(nominal, fpsCap) : nominal;
    }

    private static void rejectHdr(MediaFormat format) throws IOException {
        int transfer = format.getInteger(MediaFormat.KEY_COLOR_TRANSFER, 0);
        if (transfer == MediaFormat.COLOR_TRANSFER_ST2084 || transfer == MediaFormat.COLOR_TRANSFER_HLG
                || format.containsKey(MediaFormat.KEY_HDR_STATIC_INFO)
                || MediaFormat.MIMETYPE_VIDEO_DOLBY_VISION.equals(format.getString(MediaFormat.KEY_MIME))) {
            throw new IOException("HDR video cannot be safely converted by this SDR AVC encoder. "
                    + "Use a source converted to SDR first.");
        }
    }

    private static void copyColorKey(MediaFormat from, MediaFormat to, String key) {
        int value = from.getInteger(key, 0);
        if (value > 0) {
            to.setInteger(key, value);
        }
    }

    private record Track(int index, MediaFormat format, String mime) {}

    private static final class Input implements AutoCloseable {
        final MediaExtractor extractor;

        Input(Context context, Uri source) throws IOException {
            extractor = new MediaExtractor();
            try {
                extractor.setDataSource(context, source, null);
            } catch (IOException | RuntimeException | Error failure) {
                extractor.release();
                throw failure;
            }
        }

        @Override public void close() {
            extractor.release();
        }
    }

    private record Codec(MediaCodec codec) implements AutoCloseable {
        @Override public void close() {
            codec.release();
        }
    }

    private static final class Output implements AutoCloseable {
        final MediaMuxer muxer;

        Output(File scratch, int rotation) throws IOException {
            muxer = new MediaMuxer(scratch.getAbsolutePath(),
                    MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4);
            try {
                muxer.setOrientationHint(rotation);
            } catch (RuntimeException | Error failure) {
                muxer.release();
                throw failure;
            }
        }

        void finish() {
            muxer.stop();
        }

        @Override public void close() {
            muxer.release();
        }
    }

    private static final class SampleBuffer {
        private final MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
        private ByteBuffer bytes;

        long copy(MediaExtractor source, MediaMuxer destination, int track) throws IOException {
            long size = source.getSampleSize();
            int flags = source.getSampleFlags();
            rejectEncrypted(flags);
            if ((flags & MediaExtractor.SAMPLE_FLAG_PARTIAL_FRAME) != 0) {
                throw new IOException("A fragmented media packet cannot be copied unchanged");
            }
            if (size <= 0 || size > MAX_COPY_SAMPLE) {
                throw new IOException("A source media packet has an unsupported size");
            }
            if (bytes == null || bytes.capacity() < size) {
                bytes = ByteBuffer.allocateDirect(Math.max(32 * 1024, (int) size));
            }
            bytes.clear();
            int read = source.readSampleData(bytes, 0);
            if (read != size) {
                throw new IOException("Could not read the entire source media packet");
            }
            bytes.position(0);
            bytes.limit(read);
            long timeUs = checkTimestamp(source.getSampleTime());
            info.set(0, read, timeUs, syncFlag(flags));
            destination.writeSampleData(track, bytes, info);
            source.advance();
            return timeUs;
        }
    }

    private static final class AudioPackets implements AutoCloseable {
        private final Input input;
        private final MediaFormat[] formats;
        private final int[] outputTracks;
        private final SampleBuffer samples = new SampleBuffer();

        AudioPackets(Context context, Uri source) throws IOException {
            input = new Input(context, source);
            try {
                MediaExtractor extractor = input.extractor;
                formats = new MediaFormat[extractor.getTrackCount()];
                outputTracks = new int[formats.length];
                for (int index = 0; index < formats.length; index++) {
                    MediaFormat format = extractor.getTrackFormat(index);
                    String mime = format.getString(MediaFormat.KEY_MIME);
                    if (mime != null && mime.startsWith("audio/")) {
                        if (!MediaFormat.MIMETYPE_AUDIO_AAC.equals(mime)) {
                            throw new IOException("Audio format " + mime + " cannot be copied to "
                                    + "MP4. Enable audio removal to continue.");
                        }
                        // Do not register an empty track with the muxer.
                        extractor.selectTrack(index);
                        if (extractor.getSampleTrackIndex() == index) {
                            formats[index] = format;
                        }
                        extractor.unselectTrack(index);
                    }
                }
                for (int index = 0; index < formats.length; index++) {
                    if (formats[index] != null) {
                        extractor.selectTrack(index);
                    }
                }
            } catch (IOException | RuntimeException | Error failure) {
                close();
                throw failure;
            }
        }

        void addTracks(MediaMuxer muxer) throws IOException {
            for (int index = 0; index < formats.length; index++) {
                if (formats[index] != null) {
                    try {
                        outputTracks[index] = muxer.addTrack(formats[index]);
                    } catch (IllegalArgumentException | IllegalStateException unsupported) {
                        throw new IOException("This AAC track cannot be copied to MP4. "
                                + "Enable audio removal to continue.", unsupported);
                    }
                }
            }
        }

        void writeThrough(MediaMuxer muxer, long untilUs, BooleanSupplier cancelled)
                throws IOException {
            MediaExtractor extractor = input.extractor;
            int track;
            while ((track = extractor.getSampleTrackIndex()) >= 0
                    && extractor.getSampleTime() <= untilUs) {
                checkCancelled(cancelled);
                try {
                    samples.copy(extractor, muxer, outputTracks[track]);
                } catch (IllegalArgumentException | IllegalStateException unsupported) {
                    throw new IOException("This AAC track cannot be copied to MP4. "
                            + "Enable audio removal to continue.", unsupported);
                }
            }
        }

        @Override public void close() {
            input.close();
        }
    }

    private static final class Progress {
        private final IntConsumer callback;
        private int last = -1;

        Progress(IntConsumer callback) {
            this.callback = Objects.requireNonNull(callback, "progress");
        }

        void fromTime(long firstUs, long currentUs, long durationUs) {
            if (durationUs > 0) {
                send((int) Math.min(98, Math.max(0, (currentUs - firstUs) * 98.0 / durationUs)));
            }
        }

        void send(int percent) {
            if (percent > last) {
                last = percent;
                callback.accept(percent);
            }
        }
    }
}
