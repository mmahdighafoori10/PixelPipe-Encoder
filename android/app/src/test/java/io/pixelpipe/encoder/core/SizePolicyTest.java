package io.pixelpipe.encoder.core;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

public class SizePolicyTest {
    private static final long TEASER_BYTES = 9_829_739L;
    private static final long TEASER_DURATION_US = 145_000_000L;

    @Test
    public void autoProtectsCompactInputUnlessOutputWouldChange() {
        SizePolicy.Plan original = teaser(0, 0, 0, false);
        assertTrue(original.keepReason.contains("compact"));
        assertEquals(0, original.videoBps);
        assertEquals(0, original.retryBps);
        assertEquals(TEASER_BYTES - 1, original.limitBytes);
        assertFalse(original.allows(TEASER_BYTES));
        assertTrue(original.allows(TEASER_BYTES - 1));
        assertTrue(teaser(1080, 30, 0, false).keepReason.contains("compact"));
        assertEncodable(teaser(720, 0, 0, false));
        assertEncodable(teaser(0, 25, 0, false));
        assertEncodable(teaser(0, 0, 20, false));
        assertEncodable(teaser(0, 0, 0, true));
    }

    @Test
    public void percentageLimitsAreExactAndBudgetIncludesCopiedAudio() {
        for (int reduction : new int[] {20, 40, 60}) {
            SizePolicy.Plan keepAudio = teaser(0, 0, reduction, false);
            SizePolicy.Plan muteAudio = teaser(0, 0, reduction, true);
            assertEquals(TEASER_BYTES * (100 - reduction) / 100, keepAudio.limitBytes);
            assertTrue(keepAudio.allows(keepAudio.limitBytes));
            assertFalse(keepAudio.allows(keepAudio.limitBytes + 1));
            assertFalse(keepAudio.allows(0));
            assertFalse(keepAudio.allows(-1));
            assertEncodable(keepAudio);
            assertTrue(keepAudio.videoBps < muteAudio.videoBps);
            long payload = (keepAudio.videoBps + 159_725L) * TEASER_DURATION_US / 8_000_000L;
            assertTrue(payload + 2_048L < keepAudio.limitBytes);
        }
    }

    @Test
    public void unknownAudioUsesAReserveButSilentInputDoesNot() {
        SizePolicy.Plan unknown = SizePolicy.plan(TEASER_BYTES, TEASER_DURATION_US, 1920, 1080,
                29.97, -1, 0, 0, 40, false, false);
        SizePolicy.Plan silent = SizePolicy.plan(TEASER_BYTES, TEASER_DURATION_US, 1920, 1080,
                29.97, 0, 0, 0, 40, false, false);
        SizePolicy.Plan muted = SizePolicy.plan(TEASER_BYTES, TEASER_DURATION_US, 1920, 1080,
                29.97, -1, 0, 0, 40, true, false);
        assertEncodable(unknown);
        assertTrue(unknown.videoBps < silent.videoBps);
        assertEquals(silent.videoBps, muted.videoBps);
    }

    @Test
    public void retryOnlyForOversizeAndDropsForLargerMisses() {
        SizePolicy.Plan plan = teaser(0, 0, 20, false);
        assertEquals(0, plan.retryFor(0));
        assertEquals(0, plan.retryFor(plan.limitBytes));
        int firstRetry = plan.retryFor(plan.limitBytes + 1);
        int largerMiss = plan.retryFor(plan.limitBytes + 500_000);
        assertTrue(firstRetry <= plan.retryBps);
        assertTrue(firstRetry < plan.videoBps);
        assertTrue(largerMiss > 0);
        assertTrue(largerMiss < firstRetry);
        assertEquals(0, plan.retryFor(Long.MAX_VALUE));
    }

    @Test
    public void missingSourceSizeNeverPassesPublicationGate() {
        for (long size : new long[] {-1L, 0L, 1L}) {
            SizePolicy.Plan plan = SizePolicy.plan(size, 10_000_000, 1280, 720, 30, 128_000,
                    0, 0, 0, false, false);
            assertTrue(!plan.keepReason.isEmpty());
            assertEquals(0, plan.limitBytes);
            assertFalse(plan.allows(1));
            assertEquals(0, plan.retryFor(1));
        }
    }

    @Test
    public void durationAndAudioCanMakeATargetInfeasible() {
        SizePolicy.Plan noDuration = SizePolicy.plan(1_000_000, 0, 1280, 720, 30, 128_000,
                0, 0, 20, false, false);
        SizePolicy.Plan tooMuchAudio = SizePolicy.plan(1_000_000, 100_000_000, 1280, 720, 30,
                128_000, 0, 0, 60, false, false);
        assertTrue(noDuration.keepReason.contains("Duration"));
        assertTrue(tooMuchAudio.keepReason.contains("few bits"));
        assertEquals(0, tooMuchAudio.retryFor(1_000_000));
    }

    @Test
    public void geometryIsEvenTransposesAndNeverUpscales() {
        SizePolicy.Plan landscape = geometry(3840, 2160, 720);
        SizePolicy.Plan portrait = geometry(2160, 3840, 720);
        assertEquals(1280, landscape.width);
        assertEquals(720, landscape.height);
        assertEquals(landscape.height, portrait.width);
        assertEquals(landscape.width, portrait.height);
        assertEquals(2160, geometry(3840, 2160, 0).height);
        SizePolicy.Plan small = geometry(641, 481, 1080);
        assertEquals(640, small.width);
        assertEquals(480, small.height);
        SizePolicy.Plan odd = geometry(1919, 1079, 720);
        assertEquals(720, odd.height);
        assertTrue(Math.abs(odd.width - 1919 * (720.0 / 1079)) < 2);
        assertEquals(0, odd.width % 2);
    }

    @Test
    public void timingCapOnlyLowersTheBudgetForFasterSource() {
        assertEquals(rateAt(24, 0), rateAt(24, 30));
        assertEquals(rateAt(30, 0), rateAt(30, 30));
        assertTrue(rateAt(60, 30) < rateAt(60, 0));
        assertTrue(rateAt(Double.NaN, 0) > 0);
    }

    @Test
    public void streamCopyHasNoRetryAndCanGateWithoutDuration() {
        SizePolicy.Plan copy = SizePolicy.plan(2_000, 0, 1280, 720, 30, -1, 0, 0, 0, true, true);
        assertEquals("", copy.keepReason);
        assertEquals(0, copy.videoBps);
        assertEquals(0, copy.retryFor(2001));
        assertFalse(copy.allows(2000));
        assertTrue(copy.allows(1999));
        SizePolicy.Plan silent = SizePolicy.plan(2_000, 0, 1280, 720, 30, 0, 0, 0, 0, true, true);
        assertTrue(silent.keepReason.contains("no audio"));
    }

    @Test(expected = IllegalArgumentException.class)
    public void copyRejectsARequestedTransform() {
        SizePolicy.plan(2_000, 1_000_000, 1280, 720, 30, -1, 720, 0, 0, true, true);
    }

    @Test
    public void capsAndRatesDoNotOverflowAtLongLimits() {
        SizePolicy.Plan huge = SizePolicy.plan(Long.MAX_VALUE, 1, 3840, 2160, 60, 0,
                0, 0, 60, false, false);
        assertEquals(3_689_348_814_741_910_322L, huge.limitBytes);
        assertEquals(Integer.MAX_VALUE, huge.videoBps);
        assertTrue(huge.allows(huge.limitBytes));
        assertFalse(huge.allows(Long.MAX_VALUE));
        assertTrue(huge.retryFor(Long.MAX_VALUE) > 0);
        SizePolicy.Plan longDuration = SizePolicy.plan(Long.MAX_VALUE, Long.MAX_VALUE,
                Integer.MAX_VALUE, Integer.MAX_VALUE - 1, 60, 0, 720, 0, 20, false, false);
        assertEquals(7_378_697_629_483_820_645L, longDuration.limitBytes);
        assertEncodable(longDuration);
        assertEquals(720, longDuration.width);
        assertEquals(720, longDuration.height);
    }

    private static SizePolicy.Plan teaser(int edge, int fpsCap, int reduction, boolean mute) {
        return SizePolicy.plan(TEASER_BYTES, TEASER_DURATION_US, 1918, 1080, 29.97, 159_725,
                edge, fpsCap, reduction, mute, false);
    }

    private static SizePolicy.Plan geometry(int width, int height, int cap) {
        return SizePolicy.plan(100_000_000L, 10_000_000L, width, height, 60, 0,
                cap, 0, 0, false, false);
    }

    private static int rateAt(double fps, int cap) {
        return SizePolicy.plan(100_000_000L, 10_000_000L, 1920, 1080, fps, 0,
                0, cap, 0, false, false).videoBps;
    }

    private static void assertEncodable(SizePolicy.Plan plan) {
        assertEquals("", plan.keepReason);
        assertTrue(plan.videoBps > 0);
    }
}
