package app.freefall.phone;

import android.app.Activity;
import android.graphics.Typeface;
import android.os.Bundle;
import android.view.*;
import android.widget.*;

import java.util.List;

import static app.freefall.phone.Ui.*;

/** The laptop's notepad, as it is now. */
public class NotesActivity extends Activity {
    private Session session;
    private TextView message;
    private ScrollView scroll;
    private LinearLayout list;
    private View anchor; // what stays in place when notes above it change
    private int anchorAt, closed;

    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        session = Session.get(this);
        closed = session.notesClosed;
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        LinearLayout root = box(this, LinearLayout.VERTICAL);
        LinearLayout bar = box(this, LinearLayout.HORIZONTAL);
        bar.setGravity(Gravity.CENTER_VERTICAL);
        bar.setPadding(dp(this, 8), dp(this, 4), dp(this, 8), dp(this, 4));
        bar.addView(icon(this, R.drawable.ic_back, R.string.back, v -> finish()), lp(dp(this, 48), dp(this, 48), 0));
        TextView title = oneLine(text(this, 16, R.color.text));
        title.setText(R.string.notepad);
        title.setAccessibilityHeading(true);
        bar.addView(title, lp(0, WRAP, 1));
        root.addView(bar);
        root.addView(divider(this));
        message = text(this, 16, R.color.secondary);
        message.setPadding(dp(this, 16), dp(this, 16), dp(this, 16), dp(this, 16));
        message.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        root.addView(message);
        list = box(this, LinearLayout.VERTICAL);
        scroll = new ScrollView(this);
        scroll.addView(list);
        scroll.addOnLayoutChangeListener((v, l, t, r, b, l2, t2, r2, b2) -> restore());
        list.addOnLayoutChangeListener((v, l, t, r, b, l2, t2, r2, b2) -> restore());
        root.addView(scroll, lp(FILL, 0, 1));
        insets(root);
        setContentView(root);
    }

    private void restore() {
        if (anchor != null && anchor.getParent() == list) scroll.scrollTo(0, anchor.getTop() + anchorAt);
        anchor = null;
    }

    private final Runnable render = this::render;

    @Override protected void onStart() {
        super.onStart();
        session.screens.add(render);
        session.started();
        session.watchNotes(true);
        render();
    }

    @Override protected void onStop() {
        session.screens.remove(render);
        session.watchNotes(false);
        session.stopped(isChangingConfigurations());
        super.onStop();
    }

    private void render() {
        if (closed != session.notesClosed) {
            finish();
            return;
        }
        boolean local = session.local();
        List<Session.Note> shown = local
                ? session.store.notes().stream().map(n -> new Session.Note(n.name(), n.text())).toList() : session.notes;
        int wrong = local ? shown.isEmpty() ? R.string.no_notes : 0
                : !session.connected ? session.connecting() ? R.string.connecting : R.string.not_connected
                : !session.barUp ? R.string.no_bar
                : session.locked ? R.string.locked
                : session.notes == null ? R.string.loading_notes
                : session.notes.isEmpty() ? R.string.no_notes : 0;
        if (wrong != 0) set(message, getString(wrong));
        show(message, wrong != 0);
        show(scroll, wrong == 0);
        if (wrong == 0) notes(shown);
    }

    /** The views of a note stay, and with them a selection in them. */
    private void notes(List<Session.Note> notes) {
        if (scroll.getScrollY() > 0 && anchor == null)
            for (int i = 0; i < list.getChildCount(); i++) {
                View v = list.getChildAt(i);
                // not one that changed: it moves to the top
                if (v.getBottom() > scroll.getScrollY() && notes.contains(v.getTag())) {
                    anchor = v;
                    anchorAt = scroll.getScrollY() - v.getTop();
                    break;
                }
            }
        for (int at = 0; at < notes.size(); at++) {
            Session.Note note = notes.get(at);
            int found = at;
            while (found < list.getChildCount() && !((Session.Note) list.getChildAt(found).getTag()).name().equals(note.name())) found++;
            LinearLayout v = found < list.getChildCount() ? (LinearLayout) list.getChildAt(found) : entry();
            if (found != at || v.getParent() == null) {
                if (v.getParent() != null) list.removeView(v);
                list.addView(v, at);
            }
            v.setTag(note);
            set((TextView) v.getChildAt(0), note.name());
            set((TextView) v.getChildAt(1), note.text());
        }
        list.removeViews(notes.size(), list.getChildCount() - notes.size());
    }

    /** Only the phone's own notepad: a long press on a name. */
    private boolean delete(String name) {
        if (!session.local()) return false;
        new android.app.AlertDialog.Builder(this).setTitle(R.string.remove_entry).setMessage(name)
                .setNegativeButton(android.R.string.cancel, null)
                .setPositiveButton(R.string.remove, (dialog, which) -> {
                    String why = session.remove(() -> session.store.noteDelete(name));
                    if (why != null) android.widget.Toast.makeText(this, why, android.widget.Toast.LENGTH_LONG).show();
                }).show();
        return true;
    }

    private LinearLayout entry() {
        LinearLayout l = box(this, LinearLayout.VERTICAL);
        TextView head = text(this, 18, R.color.text);
        head.setTypeface(Typeface.DEFAULT_BOLD);
        head.setAccessibilityHeading(true);
        head.setPadding(dp(this, 16), dp(this, 12), dp(this, 16), dp(this, 4));
        head.setOnLongClickListener(v -> delete(((Session.Note) l.getTag()).name()));
        TextView body = text(this, 16, R.color.text);
        body.setTextIsSelectable(true);
        body.setPadding(dp(this, 16), 0, dp(this, 16), dp(this, 12));
        l.addView(head);
        l.addView(body);
        l.addView(divider(this));
        return l;
    }
}
