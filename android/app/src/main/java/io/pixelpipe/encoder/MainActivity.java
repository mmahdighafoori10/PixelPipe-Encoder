package io.pixelpipe.encoder;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.content.res.ColorStateList;
import android.graphics.Color;
import android.graphics.Insets;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.graphics.drawable.StateListDrawable;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.Settings;
import android.text.TextUtils;
import android.text.format.Formatter;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.ScrollView;
import android.widget.Switch;
import android.widget.TextView;

import java.text.NumberFormat;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;

public final class MainActivity extends Activity {
    private static final int PICK_VIDEOS = 17;
    private static final int NOTIFICATIONS = 18;
    private static final int LIMIT = 100;
    private static final int CANVAS = 0xff0a111b;
    private static final int PANEL = 0xff131b26;
    private static final int RAISED = 0xff212935;
    private static final int LINE = 0xff353e4a;
    private static final int CONTROL = 0xff6e7886;
    private static final int INK = 0xffe1ecfc;
    private static final int SECONDARY = 0xffaeb8c8;
    private static final int AMBER = 0xfff2c469;
    private static final int MINT = 0xff82e2ba;
    private static final int WARNING = 0xffffd68a;
    private static final int ERROR = 0xffffab9c;

    private static final int[] HEIGHTS = {0, 1080, 720};
    private static final int[] RATES = {0, 30, 25};
    private static final int[] TARGETS = {0, 20, 40, 60};

    private QueueStore store;
    private SharedPreferences prefs;
    private ScrollView scroll;
    private LinearLayout queueRows, empty, runActions, notifications;
    private TextView queueTitle, runStatus;
    private Button add, clear, run, cancel, skip;
    private Choice resolution, fps, target;
    private Switch mute, copy;
    private final LinkedHashMap<String, JobRow> rows = new LinkedHashMap<>();
    private final Runnable observer = this::refresh;
    private NumberFormat numbers;
    private NumberFormat percentages;

    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        store = QueueStore.get(this);
        prefs = getSharedPreferences("output_settings", MODE_PRIVATE);
        var locale = getResources().getConfiguration().getLocales().get(0);
        numbers = NumberFormat.getIntegerInstance(locale);
        percentages = NumberFormat.getPercentInstance(locale);
        build();
        if (saved != null) {
            scroll.post(() -> scroll.scrollTo(0, saved.getInt("scroll")));
        }
    }

    @Override protected void onStart() {
        super.onStart();
        store.observe(observer);
        refresh();
    }

    @Override protected void onStop() {
        store.forget(observer);
        super.onStop();
    }

    @Override protected void onResume() {
        super.onResume();
        updateNotifications();
    }

    @Override protected void onSaveInstanceState(Bundle state) {
        state.putInt("scroll", scroll.getScrollY());
        super.onSaveInstanceState(state);
    }

    @SuppressWarnings("deprecation") // Native Activity; no AndroidX compatibility dependency.
    private void build() {
        LinearLayout shell = column();
        shell.setBackgroundColor(CANVAS);
        var locale = getResources().getConfiguration().getLocales().get(0);
        shell.setLayoutDirection(TextUtils.getLayoutDirectionFromLocale(locale));
        if (Build.VERSION.SDK_INT >= 30) {
            getWindow().setDecorFitsSystemWindows(false);
            getWindow().setStatusBarColor(Color.TRANSPARENT);
            getWindow().setNavigationBarColor(Color.TRANSPARENT);
            getWindow().setNavigationBarContrastEnforced(false);
            shell.setOnApplyWindowInsetsListener((view, insets) -> {
                Insets safe = insets.getInsets(WindowInsets.Type.systemBars()
                        | WindowInsets.Type.displayCutout());
                view.setPadding(safe.left, safe.top, safe.right, safe.bottom);
                return insets;
            });
        } else {
            getWindow().setStatusBarColor(CANVAS);
            getWindow().setNavigationBarColor(CANVAS);
        }

        scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        shell.addView(scroll, new LinearLayout.LayoutParams(-1, 0, 1));
        LinearLayout content = column();
        pad(content, 16, 8, 16, 20);
        scroll.addView(content, new ScrollView.LayoutParams(-1, -2));
        content.addView(hero(), new LinearLayout.LayoutParams(-1, -2));

        LinearLayout heading = horizontal();
        queueTitle = label(getString(R.string.pp_queue), 20, INK, true);
        queueTitle.setAccessibilityHeading(true);
        heading.addView(queueTitle, new LinearLayout.LayoutParams(0, -2, 1));
        add = button(R.string.pp_add, false, v -> chooseVideos());
        var addParams = new LinearLayout.LayoutParams(-2, -2);
        addParams.setMarginStart(dp(8));
        heading.addView(add, addParams);
        below(content, heading, 14);

        empty = panel();
        View mark = new PacketMark(this);
        empty.addView(mark, new LinearLayout.LayoutParams(dp(32), dp(28)));
        below(empty, label(getString(R.string.pp_empty_title), 17, INK, true), 8);
        below(empty, label(getString(R.string.pp_empty_body), 14, SECONDARY, false), 4);
        below(content, empty, 8);
        queueRows = column();
        content.addView(queueRows, new LinearLayout.LayoutParams(-1, -2));
        clear = button(R.string.pp_clear_finished, false, v -> store.clearFinished());
        below(content, clear, 8);

        TextView settingsTitle = label(getString(R.string.pp_settings), 20, INK, true);
        settingsTitle.setAccessibilityHeading(true);
        below(content, settingsTitle, 20);
        LinearLayout settings = panel();
        below(content, settings, 10);
        resolution = new Choice(settings, "resolution", HEIGHTS, R.string.pp_resolution,
                R.string.pp_resolution_keep, R.string.pp_resolution_1080, R.string.pp_resolution_720);
        fps = new Choice(settings, "fps", RATES, R.string.pp_fps,
                R.string.pp_fps_keep, R.string.pp_fps_30, R.string.pp_fps_25);
        target = new Choice(settings, "target", TARGETS, R.string.pp_target,
                R.string.pp_auto, R.string.pp_reduction_20, R.string.pp_reduction_40, R.string.pp_reduction_60);
        mute = toggle(R.string.pp_mute);
        copy = toggle(R.string.pp_remux);
        mute.setChecked(prefs.getBoolean("mute", false));
        copy.setChecked(mute.isChecked() && prefs.getBoolean("copy", false));
        mute.setOnCheckedChangeListener((b, on) -> {
            prefs.edit().putBoolean("mute", on).apply();
            if (!on) copy.setChecked(false);
            updateSettings();
        });
        copy.setOnCheckedChangeListener((b, on) -> {
            prefs.edit().putBoolean("copy", on).apply();
            updateSettings();
        });
        below(settings, mute, 4);
        settings.addView(copy, new LinearLayout.LayoutParams(-1, -2));
        below(settings, label(getString(R.string.pp_remux_help), 14, SECONDARY, false), 0);
        below(settings, label(getString(R.string.pp_never_larger), 14, MINT, false), 12);

        notifications = panel();
        below(content, notifications, 12);
        notifications.addView(label(getString(R.string.pp_notification_help), 14, SECONDARY, false));
        below(notifications, button(R.string.pp_notifications, false,
                v -> enableNotifications()), 8);

        LinearLayout footer = column();
        footer.setBackgroundColor(PANEL);
        View rule = new View(this);
        rule.setBackgroundColor(LINE);
        footer.addView(rule, new LinearLayout.LayoutParams(-1, dp(1)));
        LinearLayout controls = column();
        pad(controls, 16, 8, 16, 8);
        footer.addView(controls, new LinearLayout.LayoutParams(-1, -2));
        runStatus = label("", 13, SECONDARY, true);
        runStatus.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        controls.addView(runStatus);
        run = button(R.string.pp_start, true, v -> {
            if (pendingCount() == 0) chooseVideos();
            else startBatch();
        });
        below(controls, run, 6);
        runActions = horizontal();
        cancel = button(R.string.pp_cancel_batch, false, v -> askStop());
        skip = button(R.string.pp_skip, false, v -> store.skip());
        addPair(runActions, cancel, skip);
        below(controls, runActions, 6);
        shell.addView(footer, new LinearLayout.LayoutParams(-1, -2));
        setContentView(shell);
    }

    private View hero() {
        FrameLayout hero = new FrameLayout(this);
        hero.setBackground(shape(PANEL, LINE, 12));
        hero.setClipToOutline(true);
        ImageView art = new ImageView(this);
        art.setImageResource(R.drawable.pipe_banner);
        art.setScaleType(ImageView.ScaleType.CENTER_CROP);
        art.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        hero.addView(art, new FrameLayout.LayoutParams(-1, -1));
        View shade = new View(this);
        shade.setBackground(new GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM,
                new int[] {0x600a111b, 0xf50a111b}));
        hero.addView(shade, new FrameLayout.LayoutParams(-1, -1));
        LinearLayout words = column();
        words.setGravity(Gravity.BOTTOM);
        words.setMinimumHeight(dp(134));
        pad(words, 16, 18, 16, 16);
        LinearLayout identity = horizontal();
        PacketMark mark = new PacketMark(this);
        identity.addView(mark, new LinearLayout.LayoutParams(dp(28), dp(24)));
        TextView wordmark = label(getString(R.string.app_name), 32, INK, true);
        wordmark.setAccessibilityHeading(true);
        wordmark.setTextDirection(View.TEXT_DIRECTION_LTR);
        var lp = new LinearLayout.LayoutParams(-2, -2);
        lp.setMarginStart(dp(8));
        identity.addView(wordmark, lp);
        words.addView(identity, new LinearLayout.LayoutParams(-1, -2));
        below(words, label(getString(R.string.pp_tagline), 14, INK, false), 2);
        hero.addView(words, new FrameLayout.LayoutParams(-1, -2));
        return hero;
    }

    private void refresh() {
        boolean running = store.isRunning();
        List<Job> jobs = store.jobs();
        var byId = new LinkedHashMap<String, JobRow>();
        int waiting = 0;
        boolean finished = false;
        boolean active = false;
        for (Job job : jobs) {
            if (pending(job)) waiting++;
            else if (active(job)) active = true;
            else finished = true;
            JobRow row = rows.get(job.id);
            if (row == null) row = new JobRow();
            row.bind(job, running);
            byId.put(job.id, row);
        }
        // Progress changes update existing views so scroll and accessibility focus stay put.
        if (!new ArrayList<>(rows.keySet()).equals(new ArrayList<>(byId.keySet()))) {
            for (String id : rows.keySet()) {
                if (!byId.containsKey(id)) queueRows.removeView(rows.get(id).card);
            }
            int position = 0;
            for (JobRow row : byId.values()) {
                if (queueRows.indexOfChild(row.card) != position) {
                    if (row.card.getParent() == queueRows) queueRows.removeView(row.card);
                    var lp = new LinearLayout.LayoutParams(-1, -2);
                    lp.topMargin = dp(8);
                    queueRows.addView(row.card, position, lp);
                }
                position++;
            }
            rows.clear();
            rows.putAll(byId);
        }
        text(queueTitle, jobs.isEmpty() ? getString(R.string.pp_queue)
                : getString(R.string.pp_queue_count, numbers.format(jobs.size())));
        show(empty, jobs.isEmpty());
        show(clear, finished && !running);
        show(add, !running && waiting > 0);
        show(runStatus, !jobs.isEmpty() || running);
        text(runStatus, store.isRecovering() ? getString(R.string.pp_recovering)
                : running ? getString(R.string.pp_run_active)
                : waiting > 0 ? getString(R.string.pp_run_count, numbers.format(waiting))
                : getString(R.string.pp_run_done));
        runStatus.setTextColor(running ? MINT : SECONDARY);
        show(runActions, running && !store.isRecovering());
        skip.setEnabled(active);
        cancel.setEnabled(running);
        show(run, !running);
        text(run, getString(waiting > 0 ? R.string.pp_start : R.string.pp_add));
        updateSettings();
    }

    private void updateSettings() {
        boolean editable = !store.isRunning();
        mute.setEnabled(editable);
        copy.setEnabled(editable && mute.isChecked());
        boolean useOriginalStream = mute.isChecked() && copy.isChecked();
        resolution.bind(editable, useOriginalStream);
        fps.bind(editable, useOriginalStream);
        target.bind(editable, useOriginalStream);
    }

    private void updateNotifications() {
        show(notifications, Build.VERSION.SDK_INT >= 33 && checkSelfPermission(
                Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED);
    }

    private void enableNotifications() {
        if (Build.VERSION.SDK_INT < 33) return;
        if (prefs.getBoolean("asked_notifications", false) &&
                !shouldShowRequestPermissionRationale(Manifest.permission.POST_NOTIFICATIONS)) {
            try {
                startActivity(new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                        .putExtra(Settings.EXTRA_APP_PACKAGE, getPackageName()));
            } catch (ActivityNotFoundException ignored) {
                message(R.string.pp_notification_denied);
            }
            return;
        }
        prefs.edit().putBoolean("asked_notifications", true).apply();
        requestPermissions(new String[] {Manifest.permission.POST_NOTIFICATIONS}, NOTIFICATIONS);
    }

    @Override public void onRequestPermissionsResult(int code, String[] permissions, int[] results) {
        super.onRequestPermissionsResult(code, permissions, results);
        if (code == NOTIFICATIONS) updateNotifications();
    }

    private static boolean pending(Job job) {
        return "READY".equals(job.state) || "INTERRUPTED".equals(job.state);
    }

    private static boolean active(Job job) {
        return switch (job.state) {
            case "PROBING", "ENCODING", "VERIFYING", "SAVING" -> true;
            default -> false;
        };
    }

    private int pendingCount() {
        int count = 0;
        for (Job job : store.jobs()) if (pending(job)) count++;
        return count;
    }

    @SuppressWarnings("deprecation")
    private void chooseVideos() {
        if (store.isRunning()) return;
        if (store.jobs().size() >= LIMIT) {
            message(getString(R.string.pp_queue_full, numbers.format(LIMIT)));
            return;
        }
        Intent pick = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        pick.setType("video/*");
        pick.addCategory(Intent.CATEGORY_OPENABLE);
        pick.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
        pick.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION
                | Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION);
        try {
            startActivityForResult(pick, PICK_VIDEOS);
        } catch (ActivityNotFoundException | SecurityException ex) {
            message(R.string.pp_choose_failed);
        }
    }

    @Override protected void onActivityResult(int requestCode, int resultCode, Intent result) {
        super.onActivityResult(requestCode, resultCode, result);
        if (requestCode != PICK_VIDEOS || resultCode != RESULT_OK || result == null
                || store.isRunning()) return;
        var selected = new LinkedHashSet<Uri>();
        if (result.getData() != null) selected.add(result.getData());
        ClipData data = result.getClipData();
        if (data != null) for (int i = 0; i < data.getItemCount(); i++) {
            Uri uri = data.getItemAt(i).getUri();
            if (uri != null) selected.add(uri);
        }
        List<Job> current = store.jobs();
        Set<Uri> existing = new HashSet<>();
        for (Job job : current) existing.add(job.source);
        var accepted = new ArrayList<Uri>();
        boolean denied = false;
        boolean full = false;
        for (Uri uri : selected) {
            if (existing.contains(uri)) continue;
            if (current.size() + accepted.size() >= LIMIT) {
                full = true;
                break;
            }
            if (!"content".equals(uri.getScheme())) {
                denied = true;
                continue;
            }
            try {
                getContentResolver().takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION);
                accepted.add(uri);
            } catch (SecurityException | IllegalArgumentException ex) {
                denied = true;
            }
        }
        if (!accepted.isEmpty()) store.add(accepted);
        if (denied || full) {
            String msg = denied ? getString(R.string.pp_permission_failed) : "";
            if (full) msg += (denied ? "\n\n" : "") + getString(R.string.pp_queue_full, numbers.format(LIMIT));
            message(msg);
        }
    }

    private void startBatch() {
        if (store.isRunning()) return;
        boolean muteAudio = mute.isChecked();
        boolean streamCopy = muteAudio && copy.isChecked();
        try {
            store.start(this, streamCopy ? 0 : resolution.value(), streamCopy ? 0 : fps.value(),
                    streamCopy ? 0 : target.value(), muteAudio, streamCopy);
        } catch (RuntimeException ex) {
            message(R.string.pp_start_failed);
        }
    }

    private void askStop() {
        new AlertDialog.Builder(this).setTitle(R.string.pp_stop_title)
                .setMessage(R.string.pp_stop_body)
                .setNegativeButton(R.string.pp_keep_going, null)
                .setPositiveButton(R.string.pp_cancel_batch, (d, w) -> store.cancel())
                .show();
    }

    private void launchOutput(Job job, boolean share) {
        if (job.output == null) return;
        Intent intent = share
                ? new Intent(Intent.ACTION_SEND).setType("video/mp4").putExtra(Intent.EXTRA_STREAM, job.output)
                : new Intent(Intent.ACTION_VIEW).setDataAndType(job.output, "video/mp4");
        intent.setClipData(ClipData.newRawUri("PixelPipe", job.output));
        intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
        try {
            startActivity(share ? Intent.createChooser(intent, getString(R.string.pp_share_title)) : intent);
        } catch (ActivityNotFoundException | SecurityException ex) {
            message(share ? R.string.pp_share_failed : R.string.pp_output_failed);
        }
    }

    private void message(int message) {
        message(getString(message));
    }

    private void message(String message) {
        new AlertDialog.Builder(this).setMessage(message)
                .setPositiveButton(R.string.pp_dismiss, null).show();
    }

    private final class Choice {
        final String key;
        final int title;
        final int[] values;
        final CharSequence[] labels;
        final Button control;
        int index;

        Choice(LinearLayout container, String key, int[] values, int title, int... labelIds) {
            this.key = key;
            this.title = title;
            this.values = values;
            labels = new CharSequence[labelIds.length];
            for (int i = 0; i < labels.length; i++) labels[i] = getString(labelIds[i]);
            index = Math.max(0, Math.min(values.length - 1, prefs.getInt(key, 0)));
            control = button(title, false, v -> select());
            control.setGravity(Gravity.START | Gravity.CENTER_VERTICAL);
            below(container, control, key.equals("resolution") ? 0 : 6);
        }

        int value() {
            return values[index];
        }

        void bind(boolean editable, boolean useOriginalStream) {
            CharSequence option = useOriginalStream ? getString(R.string.pp_locked_to_source) : labels[index];
            text(control, getString(title) + "\n" + option);
            control.setEnabled(editable && !useOriginalStream);
        }

        void select() {
            new AlertDialog.Builder(MainActivity.this).setTitle(title)
                    .setSingleChoiceItems(labels, index, (d, which) -> {
                        index = which;
                        prefs.edit().putInt(key, which).apply();
                        updateSettings();
                        d.dismiss();
                    })
                    .setNegativeButton(R.string.pp_dismiss, null).show();
        }
    }

    private final class JobRow {
        final LinearLayout card = panel();
        final TextView name = label("", 16, INK, true);
        final TextView status = label("", 14, SECONDARY, false);
        final ProgressBar progress = new ProgressBar(MainActivity.this, null,
                android.R.attr.progressBarStyleHorizontal);
        final TextView size = label("", 13, SECONDARY, false);
        final TextView help = label(getString(R.string.pp_file_failed_help), 14, SECONDARY, false);
        final LinearLayout resultActions = horizontal();
        final Button open = button(R.string.pp_open, false, v -> launchOutput(job(), false));
        final Button share = button(R.string.pp_share, false, v -> launchOutput(job(), true));
        final Button details = button(R.string.pp_details, false, v -> message(job().detail));
        final Button retry = button(R.string.pp_retry, false, v -> store.retry(job().id));
        final Button remove = button(R.string.pp_remove, false, v -> store.remove(job().id));
        Job current;
        String displayedName;
        long displayedInput = -1;
        long displayedOutput = -1;

        Job job() {
            return current;
        }

        JobRow() {
            name.setMaxLines(2);
            name.setEllipsize(TextUtils.TruncateAt.END);
            // Real filenames can be Latin, Persian, or mixed on either locale.
            name.setTextDirection(View.TEXT_DIRECTION_FIRST_STRONG);
            card.addView(name, new LinearLayout.LayoutParams(-1, -2));
            below(card, status, 4);
            progress.setMax(100);
            progress.setProgressTintList(ColorStateList.valueOf(MINT));
            progress.setProgressBackgroundTintList(ColorStateList.valueOf(LINE));
            progress.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
            var progressParams = new LinearLayout.LayoutParams(-1, dp(8));
            progressParams.topMargin = dp(8);
            card.addView(progress, progressParams);
            below(card, size, 4);
            below(card, help, 4);
            addPair(resultActions, open, share);
            below(card, resultActions, 8);
            below(card, details, 8);
            below(card, retry, 8);
            below(card, remove, 8);
        }

        void bind(Job job, boolean running) {
            current = job;
            String fileName = TextUtils.isEmpty(job.name) ? getString(R.string.pp_unknown_video) : job.name;
            boolean working = active(job);
            int value = Math.max(0, Math.min(job.progress, 100));
            boolean failed = "FAILED".equals(job.state);
            if (!TextUtils.equals(displayedName, fileName)) {
                displayedName = fileName;
                text(name, fileName);
                open.setContentDescription(getString(R.string.pp_open_accessible, fileName));
                share.setContentDescription(getString(R.string.pp_share_accessible, fileName));
                details.setContentDescription(getString(R.string.pp_details_accessible, fileName));
                retry.setContentDescription(getString(R.string.pp_retry_accessible, fileName));
                remove.setContentDescription(getString(R.string.pp_remove_accessible, fileName));
            }
            text(status, getString(statusLabel(job.state)) + (working
                    ? " · " + percentages.format(value / 100d) : ""));
            status.setTextColor(failed ? ERROR : working || "DONE".equals(job.state) ? MINT
                    : "INTERRUPTED".equals(job.state) ? WARNING : SECONDARY);
            show(progress, working);
            if (working) progress.setProgress(value);
            if (displayedInput != job.bytes || displayedOutput != job.outputBytes) {
                displayedInput = job.bytes;
                displayedOutput = job.outputBytes;
                show(size, job.bytes > 0 || job.outputBytes > 0);
                if (job.bytes > 0 && job.outputBytes > 0) {
                    text(size, getString(R.string.pp_sizes,
                            Formatter.formatShortFileSize(MainActivity.this, job.bytes),
                            Formatter.formatShortFileSize(MainActivity.this, job.outputBytes)));
                } else if (job.bytes > 0 || job.outputBytes > 0) {
                    text(size, Formatter.formatShortFileSize(MainActivity.this, Math.max(job.bytes, job.outputBytes)));
                }
            }
            show(help, failed);
            show(resultActions, job.output != null);
            show(details, !working && !TextUtils.isEmpty(job.detail));
            show(retry, !running && !pending(job) && job.output == null);
            show(remove, !running);
        }
    }

    private static int statusLabel(String state) {
        return switch (state) {
            case "PROBING" -> R.string.pp_state_probing;
            case "ENCODING" -> R.string.pp_state_encoding;
            case "VERIFYING" -> R.string.pp_state_verifying;
            case "SAVING" -> R.string.pp_state_saving;
            case "DONE" -> R.string.pp_state_done;
            case "KEPT" -> R.string.pp_state_kept;
            case "FAILED" -> R.string.pp_state_failed;
            case "SKIPPED" -> R.string.pp_state_skipped;
            case "CANCELLED" -> R.string.pp_state_cancelled;
            case "INTERRUPTED" -> R.string.pp_state_interrupted;
            default -> R.string.pp_state_ready;
        };
    }

    private LinearLayout column() {
        LinearLayout view = new LinearLayout(this);
        view.setOrientation(LinearLayout.VERTICAL);
        return view;
    }

    private LinearLayout horizontal() {
        LinearLayout view = new LinearLayout(this);
        view.setBaselineAligned(false);
        view.setGravity(Gravity.CENTER_VERTICAL | Gravity.START);
        return view;
    }

    private LinearLayout panel() {
        LinearLayout view = column();
        view.setBackground(shape(PANEL, LINE, 12));
        pad(view, 12, 12, 12, 12);
        return view;
    }

    private TextView label(CharSequence text, int sp, int color, boolean strong) {
        TextView view = new TextView(this);
        view.setText(text);
        view.setTextSize(sp);
        view.setTextColor(color);
        view.setGravity(Gravity.START | Gravity.CENTER_VERTICAL);
        if (strong) view.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        return view;
    }

    private Switch toggle(int label) {
        Switch view = new Switch(this);
        view.setText(label);
        view.setTextSize(15);
        view.setMinHeight(dp(48));
        view.setGravity(Gravity.CENTER_VERTICAL);
        view.setSwitchPadding(dp(12));
        return view;
    }

    private Button button(int title, boolean primary, View.OnClickListener click) {
        Button view = new Button(this);
        view.setText(title);
        view.setTextSize(14);
        view.setAllCaps(false);
        view.setLetterSpacing(0);
        view.setMinimumHeight(dp(48));
        view.setMinHeight(dp(48));
        view.setMinimumWidth(dp(48));
        view.setMinWidth(dp(48));
        view.setStateListAnimator(null);
        int[][] states = {{-android.R.attr.state_enabled}, {}};
        view.setTextColor(new ColorStateList(states, new int[] {SECONDARY, primary ? CANVAS : INK}));
        var surfaces = new StateListDrawable();
        surfaces.addState(new int[] {-android.R.attr.state_enabled}, shape(PANEL, LINE, 8));
        GradientDrawable focus = shape(primary ? AMBER : RAISED, MINT, 8);
        focus.setStroke(dp(2), primary ? CANVAS : MINT);
        surfaces.addState(new int[] {android.R.attr.state_focused}, focus);
        surfaces.addState(new int[] {android.R.attr.state_pressed},
                shape(primary ? 0xffdfad54 : 0xff2e3a4b, primary ? AMBER : CONTROL, 8));
        surfaces.addState(new int[] {}, shape(primary ? AMBER : RAISED, primary ? AMBER : CONTROL, 8));
        view.setBackground(new RippleDrawable(ColorStateList.valueOf(primary ? 0x170a111b : 0x2582e2ba),
                surfaces, shape(Color.WHITE, Color.WHITE, 8)));
        pad(view, 12, 8, 12, 8);
        view.setOnClickListener(click);
        return view;
    }

    private GradientDrawable shape(int color, int edge, int radius) {
        GradientDrawable shape = new GradientDrawable();
        shape.setColor(color);
        shape.setStroke(dp(1), edge);
        shape.setCornerRadius(dp(radius));
        return shape;
    }

    private void below(LinearLayout parent, View child, int top) {
        var lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(top);
        parent.addView(child, lp);
    }

    private void addPair(LinearLayout row, View first, View second) {
        var start = new LinearLayout.LayoutParams(0, -2, 1);
        start.setMarginEnd(dp(8));
        row.addView(first, start);
        row.addView(second, new LinearLayout.LayoutParams(0, -2, 1));
    }

    private void pad(View view, int start, int top, int end, int bottom) {
        view.setPaddingRelative(dp(start), dp(top), dp(end), dp(bottom));
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    private static void show(View view, boolean visible) {
        int next = visible ? View.VISIBLE : View.GONE;
        if (view.getVisibility() != next) view.setVisibility(next);
    }

    private static void text(TextView view, CharSequence content) {
        if (!TextUtils.equals(view.getText(), content)) view.setText(content);
    }

    private static final class PacketMark extends View {
        private final android.graphics.Paint ink = new android.graphics.Paint();

        PacketMark(android.content.Context context) {
            super(context);
            setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
        }

        @Override protected void onDraw(android.graphics.Canvas canvas) {
            super.onDraw(canvas);
            float unit = Math.min(getWidth() / 8f, getHeight() / 7f);
            float x = (getWidth() - 8 * unit) / 2f, y = (getHeight() - 7 * unit) / 2f;
            canvas.save();
            canvas.translate(x, y);
            canvas.scale(unit, unit);
            ink.setColor(AMBER);
            canvas.drawRect(0, 0, 2, 7, ink);
            canvas.drawRect(2, 0, 5, 2, ink);
            canvas.drawRect(4, 2, 6, 4, ink);
            canvas.drawRect(2, 4, 5, 5, ink);
            ink.setColor(MINT);
            canvas.drawRect(6, 5, 8, 7, ink);
            canvas.restore();
        }
    }
}
