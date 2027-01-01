package app.freefall.phone;

import android.app.Activity;
import android.content.Intent;
import android.content.res.ColorStateList;
import android.content.res.Configuration;
import android.os.Bundle;
import android.text.InputFilter;
import android.text.InputType;
import android.view.*;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputMethodManager;
import android.widget.*;

import java.util.ArrayList;
import java.util.List;

import static app.freefall.phone.Ui.*;

/** The phone as a control pad of the laptop: audio can stay on either device. */
public class CompanionActivity extends Activity {
    private Session session;
    private boolean independent;
    private ZoomView stage;
    private ImageButton liveButton;
    private final Runnable updateStage = () -> {
        boolean visible = independent && session.liveOn && session.connected && !session.locked
                && session.barUp && session.lastError.isEmpty();
        show(stage, visible);
        show(this.output, !visible);
        stage.set(visible ? session.back() : null, visible ? session.ink : null);
    };
    private LinearLayout root, left, head, controls, usage, type;
    private ScrollView output, side;
    private View out;
    private TextView status, notice, error, heard, answer, soundHead, mediaHead;
    private LinearLayout lock;
    private Button override;
    private ImageButton mic, standby, voice, mute, play, screen;
    private Ask ask;
    private EditText input;
    private ImageButton send;
    private List<Session.Plan> plans;
    private boolean follow = true, openedLive;
    // what needs a connection, what also needs an unlocked laptop, and what also needs to be known
    private final List<View> connected = new ArrayList<>(), unlocked = new ArrayList<>(),
            volumes = new ArrayList<>(), tracks = new ArrayList<>();

    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        session = Session.get(this);
        independent = getIntent().getBooleanExtra("independent", false);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);

        head = box(this, LinearLayout.HORIZONTAL);
        head.setGravity(Gravity.CENTER_VERTICAL);
        head.addView(icon(this, R.drawable.ic_close, independent ? R.string.close_independent : R.string.close_companion, v -> finish()), lp(dp(this, 48), dp(this, 48), 0));
        status = oneLine(text(this, 16, R.color.text));
        status.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        head.addView(status, lp(0, WRAP, 1));
        ImageButton lockIt = key(R.drawable.ic_lock, R.string.lock, v -> session.send(Json.of("op", "lock")));
        head.addView(lockIt, lp(dp(this, 48), dp(this, 48), 0));
        override = override(this, session);
        head.addView(override, lp(WRAP, WRAP, 0));

        LinearLayout words = box(this, LinearLayout.VERTICAL);
        notice = text(this, 16, R.color.text);
        notice.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        lock = box(this, LinearLayout.VERTICAL);
        TextView locked = text(this, 16, R.color.text);
        locked.setText(R.string.locked_pad);
        lock.addView(locked);
        lock.addView(button(this, R.string.unlock_there, v -> finish()), lp(WRAP, WRAP, 0));
        error = text(this, 14, R.color.error);
        error.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        heard = text(this, 14, R.color.secondary);
        answer = said(this, false, R.color.text);
        for (View v : new View[] {notice, lock, error, heard, answer}) words.addView(v);
        output = new ScrollView(this);
        output.addView(words);
        output.setOnScrollChangeListener((v, x, y, oldX, oldY) -> follow = y + v.getHeight() >= words.getHeight() - dp(this, 48));
        output.addOnLayoutChangeListener((v, l, t, r, b, l2, t2, r2, b2) -> {
            if (follow) output.scrollTo(0, words.getHeight());
        });
        words.addOnLayoutChangeListener((v, l, t, r, b, l2, t2, r2, b2) -> {
            if (follow) output.scrollTo(0, words.getHeight());
        });
        LinearLayout spoken = box(this, LinearLayout.VERTICAL);
        stage = new ZoomView(this, true);
        stage.setContentDescription(getString(R.string.live_view));
        spoken.addView(stage, lp(FILL, 0, 1));
        spoken.addView(output, lp(FILL, 0, 1));
        spoken.addView(ask = new Ask(this, session), lp(FILL, WRAP, 0));
        out = spoken;

        usage = box(this, LinearLayout.VERTICAL);

        // The place says what a button is for: light on the left, sound on the right, each with more above less,
        // the desktop between them as a cross, and talking to Freefall at the thumb.
        controls = box(this, LinearLayout.VERTICAL);
        ImageButton louder = press(R.drawable.ic_louder, R.string.volume_up, "volume up"),
                quieter = press(R.drawable.ic_quieter, R.string.volume_down, "volume down");
        mute = press(R.drawable.ic_sound_off, R.string.mute_laptop, "mute");
        volumes.addAll(List.of(louder, quieter, mute));
        screen = key(R.drawable.ic_screen, R.string.screen_on,
                v -> session.send(Json.of("op", "screen", "on", Boolean.FALSE.equals(session.screen))));
        ImageButton live = liveButton = key(R.drawable.ic_live, R.string.live_view, v -> live());
        LinearLayout pad = box(this, LinearLayout.HORIZONTAL);
        pad.addView(rail(heading(R.string.light), press(R.drawable.ic_brighter, R.string.brighter, "brightness up"),
                press(R.drawable.ic_dimmer, R.string.dimmer, "brightness down"), screen));
        LinearLayout cross = box(this, LinearLayout.VERTICAL);
        cross.addView(heading(R.string.desktop), lp(FILL, WRAP, 0));
        cross.addView(row(KEY, press(R.drawable.ic_fullscreen, R.string.fullscreen, "fullscreen")));
        cross.addView(row(KEY, press(R.drawable.ic_left, R.string.space_previous, "previous workspace"), live,
                press(R.drawable.ic_right, R.string.space_next, "next workspace")));
        cross.addView(row(KEY, press(R.drawable.ic_window, R.string.window_next, "next window")));
        pad.addView(cross, lp(0, WRAP, 1));
        pad.addView(rail(soundHead = heading(R.string.sound), louder, quieter, mute));
        controls.addView(pad);

        ImageButton previous = press(R.drawable.ic_previous, R.string.previous_track, "previous track"),
                next = press(R.drawable.ic_next, R.string.next_track, "next track");
        play = press(R.drawable.ic_play, R.string.play, "play pause");
        tracks.addAll(List.of(previous, play, next));
        controls.addView(mediaHead = heading(R.string.music), lp(FILL, WRAP, 0));
        controls.addView(row(KEY, previous, play, next));
        controls.addView(divider(this));

        standby = key(R.drawable.ic_standby, R.string.standby, v -> laptop("mic", bool("standby") ? "on" : "standby"));
        mic = key(R.drawable.ic_mic, R.string.mute, v -> laptop("mic", bool("mic") ? "off" : "on"));
        voice = key(R.drawable.ic_voice, R.string.voice_off, v -> laptop("sound", !bool("sound")));
        ImageButton fresh = key(R.drawable.ic_new, R.string.new_conversation, v -> session.newConversation()),
                stop = key(R.drawable.ic_stop, R.string.stop, v -> session.halt());
        LinearLayout talk = row(KEY, fresh, standby, mic, voice, stop);
        mic.setLayoutParams(lp(dp(this, 80), dp(this, 80), 0));
        controls.addView(talk);

        type = box(this, LinearLayout.HORIZONTAL);
        type.setGravity(Gravity.CENTER_VERTICAL);
        type.setPadding(0, dp(this, 4), 0, dp(this, 4));
        input = field(this, R.string.type_hint, InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_CAP_SENTENCES);
        input.setSingleLine(true);
        input.setImeOptions(EditorInfo.IME_ACTION_SEND);
        input.setFilters(new InputFilter[] {new InputFilter.LengthFilter(4000)});
        input.setOnEditorActionListener((v, action, event) -> {
            send();
            return true;
        });
        ImageButton notes = key(R.drawable.ic_notes, R.string.notepad, v -> startActivity(new Intent(this, NotesActivity.class))),
                tasks = key(R.drawable.ic_tasks, R.string.tasks, v -> startActivity(new Intent(this, TasksActivity.class)));
        type.addView(notes, lp(dp(this, 48), dp(this, 48), 0));
        type.addView(tasks, lp(dp(this, 48), dp(this, 48), 0));
        type.addView(input, lp(0, WRAP, 1));
        send = icon(this, R.drawable.ic_send, R.string.send, v -> send());
        type.addView(send, lp(dp(this, 48), dp(this, 48), 0));
        connected.addAll(List.of(input, send, lockIt, live, fresh, stop, notes, tasks));

        left = box(this, LinearLayout.VERTICAL);
        side = new ScrollView(this);
        root = box(this, LinearLayout.VERTICAL);
        root.setOnApplyWindowInsetsListener((v, in) -> {
            android.graphics.Insets i = in.getInsets(WindowInsets.Type.systemBars()
                    | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
            int edge = dp(this, 8);
            v.setPadding(i.left + edge, i.top, i.right + edge, i.bottom);
            // the keyboard takes the room of the buttons
            boolean typing = in.isVisible(WindowInsets.Type.ime());
            show(controls, !typing);
            return WindowInsets.CONSUMED;
        });
        arrange(getResources().getConfiguration());
        setContentView(root);
        immerse();
        session.enterCompanion(independent);
    }

    /** One column, or two when the phone lies on its side. */
    private void arrange(Configuration c) {
        boolean wide = c.orientation == Configuration.ORIENTATION_LANDSCAPE;
        for (ViewGroup g : new ViewGroup[] {root, left, side}) g.removeAllViews();
        root.setOrientation(wide ? LinearLayout.HORIZONTAL : LinearLayout.VERTICAL);
        LinearLayout column = wide ? left : root;
        column.addView(head);
        column.addView(usage);
        column.addView(out, lp(FILL, 0, 1));
        // shortcut: portrait does not scroll, as made for 360x780 dp; scroll it if smaller phones or huge fonts matter
        if (!wide) column.addView(controls, lp(FILL, WRAP, 0));
        column.addView(type, lp(FILL, WRAP, 0));
        if (wide) {
            side.addView(controls);
            root.addView(left, lp(0, FILL, 1));
            LinearLayout.LayoutParams second = lp(0, FILL, 1);
            second.leftMargin = dp(this, 8);
            root.addView(side, second);
        }
        root.requestApplyInsets();
    }

    @Override public void onConfigurationChanged(Configuration c) {
        super.onConfigurationChanged(c);
        arrange(c);
        immerse();
    }

    private void immerse() {
        WindowInsetsController bars = getWindow().getDecorView().getWindowInsetsController();
        if (bars == null) return;
        bars.setSystemBarsBehavior(WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
        bars.hide(WindowInsets.Type.systemBars());
    }

    @Override public void onWindowFocusChanged(boolean focus) {
        super.onWindowFocusChanged(focus);
        if (focus) immerse();
    }

    private final Runnable render = this::render;

    @Override protected void onStart() {
        super.onStart();
        session.screens.add(render);
        session.started();
        if (independent) session.stageWatchers.add(updateStage);
        else if (openedLive) session.setLive(false);
        if (!independent) openedLive = false;
        render();
    }

    @Override protected void onStop() {
        session.stageWatchers.remove(updateStage);
        session.screens.remove(render);
        session.stopped(isChangingConfigurations());
        super.onStop();
    }

    /** Only leaving it ends it, not the screen going off or another screen on top. */
    @Override protected void onPause() {
        if (isFinishing()) {
            if (independent && openedLive) session.setLive(false);
            session.leaveCompanion();
        }
        super.onPause();
    }

    private static final int KEY = 56;

    private TextView heading(int label) {
        TextView t = oneLine(text(this, 13, R.color.secondary));
        t.setText(label);
        t.setAccessibilityHeading(true);
        t.setGravity(Gravity.CENTER);
        t.setPadding(0, dp(this, 4), 0, dp(this, 2));
        return t;
    }

    private ImageButton key(int drawable, int label, View.OnClickListener click) { return icon(this, drawable, label, click); }

    /** One of the buttons that the laptop takes only while it is unlocked. */
    private ImageButton press(int drawable, int label, String name) {
        ImageButton b = key(drawable, label, v -> session.send(Json.of("op", "do", "name", name)));
        unlocked.add(b);
        return b;
    }

    /** What belongs together, from more to less, in one frame. */
    private View rail(TextView head, View... keys) {
        LinearLayout l = box(this, LinearLayout.VERTICAL), frame = box(this, LinearLayout.VERTICAL);
        l.setGravity(Gravity.CENTER_HORIZONTAL);
        frame.setBackgroundResource(R.drawable.field);
        for (View v : keys) frame.addView(v, lp(dp(this, KEY), dp(this, KEY), 0));
        l.addView(head, lp(dp(this, 80), WRAP, 0));
        l.addView(frame, lp(WRAP, WRAP, 0));
        return l;
    }

    private LinearLayout row(int size, View... keys) {
        LinearLayout row = box(this, LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.CENTER);
        for (View v : keys) row.addView(v, lp(dp(this, size), dp(this, size), 0));
        return row;
    }

    private void face(ImageButton b, int drawable, int label, boolean lit) {
        b.setImageResource(drawable);
        b.setContentDescription(getString(label));
        b.setTooltipText(getString(label));
        b.setActivated(lit);
    }

    private static void enable(View v, boolean on) {
        v.setEnabled(on);
        if (v instanceof ImageButton) v.setAlpha(on ? 1 : 0.4f);
    }

    private void laptop(String what, Object to) {
        if (!independent) session.send(Json.of("op", "laptop", what, to));
        else if (what.equals("sound")) session.setSound((Boolean) to);
        else if (to.equals("off")) session.micOff();
        else if (to.equals("standby")) session.micDown();
        else if (session.sound.recording()) session.send(Json.of("op", "mic", "on", true));
        else if (!Background.mayRecord(this))
            requestPermissions(new String[] {android.Manifest.permission.RECORD_AUDIO}, 1);
        else {
            Runnable failed = () -> Toast.makeText(this, R.string.mic_failed, Toast.LENGTH_LONG).show();
            if (!session.micOn(failed)) failed.run();
        }
    }

    @Override public void onRequestPermissionsResult(int request, String[] permissions, int[] results) {
        if (request != 1 || results.length == 0) return;
        if (Background.mayRecord(this)) laptop("mic", "on");
        else Toast.makeText(this, R.string.mic_denied, Toast.LENGTH_LONG).show();
    }

    private boolean bool(String key) {
        if (independent) {
            if (key.equals("mic")) return session.sound.recording();
            if (key.equals("standby")) return session.standby;
            if (key.equals("sound")) return session.soundOn();
        }
        return Json.bool(session.pad, key);
    }

    private void send() {
        if (!session.sayStay(input.getText().toString())) return;
        follow = true;
        input.setText("");
        input.clearFocus();
        getSystemService(InputMethodManager.class).hideSoftInputFromWindow(input.getWindowToken(), 0);
    }

    private void live() {
        openedLive = !session.liveOn;
        if (independent) {
            session.setLive(openedLive);
            return;
        }
        if (openedLive) session.setLive(true);
        startActivity(new Intent(this, ViewerActivity.class).putExtra("stage", true));
    }

    private void render() {
        boolean up = session.connected && session.barUp, free = up && !session.locked;
        String wrong = session.connected ? session.barUp ? "" : getString(R.string.no_bar)
                : getString(session.connecting() ? R.string.connecting : R.string.not_connected)
                        + (session.notice.isEmpty() ? "" : "\n" + session.notice);
        set(notice, wrong);
        show(notice, !wrong.isEmpty());
        show(lock, up && session.locked);
        String now = Json.str(session.pad, "status");
        set(status, up ? now.isEmpty() ? getString(independent ? R.string.independent_mode : R.string.companion_mode) : now
                : getString(session.connected ? R.string.no_bar : R.string.not_connected));
        set(error, session.lastError);
        show(error, !session.lastError.isEmpty());
        set(heard, session.lastHeard.isEmpty() ? "" : getString(R.string.you_said, session.lastHeard));
        show(heard, !session.lastHeard.isEmpty());
        CharSequence said = MainActivity.marked(session.lastAnswer);
        if (!said.toString().contentEquals(answer.getText())) answer.setText(said);
        show(answer, !session.lastAnswer.isEmpty());
        ask.update();

        for (View v : connected) enable(v, up);
        for (View v : unlocked) enable(v, free);
        overridden(override, session.override);
        override.setEnabled(up);
        boolean known = independent || !session.pad.isEmpty(), on = bool("mic"), waits = bool("standby");
        face(mic, on ? R.drawable.ic_mic : R.drawable.ic_mic_off, on ? R.string.mute : R.string.unmute, up && on && !waits);
        enable(mic, up && known);
        face(standby, R.drawable.ic_standby, waits ? R.string.standby_end : R.string.standby, up && waits);
        enable(standby, up && (on || waits));
        face(voice, bool("sound") ? R.drawable.ic_voice : R.drawable.ic_voice_off,
                bool("sound") ? R.string.voice_off : R.string.voice_on, false);
        enable(voice, up && known);

        boolean volume = session.pad.get("volume") instanceof Double, muted = bool("muted");
        set(soundHead, !volume ? getString(R.string.sound) : muted ? getString(R.string.sound_muted)
                : getString(R.string.percent, Json.percent(session.pad, "volume")));
        soundHead.setContentDescription(getString(R.string.sound) + " " + soundHead.getText());
        face(mute, R.drawable.ic_sound_off, muted ? R.string.unmute_laptop : R.string.mute_laptop, volume && muted);
        for (View v : volumes) enable(v, free && volume);
        String playing = Json.str(session.pad, "playing");
        set(mediaHead, playing.isEmpty() ? getString(R.string.music) : playing);
        face(play, bool("plays") ? R.drawable.ic_pause : R.drawable.ic_play, bool("plays") ? R.string.pause : R.string.play, false);
        for (View v : tracks) enable(v, free && session.pad.get("plays") instanceof Boolean);
        boolean dark = Boolean.FALSE.equals(session.screen);
        face(screen, dark ? R.drawable.ic_screen_off : R.drawable.ic_screen, dark ? R.string.screen_turn_on : R.string.screen_turn_off, false);
        enable(screen, up && session.screen != null);
        usage();
        if (independent) face(liveButton, R.drawable.ic_live, session.liveOn ? R.string.live_off : R.string.live_on, session.liveOn);
        updateStage.run();
    }

    private void usage() {
        if (session.plans.equals(plans)) return;
        plans = session.plans;
        usage.removeAllViews();
        for (Session.Plan p : plans) {
            LinearLayout row = box(this, LinearLayout.HORIZONTAL);
            row.setGravity(Gravity.CENTER_VERTICAL);
            TextView name = oneLine(text(this, 13, R.color.text));
            name.setText(p.name());
            row.addView(name, lp(dp(this, 72), WRAP, 0));
            row.addView(bar(R.string.five_hours, p.fiveHour()), lp(0, WRAP, 1));
            row.addView(bar(R.string.this_week, p.week()), lp(0, WRAP, 1));
            row.setContentDescription(p.text());
            row.setFocusable(true);
            row.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_YES);
            for (int i = 0; i < row.getChildCount(); i++)
                row.getChildAt(i).setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS);
            usage.addView(row);
        }
    }

    /** left: percent, -1 when not known. */
    private View bar(int label, int left) {
        LinearLayout l = box(this, LinearLayout.VERTICAL);
        l.setPadding(dp(this, 4), dp(this, 2), dp(this, 4), dp(this, 2));
        TextView t = text(this, 12, R.color.secondary);
        t.setPadding(0, 0, 0, 0);
        t.setText(getString(label, left < 0 ? getString(R.string.unknown) : getString(R.string.percent, left)));
        ProgressBar p = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        p.setProgress(Math.max(0, left));
        p.setProgressTintList(ColorStateList.valueOf(getColor(
                left <= 10 ? R.color.error : left <= 25 ? R.color.warn : R.color.text)));
        p.setProgressBackgroundTintList(ColorStateList.valueOf(getColor(R.color.track)));
        l.addView(t);
        l.addView(p, lp(FILL, dp(this, 6), 0));
        return l;
    }
}
