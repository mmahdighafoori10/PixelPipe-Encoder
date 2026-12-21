package io.pixelpipe.encoder.media;

import android.opengl.EGL14;
import android.opengl.EGLConfig;
import android.opengl.EGLContext;
import android.opengl.EGLDisplay;
import android.opengl.EGLExt;
import android.opengl.EGLSurface;
import android.view.Surface;

/**
 * An EGL window backed by the encoder's input buffer queue. It is confined to the codec
 * worker thread, which also owns the external texture sampled by the decoder bridge.
 */
final class GlEncoderSurface implements AutoCloseable {
    private static final int EGL_RECORDABLE_ANDROID = 0x3142;

    private EGLDisplay display = EGL14.EGL_NO_DISPLAY;
    private EGLContext context = EGL14.EGL_NO_CONTEXT;
    private EGLSurface window = EGL14.EGL_NO_SURFACE;
    private boolean initialized;
    private Surface input;

    GlEncoderSurface(Surface input) {
        this.input = input;
        try {
            display = EGL14.eglGetDisplay(EGL14.EGL_DEFAULT_DISPLAY);
            require(display != EGL14.EGL_NO_DISPLAY, "opening EGL display");
            int[] versions = new int[2];
            require(EGL14.eglInitialize(display, versions, 0, versions, 1),
                    "initializing EGL");
            initialized = true;

            int[] configAttributes = {
                EGL14.EGL_RENDERABLE_TYPE, EGL14.EGL_OPENGL_ES2_BIT,
                EGL14.EGL_SURFACE_TYPE, EGL14.EGL_WINDOW_BIT,
                EGL14.EGL_RED_SIZE, 8,
                EGL14.EGL_GREEN_SIZE, 8,
                EGL14.EGL_BLUE_SIZE, 8,
                EGL_RECORDABLE_ANDROID, 1,
                EGL14.EGL_NONE
            };
            EGLConfig[] configurations = new EGLConfig[1];
            int[] count = new int[1];
            require(EGL14.eglChooseConfig(display, configAttributes, 0, configurations, 0,
                    configurations.length, count, 0) && count[0] > 0,
                    "selecting a recordable EGL configuration");
            int[] contextAttributes = {EGL14.EGL_CONTEXT_CLIENT_VERSION, 2, EGL14.EGL_NONE};
            context = EGL14.eglCreateContext(
                    display, configurations[0], EGL14.EGL_NO_CONTEXT, contextAttributes, 0);
            require(context != EGL14.EGL_NO_CONTEXT, "creating the GLES context");
            window = EGL14.eglCreateWindowSurface(
                    display, configurations[0], input, new int[] {EGL14.EGL_NONE}, 0);
            require(window != EGL14.EGL_NO_SURFACE, "creating the encoder EGL window");
            require(EGL14.eglMakeCurrent(display, window, window, context),
                    "binding the encoder EGL window");
        } catch (RuntimeException | Error failure) {
            close();
            throw failure;
        }
    }

    void submit(long presentationTimeUs) {
        require(EGLExt.eglPresentationTimeANDROID(
                display, window, Math.multiplyExact(presentationTimeUs, 1_000L)),
                "setting the frame timestamp");
        require(EGL14.eglSwapBuffers(display, window), "submitting a frame to the encoder");
    }

    @Override
    public void close() {
        if (initialized) {
            EGL14.eglMakeCurrent(display, EGL14.EGL_NO_SURFACE, EGL14.EGL_NO_SURFACE,
                    EGL14.EGL_NO_CONTEXT);
            if (window != EGL14.EGL_NO_SURFACE) {
                EGL14.eglDestroySurface(display, window);
            }
            if (context != EGL14.EGL_NO_CONTEXT) {
                EGL14.eglDestroyContext(display, context);
            }
            EGL14.eglReleaseThread();
            EGL14.eglTerminate(display);
        }
        initialized = false;
        display = EGL14.EGL_NO_DISPLAY;
        window = EGL14.EGL_NO_SURFACE;
        context = EGL14.EGL_NO_CONTEXT;
        if (input != null) {
            input.release();
            input = null;
        }
    }

    private static void require(boolean condition, String operation) {
        if (!condition) {
            throw new IllegalStateException("EGL error while " + operation + ": 0x"
                    + Integer.toHexString(EGL14.eglGetError()));
        }
    }
}
