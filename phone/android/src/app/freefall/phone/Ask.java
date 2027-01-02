package app.freefall.phone;

import android.content.Context;
import android.text.method.ScrollingMovementMethod;
import android.view.*;
import android.widget.*;

import static app.freefall.phone.Ui.*;

/** The open yes or no question, there only while there is one. */
final class Ask extends LinearLayout {
    private final Session session;
    private final TextView question;
    private final Button no, yes;

    Ask(Context c, Session session) {
        super(c);
        this.session = session;
        setOrientation(VERTICAL);
        setBackgroundResource(R.drawable.field);
        setPadding(dp(c, 8), dp(c, 8), dp(c, 8), dp(c, 8));
        question = text(c, 16, R.color.text);
        question.setMaxLines(4);
        question.setMovementMethod(new ScrollingMovementMethod());
        question.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_ASSERTIVE);
        LinearLayout answers = box(c, HORIZONTAL);
        no = button(c, R.string.no, v -> session.answer(false));
        yes = button(c, R.string.yes, v -> session.answer(true));
        yes.setBackgroundResource(R.drawable.button_main);
        yes.setTextColor(c.getColor(R.color.on_accent));
        answers.addView(no, lp(0, WRAP, 1));
        LayoutParams second = lp(0, WRAP, 1);
        second.leftMargin = dp(c, 8);
        answers.addView(yes, second);
        addView(question);
        addView(answers);
    }

    void update() {
        set(question, session.askId != null ? session.askText : "");
        show(this, session.askId != null);
        boolean can = session.localAsks() || session.connected && !session.answered;
        no.setEnabled(can);
        yes.setEnabled(can);
    }
}
