package io.pixelpipe.encoder;

import android.net.Uri;
import org.json.JSONException;
import org.json.JSONObject;
import java.util.UUID;

/** The main thread owns these rows. Worker commands retain only immutable id/source pairs. */
public final class Job {
    public final String id;
    public final Uri source;
    public String name, state = "READY", detail = "";
    public Uri output;
    public int progress;
    public long bytes, outputBytes;

    Job(Uri source) {
        this.id = UUID.randomUUID().toString();
        this.source = source;
        this.name = "Video";
    }

    Job(JSONObject row) throws JSONException {
        id = row.getString("id");
        source = Uri.parse(row.getString("source"));
        name = row.optString("name", "Video");
        state = row.optString("state", "READY");
        detail = row.optString("detail");
        bytes = row.optLong("bytes");
        outputBytes = row.optLong("saved");
        if (row.has("output")) output = Uri.parse(row.getString("output"));
        if (active()) {
            state = "INTERRUPTED";
            detail = "Processing stopped. Start again to retry from the original.";
        }
        progress = state.equals("DONE") ? 100 : 0;
    }

    JSONObject json() throws JSONException {
        return new JSONObject().put("id", id).put("source", source.toString()).put("name", name)
            .put("state", state).put("detail", detail).put("bytes", bytes).put("saved", outputBytes)
            .put("output", output == null ? null : output.toString());
    }

    boolean waiting() {
        return state.equals("READY") || state.equals("INTERRUPTED");
    }

    boolean active() {
        return switch (state) {
            case "PROBING", "ENCODING", "VERIFYING", "SAVING" -> true;
            default -> false;
        };
    }
}
