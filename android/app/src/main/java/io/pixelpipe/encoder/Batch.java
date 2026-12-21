package io.pixelpipe.encoder;

import android.net.Uri;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CancellationException;

/** One running generation. Skips are keyed to the current item, never to the next item. */
final class Batch {
    record Entry(String id, Uri source) {}
    final List<Entry> entries = new ArrayList<>();
    final int edge, fps, reduction;
    final boolean mute, copy;
    volatile boolean stopped;
    private volatile String current, skipped;

    Batch(List<Job> jobs, int edge, int fps, int reduction, boolean mute, boolean copy) {
        this.edge = edge;
        this.fps = fps;
        this.reduction = reduction;
        this.mute = mute;
        this.copy = copy;
        for (Job job : jobs) if (job.waiting()) entries.add(new Entry(job.id, job.source));
    }

    void select(String id) { current = id; }
    void skip(String id) { if (id != null && id.equals(current)) skipped = id; }
    boolean cancelled() {
        String active = current;
        return stopped || (active != null && active.equals(skipped)) || Thread.currentThread().isInterrupted();
    }
    void check() { if (cancelled()) throw new CancellationException(); }
}
