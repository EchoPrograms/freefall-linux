package app.freefall.phone;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.drawable.InsetDrawable;
import android.text.TextUtils;
import android.text.method.LinkMovementMethod;
import android.view.*;
import android.widget.*;

/** The few building blocks of the screens. */
final class Ui {
    static final int WRAP = ViewGroup.LayoutParams.WRAP_CONTENT, FILL = ViewGroup.LayoutParams.MATCH_PARENT;

    static int dp(Context c, int v) { return Math.round(v * c.getResources().getDisplayMetrics().density); }

    static LinearLayout.LayoutParams lp(int width, int height, float weight) {
        return new LinearLayout.LayoutParams(width, height, weight);
    }

    static LinearLayout box(Context c, int orientation) {
        LinearLayout l = new LinearLayout(c);
        l.setOrientation(orientation);
        return l;
    }

    static TextView text(Context c, int sp, int color) {
        TextView t = new TextView(c);
        t.setTextSize(sp);
        t.setTextColor(c.getColor(color));
        t.setPadding(dp(c, 12), dp(c, 4), dp(c, 12), dp(c, 4));
        return t;
    }

    static TextView oneLine(TextView t) {
        t.setSingleLine(true);
        t.setEllipsize(TextUtils.TruncateAt.END);
        return t;
    }

    /** Only on a change, so that live regions do not repeat themselves. */
    static void set(TextView t, CharSequence s) {
        if (!TextUtils.equals(t.getText(), s)) t.setText(s);
    }

    static void show(View v, boolean on) { v.setVisibility(on ? View.VISIBLE : View.GONE); }

    static View divider(Context c) {
        View v = new View(c);
        v.setBackgroundColor(c.getColor(R.color.border));
        v.setLayoutParams(lp(FILL, dp(c, 1), 0));
        return v;
    }

    /** One entry of a conversation: the user's in a bubble on the right, everything else plain on the left. */
    static TextView said(Context c, boolean user, int color) {
        TextView t = text(c, 16, color);
        t.setTextIsSelectable(true);
        t.setMovementMethod(LinkMovementMethod.getInstance());
        t.setLinkTextColor(c.getColor(R.color.accent_text));
        if (user) {
            t.setBackgroundResource(R.drawable.bubble);
            t.setPadding(dp(c, 14), dp(c, 8), dp(c, 14), dp(c, 8));
        }
        return t;
    }

    static LinearLayout.LayoutParams saidAt(Context c, boolean user, boolean wrap) {
        LinearLayout.LayoutParams p = lp(wrap || user ? WRAP : FILL, WRAP, 0);
        p.setMargins(dp(c, 8), dp(c, 8), dp(c, 8), 0);
        if (user) {
            p.gravity = Gravity.END;
            p.leftMargin = dp(c, 56);
        }
        return p;
    }

    static EditText field(Context c, int hint, int type) {
        EditText e = new EditText(c);
        e.setId(View.generateViewId());
        e.setHint(hint);
        e.setInputType(type);
        e.setTextSize(16);
        e.setTextColor(c.getColor(R.color.text));
        e.setHintTextColor(c.getColor(R.color.secondary));
        e.setBackgroundResource(R.drawable.field);
        e.setMinHeight(dp(c, 48));
        e.setPadding(dp(c, 16), dp(c, 8), dp(c, 16), dp(c, 8));
        return e;
    }

    /** A picture in a conversation, opened by a tap. */
    static ImageButton thumb(Context c, Bitmap picture, String name, View.OnClickListener click) {
        ImageButton b = new ImageButton(c);
        b.setImageBitmap(picture);
        b.setAdjustViewBounds(true);
        b.setMaxWidth(dp(c, 220));
        b.setMaxHeight(dp(c, 160));
        b.setBackgroundResource(R.drawable.bubble);
        b.setClipToOutline(true); // the picture gets its round corners
        b.setPadding(0, 0, 0, 0);
        b.setContentDescription(c.getString(R.string.picture, name));
        b.setOnClickListener(click);
        return b;
    }

    static Button button(Context c, int label, View.OnClickListener click) {
        Button b = new Button(c);
        b.setText(label);
        b.setAllCaps(false);
        b.setTextSize(16);
        b.setTextColor(c.getColorStateList(R.color.button_text));
        b.setBackgroundResource(R.drawable.button);
        b.setStateListAnimator(null);
        b.setMinHeight(dp(c, 48));
        b.setMinimumHeight(dp(c, 48));
        b.setPadding(dp(c, 16), dp(c, 8), dp(c, 16), dp(c, 8));
        b.setOnClickListener(click);
        return b;
    }

    static ImageButton icon(Context c, int drawable, int label, View.OnClickListener click) {
        ImageButton b = new ImageButton(c);
        b.setImageResource(drawable);
        b.setContentDescription(c.getString(label));
        b.setTooltipText(c.getString(label));
        b.setBackground(new InsetDrawable(c.getDrawable(R.drawable.circle), dp(c, 4))); // 40 dp to see, 48 dp to touch
        b.setScaleType(ImageView.ScaleType.CENTER);
        b.setOnClickListener(click);
        return b;
    }

    /** A button that looks smaller than the 48 dp that it takes to touch. */
    static Button chip(Context c, int label, View.OnClickListener click) {
        Button b = button(c, label, click);
        b.setTextSize(14);
        shape(b, R.drawable.button);
        return b;
    }

    private static void shape(Button b, int drawable) {
        Context c = b.getContext();
        b.setBackground(new InsetDrawable(c.getDrawable(drawable), 0, dp(c, 6), 0, dp(c, 6)));
        b.setPadding(dp(c, 12), dp(c, 10), dp(c, 12), dp(c, 10));
    }

    /** The only sender of override on: nothing but a press of this button may do that. */
    static Button override(Context c, Session session) {
        Button b = chip(c, R.string.override, v -> session.send(Json.of("op", "override", "on", !session.override)));
        b.setFilterTouchesWhenObscured(true);
        b.setCompoundDrawablesRelativeWithIntrinsicBounds(R.drawable.ic_shield, 0, 0, 0);
        b.setCompoundDrawablePadding(dp(c, 6));
        overridden(b, false);
        return b;
    }

    static void overridden(Button b, boolean on) {
        Context c = b.getContext();
        if (b.getTag() instanceof Boolean was && was == on) return;
        b.setTag(on);
        b.setText(on ? R.string.override_on : R.string.override);
        shape(b, on ? R.drawable.button_override : R.drawable.button);
        if (on) b.setTextColor(c.getColor(R.color.override_text));
        else b.setTextColor(c.getColorStateList(R.color.button_text));
        b.setCompoundDrawableTintList(b.getTextColors());
    }

    /** The screen button, its words and what a press does. */
    static void screenButton(Button b, Boolean screen) {
        boolean on = !Boolean.FALSE.equals(screen);
        b.setCompoundDrawablesRelativeWithIntrinsicBounds(on ? R.drawable.ic_screen : R.drawable.ic_screen_off, 0, 0, 0);
        b.setCompoundDrawableTintList(b.getTextColors());
        set(b, b.getContext().getString(on ? R.string.screen_on : R.string.screen_off));
        b.setContentDescription(b.getContext().getString(on ? R.string.screen_turn_off : R.string.screen_turn_on));
    }

    /** Edge to edge is enforced: keep clear of the system bars, the cutout and the keyboard. */
    static void insets(View root) {
        root.setOnApplyWindowInsetsListener((v, in) -> {
            android.graphics.Insets i = in.getInsets(WindowInsets.Type.systemBars()
                    | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
            v.setPadding(i.left, i.top, i.right, i.bottom);
            return WindowInsets.CONSUMED;
        });
    }
}
