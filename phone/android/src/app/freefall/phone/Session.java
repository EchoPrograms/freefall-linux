package app.freefall.phone;

import android.content.Context;
import android.content.SharedPreferences;
import android.graphics.Bitmap;
import android.graphics.ImageDecoder;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;

import java.io.*;
import java.net.UnknownHostException;
import java.nio.ByteBuffer;
import java.nio.file.Files;
import java.util.*;
import java.util.concurrent.atomic.AtomicInteger;

/**
 * Everything that outlives an activity: the connection, the conversation, the stage.
 * All fields belong to the main thread.
 */
final class Session implements Link.Listener {
    static final class Item {
        static final int USER = 0, ANSWER = 1, ERROR = 2, FILE = 3, SNAPSHOT = 4;
        final int type;
        String text = "", mime = "";
        boolean done;
        File file;
        Bitmap thumb;
        int version;

        Item(int type) { this.type = type; }
    }

    private static Session instance;

    static Session get(Context c) {
        if (instance == null) instance = new Session(c.getApplicationContext());
        return instance;
    }

    private final Context context;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final SharedPreferences prefs; // private to the app and not backed up
    final Sound sound;
    private final File received;
    private final AtomicInteger fileCount = new AtomicInteger();
    /** The visible screen, told after every change. */
    Runnable ui;
    final Set<Runnable> stageWatchers = new LinkedHashSet<>();
    private volatile Link link;
    private int started;

    boolean connected, pairing, denied, barUp = true, locked, busy, barMic;
    String notice = "", challenge = "", name = "", status = "", model = "", line = "", askId, askText = "";
    boolean answered;
    boolean standby; // the microphone is on, but only the name counts
    boolean atLaptop; // the user talks or types there
    private boolean micLost;
    final List<Item> items = new ArrayList<>();
    private static final int PAUSE = 5000; // ms. What is said sooner than that belongs to the same message
    private Item openHeard, openAnswer, spoken;
    private String before = ""; // what the message says already, while the next piece comes in
    private long spokenAt;
    private String typed;
    Item toOpen;
    boolean liveOn; // wanted; pictures come only while a screen is visible
    private Bitmap back, live;
    Bitmap ink;
    private String pendingCode, pendingKey;
    private boolean codeSent;

    private Session(Context context) {
        this.context = context;
        prefs = context.getSharedPreferences("freefall", Context.MODE_PRIVATE);
        received = new File(context.getCacheDir(), "rx");
        delete(received);
        sound = new Sound(context, () -> main.post(this::changed));
    }

    private static void delete(File f) {
        File[] all = f.listFiles();
        if (all != null) for (File c : all) delete(c);
        f.delete();
    }

    void changed() {
        if (ui != null) ui.run();
        background(false);
    }

    private void background(boolean alert) {
        if (connected && visible() && Background.running == null) Background.start(context);
        if (Background.running != null) Background.running.update(alert);
    }

    boolean visible() { return started > 0; }
    boolean alive() { return link != null; }
    boolean hears() { return openHeard != null; }
    boolean halts() { return busy || sound.speaking; }

    String host() { return prefs.getString("host", ""); }
    private String token() { return prefs.getString("token", null); }
    boolean paired() { return token() != null && prefs.getBoolean("wanted", false); }
    int speechSpeed() { return prefs.getInt("speechSpeed", 100); }

    void setSpeechSpeed(int percent) {
        prefs.edit().putInt("speechSpeed", percent).apply();
        if (connected) sendSound();
    }

    private void sendSound() {
        send(Json.of("op", "sound", "on", soundOn(), "speechSpeed", speechSpeed()));
    }

    boolean soundOn() { return prefs.getBoolean("sound", true); }
    boolean connecting() { return link != null && !connected; }

    void started() {
        main.removeCallbacks(idle);
        if (started++ > 0) return;
        if (link == null && paired()) connect();
        else askLive();
        background(false);
    }

    void stopped(boolean changingConfiguration) {
        if (--started > 0 || changingConfiguration) return;
        if (liveOn) send(Json.of("op", "live", "on", false));
        live = null; // it would be an old one on the way back
        if (Background.running == null) {
            micOff();
            main.postDelayed(idle, 30000);
        } else if (!connected) giveUpLater();
        background(!atLaptop);
    }

    private final Runnable idle = () -> {
        drop(false);
        micLost = false;
        changed();
    };

    /** Trying for hours to reach a laptop that sleeps would only empty the battery. */
    private void giveUpLater() { if (!main.hasCallbacks(idle)) main.postDelayed(idle, 600000); }

    /** "name" or "name:port". */
    void connectTo(String address) {
        address = address.trim();
        if (address.isEmpty()) return;
        if (!address.equals(host())) prefs.edit().remove("token").apply();
        prefs.edit().putString("host", address).putBoolean("wanted", true).apply();
        drop(true);
        micLost = pairing = denied = codeSent = false;
        connect();
        changed();
    }

    private void connect() {
        String host = host();
        int port = 47615, colon = host.indexOf(':');
        if (colon > 0 && colon == host.lastIndexOf(':')) {
            try {
                port = Integer.parseInt(host.substring(colon + 1));
            } catch (NumberFormatException e) {
                port = -1;
            }
            host = host.substring(0, colon);
        }
        if (port < 1 || port > 65535) {
            notice = context.getString(R.string.bad_port);
            return;
        }
        notice = "";
        link = new Link(host, port, token() != null, this::hello, this);
        link.start();
    }

    /** Called on the link thread. */
    private Map<String, Object> hello() {
        Map<String, Object> m = Json.of("op", "hello", "version", 1, "device", Build.MANUFACTURER + " " + Build.MODEL);
        String token = token();
        synchronized (this) {
            if (token != null) m.put("token", token);
            else if (pendingCode != null) {
                m.put("code", pendingCode);
                m.put("key", pendingKey);
                pendingCode = null;
            }
        }
        return m;
    }

    void sendCode(String code, String key) {
        synchronized (this) {
            pendingCode = code;
            pendingKey = key;
        }
        notice = "";
        denied = false;
        codeSent = true;
        // the laptop may have closed the first connection while the user typed
        if (link == null || !link.sendHello(hello())) {
            synchronized (this) {
                pendingCode = code;
                pendingKey = key;
            }
            drop(false);
            connect();
        }
        changed();
    }

    private void drop(boolean bye) {
        if (link != null) link.close(bye);
        link = null;
        lost();
    }

    private void lost() {
        micLost |= sound.recording();
        micOff();
        sound.hush();
        connected = busy = barMic = standby = atLaptop = false;
        barUp = true;
        askId = null;
        openHeard = openAnswer = null;
        status = line = "";
        back = ink = live = null;
        stageChanged();
    }

    /** The task and the speech. */
    void halt() {
        send(Json.of("op", "stop"));
        sound.hush();
    }

    /** The user leaves on purpose. */
    void disconnect(boolean forgetLaptop) {
        drop(true);
        liveOn = micLost = false;
        pairing = denied = codeSent = false;
        notice = "";
        prefs.edit().putBoolean("wanted", false).apply();
        if (forgetLaptop) {
            prefs.edit().remove("token").remove("host").apply();
            Keys.delete();
            items.clear();
        }
        changed();
    }

    void forget(String why) {
        disconnect(false);
        prefs.edit().remove("token").apply();
        Keys.delete();
        notice = why;
        changed();
    }

    void send(Map<String, Object> m) { if (link != null) link.send(m); }

    boolean micOn(Runnable failed) {
        if (link == null || !connected) return false;
        if (visible()) Background.start(context); // the permission may be new
        send(Json.of("op", "mic", "on", true, "speechSpeed", speechSpeed()));
        if (!openMic(failed)) {
            send(Json.of("op", "mic", "on", false));
            return false;
        }
        changed();
        return true;
    }

    private boolean openMic(Runnable failed) {
        return sound.startMic(!standby, standby ? new Gate(link::sendAudio)::pass : link::sendAudio, () -> main.post(() -> {
            micOff();
            failed.run();
        }));
    }

    private void micFailed() { error(context.getString(R.string.mic_failed)); }

    /** It was on when the connection broke: on standby nobody would notice that it no longer listens. */
    private void micBack() {
        if (!micLost) return;
        micLost = false;
        if ((visible() || Background.running != null) && !micOn(this::micFailed)) micFailed();
    }

    /** What would be a message from a person. */
    private void message(String text) { if (!visible() && !atLaptop && Background.running != null) Background.running.message(text); }

    void micOff() {
        if (!sound.recording()) return;
        sound.stopMic();
        send(Json.of("op", "mic", "on", false));
        changed();
    }

    void say(String text) {
        send(Json.of("op", "say", "text", text, "speechSpeed", speechSpeed()));
        Item i = add(Item.USER);
        i.text = typed = text;
        i.done = true;
        openHeard = spoken = null;
        changed();
    }

    void answer(boolean yes) {
        if (askId == null) return;
        send(Json.of("op", "answer", "id", askId, "yes", yes));
        answered = true;
        changed();
    }

    void setSound(boolean on) {
        prefs.edit().putBoolean("sound", on).apply();
        if (!on) sound.hush();
        sendSound();
        changed();
    }

    void setLive(boolean on) {
        liveOn = on;
        live = null;
        send(Json.of("op", "live", "on", on));
        stageChanged();
        changed();
    }

    private void askLive() { if (liveOn && started > 0) send(Json.of("op", "live", "on", true)); }

    /** What lies under the drawings. */
    Bitmap back() { return live != null ? live : back; }

    void newConversation() {
        send(Json.of("op", "clear"));
        items.clear();
        openHeard = openAnswer = spoken = null;
        changed();
    }

    private Item add(int type) {
        Item i = new Item(type);
        items.add(i);
        if (items.size() > 300) items.remove(0);
        return i;
    }

    void error(String text) {
        Item i = add(Item.ERROR);
        i.text = text;
        i.done = true;
        changed();
    }

    private void stageChanged() { for (Runnable r : List.copyOf(stageWatchers)) r.run(); }

    // ---- from the link thread ----

    @Override public void json(Link from, Map<String, Object> m) {
        String ev = Json.str(m, "ev");
        if (ev.equals("hush")) sound.hush(); // here, to keep its order with the sound
        main.post(() -> {
            if (from == link) event(ev, m);
        });
    }

    @Override public void audio(Link from, byte[] pcm) {
        if (from == link) sound.play(pcm);
    }

    @Override public void file(Link from, Map<String, Object> header, byte[] data) {
        String kind = Json.str(header, "kind");
        if (kind.equals("stage")) {
            Bitmap picture = decode(ImageDecoder.createSource(ByteBuffer.wrap(data)), 2560);
            boolean isBack = Json.str(header, "part").equals("back");
            if (picture == null) return;
            main.post(() -> {
                if (from != link) return;
                if (isBack) back = picture;
                else ink = picture;
                stageChanged();
                changed();
            });
        } else if (kind.equals("live")) {
            Bitmap picture = decode(ImageDecoder.createSource(ByteBuffer.wrap(data)), 2560);
            main.post(() -> {
                if (from != link) return;
                if (liveOn && started > 0 && !locked && picture != null) {
                    live = picture;
                    stageChanged(); // not changed(): nothing else is new, ten times a second
                }
                send(Json.of("op", "seen"));
            });
        } else if (kind.equals("file") || kind.equals("snapshot")) {
            String fileName = Link.plainName(Json.str(header, "name"));
            String mime = Json.str(header, "mime").toLowerCase(Locale.ROOT);
            if (mime.length() > 100 || !mime.matches("[a-z0-9.+-]+/[a-z0-9.+-]+")) mime = "application/octet-stream";
            if (kind.equals("snapshot") && !fileName.contains(".")) fileName = fileName.replace(':', '.') + ".jpg";
            File target = new File(new File(received, String.valueOf(fileCount.incrementAndGet())), fileName);
            Bitmap thumb = null;
            try {
                target.getParentFile().mkdirs();
                Files.write(target.toPath(), data);
                if (kind.equals("snapshot")) thumb = decode(ImageDecoder.createSource(target), 640);
            } catch (IOException e) {
                main.post(() -> error(context.getString(R.string.no_space)));
                return;
            }
            String type = mime;
            Bitmap small = thumb;
            main.post(() -> {
                if (from != link) return;
                Item i = add(kind.equals("file") ? Item.FILE : Item.SNAPSHOT);
                i.text = target.getName();
                i.mime = type;
                i.file = target;
                i.thumb = small;
                i.done = true;
                if (i.type == Item.FILE) toOpen = i;
                changed();
            });
        }
    }

    /** Never larger than side pixels, so no picture can exhaust the memory. Null if it cannot be read. */
    static Bitmap decode(ImageDecoder.Source source, int side) {
        try {
            return ImageDecoder.decodeBitmap(source, (decoder, info, s) -> {
                int w = info.getSize().getWidth(), h = info.getSize().getHeight();
                float scale = Math.min(1f, (float) side / Math.max(w, h));
                decoder.setTargetSize(Math.max(1, (int) (w * scale)), Math.max(1, (int) (h * scale)));
                decoder.setAllocator(ImageDecoder.ALLOCATOR_SOFTWARE);
            });
        } catch (IOException | RuntimeException | OutOfMemoryError e) {
            return null;
        }
    }

    @Override public void down(Link from, Exception why, boolean willRetry) {
        main.post(() -> {
            if (from != link) return;
            if (!willRetry) link = null;
            lost();
            int what = why instanceof UnknownHostException ? R.string.no_name : R.string.no_connection;
            notice = context.getString(what, host()) + " " + context.getString(R.string.check);
            if (willRetry && !visible() && Background.running != null) giveUpLater();
            changed();
        });
    }

    private void event(String ev, Map<String, Object> m) {
        switch (ev) {
            case "welcome": {
                String token = Json.str(m, "token");
                if (!token.isEmpty()) prefs.edit().putString("token", token).apply();
                prefs.edit().putBoolean("wanted", true).apply(); // a denied code cleared it
                link.retry = token() != null;
                connected = true;
                pairing = denied = codeSent = false;
                notice = "";
                locked = Json.bool(m, "locked");
                challenge = Json.str(m, "challenge");
                sendSound();
                askLive();
                if (Background.running != null) main.removeCallbacks(idle);
                break;
            }
            case "pair":
                pairing = true;
                break;
            case "denied": {
                boolean had = token() != null;
                drop(false);
                // after a refused code the next one is tried, on a new connection
                pairing = codeSent && !Json.bool(m, "forget");
                codeSent = false;
                if (Json.bool(m, "forget")) {
                    prefs.edit().remove("token").apply();
                    Keys.delete();
                    if (had) connect(); // pair again
                }
                if (!had || !Json.bool(m, "forget")) prefs.edit().putBoolean("wanted", false).apply();
                notice = cut(Json.str(m, "reason"), 500);
                denied = link == null; // not when already pairing again
                break;
            }
            case "lock":
                locked = Json.bool(m, "locked");
                if (locked) {
                    live = null;
                    stageChanged();
                }
                challenge = Json.str(m, "challenge");
                break;
            case "error":
                error(cut(Json.str(m, "text"), 500));
                message(cut(Json.str(m, "text"), 500));
                return;
            case "bar":
                barUp = Json.bool(m, "up");
                if (!barUp) {
                    micLost |= sound.recording();
                    micOff();
                    busy = barMic = standby = false;
                    askId = null;
                    openHeard = openAnswer = null;
                    status = line = "";
                    back = ink = null;
                    stageChanged();
                } else sendSound();
                break;
            case "state": {
                boolean took = barMic;
                barMic = Json.bool(m, "mic");
                name = cut(Json.str(m, "name"), 100);
                status = cut(Json.str(m, "status"), 100);
                model = cut(Json.str(m, "model"), 100);
                line = cut(Json.str(m, "line"), 500);
                busy = Json.bool(m, "busy");
                if (took && !barMic) micOff(); // only when it turns false
                atLaptop = Json.bool(m, "here");
                if (atLaptop) micLost = false;
                else micBack();
                boolean rests = barMic && Json.bool(m, "standby");
                if (rests != standby) {
                    standby = rests;
                    if (sound.recording() && !openMic(this::micFailed)) {
                        micOff();
                        micFailed();
                    }
                }
                break;
            }
            case "heard": {
                String text = cut(Json.str(m, "text"), 20000);
                boolean fin = Json.bool(m, "final");
                if (fin && openHeard == null && text.equals(typed)) {
                    typed = null; // the echo of what was typed
                    return;
                }
                if (openHeard == null) {
                    boolean goesOn = spoken != null && SystemClock.elapsedRealtime() - spokenAt < PAUSE;
                    before = goesOn ? spoken.text + " " : "";
                    openHeard = spoken = goesOn ? spoken : add(Item.USER);
                }
                openHeard.text = before + text;
                openHeard.done = fin || !before.isEmpty(); // else it would turn grey again
                openHeard.version++;
                if (fin) {
                    openHeard = null;
                    spokenAt = SystemClock.elapsedRealtime();
                }
                break;
            }
            case "text": {
                if (openAnswer == null) openAnswer = add(Item.ANSWER);
                // shortcut: one TextView per answer, longer answers are cut; page them if that ever matters
                openAnswer.text = cut(Json.str(m, "text"), 100000);
                openAnswer.done = Json.bool(m, "done");
                openAnswer.version++;
                if (openAnswer.done) {
                    message(openAnswer.text);
                    openAnswer = null;
                }
                break;
            }
            case "ask":
                askId = Json.str(m, "id");
                askText = cut(Json.str(m, "text"), 2000);
                message(askText);
                answered = false;
                break;
            case "asked":
                if (Json.str(m, "id").equals(askId)) askId = null;
                break;
            case "stage":
                if (!Json.bool(m, "back")) back = null;
                if (!Json.bool(m, "ink")) ink = null;
                stageChanged();
                break;
            default:
                return;
        }
        changed();
    }

    private static String cut(String s, int max) { return s.length() <= max ? s : s.substring(0, max) + "\u2026"; }
}
