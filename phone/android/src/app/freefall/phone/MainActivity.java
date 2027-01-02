package app.freefall.phone;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.app.KeyguardManager;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.res.Configuration;
import android.graphics.Typeface;
import android.net.Uri;
import android.hardware.biometrics.BiometricManager.Authenticators;
import android.hardware.biometrics.BiometricPrompt;
import android.media.AudioManager;
import android.os.Bundle;
import android.os.CancellationSignal;
import android.security.keystore.KeyPermanentlyInvalidatedException;
import android.text.InputFilter;
import android.text.InputType;
import android.text.SpannableStringBuilder;
import android.text.style.StyleSpan;
import android.text.style.TypefaceSpan;
import android.text.util.Linkify;
import android.util.Base64;
import android.view.*;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputMethodManager;
import android.widget.*;

import java.nio.charset.StandardCharsets;
import java.security.Signature;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.Iterator;
import java.util.List;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import static app.freefall.phone.Ui.*;

public class MainActivity extends Activity {
    private static final class Row {
        View view;
        int version = -1;
    }

    private Session session;
    private AlertDialog webDialog;
    private final Map<Session.Item, Row> rows = new HashMap<>();
    private boolean resumed, talks;
    private int way; // the orientation seen last
    private static boolean asked; // Android itself stops asking after two refusals
    private boolean follow = true; // the conversation stays at its end until the user scrolls up

    private View setup, main, banner, card, modelControl;
    private Ring dot;
    private EditText host, code;
    private Composer composer;
    private TextView setupNotice, hostLabel, codeLabel, title, status, notice, line;
    private Button connect, again, cancel, alone, sign;
    private View signRow;
    private TextView signText;
    private ImageButton voice, snapshot, live, mic;
    private ZoomView stage;
    private LinearLayout middle, conversation;
    private View glance;
    private Button screenButton, overrideButton;
    private ScrollView scroll;

    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        session = Session.get(this);
        FrameLayout root = new FrameLayout(this);
        root.addView(setup = setupScreen());
        root.addView(main = mainScreen());
        insets(root);
        setContentView(root);
        orient(getResources().getConfiguration());
        way = getResources().getConfiguration().orientation;
        if (saved == null && (getIntent().getFlags() & Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY) == 0) shared(getIntent());
    }

    /** Pictures from another app wait in the text field; they are never sent by themselves. */
    private void shared(Intent i) {
        List<Uri> uris = new ArrayList<>();
        if (Intent.ACTION_SEND.equals(i.getAction())) {
            Uri one = i.getParcelableExtra(Intent.EXTRA_STREAM, Uri.class);
            if (one != null) uris.add(one);
        } else if (Intent.ACTION_SEND_MULTIPLE.equals(i.getAction())) {
            List<Uri> many = i.getParcelableArrayListExtra(Intent.EXTRA_STREAM, Uri.class);
            if (many != null) uris.addAll(many);
        }
        uris.removeIf(u -> u == null);
        if (!uris.isEmpty()) session.attach(session.draft, uris);
    }

    @Override protected void onDestroy() {
        if (webDialog != null) webDialog.dismiss(); // or it goes on being updated
        super.onDestroy();
    }

    @Override protected void onActivityResult(int request, int result, Intent data) {
        if (request == Composer.PICK && result == RESULT_OK) composer.picked(data);
    }

    private View setupScreen() {
        LinearLayout l = box(this, LinearLayout.VERTICAL);
        l.setPadding(dp(this, 16), dp(this, 24), dp(this, 16), dp(this, 24));
        TextView head = text(this, 22, R.color.text);
        head.setText(R.string.app_name);
        head.setAccessibilityHeading(true);
        setupNotice = text(this, 16, R.color.text);
        setupNotice.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        hostLabel = text(this, 14, R.color.secondary);
        hostLabel.setText(R.string.host_label);
        host = field(this, R.string.host_hint, InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        host.setText(session.host());
        hostLabel.setLabelFor(host.getId());
        codeLabel = text(this, 14, R.color.secondary);
        codeLabel.setText(R.string.code_label);
        code = field(this, R.string.code_hint, InputType.TYPE_CLASS_NUMBER);
        code.setFilters(new InputFilter[] {new InputFilter.LengthFilter(6)});
        codeLabel.setLabelFor(code.getId());
        connect = button(this, R.string.connect, v -> connectOrPair());
        connect.setBackgroundResource(R.drawable.button_main);
        connect.setTextColor(getColor(R.color.on_accent));
        again = button(this, R.string.try_again, v -> session.connectTo(session.host())); // a plain hello: a new code
        cancel = button(this, R.string.cancel, v -> session.disconnect(false));
        for (EditText e : new EditText[] {host, code}) {
            e.setSingleLine(true);
            e.setOnEditorActionListener((v, action, event) -> connect.performClick());
        }
        for (TextView t : new TextView[] {head, setupNotice, hostLabel, codeLabel}) // in line with the text in the fields
            t.setPadding(dp(this, 16), dp(this, 6), dp(this, 16), dp(this, 6));
        l.addView(head);
        l.addView(setupNotice, lp(FILL, WRAP, 0));
        l.addView(hostLabel);
        l.addView(host, lp(FILL, WRAP, 0));
        l.addView(codeLabel);
        l.addView(code, lp(FILL, WRAP, 0));
        LinearLayout.LayoutParams gap = lp(FILL, WRAP, 0);
        gap.topMargin = dp(this, 16);
        l.addView(connect, gap);
        alone = button(this, R.string.without_laptop, v -> session.chooseLocal(true));
        gap = lp(FILL, WRAP, 0);
        gap.topMargin = dp(this, 8);
        l.addView(alone, gap);
        gap = lp(FILL, WRAP, 0);
        gap.topMargin = dp(this, 8);
        l.addView(again, gap);
        gap = lp(FILL, WRAP, 0);
        gap.topMargin = dp(this, 8);
        l.addView(cancel, gap);
        ScrollView s = new ScrollView(this);
        s.addView(l);
        return s;
    }

    private View mainScreen() {
        LinearLayout l = box(this, LinearLayout.VERTICAL);

        LinearLayout bar = box(this, LinearLayout.HORIZONTAL);
        bar.setGravity(Gravity.CENTER_VERTICAL);
        bar.setPadding(dp(this, 4), dp(this, 4), dp(this, 8), dp(this, 4));
        dot = new Ring(this);
        dot.setOnClickListener(v -> new android.app.AlertDialog.Builder(this).setMessage(session.usage)
                .setPositiveButton(android.R.string.ok, null).show());
        LinearLayout names = box(this, LinearLayout.VERTICAL);
        modelControl = names;
        names.setMinimumHeight(dp(this, 48));
        names.setGravity(Gravity.CENTER_VERTICAL);
        names.setOnClickListener(v -> modelPicker(true));
        names.setTooltipText(getString(R.string.guide_model));
        title = oneLine(text(this, 16, R.color.text));
        status = oneLine(text(this, 13, R.color.secondary));
        title.setPadding(dp(this, 4), 0, dp(this, 8), 0);
        status.setPadding(dp(this, 4), 0, dp(this, 8), 0);
        names.addView(title);
        names.addView(status);
        snapshot = icon(this, R.drawable.ic_snapshot, R.string.snapshot, v -> session.send(Json.of("op", "snapshot")));
        voice = icon(this, R.drawable.ic_sound, R.string.voice_off, v -> session.setSound(!session.soundOn()));
        live = icon(this, R.drawable.ic_live, R.string.live_on, v -> session.setLive(!session.liveOn));
        ImageButton menu = icon(this, R.drawable.ic_menu, R.string.menu, this::menu);
        bar.addView(dot, lp(dp(this, 48), dp(this, 48), 0));
        bar.addView(names, lp(0, WRAP, 1));
        bar.addView(voice, lp(dp(this, 48), dp(this, 48), 0));
        bar.addView(live, lp(dp(this, 48), dp(this, 48), 0));
        bar.addView(snapshot, lp(dp(this, 48), dp(this, 48), 0));
        LinearLayout.LayoutParams apart = lp(dp(this, 48), dp(this, 48), 0);
        bar.addView(menu, apart);
        l.addView(bar);
        l.addView(divider(this));
        l.addView(glance = glanceRow());

        notice = text(this, 14, R.color.error);
        notice.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        l.addView(notice);

        LinearLayout signing = box(this, LinearLayout.HORIZONTAL);
        signing.setGravity(Gravity.CENTER_VERTICAL);
        signing.setPadding(0, dp(this, 4), dp(this, 8), dp(this, 4));
        signText = text(this, 14, R.color.text);
        signText.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        signing.addView(signText, lp(0, WRAP, 1));
        signing.addView(sign = button(this, R.string.connect_codex, v -> {
            if (session.signing()) session.cancelSignIn();
            else session.signIn();
        }));
        l.addView(signRow = signing);

        LinearLayout lock = box(this, LinearLayout.HORIZONTAL);
        lock.setGravity(Gravity.CENTER_VERTICAL);
        lock.setPadding(0, dp(this, 4), dp(this, 8), dp(this, 4));
        TextView locked = text(this, 14, R.color.text);
        locked.setText(R.string.locked);
        lock.addView(locked, lp(0, WRAP, 1));
        lock.addView(button(this, R.string.unlock, v -> unlock()));
        l.addView(banner = lock);

        middle = box(this, LinearLayout.VERTICAL);
        stage = new ZoomView(this, false);
        stage.setContentDescription(getString(R.string.stage));
        stage.setFocusable(true);
        stage.setOnClickListener(v -> startActivity(new Intent(this, ViewerActivity.class).putExtra("stage", true)));
        conversation = box(this, LinearLayout.VERTICAL);
        conversation.setPadding(dp(this, 4), dp(this, 8), dp(this, 4), dp(this, 8));
        conversation.setGravity(Gravity.BOTTOM); // the newest words are next to the controls
        scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.addView(conversation);
        scroll.setOnScrollChangeListener((v, x, y, oldX, oldY) ->
                follow = y + v.getHeight() >= conversation.getHeight() - dp(this, 48));
        scroll.addOnLayoutChangeListener((v, l1, t1, r1, b1, l2, t2, r2, b2) -> {
            if (follow) scroll.scrollTo(0, conversation.getHeight());
        });
        middle.addView(stage);
        middle.addView(scroll);
        l.addView(middle, lp(FILL, 0, 1));

        line = oneLine(text(this, 13, R.color.secondary));
        l.addView(line);

        card = new Ask(this, session);
        LinearLayout.LayoutParams around = lp(FILL, WRAP, 0);
        around.setMargins(dp(this, 8), dp(this, 4), dp(this, 8), dp(this, 4));
        l.addView(card, around);

        composer = new Composer(this, session, R.string.type_hint, this::say, this::sendOrStop);
        composer.bind(session.draft);
        composer.send.setOnClickListener(v -> {
            if (!stops()) say();
            else session.halt();
        });
        mic = composer.add(R.drawable.ic_mic, R.string.mic_on, v -> toggleMic());
        l.addView(composer);
        return l;
    }

    /** One place for both: while it works, there is nothing to send until something is typed. */
    private boolean stops() {
        return session.halts() && composer.blank();
    }

    private void sendOrStop() { composer.update(session.connected || session.local(), stops()); }

    /** What is used at a glance: the laptop's screen and the override. The rest is in the menu. */
    private View glanceRow() {
        screenButton = chip(this, R.string.screen_on,
                v -> session.send(Json.of("op", "screen", "on", Boolean.FALSE.equals(session.screen))));
        overrideButton = override(this, session);
        LinearLayout row = box(this, LinearLayout.HORIZONTAL);
        row.setPadding(dp(this, 8), 0, dp(this, 8), 0);
        LinearLayout.LayoutParams first = lp(0, WRAP, 1);
        first.rightMargin = dp(this, 8);
        row.addView(screenButton, first);
        row.addView(overrideButton, lp(0, WRAP, 1));
        LinearLayout l = box(this, LinearLayout.VERTICAL);
        l.addView(row);
        l.addView(divider(this));
        return l;
    }

    private void glances(boolean up) {
        show(screenButton, up && session.screen != null);
        screenButton(screenButton, session.screen);
        overridden(overrideButton, session.override);
        overrideButton.setEnabled(up && session.barUp);
        show(glance, up);
    }

    /** Landscape is low: the stage goes beside the conversation. */
    private void orient(Configuration c) {
        boolean wide = c.orientation == Configuration.ORIENTATION_LANDSCAPE;
        middle.setOrientation(wide ? LinearLayout.HORIZONTAL : LinearLayout.VERTICAL);
        stage.setLayoutParams(wide ? lp(0, WRAP, 1) : lp(FILL, WRAP, 0));
        scroll.setLayoutParams(wide ? lp(0, FILL, 1) : lp(FILL, 0, 1));
    }

    @Override public void onConfigurationChanged(Configuration c) {
        super.onConfigurationChanged(c);
        orient(c);
        boolean turned = way == Configuration.ORIENTATION_PORTRAIT && c.orientation == Configuration.ORIENTATION_LANDSCAPE;
        way = c.orientation;
        // Like a video app. The focus: a turn that happened under another screen is only reported on the way back.
        if (turned && resumed && hasWindowFocus() && session.liveOn && session.connected && !session.locked
                && !getWindow().getDecorView().getRootWindowInsets().isVisible(WindowInsets.Type.ime()))
            startActivity(new Intent(this, ViewerActivity.class).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP)
                    .putExtra("stage", true).putExtra("turned", true));
    }

    @Override protected void onStart() {
        super.onStart();
        session.ui = render;
        session.stageWatchers.add(showStage);
        session.started();
        render();
    }

    @Override protected void onResume() {
        super.onResume();
        resumed = true;
        render();
    }

    @Override protected void onPause() {
        resumed = false;
        super.onPause();
    }

    @Override protected void onStop() {
        if (talks) hideKeyboard();
        if (session.ui == render) session.ui = null; // a share may have started another of these screens
        session.stageWatchers.remove(showStage);
        session.stopped(isChangingConfigurations());
        super.onStop();
    }

    private final Runnable showStage = this::stage;
    private final Runnable render = this::render;

    private void stage() {
        stage.set(session.back(), session.ink);
        stage.setContentDescription(getString(session.liveOn ? R.string.live : R.string.stage));
        show(stage, session.back() != null || session.ink != null);
    }

    private void render() {
        boolean paired = session.paired();
        if (paired && setup.getVisibility() == View.VISIBLE) hideKeyboard();
        boolean local = session.local();
        show(setup, !paired && !local);
        show(main, paired || local);
        show(alone, !session.pairing);

        boolean pairing = session.pairing, connecting = session.connecting();
        show(codeLabel, pairing);
        show(code, pairing);
        host.setEnabled(!pairing && !connecting);
        set(connect, getString(pairing ? R.string.pair : session.denied ? R.string.try_again : R.string.connect));
        show(again, pairing && session.denied);
        connect.setEnabled(pairing || !connecting);
        show(cancel, pairing || connecting);
        String message = session.notice;
        if (pairing && !session.denied) message = (message.isEmpty() ? "" : message + "\n\n") + getString(R.string.enter_code);
        else if (connecting && message.isEmpty()) message = getString(R.string.connecting);
        set(setupNotice, message);
        show(setupNotice, !message.isEmpty());
        setupNotice.setTextColor(getColor(session.denied || !pairing && !connecting ? R.color.error : R.color.text));

        boolean up = session.connected;
        boolean signed = session.codex.signedIn();
        dot.set(getColor(local && signed || up && session.barUp ? R.color.ok
                : local ? R.color.secondary
                : up || connecting && session.notice.isEmpty() ? R.color.secondary : R.color.error), session.fiveHour, session.week);
        dot.setContentDescription(session.usage);
        dot.setClickable(!session.usage.isEmpty());
        dot.setFocusable(!session.usage.isEmpty());
        dot.setImportantForAccessibility(session.usage.isEmpty() ? View.IMPORTANT_FOR_ACCESSIBILITY_NO : View.IMPORTANT_FOR_ACCESSIBILITY_YES);
        set(title, local || session.name.isEmpty() ? getString(R.string.app_name) : session.name);
        String state = local ? getString(connecting ? R.string.on_phone_looking : R.string.on_phone)
                : !up ? getString(connecting && session.notice.isEmpty() ? R.string.connecting : R.string.not_connected)
                : !session.barUp ? getString(R.string.no_bar)
                : session.status.isEmpty() || session.model.isEmpty() ? session.status + session.model
                : session.status + " \u00b7 " + session.model;
        boolean canChooseGuide = up && session.barUp && !session.guideModels.isEmpty();
        modelControl.setClickable(canChooseGuide);
        modelControl.setFocusable(canChooseGuide);
        if (canChooseGuide) {
            String selected = session.guideModels.stream()
                    .filter(m -> m.id().equals(session.guideSelected))
                    .map(Session.Model::label).findFirst().orElse(session.model);
            modelControl.setContentDescription(getString(R.string.guide_model_choice, selected, state));
        } else modelControl.setContentDescription(null);
        set(status, state);
        set(notice, session.notice);
        show(notice, !up && !local && !session.notice.isEmpty());
        show(signRow, local && !signed);
        set(signText, getString(session.signing() ? R.string.sign_in_waiting : R.string.sign_in_why));
        set(sign, getString(session.signing() ? R.string.cancel : R.string.connect_codex));
        show(banner, up && session.locked);
        glances(up);
        stage();
        conversation();
        set(line, session.line);
        show(line, !session.line.isEmpty() && session.askId == null); // the question has it too

        ((Ask) card).update();

        boolean records = local ? session.voice.on() : session.sound.recording();
        lit(mic, records && !session.standby);
        mic.setImageResource(records ? R.drawable.ic_mic : R.drawable.ic_mic_off);
        boolean speaks = session.soundOn();
        voice.setImageResource(speaks ? R.drawable.ic_sound : R.drawable.ic_sound_off);
        voice.setContentDescription(getString(speaks ? R.string.voice_off : R.string.voice_on));
        voice.setTooltipText(voice.getContentDescription());
        boolean talking = records && !session.standby && (!talks || session.hears());
        if (talking) hideKeyboard(); // whoever talks does not type
        talks = records && !session.standby;
        lit(live, session.liveOn);
        live.setContentDescription(getString(session.liveOn ? R.string.live_off : R.string.live_on));
        live.setTooltipText(live.getContentDescription());
        live.setEnabled(up);
        mic.setContentDescription(getString(!records ? R.string.mic_on : session.standby || local ? R.string.mic_off : R.string.mic_standby));
        mic.setTooltipText(mic.getContentDescription());
        snapshot.setEnabled(up);
        sendOrStop();
        mic.setEnabled(up || local);
        for (ImageButton b : new ImageButton[] {snapshot, live}) b.setImageAlpha(up ? 255 : 100);
        mic.setImageAlpha(up || local ? 255 : 100);
        setVolumeControlStream(records && !local ? AudioManager.STREAM_VOICE_CALL : AudioManager.STREAM_MUSIC);
        if (up || local && records) getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        else getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);

        if (up && resumed && !asked && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            asked = true;
            requestPermissions(new String[] {Manifest.permission.POST_NOTIFICATIONS}, 2);
        }
        if (resumed && session.toOpen != null) {
            Session.Item file = session.toOpen;
            session.toOpen = null;
            open(file);
        }
    }

    private void lit(ImageButton b, boolean on) {
        b.setActivated(on);
        b.setImageTintList(android.content.res.ColorStateList.valueOf(on ? 0xffffffff : getColor(R.color.text)));
    }

    private void conversation() {
        for (Iterator<Map.Entry<Session.Item, Row>> i = rows.entrySet().iterator(); i.hasNext(); ) {
            Map.Entry<Session.Item, Row> e = i.next();
            if (session.items.contains(e.getKey())) continue;
            conversation.removeView(e.getValue().view);
            i.remove();
        }
        for (Session.Item item : session.items) {
            Row row = rows.get(item);
            if (row == null) {
                row = new Row();
                row.view = rowView(item);
                rows.put(item, row);
                conversation.addView(row.view, saidAt(this, item.type == Session.Item.USER || item.type == Session.Item.SENT,
                        item.type == Session.Item.SNAPSHOT));
            }
            if (row.version == item.version) continue;
            row.version = item.version;
            if (row.view instanceof TextView && !(row.view instanceof Button)) fill((TextView) row.view, item);
        }
    }

    private void fill(TextView t, Session.Item item) {
        if (item.type == Session.Item.NOTE) {
            t.setTextSize(13);
            t.setTextColor(getColor(R.color.secondary));
        }
        if (item.type == Session.Item.USER) t.setTextColor(getColor(item.done ? R.color.text : R.color.secondary));
        // TalkBack reads an answer once, when it is complete, not at every piece of the stream
        if (item.done && item.type != Session.Item.USER) t.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        t.setText(item.type == Session.Item.ANSWER ? marked(item.text) : item.text);
        if (item.type == Session.Item.ANSWER && item.done) Linkify.addLinks(t, Linkify.WEB_URLS);
    }

    private static final Pattern MARKS = Pattern.compile("\\*\\*(?=\\S)(.+?)\\*\\*|`([^`\n]+)`");

    /** The two marks that models use in short answers: **bold** and `code`. */
    static CharSequence marked(String text) {
        SpannableStringBuilder out = new SpannableStringBuilder();
        Matcher m = MARKS.matcher(text);
        int from = 0;
        for (; m.find(); from = m.end()) {
            boolean bold = m.group(1) != null;
            out.append(text, from, m.start()).append(bold ? m.group(1) : m.group(2),
                    bold ? new StyleSpan(Typeface.BOLD) : new TypefaceSpan("monospace"), 0);
        }
        return out.append(text, from, text.length());
    }

    private View rowView(Session.Item item) {
        if ((item.type == Session.Item.SNAPSHOT || item.type == Session.Item.SENT) && item.thumb != null)
            return thumb(this, item.thumb, item.text, v -> open(item));
        if (item.type >= Session.Item.FILE && item.type != Session.Item.NOTE) {
            Button b = button(this, R.string.app_name, v -> open(item));
            b.setText(item.text);
            b.setGravity(Gravity.START | Gravity.CENTER_VERTICAL);
            return b;
        }
        return said(this, item.type == Session.Item.USER, item.type == Session.Item.ERROR ? R.color.error : R.color.text);
    }

    private void open(Session.Item item) {
        startActivity(new Intent(this, ViewerActivity.class)
                .putExtra("path", item.file.getPath()).putExtra("mime", item.mime));
    }

    private void speechSpeed() {
        SeekBar slider = new SeekBar(this);
        slider.setMin(15);
        slider.setMax(40);
        slider.setProgress(session.speechSpeed() / 5);
        slider.setContentDescription(getString(R.string.speech_speed));
        int pad = dp(this, 24);
        slider.setPadding(pad, pad, pad, pad);
        android.app.AlertDialog dialog = new android.app.AlertDialog.Builder(this)
                .setTitle(R.string.speech_speed)
                .setView(slider)
                .setPositiveButton(android.R.string.ok, null)
                .create();
        SeekBar.OnSeekBarChangeListener listener = new SeekBar.OnSeekBarChangeListener() {
            public void onProgressChanged(SeekBar bar, int step, boolean user) {
                String value = getString(R.string.speed_value, step / 20.0);
                bar.setStateDescription(value);
                dialog.setTitle(getString(R.string.speech_speed) + "  " + value);
                if (user) session.setSpeechSpeed(step * 5);
            }
            public void onStartTrackingTouch(SeekBar bar) {}
            public void onStopTrackingTouch(SeekBar bar) {}
        };
        slider.setOnSeekBarChangeListener(listener);
        listener.onProgressChanged(slider, slider.getProgress(), false);
        dialog.show();
    }

    private void modelPicker(boolean guide) {
        List<Session.Model> choices = guide ? session.guideModels : session.agentModels;
        if (!session.connected || !session.barUp || choices.isEmpty()) return;
        String selected = guide ? session.guideSelected : session.agentSelected;
        String[] labels = new String[choices.size()];
        int checked = -1;
        for (int i = 0; i < choices.size(); i++) {
            Session.Model model = choices.get(i);
            labels[i] = model.label();
            if (model.id().equals(selected)) checked = i;
        }
        new AlertDialog.Builder(this)
                .setTitle(guide ? R.string.guide_model : R.string.background_model)
                .setSingleChoiceItems(labels, checked, (dialog, which) -> {
                    session.selectModel(guide ? "guide" : "agent", choices.get(which).id());
                    dialog.dismiss();
                })
                .setNegativeButton(android.R.string.cancel, null)
                .show();
    }

    private void webApp() {
        LinearLayout all = box(this, LinearLayout.VERTICAL);
        int pad = dp(this, 12);
        all.setPadding(pad, pad, pad, 0);
        TextView status = text(this, 16, R.color.text);
        status.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        TextView url = text(this, 16, R.color.text);
        url.setTextIsSelectable(true);
        LinearLayout address = box(this, LinearLayout.HORIZONTAL);
        address.addView(button(this, R.string.copy, v -> getSystemService(ClipboardManager.class)
                .setPrimaryClip(ClipData.newPlainText(getString(R.string.web_app), url.getText()))));
        address.addView(button(this, R.string.share, v -> startActivity(Intent.createChooser(
                new Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, url.getText().toString()),
                null))));
        TextView label = text(this, 14, R.color.secondary);
        label.setText(R.string.web_port);
        EditText port = field(this, R.string.web_port_hint, InputType.TYPE_CLASS_NUMBER);
        port.setFilters(new InputFilter[] {new InputFilter.LengthFilter(5)});
        label.setLabelFor(port.getId());
        Button change = button(this, R.string.web_change_port, v -> {
            String typed = port.getText().toString();
            int n = typed.matches("[0-9]{1,5}") ? Integer.parseInt(typed) : 0;
            if (n < 1024 || n > 65535 || n == 47615) port.setError(getString(R.string.web_bad_port));
            else session.setWebPort(n);
        });
        LinearLayout row = box(this, LinearLayout.HORIZONTAL);
        row.addView(port, lp(0, WRAP, 1));
        row.addView(change);
        Button power = button(this, R.string.web_start, v -> {
            if (session.web != null) session.setWeb(!session.web.on());
        });
        TextView error = text(this, 14, R.color.error);
        error.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        for (View v : new View[] {status, url, address, label, row}) all.addView(v);
        LinearLayout.LayoutParams below = lp(WRAP, WRAP, 0);
        below.topMargin = dp(this, 8);
        all.addView(power, below);
        all.addView(error);

        String[] filled = {""}; // the port that was put into the field
        Runnable update = () -> {
            Session.Web w = session.web;
            set(status, w == null ? getString(R.string.not_connected)
                    : w.running() ? getResources().getQuantityString(R.plurals.web_running, w.browsers(), w.browsers())
                    : getString(w.on() ? R.string.web_not_running : R.string.web_stopped));
            boolean there = w != null && w.running() && !w.url().isEmpty();
            set(url, there ? w.url() : "");
            show(url, there);
            show(address, there);
            if (w != null) {
                // what the user is typing stays
                if (port.getText().toString().equals(filled[0])) {
                    filled[0] = String.valueOf(w.port());
                    set(port, filled[0]);
                }
                set(power, getString(w.on() ? R.string.stop : R.string.web_start));
            }
            change.setEnabled(w != null);
            power.setEnabled(w != null);
            set(error, w == null ? "" : w.error());
            show(error, error.length() > 0);
        };
        ScrollView sheet = new ScrollView(this);
        sheet.addView(all);
        webDialog = new AlertDialog.Builder(this)
                .setTitle(R.string.web_app)
                .setView(sheet)
                .setPositiveButton(android.R.string.ok, null)
                .create();
        webDialog.setOnDismissListener(d -> session.screens.remove(update));
        session.screens.add(update);
        update.run();
        webDialog.show();
        session.askWeb();
    }

    private void menu(View anchor) {
        PopupMenu m = new PopupMenu(this, anchor);
        boolean local = session.local(), bound = session.paired();
        m.getMenu().add(0, 8, 0, R.string.companion_mode).setEnabled(session.connected);
        m.getMenu().add(0, 11, 0, R.string.independent_mode).setEnabled(session.connected);
        m.getMenu().add(0, 9, 0, R.string.notepad).setEnabled(session.connected || local);
        if (local) {
            m.getMenu().add(0, 12, 0, R.string.memory);
            m.getMenu().add(0, 13, 0, getString(R.string.for_laptop, session.store.queue.size()));
            m.getMenu().add(0, 14, 0, R.string.alexa_menu);
        }
        String count = session.working > 0 ? getString(R.string.tasks_working, session.working) : String.valueOf(session.tasks);
        m.getMenu().add(0, 10, 0, getString(R.string.tasks) + (session.tasks > 0 ? " (" + count + ")" : ""))
                .setEnabled(session.connected);
        m.getMenu().add(0, 20, 0, getString(R.string.web_app)
                        + (session.web != null && session.web.running() ? " " + getString(R.string.web_menu_running) : ""))
                .setEnabled(session.connected && session.web != null);
        m.getMenu().add(0, 6, 0, R.string.guide_model)
                .setEnabled(session.connected && session.barUp && !session.guideModels.isEmpty());
        m.getMenu().add(0, 7, 0, R.string.background_model)
                .setEnabled(session.connected && session.barUp && !session.agentModels.isEmpty());
        m.getMenu().add(0, 1, 0, R.string.new_conversation).setEnabled(session.connected || local);
        m.getMenu().add(0, 2, 0, R.string.speech_speed);
        m.getMenu().add(0, 3, 0, R.string.lock).setEnabled(session.connected);
        m.getMenu().add(0, 4, 0, R.string.other_laptop).setEnabled(!local || bound);
        m.getMenu().add(0, 5, 0, R.string.disconnect).setEnabled(!local || bound);
        if (local && !bound) m.getMenu().add(0, 15, 0, R.string.connect_laptop);
        if (local && session.codex.signedIn()) m.getMenu().add(0, 16, 0, R.string.sign_out);
        m.setOnMenuItemClickListener(i -> {
            switch (i.getItemId()) {
                case 1 -> session.newConversation();
                case 2 -> speechSpeed();
                case 20 -> webApp();
                case 6 -> modelPicker(true);
                case 7 -> modelPicker(false);
                case 8 -> startActivity(new Intent(this, CompanionActivity.class));
                case 11 -> startActivity(new Intent(this, CompanionActivity.class).putExtra("independent", true));
                case 9 -> startActivity(new Intent(this, NotesActivity.class));
                case 10 -> startActivity(new Intent(this, TasksActivity.class));
                case 3 -> session.send(Json.of("op", "lock"));
                case 12 -> memories();
                case 13 -> requests();
                case 14 -> startActivity(new Intent(this, AlexaActivity.class));
                case 15 -> session.chooseLocal(false);
                case 16 -> session.signOut();
                case 4 -> {
                    host.setText("");
                    session.disconnect(true);
                }
                default -> session.disconnect(false);
            }
            return true;
        });
        m.show();
    }

    private void memories() {
        List<String> all = session.store.memories();
        list(R.string.memory, R.string.no_memories, all,
                i -> confirm(all.get(i), () -> session.store.memoryChange(all.get(i), null)));
    }

    private void requests() {
        List<Store.Request> all = List.copyOf(session.store.queue);
        list(R.string.for_laptop_title, R.string.no_requests,
                all.stream().map(r -> r.text + "\n" + getString(R.string.waiting)).toList(),
                i -> confirm(all.get(i).text, () -> session.store.laterRemove(all.get(i).id)));
    }

    private void list(int title, int none, List<String> entries, java.util.function.IntConsumer tapped) {
        AlertDialog.Builder b = new AlertDialog.Builder(this).setTitle(title).setNegativeButton(android.R.string.cancel, null);
        if (entries.isEmpty()) b.setMessage(none);
        else b.setItems(entries.toArray(new String[0]), (dialog, i) -> tapped.accept(i));
        b.show();
    }

    private void confirm(String what, Runnable removal) {
        new AlertDialog.Builder(this).setTitle(R.string.remove_entry).setMessage(what)
                .setNegativeButton(android.R.string.cancel, null)
                .setPositiveButton(R.string.remove, (dialog, which) -> {
                    String why = session.remove(removal);
                    if (why != null) toast(why);
                }).show();
    }

    private void say() {
        follow = true;
        if (session.say(session.draft)) hideKeyboard(); // the answer needs the space
    }

    private void hideKeyboard() {
        composer.input.clearFocus(); // or it is back with the next look at the app
        getSystemService(InputMethodManager.class).hideSoftInputFromWindow(composer.input.getWindowToken(), 0);
    }

    private void toast(CharSequence s) { Toast.makeText(this, s, Toast.LENGTH_LONG).show(); }

    private void toggleMic() {
        if (session.local()) {
            if (session.voice.on()) session.voice.stop();
            else if (!session.codex.signedIn()) session.signIn();
            else if (!Background.mayRecord(this)) requestPermissions(new String[] {Manifest.permission.RECORD_AUDIO}, 1);
            else session.voice.start();
        } else if (session.sound.recording()) session.micDown();
        else if (!Background.mayRecord(this))
            requestPermissions(new String[] {Manifest.permission.RECORD_AUDIO}, 1);
        else if (!session.micOn(() -> toast(getString(R.string.mic_failed)))) toast(getString(R.string.mic_failed));
    }

    @Override public void onRequestPermissionsResult(int request, String[] permissions, int[] results) {
        if (request == 2) session.changed(); // the notification may show now
        if (request != 1 || results.length == 0) return;
        if (results[0] == PackageManager.PERMISSION_GRANTED) toggleMic();
        else toast(getString(R.string.mic_denied));
    }

    private void connectOrPair() {
        if (!session.pairing) {
            session.connectTo(host.getText().toString());
            return;
        }
        String digits = code.getText().toString();
        if (digits.length() != 6) {
            code.setError(getString(R.string.enter_code));
            return;
        }
        if (!getSystemService(KeyguardManager.class).isDeviceSecure()) {
            toast(getString(R.string.no_screen_lock));
            return;
        }
        connect.setEnabled(false);
        Session s = session;
        new Thread(() -> {
            try {
                String key = Keys.create();
                runOnUiThread(() -> {
                    if (s.pairing) s.sendCode(digits, key);
                });
            } catch (Exception e) {
                runOnUiThread(() -> {
                    connect.setEnabled(true);
                    toast(getString(R.string.key_failed));
                });
            }
        }).start();
        code.setText("");
    }

    private void unlock() {
        Signature signer;
        try {
            signer = Keys.signer();
        } catch (KeyPermanentlyInvalidatedException e) {
            session.forget(getString(R.string.key_gone));
            return;
        } catch (Exception e) {
            toast(getString(R.string.unlock_failed));
            return;
        }
        if (signer == null) {
            session.forget(getString(R.string.key_gone));
            return;
        }
        new BiometricPrompt.Builder(this)
                .setTitle(getString(R.string.unlock_title))
                .setAllowedAuthenticators(Authenticators.BIOMETRIC_STRONG | Authenticators.DEVICE_CREDENTIAL)
                .build()
                .authenticate(new BiometricPrompt.CryptoObject(signer), new CancellationSignal(), getMainExecutor(),
                        new BiometricPrompt.AuthenticationCallback() {
                            @Override public void onAuthenticationSucceeded(BiometricPrompt.AuthenticationResult result) {
                                try {
                                    Signature s = result.getCryptoObject().getSignature();
                                    s.update(("freefall-unlock:" + session.challenge).getBytes(StandardCharsets.UTF_8));
                                    session.send(Json.of("op", "unlock", "signature",
                                            Base64.encodeToString(s.sign(), Base64.NO_WRAP)));
                                } catch (Exception e) {
                                    toast(getString(R.string.unlock_failed));
                                }
                            }

                            @Override public void onAuthenticationError(int error, CharSequence why) {
                                if (error != BiometricPrompt.BIOMETRIC_ERROR_USER_CANCELED) toast(why);
                            }
                        });
    }
}
