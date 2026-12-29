package app.freefall.phone;

import android.content.Context;
import android.graphics.*;
import android.view.*;

/** One picture, or two on top of each other (back and ink). Zooms if asked to, else keeps the picture's ratio. */
final class ZoomView extends View {
    private final boolean zoomable;
    private Bitmap back, ink;
    private final Paint paint = new Paint(Paint.FILTER_BITMAP_FLAG);
    private float zoom = 1, x, y; // x, y: how far the picture's centre is from the view's
    private final ScaleGestureDetector pinch;
    private final GestureDetector gestures;

    ZoomView(Context context, boolean zoomable) {
        super(context);
        this.zoomable = zoomable;
        pinch = new ScaleGestureDetector(context, new ScaleGestureDetector.SimpleOnScaleGestureListener() {
            @Override public boolean onScale(ScaleGestureDetector d) {
                zoomTo(zoom * d.getScaleFactor(), d.getFocusX(), d.getFocusY());
                return true;
            }
        });
        gestures = new GestureDetector(context, new GestureDetector.SimpleOnGestureListener() {
            @Override public boolean onDown(MotionEvent e) { return true; }
            @Override public boolean onScroll(MotionEvent a, MotionEvent b, float dx, float dy) {
                x -= dx;
                y -= dy;
                invalidate();
                return true;
            }
            @Override public boolean onDoubleTap(MotionEvent e) {
                zoomTo(zoom > 1.01f ? 1 : 3, e.getX(), e.getY());
                return true;
            }
        });
    }

    private Bitmap first() { return back != null ? back : ink; }

    void set(Bitmap newBack, Bitmap newInk) {
        if (newBack == back && newInk == ink) return;
        Bitmap old = first();
        back = newBack;
        ink = newInk;
        Bitmap now = first();
        if (old == null || now == null || old.getWidth() != now.getWidth() || old.getHeight() != now.getHeight()) {
            zoom = 1;
            x = y = 0;
            requestLayout();
        }
        invalidate();
    }

    private void zoomTo(float to, float fx, float fy) {
        to = Math.max(1, Math.min(to, 12));
        float k = to / zoom, cx = getWidth() / 2f, cy = getHeight() / 2f;
        x = fx - cx - (fx - cx - x) * k;
        y = fy - cy - (fy - cy - y) * k;
        zoom = to;
        invalidate();
    }

    @Override public boolean onTouchEvent(MotionEvent e) {
        if (!zoomable) return super.onTouchEvent(e);
        pinch.onTouchEvent(e);
        gestures.onTouchEvent(e);
        return true;
    }

    @Override protected void onMeasure(int widthSpec, int heightSpec) {
        if (zoomable) {
            super.onMeasure(widthSpec, heightSpec);
            return;
        }
        Bitmap p = first();
        int width = MeasureSpec.getSize(widthSpec);
        int height = p == null ? width * 10 / 16 : (int) ((long) width * p.getHeight() / p.getWidth());
        int most = getResources().getDisplayMetrics().heightPixels * 2 / 5;
        if (MeasureSpec.getMode(heightSpec) != MeasureSpec.UNSPECIFIED) most = Math.min(most, MeasureSpec.getSize(heightSpec));
        setMeasuredDimension(width, Math.min(height, most));
    }

    @Override protected void onDraw(Canvas canvas) {
        Bitmap p = first();
        if (p == null) return;
        float fit = Math.min((float) getWidth() / p.getWidth(), (float) getHeight() / p.getHeight()) * zoom;
        float w = p.getWidth() * fit, h = p.getHeight() * fit;
        float maxX = Math.max(0, (w - getWidth()) / 2), maxY = Math.max(0, (h - getHeight()) / 2);
        x = Math.max(-maxX, Math.min(x, maxX));
        y = Math.max(-maxY, Math.min(y, maxY));
        float left = (getWidth() - w) / 2 + x, top = (getHeight() - h) / 2 + y;
        RectF to = new RectF(left, top, left + w, top + h);
        if (back != null) canvas.drawBitmap(back, null, to, paint);
        if (ink != null) canvas.drawBitmap(ink, null, to, paint);
    }
}
