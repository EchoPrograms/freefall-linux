package app.freefall.phone;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.view.View;

import static app.freefall.phone.Ui.dp;

/** The status dot, in a ring of the usage left: the top half for five hours, the bottom half for the week. */
final class Ring extends View {
    private static final int GAP = 10; // degrees at both ends of a half, for the round ends too
    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private int dot, fiveHour = -1, week = -1;

    Ring(Context c) {
        super(c);
        paint.setStrokeWidth(dp(c, 3));
        paint.setStrokeCap(Paint.Cap.ROUND);
    }

    /** Percent left, -1 when not known. */
    void set(int dot, int fiveHour, int week) {
        if (dot == this.dot && fiveHour == this.fiveHour && week == this.week) return;
        this.dot = dot;
        this.fiveHour = fiveHour;
        this.week = week;
        invalidate();
    }

    @Override protected void onDraw(Canvas canvas) {
        float x = getWidth() / 2f, y = getHeight() / 2f;
        paint.setStyle(Paint.Style.FILL);
        paint.setColor(dot);
        canvas.drawCircle(x, y, dp(getContext(), 6), paint);
        paint.setStyle(Paint.Style.STROKE);
        half(canvas, x, y, fiveHour, 1);
        half(canvas, x, y, week, -1);
    }

    /** Both halves run from left to right. */
    private void half(Canvas canvas, float x, float y, int left, int way) {
        if (left < 0) return;
        float r = dp(getContext(), 14), all = 180 - 2 * GAP;
        paint.setColor(getContext().getColor(R.color.track));
        canvas.drawArc(x - r, y - r, x + r, y + r, 180 + way * GAP, way * all, false, paint);
        if (left == 0) return;
        paint.setColor(getContext().getColor(left <= 10 ? R.color.error : left <= 25 ? R.color.warn : R.color.text));
        canvas.drawArc(x - r, y - r, x + r, y + r, 180 + way * GAP, way * all * left / 100, false, paint);
    }
}
