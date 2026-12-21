package io.pixelpipe.encoder.media;

import android.graphics.SurfaceTexture;
import android.opengl.GLES11Ext;
import android.opengl.GLES20;
import android.os.Handler;
import android.os.HandlerThread;
import android.view.Surface;

import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.FloatBuffer;
import java.util.concurrent.TimeUnit;
import java.util.function.BooleanSupplier;

/** Bridges each explicitly released decoder frame to a single EGL draw. */
final class GlDecoderTexture implements AutoCloseable {
    private static final String VERTEX_SHADER = """
            attribute vec2 position;
            attribute vec2 texCoord;
            uniform mat4 textureMatrix;
            varying TEX_PRECISION vec2 uv;
            void main() {
                gl_Position = vec4(position, 0.0, 1.0);
                uv = (textureMatrix * vec4(texCoord, 0.0, 1.0)).xy;
            }
            """;
    private static final String FRAGMENT_SHADER = """
            #extension GL_OES_EGL_image_external : require
            precision mediump float;
            uniform samplerExternalOES frame;
            varying TEX_PRECISION vec2 uv;
            void main() {
                gl_FragColor = texture2D(frame, uv);
            }
            """;
    private static final float[] QUAD = {
        -1f, -1f, 0f, 0f,
         1f, -1f, 1f, 0f,
        -1f,  1f, 0f, 1f,
         1f,  1f, 1f, 1f
    };

    private final Object frameLock = new Object();
    private final FloatBuffer quad = ByteBuffer.allocateDirect(QUAD.length * Float.BYTES)
            .order(ByteOrder.nativeOrder()).asFloatBuffer().put(QUAD);
    private final float[] transform = new float[16];
    private final int[] textures = new int[1];
    private final HandlerThread callbackThread = new HandlerThread("PixelPipe video frame");
    private SurfaceTexture texture;
    private Surface surface;
    private boolean frameReady;
    private int program;
    private int transformLocation;
    private int samplerLocation;

    GlDecoderTexture() {
        try {
            program = makeProgram();
            transformLocation = GLES20.glGetUniformLocation(program, "textureMatrix");
            samplerLocation = GLES20.glGetUniformLocation(program, "frame");
            if (transformLocation < 0 || samplerLocation < 0) {
                throw new IllegalStateException("Video shader uniforms are missing");
            }
            GLES20.glGenTextures(1, textures, 0);
            GLES20.glBindTexture(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, textures[0]);
            GLES20.glTexParameteri(GLES11Ext.GL_TEXTURE_EXTERNAL_OES,
                    GLES20.GL_TEXTURE_MIN_FILTER, GLES20.GL_LINEAR);
            GLES20.glTexParameteri(GLES11Ext.GL_TEXTURE_EXTERNAL_OES,
                    GLES20.GL_TEXTURE_MAG_FILTER, GLES20.GL_LINEAR);
            GLES20.glTexParameteri(GLES11Ext.GL_TEXTURE_EXTERNAL_OES,
                    GLES20.GL_TEXTURE_WRAP_S, GLES20.GL_CLAMP_TO_EDGE);
            GLES20.glTexParameteri(GLES11Ext.GL_TEXTURE_EXTERNAL_OES,
                    GLES20.GL_TEXTURE_WRAP_T, GLES20.GL_CLAMP_TO_EDGE);
            requireGl("creating the decoder texture");

            callbackThread.start();
            texture = new SurfaceTexture(textures[0]);
            texture.setOnFrameAvailableListener(ignored -> {
                synchronized (frameLock) {
                    frameReady = true;
                    frameLock.notifyAll();
                }
            }, new Handler(callbackThread.getLooper()));
            surface = new Surface(texture);
        } catch (RuntimeException | Error failure) {
            close();
            throw failure;
        }
    }

    Surface surface() {
        return surface;
    }

    void drawFrame(int width, int height, BooleanSupplier cancelled) {
        long start = System.nanoTime();
        synchronized (frameLock) {
            while (!frameReady) {
                CodecEngine.checkCancelled(cancelled);
                if (System.nanoTime() - start > TimeUnit.SECONDS.toNanos(10)) {
                    throw new IllegalStateException("Timed out waiting for a decoded video frame");
                }
                try {
                    frameLock.wait(50);
                } catch (InterruptedException interrupted) {
                    Thread.currentThread().interrupt();
                    CodecEngine.checkCancelled(cancelled);
                }
            }
            frameReady = false;
        }
        CodecEngine.checkCancelled(cancelled);
        texture.updateTexImage();
        texture.getTransformMatrix(transform);

        GLES20.glViewport(0, 0, width, height);
        GLES20.glUseProgram(program);
        GLES20.glActiveTexture(GLES20.GL_TEXTURE0);
        GLES20.glBindTexture(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, textures[0]);
        GLES20.glUniform1i(samplerLocation, 0);
        GLES20.glUniformMatrix4fv(transformLocation, 1, false, transform, 0);

        quad.position(0);
        GLES20.glVertexAttribPointer(0, 2, GLES20.GL_FLOAT, false, 4 * Float.BYTES, quad);
        quad.position(2);
        GLES20.glVertexAttribPointer(1, 2, GLES20.GL_FLOAT, false, 4 * Float.BYTES, quad);
        GLES20.glEnableVertexAttribArray(0);
        GLES20.glEnableVertexAttribArray(1);
        GLES20.glDrawArrays(GLES20.GL_TRIANGLE_STRIP, 0, 4);
        requireGl("drawing the decoded frame");
    }

    @Override
    public void close() {
        if (surface != null) {
            surface.release();
            surface = null;
        }
        if (texture != null) {
            texture.setOnFrameAvailableListener(null);
            texture.release();
            texture = null;
        }
        if (callbackThread.isAlive()) {
            callbackThread.quitSafely();
        }
        if (textures[0] != 0) {
            GLES20.glDeleteTextures(1, textures, 0);
            textures[0] = 0;
        }
        if (program != 0) {
            GLES20.glDeleteProgram(program);
            program = 0;
        }
    }

    private static int makeProgram() {
        int[] precision = new int[1];
        GLES20.glGetShaderPrecisionFormat(GLES20.GL_FRAGMENT_SHADER, GLES20.GL_HIGH_FLOAT,
                new int[2], 0, precision, 0);
        String uvPrecision = precision[0] > 0 ? "highp" : "mediump";
        int vertex = compileShader(
                GLES20.GL_VERTEX_SHADER, VERTEX_SHADER.replace("TEX_PRECISION", uvPrecision));
        int fragment = 0;
        int program = 0;
        boolean success = false;
        try {
            fragment = compileShader(GLES20.GL_FRAGMENT_SHADER,
                    FRAGMENT_SHADER.replace("TEX_PRECISION", uvPrecision));
            program = GLES20.glCreateProgram();
            if (program == 0) {
                throw new IllegalStateException("Could not create the video shader program");
            }
            GLES20.glAttachShader(program, vertex);
            GLES20.glAttachShader(program, fragment);
            GLES20.glBindAttribLocation(program, 0, "position");
            GLES20.glBindAttribLocation(program, 1, "texCoord");
            GLES20.glLinkProgram(program);
            int[] linked = new int[1];
            GLES20.glGetProgramiv(program, GLES20.GL_LINK_STATUS, linked, 0);
            if (linked[0] == 0) {
                throw new IllegalStateException(
                        "Could not link the video shader: " + GLES20.glGetProgramInfoLog(program));
            }
            success = true;
            return program;
        } finally {
            GLES20.glDeleteShader(vertex);
            if (fragment != 0) {
                GLES20.glDeleteShader(fragment);
            }
            if (!success && program != 0) {
                GLES20.glDeleteProgram(program);
            }
        }
    }

    private static int compileShader(int type, String source) {
        int shader = GLES20.glCreateShader(type);
        if (shader == 0) {
            throw new IllegalStateException("Could not create a video shader");
        }
        GLES20.glShaderSource(shader, source);
        GLES20.glCompileShader(shader);
        int[] compiled = new int[1];
        GLES20.glGetShaderiv(shader, GLES20.GL_COMPILE_STATUS, compiled, 0);
        if (compiled[0] == 0) {
            String log = GLES20.glGetShaderInfoLog(shader);
            GLES20.glDeleteShader(shader);
            throw new IllegalStateException("Could not compile the video shader: " + log);
        }
        return shader;
    }

    private static void requireGl(String operation) {
        int result = GLES20.glGetError();
        if (result != GLES20.GL_NO_ERROR) {
            throw new IllegalStateException("OpenGL ES error while " + operation + ": 0x"
                    + Integer.toHexString(result));
        }
    }
}
