package io.pixelpipe.encoder.core;

import java.math.BigInteger;

/** Pure planning and post-mux byte checks; the caller owns encoding and publishing. */
public final class SizePolicy {
    private static final long BYTE_DURATION_TO_BPS = 8_000_000L;
    private static final int MIN_VIDEO_BPS = 24_000;
    private static final int UNKNOWN_AUDIO_BPS = 128_000;
    private static final long MIN_COMPACT_DURATION_US = 5_000_000L;
    // The Android transcode path targets H.264 and has no input video bitrate metadata.
    private static final double COMPACT_VIDEO_BITS_PER_PIXEL_FRAME = 0.035;

    private SizePolicy() {}

    public static final class Plan {
        public final int width;
        public final int height;
        public final int videoBps;
        public final int retryBps;
        public final long limitBytes;
        public final String keepReason;
        private final long nonVideoBytes;

        private Plan(int width, int height, int videoBps, int retryBps, long limitBytes,
                long nonVideoBytes, String keepReason) {
            this.width = width;
            this.height = height;
            this.videoBps = videoBps;
            this.retryBps = retryBps;
            this.limitBytes = limitBytes;
            this.nonVideoBytes = nonVideoBytes;
            this.keepReason = keepReason;
        }

        /** The actual positive muxed file size must fit the cap before publication. */
        public boolean allows(long size) {
            return size > 0 && size <= limitBytes;
        }

        /** Rebudget an oversized first attempt; callers may retry only once, from the input. */
        public int retryFor(long actualBytes) {
            if (retryBps == 0 || actualBytes <= limitBytes || actualBytes <= 0) {
                return 0;
            }
            long allowedVideoBytes = positiveDifference(limitBytes, nonVideoBytes);
            long actualVideoBytes = positiveDifference(actualBytes, nonVideoBytes);
            if (allowedVideoBytes == 0 || actualVideoBytes == 0) {
                return 0;
            }
            long rate = multiplyDivide(retryBps, allowedVideoBytes, actualVideoBytes);
            return rate >= MIN_VIDEO_BPS ? (int) rate : 0;
        }
    }

    /** A zero resolution or timing cap keeps the source; audioBps is -1 if present but unknown. */
    public static Plan plan(long inputBytes, long durationUs, int rawWidth, int rawHeight,
            double fps, int audioBps, int maxShortEdge, int fpsCap, int reduction,
            boolean mute, boolean copyVideo) {
        validateOptions(audioBps, maxShortEdge, fpsCap, reduction, mute, copyVideo);
        long limit = inputBytes > 0
                ? (reduction == 0 ? inputBytes - 1 : multiplyDivide(inputBytes, 100 - reduction, 100))
                : 0;

        int sourceShortEdge = Math.min(rawWidth, rawHeight);
        if (sourceShortEdge < 2) {
            return keep(0, 0, limit, "Video dimensions are unavailable or unsupported.");
        }
        boolean resize = maxShortEdge != 0 && sourceShortEdge > maxShortEdge;
        int width = evenDimension(rawWidth, sourceShortEdge, resize ? maxShortEdge : sourceShortEdge);
        int height = evenDimension(rawHeight, sourceShortEdge, resize ? maxShortEdge : sourceShortEdge);
        if (limit == 0) {
            return keep(width, height, limit, "Source size is unavailable or too small to reduce.");
        }
        if (copyVideo) {
            return audioBps == 0 ? keep(width, height, limit, "Video already has no audio.")
                    : new Plan(width, height, 0, 0, limit, 0, "");
        }
        if (durationUs <= 0) {
            return keep(width, height, limit, "Duration is unavailable; cannot safely budget video.");
        }

        boolean fpsKnown = Double.isFinite(fps) && fps > 0;
        double sourceFps = fpsKnown ? fps : 25.0;
        double outputFps = fpsCap > 0 ? Math.min(sourceFps, fpsCap) : sourceFps;
        boolean timingChange = fpsCap > 0 && (!fpsKnown || outputFps < sourceFps);
        long inputOverhead = overheadBytes(durationUs, sourceFps);
        long totalInputBps = bps(positiveDifference(inputBytes, inputOverhead), durationUs);
        long inputAudioBps = audioBps >= 0 ? audioBps : Math.min(UNKNOWN_AUDIO_BPS, totalInputBps / 3);
        long inputVideoBps = positiveDifference(totalInputBps, inputAudioBps);
        long outputAudioBps = mute ? 0 : inputAudioBps;

        boolean unchanged = !resize && !timingChange && (!mute || audioBps == 0);
        double inputDensity = inputVideoBps / ((double) rawWidth * rawHeight * sourceFps);
        if (reduction == 0 && unchanged && durationUs >= MIN_COMPACT_DURATION_US
                && inputDensity > 0 && inputDensity < COMPACT_VIDEO_BITS_PER_PIXEL_FRAME) {
            return keep(width, height, limit, "Already compact. Choose a size target or change the output settings.");
        }

        long overhead = overheadBytes(durationUs, outputFps);
        long budget = positiveDifference(bps(positiveDifference(limit, overhead), durationUs), outputAudioBps);
        long target;
        if (reduction != 0) {
            target = multiplyDivide(budget, 975, 1_000);
        } else {
            // Smaller dimensions/FPS need fewer bits; muting doesn't reassign audio bits to video.
            double scale = (double) Math.min(width, height) / sourceShortEdge;
            double factor = 0.90 * Math.pow(scale, 0.55) * Math.sqrt(outputFps / sourceFps);
            target = (long) (Math.min(budget, inputVideoBps) * factor);
        }
        if (target < MIN_VIDEO_BPS) {
            return keep(width, height, limit, "Size limit leaves too few bits for video.");
        }

        int videoBps = (int) Math.min(target, Integer.MAX_VALUE);
        int retryBps = (int) multiplyDivide(videoBps, 88, 100);
        if (retryBps < MIN_VIDEO_BPS) {
            retryBps = 0;
        }
        long audioBytes = multiplyDivide(outputAudioBps, durationUs, BYTE_DURATION_TO_BPS);
        long nonVideoBytes = overhead + Math.min(audioBytes, Long.MAX_VALUE - overhead);
        return new Plan(width, height, videoBps, retryBps, limit, nonVideoBytes, "");
    }

    private static void validateOptions(int audioBps, int maxShortEdge, int fpsCap, int reduction,
            boolean mute, boolean copyVideo) {
        if (audioBps < -1
                || (maxShortEdge != 0 && maxShortEdge != 720 && maxShortEdge != 1080)
                || (fpsCap != 0 && fpsCap != 25 && fpsCap != 30)
                || (reduction != 0 && reduction != 20 && reduction != 40 && reduction != 60)) {
            throw new IllegalArgumentException("Unsupported size policy option.");
        }
        if (copyVideo && (!mute || maxShortEdge != 0 || fpsCap != 0 || reduction != 0)) {
            throw new IllegalArgumentException("Copy video requires mute, source resolution and timing, and Auto size.");
        }
    }

    private static Plan keep(int width, int height, long limit, String reason) {
        return new Plan(width, height, 0, 0, limit, 0, reason);
    }

    private static int evenDimension(int raw, int sourceShortEdge, int outputShortEdge) {
        return (int) ((long) raw * outputShortEdge / sourceShortEdge) & ~1;
    }

    private static long overheadBytes(long durationUs, double fps) {
        return Math.max(2_048L, (long) (durationUs / 1_000_000.0 * (40.0 + 0.65 * fps)));
    }

    private static long bps(long bytes, long durationUs) {
        return multiplyDivide(bytes, BYTE_DURATION_TO_BPS, durationUs);
    }

    private static long positiveDifference(long first, long second) {
        return first > second ? first - second : 0;
    }

    /** Floor for non-negative operands, saturating only if the quotient itself is too large. */
    private static long multiplyDivide(long a, long b, long divisor) {
        if (a == 0 || b == 0) {
            return 0;
        }
        if (a <= Long.MAX_VALUE / b) {
            return a * b / divisor;
        }
        BigInteger result = BigInteger.valueOf(a).multiply(BigInteger.valueOf(b))
                .divide(BigInteger.valueOf(divisor));
        return result.bitLength() > 63 ? Long.MAX_VALUE : result.longValue();
    }
}
