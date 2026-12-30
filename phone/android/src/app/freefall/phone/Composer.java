package app.freefall.phone;

import android.app.Activity;
import android.content.ClipData;
import android.content.Intent;
import android.net.Uri;
import android.provider.MediaStore;
import android.text.Editable;
import android.text.InputType;
import android.text.TextWatcher;
import android.view.*;
import android.view.inputmethod.EditorInfo;
import android.widget.*;

import java.util.ArrayList;
import java.util.List;

import static app.freefall.phone.Ui.*;

/** The chosen pictures, and under them the text field with its buttons. */
final class Composer extends LinearLayout {
    static final int PICK = 3;

    final EditText input;
    final ImageButton send;
    private final Activity activity;
    private final Session session;
    private final ImageButton attach;
    private final LinearLayout row, strip;
    private final View pictures;
    private Session.Draft draft = new Session.Draft();
    private List<Object> shown = List.of();

    Composer(Activity activity, Session session, int hint, Runnable submit, Runnable edited) {
        super(activity);
        this.activity = activity;
        this.session = session;
        setOrientation(VERTICAL);
        strip = box(activity, HORIZONTAL);
        strip.setPadding(dp(activity, 8), 0, dp(activity, 8), 0);
        HorizontalScrollView scroll = new HorizontalScrollView(activity);
        scroll.addView(strip);
        addView(pictures = scroll);
        row = box(activity, HORIZONTAL);
        row.setGravity(Gravity.BOTTOM);
        row.setPadding(0, dp(activity, 8), dp(activity, 8), dp(activity, 8));
        attach = add(R.drawable.ic_attach, R.string.add_picture, v -> pick());
        input = field(activity, hint, InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_CAP_SENTENCES);
        input.setHorizontallyScrolling(false);
        input.setMaxLines(4);
        input.setImeOptions(EditorInfo.IME_ACTION_SEND);
        input.setOnEditorActionListener((v, action, event) -> {
            submit.run();
            return true;
        });
        input.addTextChangedListener(new TextWatcher() {
            @Override public void beforeTextChanged(CharSequence s, int start, int count, int after) {}
            @Override public void onTextChanged(CharSequence s, int start, int before, int count) {}
            @Override public void afterTextChanged(Editable s) {
                if (s.toString().equals(draft.text)) return;
                draft.text = s.toString();
                edited.run();
            }
        });
        LayoutParams wide = lp(0, WRAP, 1);
        wide.leftMargin = dp(activity, 8);
        row.addView(input, wide);
        send = add(R.drawable.ic_send, R.string.send, v -> submit.run());
        addView(row);
    }

    /** A round button at the end of the row, as high as the field. */
    ImageButton add(int drawable, int label, View.OnClickListener click) {
        ImageButton b = icon(activity, drawable, label, click);
        b.setBackgroundResource(R.drawable.circle);
        LayoutParams p = lp(dp(activity, 48), dp(activity, 48), 0);
        p.leftMargin = dp(activity, 8);
        // before the send button, if that is there already
        row.addView(b, send == null ? row.getChildCount() : row.indexOfChild(send), p);
        return b;
    }

    void bind(Session.Draft d) { draft = d; }

    boolean blank() { return draft.text.isBlank() && draft.pictures.isEmpty(); }

    /** stops: the send button stops the task instead. */
    void update(boolean up, boolean stops) {
        if (!input.getText().toString().equals(draft.text)) {
            input.setText(draft.text);
            input.setSelection(input.length());
        }
        thumbs();
        boolean can = up && (stops || !blank() && draft.loading == 0);
        send.setImageResource(stops ? R.drawable.ic_stop : R.drawable.ic_send);
        send.setContentDescription(activity.getString(stops ? R.string.stop : R.string.send));
        send.setTooltipText(send.getContentDescription());
        send.setEnabled(can);
        send.setImageAlpha(can ? 255 : 100);
        attach.setEnabled(draft.pictures.size() + draft.loading < Session.PICTURES);
        attach.setImageAlpha(attach.isEnabled() ? 255 : 100);
    }

    private void thumbs() {
        List<Object> now = new ArrayList<>(draft.pictures);
        if (draft.loading > 0) now.add(draft.loading);
        show(pictures, !now.isEmpty());
        if (now.equals(shown)) return;
        shown = now;
        strip.removeAllViews();
        for (Session.Picture p : draft.pictures) {
            int n = strip.getChildCount() + 1;
            FrameLayout one = new FrameLayout(activity);
            ImageView picture = new ImageView(activity);
            picture.setImageBitmap(p.thumb);
            picture.setScaleType(ImageView.ScaleType.CENTER_CROP);
            picture.setBackgroundResource(R.drawable.bubble);
            picture.setClipToOutline(true);
            one.addView(picture, new FrameLayout.LayoutParams(dp(activity, 80), dp(activity, 80), Gravity.BOTTOM | Gravity.START));
            ImageButton remove = icon(activity, R.drawable.ic_close, R.string.add_picture, v -> {
                draft.pictures.remove(p);
                session.changed();
            });
            remove.setContentDescription(activity.getString(R.string.remove_picture, n));
            remove.setTooltipText(remove.getContentDescription());
            one.addView(remove, new FrameLayout.LayoutParams(dp(activity, 48), dp(activity, 48), Gravity.TOP | Gravity.END));
            strip.addView(one, lp(dp(activity, 100), dp(activity, 100), 0));
        }
        if (draft.loading > 0) {
            TextView t = text(activity, 13, R.color.secondary);
            t.setText(R.string.adding_picture);
            strip.addView(t);
        }
    }

    /** Android's own picker: it hands over only what is chosen, so it needs no permission. */
    private void pick() {
        Intent i = new Intent(MediaStore.ACTION_PICK_IMAGES).setType("image/*");
        int room = Session.PICTURES - draft.pictures.size() - draft.loading;
        if (room > 1) i.putExtra(MediaStore.EXTRA_PICK_IMAGES_MAX, room);
        activity.startActivityForResult(i, PICK);
    }

    void picked(Intent data) {
        if (data == null) return;
        List<Uri> uris = new ArrayList<>();
        ClipData clip = data.getClipData();
        if (clip != null)
            for (int i = 0; i < clip.getItemCount(); i++) uris.add(clip.getItemAt(i).getUri());
        else if (data.getData() != null) uris.add(data.getData());
        session.attach(draft, uris);
    }
}
