package app.freefall.phone;

import android.content.Context;
import android.graphics.drawable.InsetDrawable;
import android.text.TextUtils;
import android.view.*;
import android.widget.*;

/** The few building blocks of both screens. */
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
