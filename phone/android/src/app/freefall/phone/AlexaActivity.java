package app.freefall.phone;

import android.app.Activity;
import android.content.SharedPreferences;
import android.graphics.Bitmap;
import android.net.Uri;
import android.os.Bundle;
import android.view.*;
import android.webkit.*;
import android.widget.*;
import android.window.OnBackInvokedCallback;
import android.window.OnBackInvokedDispatcher;

import java.io.IOException;
import java.util.List;
import java.util.Map;

import static app.freefall.phone.Ui.*;

/** Signing in to Amazon on Amazon's own page, and choosing the Echo that carries out orders. */
public class AlexaActivity extends Activity {
    private Alexa alexa;
    private SharedPreferences prefs;
    private TextView message;
    private Button retry, out;
    private LinearLayout list;
    private ScrollView scroll;
    private LinearLayout root;
    private WebView web;
    private Runnable again;
    private volatile boolean signedOut; // a request still under way must not write the login back
    private boolean backing;

    private final OnBackInvokedCallback back = () -> {
        if (web != null) web.goBack();
    };

    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        prefs = getSharedPreferences("alexa", MODE_PRIVATE);
        alexa = new Alexa(prefs.getString("login", null), login -> {
            if (!signedOut) prefs.edit().putString("login", login).apply();
        });
        root = box(this, LinearLayout.VERTICAL);
        LinearLayout bar = box(this, LinearLayout.HORIZONTAL);
        bar.setGravity(Gravity.CENTER_VERTICAL);
        bar.setPadding(dp(this, 8), dp(this, 4), dp(this, 8), dp(this, 4));
        bar.addView(icon(this, R.drawable.ic_back, R.string.back, v -> finish()), lp(dp(this, 48), dp(this, 48), 0));
        TextView title = oneLine(text(this, 16, R.color.text));
        title.setText(R.string.alexa_title);
        title.setAccessibilityHeading(true);
        bar.addView(title, lp(0, WRAP, 1));
        root.addView(bar);
        root.addView(divider(this));
        TextView note = text(this, 14, R.color.secondary);
        note.setText(R.string.alexa_note);
        note.setPadding(dp(this, 16), dp(this, 8), dp(this, 16), dp(this, 8));
        root.addView(note);
        message = text(this, 16, R.color.text);
        message.setPadding(dp(this, 16), dp(this, 8), dp(this, 16), dp(this, 8));
        message.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        root.addView(message);
        retry = button(this, R.string.try_again, v -> again.run());
        root.addView(retry, at(WRAP));
        list = box(this, LinearLayout.VERTICAL);
        scroll = new ScrollView(this);
        scroll.addView(list);
        root.addView(scroll, lp(FILL, 0, 1));
        out = button(this, R.string.alexa_sign_out, v -> signOut());
        root.addView(out, at(FILL));
        insets(root);
        setContentView(root);
        show(retry, false);
        if (alexa.signedIn()) echos();
        else signIn();
    }

    private LinearLayout.LayoutParams at(int width) {
        LinearLayout.LayoutParams p = lp(width, WRAP, 0);
        p.setMargins(dp(this, 16), dp(this, 4), dp(this, 16), dp(this, 4));
        return p;
    }

    private void say(CharSequence s) {
        set(message, s);
        show(message, s.length() > 0);
    }

    private void failed(CharSequence why, Runnable next) {
        say(why);
        again = next;
        show(retry, true);
    }

    private void signIn() {
        closePage();
        show(retry, false);
        show(out, false);
        show(scroll, false);
        say("");
        String serial = Alexa.serial(), verifier = Alexa.verifier();
        Map<String, String> first = Alexa.startCookies();
        web = new WebView(this);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        web.setWebViewClient(new WebViewClient() {
            private boolean done;

            /** Whether the page may load it: only Amazon. The landing page carries the code and is not loaded either. */
            private boolean go(WebView view, Uri u) {
                if (done || !"https".equals(u.getScheme()) || !Alexa.amazon(u.getHost())) return false;
                if (!"www.amazon.com".equals(u.getHost()) || !"/ap/maplanding".equals(u.getPath())) return true;
                String code = u.getQueryParameter("openid.oa2.authorization_code");
                if (code == null) return true;
                done = true;
                view.stopLoading();
                // not from inside the page's own callback: it destroys the page
                view.post(() -> register(serial, verifier, code, first));
                return false;
            }

            @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                return request.isForMainFrame() && !go(view, request.getUrl());
            }

            @Override public void onPageStarted(WebView view, String url, Bitmap icon) {
                if (!go(view, Uri.parse(url))) view.stopLoading();
            }

            @Override public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (!done && request.isForMainFrame() && view == web) {
                    closePage();
                    failed(getString(R.string.alexa_unreachable), AlexaActivity.this::signIn);
                }
            }

            @Override public void doUpdateVisitedHistory(WebView view, String url, boolean reload) { backing(view.canGoBack()); }
        });
        root.addView(web, lp(FILL, 0, 1));
        WebView page = web;
        CookieManager cookies = CookieManager.getInstance();
        cookies.removeAllCookies(gone -> {
            if (page != web) return;
            first.forEach((k, v) -> cookies.setCookie("https://www.amazon.com", k + "=" + v + "; Domain=.amazon.com; Path=/; Secure"));
            page.loadUrl(Alexa.signInUrl(serial, verifier));
        });
    }

    private void backing(boolean on) {
        if (on == backing) return;
        backing = on;
        if (on) getOnBackInvokedDispatcher().registerOnBackInvokedCallback(OnBackInvokedDispatcher.PRIORITY_DEFAULT, back);
        else getOnBackInvokedDispatcher().unregisterOnBackInvokedCallback(back);
    }

    /** The page and everything it stored, Amazon's cookies first of all. */
    private void closePage() {
        if (web == null) return;
        backing(false);
        root.removeView(web);
        web.clearCache(true);
        web.destroy();
        web = null;
        CookieManager.getInstance().removeAllCookies(null);
        CookieManager.getInstance().flush();
        WebStorage.getInstance().deleteAllData();
    }

    private void register(String serial, String verifier, String code, Map<String, String> first) {
        if (isDestroyed()) return;
        closePage();
        say(getString(R.string.alexa_joining));
        new Thread(() -> {
            String error = null;
            try {
                alexa.register(serial, verifier, code, first);
            } catch (IOException e) {
                error = e.getMessage();
            }
            String why = error;
            runOnUiThread(() -> {
                if (isDestroyed()) return;
                if (why == null) echos();
                else failed(why, this::signIn);
            });
        }).start();
    }

    private void echos() {
        show(retry, false);
        show(out, true);
        show(scroll, true);
        list.removeAllViews();
        say(getString(R.string.alexa_loading));
        new Thread(() -> {
            List<Alexa.Echo> found = null;
            String error = null;
            try {
                found = alexa.echos().stream().filter(Alexa.Echo::online).toList();
            } catch (IOException e) {
                error = e.getMessage();
            }
            List<Alexa.Echo> echos = found;
            String why = error;
            runOnUiThread(() -> {
                if (!isDestroyed() && !signedOut) listed(echos, why);
            });
        }).start();
    }

    private void listed(List<Alexa.Echo> echos, String error) {
        if (error != null || echos.isEmpty()) {
            failed(error != null ? error : getString(R.string.alexa_none), this::echos);
            return;
        }
        String chosen = alexa.echoName();
        say(chosen.isEmpty() ? getString(R.string.alexa_choose) : getString(R.string.alexa_chosen, chosen));
        for (Alexa.Echo echo : echos) {
            Button b = button(this, R.string.alexa_title, v -> {
                alexa.choose(echo);
                setResult(RESULT_OK);
                finish();
            });
            b.setText(echo.name());
            list.addView(b, at(FILL));
        }
    }

    private void signOut() {
        signedOut = true;
        prefs.edit().remove("login").apply();
        Toast.makeText(this, R.string.alexa_signed_out, Toast.LENGTH_LONG).show();
        setResult(RESULT_CANCELED);
        finish();
    }

    @Override protected void onDestroy() {
        closePage();
        super.onDestroy();
    }
}
