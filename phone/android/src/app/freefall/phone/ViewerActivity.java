package app.freefall.phone;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.Intent;
import android.content.res.Configuration;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.graphics.ImageDecoder;
import android.graphics.Typeface;
import android.graphics.pdf.PdfRenderer;
import android.net.Uri;
import android.os.Bundle;
import android.os.ParcelFileDescriptor;
import android.text.format.Formatter;
import android.view.*;
import android.webkit.*;
import android.widget.*;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

import static app.freefall.phone.Ui.*;

/** A received file, or the stage with live updates. */
public class ViewerActivity extends Activity {
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private Session session;
    private ZoomView live;
    private FrameLayout content;
    private LinearLayout root, bar;
    private ImageButton leave;
    private File file;
    private String mime;
    private PdfRenderer pdf; // used on the worker only
    private boolean monospace;

    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        session = Session.get(this);
        root = box(this, LinearLayout.VERTICAL);
        bar = box(this, LinearLayout.HORIZONTAL);
        bar.setGravity(Gravity.CENTER_VERTICAL);
        bar.setPadding(dp(this, 8), dp(this, 4), dp(this, 8), dp(this, 4));
        content = new FrameLayout(this);
        root.addView(bar);
        root.addView(content, lp(FILL, 0, 1));
        insets(root);
        setContentView(root);

        bar.addView(icon(this, R.drawable.ic_back, R.string.back, v -> finish()), lp(dp(this, 48), dp(this, 48), 0));
        TextView title = oneLine(text(this, 16, R.color.text));
        bar.addView(title, lp(0, WRAP, 1));

        if (getIntent().getBooleanExtra("stage", false)) {
            title.setText(session.liveOn ? R.string.live : R.string.stage);
            live = new ZoomView(this, true);
            live.setContentDescription(title.getText());
            live.setKeepScreenOn(true);
            content.addView(live);
            leave = icon(this, R.drawable.ic_back, R.string.back, v -> finish());
            FrameLayout.LayoutParams corner = new FrameLayout.LayoutParams(dp(this, 48), dp(this, 48), Gravity.TOP | Gravity.START);
            corner.setMargins(dp(this, 16), dp(this, 16), 0, 0);
            content.addView(leave, corner);
            orient(getResources().getConfiguration());
            return;
        }
        String path = getIntent().getStringExtra("path");
        mime = getIntent().getStringExtra("mime");
        if (path == null || mime == null || !(file = new File(path)).isFile()) {
            finish(); // the cache was emptied by a new start of the app
            return;
        }
        title.setText(file.getName());
        if (mime.equals("text/plain")) {
            Button mono = button(this, R.string.monospace, null);
            bar.addView(mono);
            plain(mono);
        } else if (mime.equals("text/html")) html();
        else if (mime.equals("application/pdf")) pdf();
        else if (mime.startsWith("image/")) image();
        else other();
        action(R.drawable.ic_save, R.string.save, this::save);
        action(R.drawable.ic_share, R.string.share, this::share);
    }

    /** Landscape is low: the laptop's screen gets all of it, and the way back lies in the free strip beside the picture. */
    private void orient(Configuration c) {
        boolean wide = c.orientation == Configuration.ORIENTATION_LANDSCAPE;
        if (!wide && getIntent().getBooleanExtra("turned", false)) { // it came with the turn, and goes with it
            finish();
            return;
        }
        show(bar, !wide);
        show(leave, wide);
        root.setBackgroundColor(wide ? Color.BLACK : Color.TRANSPARENT);
        WindowInsetsController bars = getWindow().getInsetsController();
        bars.setSystemBarsBehavior(WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
        if (wide) {
            bars.hide(WindowInsets.Type.systemBars());
            root.setOnApplyWindowInsetsListener((v, in) -> WindowInsets.CONSUMED);
            root.setPadding(0, 0, 0, 0);
        } else {
            bars.show(WindowInsets.Type.systemBars());
            insets(root);
        }
        root.requestApplyInsets();
    }

    @Override public void onConfigurationChanged(Configuration c) {
        super.onConfigurationChanged(c);
        if (live != null) orient(c);
    }

    private void action(int drawable, int label, Runnable run) {
        LinearLayout.LayoutParams p = lp(dp(this, 48), dp(this, 48), 0);
        p.leftMargin = dp(this, 8);
        bar.addView(icon(this, drawable, label, v -> run.run()), p);
    }

    @Override protected void onStart() {
        super.onStart();
        session.started();
        if (live != null) {
            session.stageWatchers.add(showStage);
            stageChanged();
        }
    }

    private final Runnable showStage = this::stageChanged;

    private void stageChanged() {
        boolean comes = session.liveOn && session.connected && !session.locked; // back in front, the next picture is on its way
        if (session.back() == null && session.ink == null && !comes) finish();
        else live.set(session.back(), session.ink);
    }

    @Override protected void onStop() {
        session.stageWatchers.remove(showStage);
        session.stopped(isChangingConfigurations());
        super.onStop();
    }

    @Override protected void onDestroy() {
        worker.execute(() -> {
            if (pdf != null) pdf.close();
            pdf = null;
        });
        worker.shutdown();
        super.onDestroy();
    }

    private void image() {
        ZoomView v = new ZoomView(this, true);
        v.setContentDescription(file.getName());
        content.addView(v);
        worker.execute(() -> {
            Bitmap b = Session.decode(ImageDecoder.createSource(file), 4096);
            runOnUiThread(() -> {
                if (b != null) v.set(b, null);
                else broken();
            });
        });
    }

    private void broken() {
        if (isDestroyed()) return;
        content.removeAllViews();
        other();
        Toast.makeText(this, R.string.cannot_show, Toast.LENGTH_LONG).show();
    }

    private void other() {
        LinearLayout l = box(this, LinearLayout.VERTICAL);
        l.setPadding(dp(this, 16), dp(this, 16), dp(this, 16), dp(this, 16));
        TextView info = text(this, 16, R.color.text);
        info.setText(file.getName() + "\n" + Formatter.formatFileSize(this, file.length()) + "\n" + mime);
        l.addView(info);
        l.addView(button(this, R.string.save, v -> save()), lp(FILL, WRAP, 0));
        LinearLayout.LayoutParams p = lp(FILL, WRAP, 0);
        p.topMargin = dp(this, 8);
        l.addView(button(this, R.string.share, v -> share()), p);
        ScrollView s = new ScrollView(this);
        s.addView(l);
        content.addView(s);
    }

    /** A list of blocks, so that only what is on screen is laid out. */
    private void plain(Button mono) {
        List<String> blocks = new ArrayList<>();
        ListView list = new ListView(this);
        list.setDivider(null);
        content.addView(list);
        BaseAdapter adapter = new BaseAdapter() {
            @Override public int getCount() { return blocks.size(); }
            @Override public Object getItem(int i) { return blocks.get(i); }
            @Override public long getItemId(int i) { return i; }
            @Override public View getView(int i, View old, ViewGroup parent) {
                TextView t = (TextView) old;
                if (t == null) {
                    t = text(ViewerActivity.this, 14, R.color.text);
                    t.setPadding(dp(ViewerActivity.this, 12), 0, dp(ViewerActivity.this, 12), 0);
                }
                t.setTextIsSelectable(false); // a reused view loses its selection handling otherwise
                t.setTypeface(monospace ? Typeface.MONOSPACE : Typeface.DEFAULT);
                t.setText(blocks.get(i));
                t.setTextIsSelectable(true);
                return t;
            }
        };
        mono.setOnClickListener(v -> {
            monospace = !monospace;
            mono.setActivated(monospace);
            mono.setSelected(monospace);
            adapter.notifyDataSetChanged();
        });
        worker.execute(() -> {
            try {
                List<String> read = split(new String(Files.readAllBytes(file.toPath()), StandardCharsets.UTF_8));
                runOnUiThread(() -> {
                    blocks.addAll(read);
                    list.setAdapter(adapter);
                });
            } catch (IOException | OutOfMemoryError e) {
                runOnUiThread(this::broken);
            }
        });
    }

    // shortcut: a selection cannot cross a block of up to 4000 characters; needs a custom text view to lift that
    private static List<String> split(String s) {
        List<String> out = new ArrayList<>();
        for (int start = 0; start < s.length(); ) {
            int end = Math.min(s.length(), start + 4000);
            if (end < s.length()) {
                int newline = s.lastIndexOf('\n', end - 1);
                if (newline >= start) end = newline + 1;
                else if (Character.isHighSurrogate(s.charAt(end - 1))) end--;
            }
            out.add(s.substring(start, s.charAt(end - 1) == '\n' ? end - 1 : end));
            start = end;
        }
        return out;
    }

    private String css(int color) { return String.format("#%06x", getColor(color) & 0xffffff); }

    private void html() {
        WebView web;
        try {
            web = new WebView(this);
        } catch (RuntimeException e) { // no WebView, or it is being updated
            broken();
            return;
        }
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(false);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setBlockNetworkLoads(true);
        s.setBuiltInZoomControls(true);
        s.setDisplayZoomControls(false);
        web.setBackgroundColor(getColor(R.color.background));
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest request) {
                Uri url = request.getUrl();
                String scheme = String.valueOf(url.getScheme());
                if (request.hasGesture() && scheme.matches("https?|mailto") && !"freefall.invalid".equals(url.getHost())) {
                    try {
                        startActivity(new Intent(Intent.ACTION_VIEW, url));
                    } catch (ActivityNotFoundException ignored) {
                        // no browser
                    }
                }
                return true;
            }

            @Override public boolean onRenderProcessGone(WebView v, RenderProcessGoneDetail detail) {
                finish();
                return true;
            }
        });
        content.addView(web);
        String style = "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><style>"
                + "html,body{background:" + css(R.color.background) + "!important;overflow-wrap:break-word}"
                + "*{color:" + css(R.color.text) + "!important;background-color:transparent!important;"
                + "border-color:" + css(R.color.border) + "!important}"
                + "a,a *{color:" + css(R.color.accent_text) + "!important}img{max-width:100%;height:auto}</style>";
        worker.execute(() -> {
            try {
                String page = new String(Files.readAllBytes(file.toPath()), StandardCharsets.UTF_8) + style;
                runOnUiThread(() -> {
                    // an https base, because data: pages have a size limit
                    if (!isDestroyed()) web.loadDataWithBaseURL("https://freefall.invalid/", page, "text/html", "utf-8", null);
                });
            } catch (IOException | OutOfMemoryError e) {
                runOnUiThread(this::broken);
            }
        });
    }

    private void pdf() {
        ListView list = new ListView(this);
        list.setDividerHeight(dp(this, 8));
        content.addView(list);
        int width = Math.min(getResources().getDisplayMetrics().widthPixels, 2048);
        worker.execute(() -> {
            try {
                ParcelFileDescriptor f = ParcelFileDescriptor.open(file, ParcelFileDescriptor.MODE_READ_ONLY);
                try {
                    pdf = new PdfRenderer(f);
                } catch (IOException | RuntimeException e) {
                    f.close();
                    throw e;
                }
                int pages = pdf.getPageCount();
                runOnUiThread(() -> {
                    if (!isDestroyed()) list.setAdapter(pages(pages, width));
                });
            } catch (IOException | RuntimeException e) {
                runOnUiThread(this::broken);
            }
        });
    }

    private BaseAdapter pages(int count, int width) {
        return new BaseAdapter() {
            @Override public int getCount() { return count; }
            @Override public Object getItem(int i) { return i; }
            @Override public long getItemId(int i) { return i; }
            @Override public View getView(int i, View old, ViewGroup parent) {
                ImageView v = (ImageView) old;
                if (v == null) {
                    v = new ImageView(ViewerActivity.this);
                    v.setAdjustViewBounds(true);
                    v.setMinimumHeight(width);
                }
                ImageView page = v;
                page.setImageBitmap(null);
                page.setTag(i);
                page.setContentDescription(getString(R.string.page, i + 1, count));
                worker.execute(() -> {
                    if (pdf == null || !Integer.valueOf(i).equals(page.getTag())) return;
                    try (PdfRenderer.Page p = pdf.openPage(i)) {
                        int height = (int) Math.max(1, Math.min(4096, (long) width * p.getHeight() / Math.max(1, p.getWidth())));
                        Bitmap b = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888);
                        b.eraseColor(Color.WHITE);
                        p.render(b, null, null, PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY);
                        runOnUiThread(() -> {
                            if (Integer.valueOf(i).equals(page.getTag())) page.setImageBitmap(b);
                        });
                    } catch (RuntimeException | OutOfMemoryError ignored) {
                        // a damaged page stays empty
                    }
                });
                return page;
            }
        };
    }

    private void save() {
        Intent i = new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                .setType(mime).putExtra(Intent.EXTRA_TITLE, file.getName());
        try {
            startActivityForResult(i, 1);
        } catch (ActivityNotFoundException e) {
            Toast.makeText(this, R.string.not_saved, Toast.LENGTH_LONG).show();
        }
    }

    @Override protected void onActivityResult(int request, int result, Intent data) {
        if (result != RESULT_OK || data == null || data.getData() == null || file == null) return;
        Uri to = data.getData();
        File from = file;
        android.content.Context app = getApplicationContext();
        new Thread(() -> {
            int message = R.string.saved;
            try (OutputStream out = app.getContentResolver().openOutputStream(to, "wt")) {
                Files.copy(from.toPath(), out);
            } catch (IOException | RuntimeException e) {
                message = R.string.not_saved;
            }
            int shown = message;
            new android.os.Handler(app.getMainLooper()).post(() -> Toast.makeText(app, shown, Toast.LENGTH_LONG).show());
        }).start();
    }

    private void share() {
        Uri uri = Shared.uri(file, mime);
        Intent send = new Intent(Intent.ACTION_SEND).setType(mime).putExtra(Intent.EXTRA_STREAM, uri)
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
        send.setClipData(ClipData.newRawUri(file.getName(), uri));
        startActivity(Intent.createChooser(send, null));
    }
}
