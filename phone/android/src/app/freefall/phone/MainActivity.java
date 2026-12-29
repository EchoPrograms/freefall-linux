package app.freefall.phone;

import android.Manifest;
import android.app.Activity;
import android.app.KeyguardManager;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.res.Configuration;
import android.graphics.Typeface;
import android.hardware.biometrics.BiometricManager.Authenticators;
import android.hardware.biometrics.BiometricPrompt;
import android.media.AudioManager;
import android.os.Bundle;
import android.os.CancellationSignal;
import android.security.keystore.KeyPermanentlyInvalidatedException;
import android.text.Editable;
import android.text.InputFilter;
import android.text.InputType;
import android.text.SpannableStringBuilder;
import android.text.TextWatcher;
import android.text.method.LinkMovementMethod;
import android.text.method.ScrollingMovementMethod;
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
import java.util.HashMap;
import java.util.Iterator;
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
    private final Map<Session.Item, Row> rows = new HashMap<>();
    private boolean resumed, talks;
    private static boolean asked; // Android itself stops asking after two refusals
    private boolean follow = true; // the conversation stays at its end until the user scrolls up

    private View setup, main, banner, card, dot;
    private EditText host, code, input;
    private TextView setupNotice, hostLabel, codeLabel, title, status, notice, line, question;
    private Button connect, again, cancel, no, yes;
    private ImageButton voice, snapshot, live, send, mic;
    private ZoomView stage;
    private LinearLayout middle, conversation;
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
        host = field(R.string.host_hint, InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        host.setText(session.host());
        hostLabel.setLabelFor(host.getId());
        codeLabel = text(this, 14, R.color.secondary);
        codeLabel.setText(R.string.code_label);
        code = field(R.string.code_hint, InputType.TYPE_CLASS_NUMBER);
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

    private EditText field(int hint, int type) {
        EditText e = new EditText(this);
        e.setId(View.generateViewId());
        e.setHint(hint);
        e.setInputType(type);
        e.setTextSize(16);
        e.setTextColor(getColor(R.color.text));
        e.setHintTextColor(getColor(R.color.secondary));
        e.setBackgroundResource(R.drawable.field);
        e.setMinHeight(dp(this, 48));
        e.setPadding(dp(this, 16), dp(this, 8), dp(this, 16), dp(this, 8));
        return e;
    }

    private View mainScreen() {
        LinearLayout l = box(this, LinearLayout.VERTICAL);

        LinearLayout bar = box(this, LinearLayout.HORIZONTAL);
        bar.setGravity(Gravity.CENTER_VERTICAL);
        bar.setPadding(dp(this, 12), dp(this, 4), dp(this, 8), dp(this, 4));
        dot = new View(this);
        dot.setBackgroundResource(R.drawable.dot);
        LinearLayout names = box(this, LinearLayout.VERTICAL);
        title = oneLine(text(this, 16, R.color.text));
        status = oneLine(text(this, 13, R.color.secondary));
        title.setPadding(dp(this, 8), 0, dp(this, 8), 0);
        status.setPadding(dp(this, 8), 0, dp(this, 8), 0);
        names.addView(title);
        names.addView(status);
        snapshot = icon(this, R.drawable.ic_snapshot, R.string.snapshot, v -> session.send(Json.of("op", "snapshot")));
        voice = icon(this, R.drawable.ic_sound, R.string.voice_off, v -> session.setSound(!session.soundOn()));
        live = icon(this, R.drawable.ic_live, R.string.live_on, v -> session.setLive(!session.liveOn));
        ImageButton menu = icon(this, R.drawable.ic_menu, R.string.menu, this::menu);
        bar.addView(dot, lp(dp(this, 12), dp(this, 12), 0));
        bar.addView(names, lp(0, WRAP, 1));
        bar.addView(voice, lp(dp(this, 48), dp(this, 48), 0));
        bar.addView(live, lp(dp(this, 48), dp(this, 48), 0));
        bar.addView(snapshot, lp(dp(this, 48), dp(this, 48), 0));
        LinearLayout.LayoutParams apart = lp(dp(this, 48), dp(this, 48), 0);
        bar.addView(menu, apart);
        l.addView(bar);
        View divider = new View(this);
        divider.setBackgroundColor(getColor(R.color.border));
        l.addView(divider, lp(FILL, dp(this, 1), 0));

        notice = text(this, 14, R.color.error);
        notice.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        l.addView(notice);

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

        LinearLayout ask = box(this, LinearLayout.VERTICAL);
        ask.setBackgroundResource(R.drawable.field);
        ask.setPadding(dp(this, 8), dp(this, 8), dp(this, 8), dp(this, 8));
        question = text(this, 16, R.color.text);
        question.setMaxLines(4);
        question.setMovementMethod(new ScrollingMovementMethod());
        question.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_ASSERTIVE);
        LinearLayout answers = box(this, LinearLayout.HORIZONTAL);
        no = button(this, R.string.no, v -> session.answer(false));
        yes = button(this, R.string.yes, v -> session.answer(true));
        yes.setBackgroundResource(R.drawable.button_main);
        yes.setTextColor(getColor(R.color.on_accent));
        answers.addView(no, lp(0, WRAP, 1));
        LinearLayout.LayoutParams second = lp(0, WRAP, 1);
        second.leftMargin = dp(this, 8);
        answers.addView(yes, second);
        ask.addView(question);
        ask.addView(answers);
        LinearLayout.LayoutParams around = lp(FILL, WRAP, 0);
        around.setMargins(dp(this, 8), dp(this, 4), dp(this, 8), dp(this, 4));
        l.addView(card = ask, around);

        LinearLayout controls = box(this, LinearLayout.HORIZONTAL);
        controls.setGravity(Gravity.BOTTOM);
        controls.setPadding(dp(this, 8), dp(this, 8), dp(this, 8), dp(this, 8));
        input = field(R.string.type_hint, InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_CAP_SENTENCES);
        input.setHorizontallyScrolling(false);
        input.setMaxLines(4);
        input.setImeOptions(EditorInfo.IME_ACTION_SEND);
        input.setOnEditorActionListener((v, action, event) -> {
            say();
            return true;
        });
        input.addTextChangedListener(new TextWatcher() {
            @Override public void beforeTextChanged(CharSequence s, int start, int count, int after) {}
            @Override public void onTextChanged(CharSequence s, int start, int before, int count) {}
            @Override public void afterTextChanged(Editable s) { sendOrStop(); }
        });
        mic = icon(this, R.drawable.ic_mic, R.string.mic_on, v -> toggleMic());
        send = icon(this, R.drawable.ic_send, R.string.send, v -> {
            if (!stops()) say();
            else session.halt();
        });
        controls.addView(input, lp(0, WRAP, 1));
        for (ImageButton b : new ImageButton[] {mic, send}) {
            b.setBackgroundResource(R.drawable.circle); // as high as the field
            LinearLayout.LayoutParams p = lp(dp(this, 48), dp(this, 48), 0);
            p.leftMargin = dp(this, 8);
            controls.addView(b, p);
        }
        l.addView(controls);
        return l;
    }

    /** One place for both: while it works, there is nothing to send until something is typed. */
    private boolean stops() {
        return session.halts() && input.getText().toString().isBlank();
    }

    private void sendOrStop() {
        boolean stops = stops(), can = session.connected && (stops || !input.getText().toString().isBlank());
        send.setImageResource(stops ? R.drawable.ic_stop : R.drawable.ic_send);
        send.setContentDescription(getString(stops ? R.string.stop : R.string.send));
        send.setTooltipText(send.getContentDescription());
        send.setEnabled(can);
        send.setImageAlpha(can ? 255 : 100);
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
    }

    @Override protected void onStart() {
        super.onStart();
        session.ui = this::render;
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
        session.ui = null;
        session.stageWatchers.remove(showStage);
        session.stopped(isChangingConfigurations());
        super.onStop();
    }

    private final Runnable showStage = this::stage;

    private void stage() {
        stage.set(session.back(), session.ink);
        stage.setContentDescription(getString(session.liveOn ? R.string.live : R.string.stage));
        show(stage, session.back() != null || session.ink != null);
    }

    private void render() {
        boolean paired = session.paired();
        if (paired && setup.getVisibility() == View.VISIBLE) hideKeyboard();
        show(setup, !paired);
        show(main, paired);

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
        dot.getBackground().mutate().setTint(getColor(up && session.barUp ? R.color.ok
                : up || connecting && session.notice.isEmpty() ? R.color.secondary : R.color.error));
        set(title, session.name.isEmpty() ? getString(R.string.app_name) : session.name);
        String state = !up ? getString(connecting && session.notice.isEmpty() ? R.string.connecting : R.string.not_connected)
                : !session.barUp ? getString(R.string.no_bar)
                : session.status.isEmpty() || session.model.isEmpty() ? session.status + session.model
                : session.status + " \u00b7 " + session.model;
        set(status, state);
        set(notice, session.notice);
        show(notice, !up && !session.notice.isEmpty());
        show(banner, up && session.locked);
        stage();
        conversation();
        set(line, session.line);
        show(line, !session.line.isEmpty() && session.askId == null); // the question has it too

        if (session.askId != null) set(question, session.askText);
        else set(question, "");
        show(card, session.askId != null);
        no.setEnabled(up && !session.answered);
        yes.setEnabled(up && !session.answered);

        boolean records = session.sound.recording();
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
        mic.setContentDescription(getString(records ? R.string.mic_off : R.string.mic_on));
        mic.setTooltipText(mic.getContentDescription());
        snapshot.setEnabled(up);
        sendOrStop();
        mic.setEnabled(up);
        for (ImageButton b : new ImageButton[] {snapshot, live, mic}) b.setImageAlpha(up ? 255 : 100);
        setVolumeControlStream(records ? AudioManager.STREAM_VOICE_CALL : AudioManager.STREAM_MUSIC);
        if (up) getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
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
                LinearLayout.LayoutParams p = lp(item.type == Session.Item.SNAPSHOT || item.type == Session.Item.USER ? WRAP : FILL, WRAP, 0);
                p.setMargins(dp(this, 8), dp(this, 8), dp(this, 8), 0);
                if (item.type == Session.Item.USER) {
                    p.gravity = Gravity.END;
                    p.leftMargin = dp(this, 56);
                }
                conversation.addView(row.view, p);
            }
            if (row.version == item.version) continue;
            row.version = item.version;
            if (item.type <= Session.Item.ERROR) fill((TextView) row.view, item);
        }
    }

    private void fill(TextView t, Session.Item item) {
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
        if (item.type == Session.Item.SNAPSHOT && item.thumb != null) {
            ImageButton b = new ImageButton(this);
            b.setImageBitmap(item.thumb);
            b.setAdjustViewBounds(true);
            b.setMaxWidth(dp(this, 220));
            b.setMaxHeight(dp(this, 160));
            b.setBackgroundResource(R.drawable.bubble);
            b.setClipToOutline(true); // the picture gets its round corners
            b.setPadding(0, 0, 0, 0);
            b.setContentDescription(getString(R.string.picture, item.text));
            b.setOnClickListener(v -> open(item));
            return b;
        }
        if (item.type >= Session.Item.FILE) {
            Button b = button(this, R.string.app_name, v -> open(item));
            b.setText(item.text);
            b.setGravity(Gravity.START | Gravity.CENTER_VERTICAL);
            return b;
        }
        TextView t = text(this, 16, item.type == Session.Item.ERROR ? R.color.error : R.color.text);
        t.setTextIsSelectable(true);
        t.setMovementMethod(LinkMovementMethod.getInstance());
        t.setLinkTextColor(getColor(R.color.accent_text));
        if (item.type == Session.Item.USER) {
            t.setBackgroundResource(R.drawable.bubble);
            t.setPadding(dp(this, 14), dp(this, 8), dp(this, 14), dp(this, 8));
        }
        return t;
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

    private void menu(View anchor) {
        PopupMenu m = new PopupMenu(this, anchor);
        m.getMenu().add(0, 1, 0, R.string.new_conversation).setEnabled(session.connected);
        m.getMenu().add(0, 2, 0, R.string.speech_speed);
        m.getMenu().add(0, 3, 0, R.string.lock).setEnabled(session.connected);
        m.getMenu().add(0, 4, 0, R.string.other_laptop);
        m.getMenu().add(0, 5, 0, R.string.disconnect);
        m.setOnMenuItemClickListener(i -> {
            switch (i.getItemId()) {
                case 1 -> session.newConversation();
                case 2 -> speechSpeed();
                case 3 -> session.send(Json.of("op", "lock"));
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

    private void say() {
        String text = input.getText().toString().trim();
        if (text.isEmpty() || !session.connected) return;
        input.setText("");
        hideKeyboard(); // the answer needs the space
        follow = true;
        session.say(text);
    }

    private void hideKeyboard() {
        input.clearFocus(); // or it is back with the next look at the app
        getSystemService(InputMethodManager.class).hideSoftInputFromWindow(input.getWindowToken(), 0);
    }

    private void toast(CharSequence s) { Toast.makeText(this, s, Toast.LENGTH_LONG).show(); }

    private void toggleMic() {
        if (session.sound.recording()) session.micOff();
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
