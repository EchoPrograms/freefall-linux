package app.freefall.phone;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.Typeface;
import android.os.Bundle;
import android.text.InputFilter;
import android.text.util.Linkify;
import android.view.*;
import android.widget.*;
import android.window.OnBackInvokedCallback;
import android.window.OnBackInvokedDispatcher;

import java.io.File;
import java.util.ArrayList;
import java.util.List;

import static app.freefall.phone.Ui.*;

/** The background agents and commands, and what was said in one of them; an agent can be told more. */
public class TasksActivity extends Activity {
    private Session session;
    private TextView title, about, message, line;
    private ScrollView listScroll, chatScroll;
    private LinearLayout list, chat;
    private View chatScreen;
    private Composer composer;
    private boolean follow = true, backs;
    private View anchor; // what stays in place while the user reads further up
    private int anchorAt;
    private final OnBackInvokedCallback toList = () -> open("");

    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        session = Session.get(this);
        if (saved == null) session.openTask("");
        LinearLayout root = box(this, LinearLayout.VERTICAL);
        LinearLayout bar = box(this, LinearLayout.HORIZONTAL);
        bar.setGravity(Gravity.CENTER_VERTICAL);
        bar.setPadding(dp(this, 8), dp(this, 4), dp(this, 8), dp(this, 4));
        bar.addView(icon(this, R.drawable.ic_back, R.string.back, v -> {
            if (session.openTask.isEmpty()) finish();
            else open("");
        }), lp(dp(this, 48), dp(this, 48), 0));
        title = oneLine(text(this, 16, R.color.text));
        title.setAccessibilityHeading(true);
        bar.addView(title, lp(0, WRAP, 1));
        root.addView(bar);
        root.addView(divider(this));

        message = text(this, 16, R.color.secondary);
        message.setPadding(dp(this, 16), dp(this, 16), dp(this, 16), dp(this, 16));
        message.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        root.addView(message);

        list = box(this, LinearLayout.VERTICAL);
        listScroll = new ScrollView(this);
        listScroll.addView(list);
        root.addView(listScroll, lp(FILL, 0, 1));

        LinearLayout one = box(this, LinearLayout.VERTICAL);
        about = text(this, 13, R.color.secondary);
        about.setPadding(dp(this, 16), dp(this, 8), dp(this, 16), dp(this, 8));
        one.addView(about);
        one.addView(divider(this));
        chat = box(this, LinearLayout.VERTICAL);
        chat.setPadding(dp(this, 4), 0, dp(this, 4), dp(this, 8));
        chatScroll = new ScrollView(this);
        chatScroll.addView(chat);
        chatScroll.setOnScrollChangeListener((v, x, y, oldX, oldY) -> {
            follow = y + v.getHeight() >= chat.getHeight() - dp(this, 48);
            anchor = null;
        });
        chatScroll.addOnLayoutChangeListener((v, l, t, r, b, l2, t2, r2, b2) -> {
            if (follow) chatScroll.scrollTo(0, chat.getHeight());
            else if (anchor != null && anchor.getParent() == chat) chatScroll.scrollTo(0, anchor.getTop() + anchorAt);
            anchor = null;
        });
        one.addView(chatScroll, lp(FILL, 0, 1));
        line = text(this, 13, R.color.secondary);
        line.setMaxLines(2);
        line.setEllipsize(android.text.TextUtils.TruncateAt.END);
        line.setPadding(dp(this, 16), dp(this, 4), dp(this, 16), dp(this, 8));
        one.addView(line);
        composer = new Composer(this, session, R.string.message_hint, this::send, this::render);
        composer.input.setFilters(new InputFilter[] {new InputFilter.LengthFilter(3500)}); // the bar keeps 4000 with the picture lines
        composer.send.setOnClickListener(v -> send());
        one.addView(composer);
        root.addView(chatScreen = one, lp(FILL, 0, 1));
        insets(root);
        setContentView(root);
    }

    private final Runnable render = this::render;

    private void send() {
        follow = true;
        session.tell(session.taskDraft(session.openTask));
    }

    @Override protected void onActivityResult(int request, int result, Intent data) {
        if (request == Composer.PICK && result == RESULT_OK) composer.picked(data);
    }

    @Override protected void onStart() {
        super.onStart();
        session.screens.add(render);
        session.started();
        session.watchTasks(true);
        render();
    }

    @Override protected void onStop() {
        session.screens.remove(render);
        session.watchTasks(false);
        session.stopped(isChangingConfigurations());
        super.onStop();
    }

    private void open(String id) {
        chat.removeAllViews();
        follow = true;
        session.openTask(id);
        render();
    }

    private void render() {
        if (session.chat != null && session.chat.isEmpty()) { // the task is gone
            open("");
            return;
        }
        boolean one = !session.openTask.isEmpty();
        if (one != backs) { // in the list, back is the system's own: out of this screen
            backs = one;
            if (one) getOnBackInvokedDispatcher().registerOnBackInvokedCallback(OnBackInvokedDispatcher.PRIORITY_DEFAULT, toList);
            else getOnBackInvokedDispatcher().unregisterOnBackInvokedCallback(toList);
        }
        Session.Task task = null;
        if (session.taskList != null)
            for (Session.Task t : session.taskList)
                if (t.id.equals(session.openTask)) task = t;
        if (!one) set(title, getString(R.string.tasks));
        else if (task != null) set(title, task.name);

        int wrong = !session.connected ? session.connecting() ? R.string.connecting : R.string.not_connected
                : !session.barUp ? R.string.no_bar
                : (one ? session.chat == null : session.taskList == null) ? R.string.loading_tasks
                : !one && session.taskList.isEmpty() ? R.string.no_tasks : 0;
        if (wrong != 0) set(message, getString(wrong));
        show(message, wrong != 0);
        show(listScroll, wrong == 0 && !one);
        show(chatScreen, wrong == 0 && one);
        if (wrong != 0) return;
        if (!one) {
            list();
            return;
        }
        if (task != null) {
            state(about, task);
            boolean works = task.state.equals("working") || task.state.equals("starting");
            set(line, works ? task.line : "");
        }
        show(line, line.length() > 0);
        boolean agent = !session.chat.get(0).get(0).equals("output");
        show(composer, agent);
        if (agent) {
            composer.bind(session.taskDraft(session.openTask));
            composer.update(true, false); // without a connection it is not on screen
        }
        chat(entries());
    }

    /** What to show: the bar's chat with its picture lines made pictures again, and what was just sent. */
    private List<List<String>> entries() {
        List<List<String>> out = new ArrayList<>();
        for (List<String> e : session.chat) {
            int n = Session.picturesOf(e.get(1));
            if (!e.get(0).equals("user") || n == 0) {
                out.add(e);
                continue;
            }
            String words = Session.wordsOf(e.get(1));
            Session.Sent ours = null;
            for (Session.Sent s : session.sent)
                if (s.task.equals(session.openTask) && s.text.equals(words) && s.pictures.size() == n) ours = s;
            if (ours != null) pictures(out, ours);
            else words = (words + "\n" + getResources().getQuantityString(R.plurals.pictures, n, n)).trim();
            out.add(List.of("user", words));
        }
        for (Session.Sent s : session.sent)
            if (!s.shown && s.task.equals(session.openTask)) {
                pictures(out, s);
                out.add(List.of("user", s.text));
            }
        return out;
    }

    private static void pictures(List<List<String>> out, Session.Sent s) {
        for (Session.Picture p : s.pictures) out.add(List.of("picture", p.file.getPath()));
    }

    private View picture(String path) {
        Bitmap small = null;
        for (Session.Sent s : session.sent)
            for (Session.Picture p : s.pictures)
                if (p.file.getPath().equals(path)) small = p.thumb;
        return thumb(this, small, new File(path).getName(), v -> startActivity(new Intent(this, ViewerActivity.class)
                .putExtra("path", path).putExtra("mime", "image/jpeg")));
    }

    /** As a shape and in words, not by colour alone. */
    private void state(TextView t, Session.Task task) {
        String mark = switch (task.state) {
            case "done" -> "\u2713";
            case "failed" -> "\u2715";
            case "waiting" -> "?";
            case "stopped" -> "\u25a0";
            default -> "\u25b8";
        };
        // a finished command says its state itself
        String words = task.meta.contains(" \u00b7 " + task.state) ? task.meta : word(task.state) + " \u00b7 " + task.meta;
        set(t, mark + "  " + words);
        t.setContentDescription(words);
        t.setTextColor(getColor(task.state.equals("failed") ? R.color.error : R.color.secondary));
    }

    private static String word(String state) {
        return state.isEmpty() ? state : Character.toUpperCase(state.charAt(0)) + state.substring(1);
    }

    private void list() {
        List<Session.Task> tasks = session.taskList;
        boolean same = list.getChildCount() == tasks.size();
        for (int i = 0; same && i < tasks.size(); i++) same = tasks.get(i).id.equals(list.getChildAt(i).getTag());
        if (!same) {
            list.removeAllViews();
            for (Session.Task t : tasks) list.addView(row(t.id));
        }
        for (int i = 0; i < tasks.size(); i++) {
            Session.Task t = tasks.get(i);
            LinearLayout row = (LinearLayout) ((LinearLayout) list.getChildAt(i)).getChildAt(0);
            set((TextView) row.getChildAt(0), t.name);
            state((TextView) row.getChildAt(1), t);
            // the state is said above already
            String said = word(t.state), now = t.line.equals(said) ? ""
                    : t.line.startsWith(said + " \u00b7 ") ? t.line.substring(said.length() + 3) : t.line;
            set((TextView) row.getChildAt(2), now);
            show(row.getChildAt(2), !now.isEmpty());
        }
    }

    private View row(String id) {
        LinearLayout words = box(this, LinearLayout.VERTICAL);
        words.setPadding(dp(this, 4), dp(this, 8), dp(this, 4), dp(this, 8));
        words.setMinimumHeight(dp(this, 48));
        words.setFocusable(true);
        words.setOnClickListener(v -> open(id));
        android.util.TypedValue ripple = new android.util.TypedValue();
        getTheme().resolveAttribute(android.R.attr.selectableItemBackground, ripple, true);
        words.setBackgroundResource(ripple.resourceId);
        words.addView(oneLine(text(this, 16, R.color.text)));
        words.addView(text(this, 13, R.color.secondary));
        words.addView(oneLine(text(this, 13, R.color.secondary)));
        LinearLayout row = box(this, LinearLayout.VERTICAL);
        row.setTag(id);
        row.addView(words);
        row.addView(divider(this));
        return row;
    }

    /** Views of unchanged entries stay, and with them a selection in them. */
    private void chat(List<List<String>> said) {
        if (!follow && anchor == null)
            for (int i = 0; i < chat.getChildCount(); i++) {
                View v = chat.getChildAt(i);
                if (v.getBottom() > chatScroll.getScrollY()) {
                    anchor = v;
                    anchorAt = chatScroll.getScrollY() - v.getTop();
                    break;
                }
            }
        int at = 0;
        for (List<String> entry : said) {
            String who = entry.get(0), words = entry.get(1);
            if (words.isEmpty()) continue;
            int found = at;
            while (found < chat.getChildCount() && !entry.equals(chat.getChildAt(found).getTag())) found++;
            if (found < chat.getChildCount()) {
                chat.removeViews(at, found - at);
            } else if (who.equals("picture")) {
                View v = picture(words);
                v.setTag(entry);
                chat.addView(v, at, saidAt(this, true, true));
            } else {
                boolean user = who.equals("user");
                TextView t = said(this, user, R.color.text);
                if (who.equals("output")) {
                    t.setTypeface(Typeface.MONOSPACE);
                    t.setTextSize(13);
                }
                t.setText(who.equals("agent") ? MainActivity.marked(words) : words);
                if (!user) Linkify.addLinks(t, Linkify.WEB_URLS);
                t.setTag(entry);
                chat.addView(t, at, saidAt(this, user, false));
            }
            at++;
        }
        chat.removeViews(at, chat.getChildCount() - at);
    }
}
