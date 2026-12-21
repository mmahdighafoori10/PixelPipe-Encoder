package io.pixelpipe.encoder;

import java.io.IOException;
import java.util.Arrays;
import java.util.concurrent.CancellationException;
import org.junit.Test;
import static org.junit.Assert.*;

public class QueuePolicyTest {
    @Test public void snapshotOnlyContainsPendingRows() {
        Job waiting = new Job((android.net.Uri) null), interrupted = new Job((android.net.Uri) null),
                saved = new Job((android.net.Uri) null);
        interrupted.state = "INTERRUPTED";
        saved.state = "DONE";
        Batch run = new Batch(Arrays.asList(waiting, saved, interrupted), 720, 25, 20, false, false);
        assertEquals(2, run.entries.size());
        assertEquals(interrupted.id, run.entries.get(1).id());
        assertFalse(saved.active());
    }

    @Test public void skipIsLocalAndStaleClicksCannotSkipAnotherVideo() {
        Batch run = new Batch(Arrays.asList(), 0, 0, 0, true, true);
        run.select("first");
        run.skip("first");
        assertThrows(CancellationException.class, run::check);
        run.select("second");
        run.skip("first");
        run.check();
        run.stopped = true;
        assertThrows(CancellationException.class, run::check);
    }

    private static MediaProbe probe() {
        MediaProbe p = new MediaProbe();
        p.mime = "video/avc"; p.width = 1918; p.height = 1080; p.durationUs = 145_000_000;
        p.audioTracks = 1; p.rotation = 90;
        return p;
    }

    @Test public void rotatedInputAndRequestedAudioMustSurvive() throws Exception {
        MediaProbe in = probe(), out = probe();
        in.verify(out, 1918, 1080, false, false);
        out.rotation = 0;
        assertThrows(IOException.class, () -> in.verify(out, 1918, 1080, false, false));
        out.rotation = 90;
        out.audioTracks = 0;
        assertThrows(IOException.class, () -> in.verify(out, 1918, 1080, false, false));
        in.verify(out, 1918, 1080, true, true);
    }

    @Test public void rejectWrongCodecOrTruncatedResult() {
        MediaProbe in = probe(), out = probe();
        out.mime = "video/hevc";
        assertThrows(IOException.class, () -> in.verify(out, 1918, 1080, false, false));
        out.mime = "video/avc";
        out.durationUs = 140_000_000;
        assertThrows(IOException.class, () -> in.verify(out, 1918, 1080, false, false));
    }
}
