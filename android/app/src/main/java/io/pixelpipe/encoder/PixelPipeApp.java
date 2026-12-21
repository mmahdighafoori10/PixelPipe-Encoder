package io.pixelpipe.encoder;

import android.app.Application;

/** Owns exactly one queue per process, without retaining activities or services. */
public final class PixelPipeApp extends Application {
    QueueStore queue;

    @Override public void onCreate() {
        super.onCreate();
        queue = new QueueStore(this);
    }
}
