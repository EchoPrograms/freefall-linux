package app.freefall.phone;

import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.ImageDecoder;
import android.net.Uri;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.widget.Toast;

import java.io.*;
import java.net.UnknownHostException;
import java.nio.ByteBuffer;
import java.nio.file.Files;
import java.util.*;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicInteger;

/**
 * Everything that outlives an activity: the connection, the conversation, the stage.
 * All fields belong to the main thread.
 */
final class Session implements Link.Listener, Local.Host, Voice.Listener {
    static final class Item {
        static final int USER = 0, ANSWER = 1, ERROR = 2, FILE = 3, SNAPSHOT = 4, SENT = 5, NOTE = 6;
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
    // the other screens: the main one stops, and clears ui, only after the next one has started
    final Set<Runnable> screens = new LinkedHashSet<>();
    final Set<Runnable> stageWatchers = new LinkedHashSet<>();
    private volatile Link link;
    private int started;

    boolean connected, pairing, denied, barUp = true, locked, busy, barMic;
    String notice = "", challenge = "", name = "", status = "", model = "", line = "", askId, askText = "";
    record Model(String id, String label) {}
    List<Model> guideModels = List.of(), agentModels = List.of();
    String guideSelected = "", agentSelected = "";
    boolean answered;
    int fiveHour = -1, week = -1; // percent left of the limits of the model's provider, -1: not known
    String usage = "";
    boolean standby; // the microphone is on, but only the name counts
    private boolean resting; // standby was asked for, and the laptop has not answered
    boolean atLaptop; // the user talks or types there
    private boolean micLost;
    int working, tasks;
    Boolean screen; // whether the laptop's own is lit; null: unknown
    static final class Task {
        String id, name, state, meta, line;
    }
    List<Task> taskList; // null: not told yet
    List<List<String>> chat; // who and text of the open task; null: not told yet, empty: the task is gone
    String openTask = "";
    private boolean watching; // the tasks screen is visible

    record Web(boolean on, boolean running, int port, String url, int browsers, String error) {}
    Web web; // the web app on the laptop; null: not told, an old laptop never does
    boolean override; // nothing asks for permission
    record Note(String name, String text) {}
    List<Note> notes; // null: not told yet
    private boolean noting; // the notepad is visible
    int notesClosed; // how often the assistant has closed it
    private boolean companion, independent; // the phone is a control pad
    Map<String, Object> pad = Map.of(); // what it knows of the laptop itself
    record Plan(String name, int fiveHour, int week, String text) {}
    List<Plan> plans = List.of();
    String lastHeard = "", lastAnswer = "", lastError = ""; // what the control pad shows

    static final int PICTURES = 4; // of one message
    static final String PICTURE = "Picture from the user: "; // the line that the bar adds for each
    static final class Picture {
        File file;
        byte[] data;
        Bitmap thumb;
    }
    /** What is in a text field and not sent yet. */
    static final class Draft {
        String text = "";
        final List<Picture> pictures = new ArrayList<>();
        int loading; // pictures that are being scaled
    }
    /** A message to a task, shown until the bar's chat has it. */
    static final class Sent {
        String task, text;
        List<Picture> pictures;
        int before; // how often the chat had these words already
        boolean shown;
    }
    final Draft draft = new Draft();
    private final Map<String, Draft> taskDrafts = new HashMap<>();
    final List<Sent> sent = new ArrayList<>();
    private final ExecutorService scaler = Executors.newSingleThreadExecutor();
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
        store = new Store(new File(context.getFilesDir(), "local.json").getPath());
        SharedPreferences login = context.getSharedPreferences("codex", Context.MODE_PRIVATE); // private, not backed up
        codex = new Codex(login.getString("login", null), v -> login.edit().putString("login", v).apply(),
                "https://auth.openai.com", "https://chatgpt.com/backend-api/codex", version());
        local = new Local(store, codex, this::home, main::post, this);
        voice = new Voice(context, this);
    }

    private String version() {
        try {
            return context.getPackageManager().getPackageInfo(context.getPackageName(), 0).versionName;
        } catch (PackageManager.NameNotFoundException e) {
            return "1";
        }
    }

    // ---- without a laptop ----

    final Store store;
    final Codex codex;
    final Local local;
    final Voice voice;
    private Codex.SignIn signing;
    private boolean forSignIn; // the background service runs only for the sign-in
    private Item localHeard, localAnswer;
    private static final String LOCAL_ASK = "local";
    private boolean asked; // for the bar, in this connection
    private boolean barTold; // the bar is there and said so: kept, keep and later may go
    private final List<String> echoes = new ArrayList<>(); // requests whose heard is not shown again
    private long ackAt; // of the last acknowledgement, or of the hand over
    private boolean delivering, acked;
    private Alexa alexaNow;
    private String alexaLogin;

    boolean local() { return !connected && !pairing && (paired() || prefs.getBoolean("local", false)); }

    /** From the setup screen, and back to it to connect a laptop. */
    void chooseLocal(boolean on) {
        if (on) drop(false);
        else {
            voice.stop();
            halt();
        }
        notice = "";
        pairing = denied = codeSent = false;
        prefs.edit().putBoolean("local", on).apply();
        changed();
    }

    boolean signing() { return signing != null; }

    void signIn() {
        if (signing != null) return;
        Codex.SignIn s = signing = codex.new SignIn();
        changed(); // the service starts: Android freezes an app in the background
        new Thread(() -> {
            String failed = null;
            try {
                String address = s.listen();
                main.post(() -> {
                    if (signing == s) browse(address);
                });
                s.await();
            } catch (IOException e) {
                failed = e.getMessage();
            }
            String why = failed;
            main.post(() -> {
                if (signing != s) return; // cancelled
                endSignIn();
                if (why != null) error(why);
            });
        }, "sign-in").start();
    }

    private void browse(String address) {
        try {
            context.startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(address)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
        } catch (RuntimeException e) {
            cancelSignIn();
            error(context.getString(R.string.no_browser));
        }
    }

    void cancelSignIn() {
        if (signing == null) return;
        signing.cancel();
        endSignIn();
    }

    private void endSignIn() {
        signing = null;
        if (forSignIn && !connected && Background.running != null) {
            Background.running.end();
            if (!visible()) main.postDelayed(idle, 30000);
        }
        forSignIn = false;
        changed();
    }

    void signOut() {
        cancelSignIn();
        voice.stop();
        voice.hush();
        local.clear();
        codex.signOut();
        changed();
    }

    private Local.Home home() {
        SharedPreferences saved = context.getSharedPreferences("alexa", Context.MODE_PRIVATE);
        String login = saved.getString("login", null);
        if (alexaNow == null || !Objects.equals(login, alexaLogin)) {
            alexaLogin = login;
            // a request still under way must not write the login back after a sign-out
            alexaNow = new Alexa(login, v -> {
                if (saved.contains("login")) saved.edit().putString("login", v).apply();
            });
        }
        Alexa alexa = alexaNow;
        return new Local.Home() {
            @Override public boolean ready() { return alexa.ready(); }
            @Override public boolean allowed(String order) { return Alexa.allowed(order); }
            @Override public boolean harmless(String order) { return Alexa.harmless(order); }
            @Override public void send(String order) throws IOException { alexa.send(order); }
            @Override public List<Local.Device> devices() throws IOException {
                List<Local.Device> out = new ArrayList<>();
                for (Alexa.Device d : alexa.devices()) out.add(new Local.Device(d.name(), d.kind(), d.state(), d.switchable()));
                return out;
            }
            @Override public String echo() {
                String name = alexa.echoName();
                return name == null ? "" : name;
            }
        };
    }

    private void localSay(String text, List<Picture> pictures) {
        voice.hush();
        showSaid(text, pictures);
        List<String> data = new ArrayList<>();
        for (Picture p : pictures) data.add("data:image/jpeg;base64," + Base64.getEncoder().encodeToString(p.data));
        local.say(text, data);
    }

    @Override public void answer(String text, boolean done) {
        if (localAnswer == null) localAnswer = add(Item.ANSWER);
        // a long answer is cut on the screen only
        localAnswer.text = cut(text.replaceAll("\\[([^\\]]*)\\]\\(https?://[^)\\s]*\\)", "$1"), 100000); // a source: its site is enough
        localAnswer.done = done;
        localAnswer.version++;
        lastAnswer = localAnswer.text;
        if (soundOn() && !connected) voice.answer(text, done, speechSpeed());
        if (done) localAnswer = null;
        changed();
    }

    @Override public void problem(String sentence) { error(sentence); }

    @Override public void ask(String question) {
        if (question != null) {
            askId = LOCAL_ASK;
            askText = question;
            answered = false;
            if (soundOn() && !connected) voice.say(question, speechSpeed());
        } else if (LOCAL_ASK.equals(askId)) askId = null;
        changed();
    }

    boolean localAsks() { return LOCAL_ASK.equals(askId); }

    @Override public void working() {
        if (!local.busy() && localAnswer != null) { // stopped in the middle
            localAnswer.done = true;
            localAnswer.version++;
            localAnswer = null;
        }
        if (!local.busy()) sync(); // what the turn made while the laptop came
        changed();
    }

    @Override public void stored() {
        plan();
        changed();
    }

    @Override public void heard(String text, boolean done) {
        if (connected) return;
        if (text.isEmpty()) {
            if (done && localHeard != null) {
                items.remove(localHeard);
                localHeard = null;
                changed();
            }
            return;
        }
        if (localHeard == null) {
            localHeard = add(Item.USER);
        }
        localHeard.text = text;
        localHeard.done = done;
        localHeard.version++;
        if (done) {
            localHeard = null;
            lastHeard = text;
            voice.hush();
            local.say(text, List.of());
        }
        changed();
    }

    @Override public void failed(String sentence) { error(sentence); }

    @Override public void voiceChanged() { changed(); }

    /** The menu's removals. The sentence why not, or null. */
    String remove(Runnable what) {
        try {
            what.run();
        } catch (Store.Refused e) {
            return e.getMessage();
        }
        stored();
        return null;
    }

    void plan() {
        boolean wanted = token() != null && prefs.getBoolean("wanted", false) && store.waiting();
        // cancelling a running job would cut off what the laptop still does
        if (wanted || !delivering) Deliver.plan(context, wanted);
    }

    /** Everything that waits goes to the bar. Sent again after a lost connection: it changes nothing twice. */
    private void sync() {
        if (!barTold || !connected || local.busy() || !store.waiting()) return;
        try {
            store.markSent(); // saved first: the laptop may have it, whatever happens next
        } catch (Store.Refused e) {
            error(e.getMessage());
            return;
        }
        ackAt = SystemClock.elapsedRealtime();
        for (Store.Change c : store.changes)
            send(c.memory ? Json.of("op", "keep", "id", c.id, "memory", true, "was", c.was, "text", c.text)
                    : Json.of("op", "keep", "id", c.id, "note", c.name, "was", c.was, "text", c.text));
        if (store.queue.isEmpty()) return;
        List<Object> all = new ArrayList<>();
        for (Store.Request r : store.queue) {
            all.add(Json.of("id", r.id, "text", r.text));
            if (!echoes.contains(r.text)) echoes.add(r.text);
        }
        send(Json.of("op", "later", "stay", !visible(), "items", all));
    }

    private void fromStore(String ev, Map<String, Object> m) {
        try {
            if (ev.equals("kept")) {
                List<Store.Note> notes = new ArrayList<>();
                for (Map<String, Object> o : objects(m.get("notes"), 1000)) notes.add(new Store.Note(Json.str(o, "name"), Json.str(o, "text")));
                List<String> memories = new ArrayList<>();
                if (m.get("memories") instanceof List<?> all)
                    for (Object o : all) if (o instanceof String s) memories.add(s);
                store.kept(notes, memories);
                return;
            }
            ackAt = SystemClock.elapsedRealtime();
            acked = true;
            if (ev.equals("keeps")) {
                String why = store.ack(Json.str(m, "id"), cut(Json.str(m, "error"), 500));
                if (why != null) error(why);
            } else {
                String text = store.laterDone(Json.str(m, "id"));
                if (text != null) {
                    Item i = add(Item.NOTE);
                    i.text = context.getString(R.string.sent_to_laptop, text);
                    i.done = true;
                }
            }
            plan();
        } catch (Store.Refused e) {
            error(e.getMessage());
        }
    }

    // ---- delivery with the app closed, see Deliver ----

    boolean deliver() {
        plan();
        if (visible() || Background.running != null || !paired() || !store.waiting()) return false;
        main.removeCallbacks(idle);
        delivering = true;
        acked = false;
        ackAt = SystemClock.elapsedRealtime();
        if (link == null) connect();
        return link != null;
    }

    /** False: done, or not worth waiting. */
    boolean delivering(boolean late) {
        if (visible() || Background.running != null || link == null) return false;
        if (!connected) return !late;
        long quiet = SystemClock.elapsedRealtime() - ackAt;
        // without any answer it may be an older laptop
        return busy || local.busy() || quiet < (acked ? 10000 : 30000);
    }

    void delivered() {
        delivering = false;
        if (!visible() && Background.running == null) drop(true);
    }

    private static void delete(File f) {
        File[] all = f.listFiles();
        if (all != null) for (File c : all) delete(c);
        f.delete();
    }

    void changed() {
        if (ui != null) ui.run();
        for (Runnable r : List.copyOf(screens)) r.run();
        background(false);
    }

    private void background(boolean alert) {
        if ((connected || signing != null) && visible() && Background.running == null) {
            forSignIn = !connected;
            Background.start(context);
        }
        if (Background.running != null) Background.running.update(alert);
    }

    boolean visible() { return started > 0; }
    boolean alive() { return link != null || signing != null; }
    boolean hears() { return openHeard != null || localHeard != null; }
    boolean halts() { return busy || sound.speaking || local.busy() || voice.speaking(); }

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
        plan(); // a forced stop of the app has removed the job
        if (link == null && paired()) connect();
        else {
            if (connected) front();
            askLive();
        }
        background(false);
    }

    void stopped(boolean changingConfiguration) {
        if (--started > 0 || changingConfiguration) return;
        if (liveOn) send(Json.of("op", "live", "on", false));
        live = null; // it would be an old one on the way back
        voice.stop(); // the phone only listens while it is in sight
        if (Background.running == null) {
            micOff();
            main.postDelayed(idle, 30000);
        } else if (!connected) giveUpLater();
        background(!atLaptop);
    }

    private final Runnable idle = () -> {
        if (delivering) return;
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
        prefs.edit().putString("host", address).putBoolean("wanted", true).putBoolean("local", false).apply();
        voice.stop();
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
        forgetTasks();
    }

    private void forgetTasks() {
        taskList = null;
        chat = null;
        notes = null;
    }

    void watchNotes(boolean on) {
        noting = on;
        send(Json.of("op", "notes", "on", on));
    }

    /** Voice and microphone are at the laptop from now on. Told before the phone's goes off, so that the laptop's goes on in its place. */
    void enterCompanion(boolean phoneAudio) {
        independent = phoneAudio;
        companion = true;
        if (!independent) micLost = false;
        lastHeard = lastAnswer = lastError = "";
        send(Json.of("op", "companion", "on", true, "independent", independent));
        if (!independent) micOff();
    }

    void leaveCompanion() {
        companion = independent = false;
        noPad();
        send(Json.of("op", "companion", "on", false));
    }

    private void noPad() {
        pad = Map.of();
        plans = List.of();
    }

    /** What the bar forgets with each connection. */
    private void askAgain() {
        if (watching) askTasks();
        if (noting) watchNotes(true);
        if (companion) send(Json.of("op", "companion", "on", true, "independent", independent));
    }

    void watchTasks(boolean on) {
        watching = on;
        askTasks();
    }

    Draft taskDraft(String id) { return taskDrafts.computeIfAbsent(id, k -> new Draft()); }

    /** The words of a message without its picture lines. */
    static String wordsOf(String entry) {
        StringBuilder b = new StringBuilder();
        for (String l : entry.split("\n")) if (!l.startsWith(PICTURE)) b.append(l).append('\n');
        return b.toString().trim();
    }

    static int picturesOf(String entry) {
        int n = 0;
        for (String l : entry.split("\n")) if (l.startsWith(PICTURE)) n++;
        return n;
    }

    private int times(String text, int pictures) {
        int n = 0;
        if (chat != null)
            for (List<String> e : chat)
                if (e.get(0).equals("user") && wordsOf(e.get(1)).equals(text) && picturesOf(e.get(1)) == pictures) n++;
        return n;
    }

    private void sendPictures(List<Picture> pictures) {
        for (Picture p : pictures) link.sendFile(Json.of("kind", "picture", "mime", "image/jpeg", "name", p.file.getName()), p.data);
    }

    private boolean ready(Draft d) {
        return connected && d.loading == 0 && !(d.text.isBlank() && d.pictures.isEmpty());
    }

    /** False, and everything stays where it is, while it cannot go. */
    boolean tell(Draft d) {
        if (!ready(d) || !barUp || openTask.isEmpty()) return false;
        Sent s = new Sent();
        s.task = openTask;
        s.text = d.text.trim();
        s.pictures = List.copyOf(d.pictures);
        s.before = times(s.text, s.pictures.size());
        sendPictures(s.pictures);
        send(Json.of("op", "tell", "id", s.task, "text", s.text, "pictures", s.pictures.size()));
        sent.add(s);
        if (sent.size() > 50) sent.remove(0);
        d.text = "";
        d.pictures.clear();
        changed();
        return true;
    }

    /** Scaled and turned upright off the main thread. */
    void attach(Draft d, List<Uri> uris) {
        int room = PICTURES - d.pictures.size() - d.loading;
        if (uris.size() > room) toast(context.getString(R.string.too_many_pictures));
        for (Uri uri : uris.subList(0, Math.max(0, Math.min(room, uris.size())))) {
            int n = fileCount.incrementAndGet();
            File target = new File(new File(received, String.valueOf(n)), "picture-" + n + ".jpg");
            d.loading++;
            scaler.execute(() -> {
                Picture p = prepare(uri, target);
                main.post(() -> {
                    d.loading--;
                    if (p == null) toast(context.getString(R.string.picture_failed));
                    else d.pictures.add(p);
                    changed();
                });
            });
        }
        changed();
    }

    private Picture prepare(Uri uri, File target) {
        // another app chose this address: never a file path, which could name one of our own
        if (!"content".equals(uri.getScheme())) return null;
        try {
            Bitmap read = decode(ImageDecoder.createSource(context.getContentResolver(), uri), 2048);
            if (read == null) return null;
            Bitmap flat = Bitmap.createBitmap(read.getWidth(), read.getHeight(), Bitmap.Config.ARGB_8888);
            Canvas canvas = new Canvas(flat);
            canvas.drawColor(Color.WHITE); // a JPEG has no transparency
            canvas.drawBitmap(read, 0, 0, null);
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            flat.compress(Bitmap.CompressFormat.JPEG, 85, out);
            Picture p = new Picture();
            p.file = target;
            p.data = out.toByteArray();
            target.getParentFile().mkdirs();
            Files.write(target.toPath(), p.data);
            float scale = Math.min(1f, 480f / Math.max(flat.getWidth(), flat.getHeight()));
            p.thumb = Bitmap.createScaledBitmap(flat, Math.max(1, (int) (flat.getWidth() * scale)),
                    Math.max(1, (int) (flat.getHeight() * scale)), true);
            return p;
        } catch (IOException | RuntimeException | OutOfMemoryError e) {
            return null;
        }
    }

    private void toast(String text) { Toast.makeText(context, text, Toast.LENGTH_LONG).show(); }

    void openTask(String id) {
        if (!id.equals(openTask)) chat = null;
        openTask = id;
        askTasks();
    }

    private void askTasks() {
        send(Json.of("op", "tasks", "on", watching));
        send(Json.of("op", "task", "id", watching ? openTask : ""));
    }

    private void noUsage() {
        fiveHour = week = -1;
        usage = "";
    }

    private void noModels() {
        guideModels = agentModels = List.of();
        guideSelected = agentSelected = "";
        model = "";
    }

    private void lost() {
        noUsage();
        noModels();
        micLost |= sound.recording();
        micOff();
        sound.hush();
        barTold = store.online = false;
        echoes.clear();
        connected = busy = barMic = standby = atLaptop = false;
        barUp = true;
        working = tasks = 0;
        screen = null;
        override = false;
        web = null;
        noPad();
        if (!localAsks()) askId = null;
        openHeard = openAnswer = null;
        status = line = "";
        back = ink = live = null;
        stageChanged();
    }

    /** The task and the speech. */
    void halt() {
        send(Json.of("op", "stop"));
        sound.hush();
        voice.hush();
        local.stop();
    }

    /** The user leaves on purpose. */
    void disconnect(boolean forgetLaptop) {
        drop(true);
        liveOn = micLost = false;
        pairing = denied = codeSent = false;
        notice = "";
        prefs.edit().putBoolean("wanted", false).putBoolean("local", false).apply();
        voice.stop();
        voice.hush();
        if (forgetLaptop) {
            local.clear();
            try {
                store.forgetLaptop();
            } catch (Store.Refused e) {
                toast(e.getMessage());
            }
            prefs.edit().remove("token").remove("host").apply();
            Keys.delete();
            items.clear();
            draft.text = "";
            draft.pictures.clear();
            taskDrafts.clear();
            sent.clear();
        }
        plan();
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
        resting = false;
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

    /** The microphone button while it is on: first standby, then off. A second tap mutes even if the laptop did not follow the first. */
    void micDown() {
        if (standby || resting || !connected) {
            micOff();
            return;
        }
        resting = true;
        send(Json.of("op", "mic", "on", true, "standby", true)); // the laptop decides, its state comes back
    }

    void micOff() {
        if (!sound.recording()) return;
        sound.stopMic();
        send(Json.of("op", "mic", "on", false));
        changed();
    }

    void selectModel(String scope, String id) {
        if (connected && barUp) send(Json.of("op", "model", "scope", scope, "id", id));
    }

    private static List<Model> models(Object data) {
        List<Model> choices = new ArrayList<>();
        if (data instanceof List<?> entries) {
            for (Object entry : entries) {
                if (entry instanceof Map<?, ?> choice
                        && choice.get("id") instanceof String id && !id.isEmpty()
                        && choice.get("label") instanceof String label && !label.isEmpty()) {
                    choices.add(new Model(cut(id, 100), cut(label, 100)));
                }
            }
        }
        return choices;
    }

    /** The main screen's message. False, and everything stays where it is, while it cannot go. */
    boolean say(Draft d) {
        if (local()) {
            if (d.loading > 0 || d.text.isBlank() && d.pictures.isEmpty()) return false;
            if (!codex.signedIn()) {
                signIn(); // the text stays
                return false;
            }
            localSay(d.text.trim(), List.copyOf(d.pictures));
        } else if (!ready(d)) return false;
        else say(d.text.trim(), List.copyOf(d.pictures));
        d.text = "";
        d.pictures.clear();
        changed();
        return true;
    }

    /** A reply from the notification. */
    void say(String text) {
        say(text, List.of());
        changed();
    }

    /** Typed on the control pad: keep the chosen audio route. */
    boolean sayStay(String text) {
        if (!connected || !barUp || text.isBlank()) return false;
        say(text.trim(), List.of(), !independent);
        changed();
        return true;
    }

    private void say(String text, List<Picture> pictures) { say(text, pictures, false); }

    private void say(String text, List<Picture> pictures, boolean stay) {
        Map<String, Object> m = Json.of("op", "say", "text", text, "speechSpeed", speechSpeed());
        if (stay) m.put("stay", true);
        if (!pictures.isEmpty()) {
            sendPictures(pictures);
            m.put("pictures", pictures.size());
        }
        send(m);
        showSaid(text, pictures);
        if (!text.isEmpty()) typed = text;
        openHeard = spoken = null;
    }

    private void showSaid(String text, List<Picture> pictures) {
        for (Picture p : pictures) {
            Item i = add(Item.SENT);
            i.text = p.file.getName();
            i.mime = "image/jpeg";
            i.file = p.file;
            i.thumb = p.thumb;
            i.done = true;
        }
        if (!text.isEmpty()) {
            Item i = add(Item.USER);
            i.text = text;
            i.done = true;
            lastHeard = text;
            lastAnswer = lastError = "";
        }
    }

    void answer(boolean yes) {
        if (askId == null) return;
        if (localAsks()) {
            local.answer(yes);
            return;
        }
        send(Json.of("op", "answer", "id", askId, "yes", yes));
        answered = true;
        changed();
    }

    void setSound(boolean on) {
        prefs.edit().putBoolean("sound", on).apply();
        if (!on) {
            sound.hush();
            voice.hush();
        }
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

    /** This device is looked at now: of several connected ones, it gets the assistant. */
    private void front() { send(Json.of("op", "front")); }

    void askWeb() { send(Json.of("op", "web")); }

    void setWeb(boolean on) { send(Json.of("op", "web", "on", on)); }

    void setWebPort(int port) { send(Json.of("op", "web", "port", port)); }

    /** What lies under the drawings. */
    Bitmap back() { return live != null ? live : back; }

    void newConversation() {
        send(Json.of("op", "clear"));
        voice.hush();
        local.clear();
        localHeard = localAnswer = null;
        items.clear();
        openHeard = openAnswer = spoken = null;
        lastHeard = lastAnswer = lastError = "";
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
        i.text = lastError = text;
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
        if (from == link && !(delivering && started == 0)) sound.play(pcm);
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
            if (!willRetry) forgetTasks();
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
                prefs.edit().putBoolean("wanted", true).putBoolean("local", false).apply(); // a denied code cleared it
                // the laptop is here: it listens and reads now
                voice.stop();
                voice.hush();
                forSignIn = false;
                link.retry = token() != null;
                connected = true;
                pairing = denied = codeSent = false;
                notice = "";
                locked = Json.bool(m, "locked");
                challenge = Json.str(m, "challenge");
                asked = false;
                if (visible()) front(); // not when only the background service reconnects
                sendSound();
                askLive();
                askAgain();
                if (Background.running != null) main.removeCallbacks(idle);
                plan();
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
                if (watching) toast(cut(Json.str(m, "text"), 500)); // the conversation is not in sight
                error(cut(Json.str(m, "text"), 500));
                message(cut(Json.str(m, "text"), 500));
                return;
            case "bar":
                barUp = Json.bool(m, "up");
                barTold = store.online = barUp;
                if (!barUp) {
                    if (!asked && store.waiting()) { // a browser may have it. Once, or the two would take it from each other
                        asked = true;
                        front();
                    }
                    noUsage();
                    noModels();
                    micLost |= sound.recording();
                    micOff();
                    busy = barMic = standby = false;
                    if (!localAsks()) askId = null;
                    openHeard = openAnswer = null;
                    status = line = "";
                    working = tasks = 0;
                    screen = null;
                    override = false;
                    noPad();
                    back = ink = null;
                    stageChanged();
                } else {
                    sendSound();
                    askAgain();
                    send(Json.of("op", "kept", "on", true));
                    sync();
                }
                break;
            case "state": {
                boolean took = barMic;
                barMic = Json.bool(m, "mic");
                name = cut(Json.str(m, "name"), 100);
                status = cut(Json.str(m, "status"), 100);
                model = cut(Json.str(m, "model"), 100);
                line = cut(Json.str(m, "line"), 500);
                busy = Json.bool(m, "busy");
                working = m.get("working") instanceof Double n ? n.intValue() : 0;
                tasks = m.get("tasks") instanceof Double n ? n.intValue() : 0;
                screen = m.get("screen") instanceof Boolean b ? b : null;
                override = Json.bool(m, "override");
                if (took && !barMic) micOff(); // only when it turns false
                atLaptop = Json.bool(m, "here");
                if (atLaptop) micLost = false;
                else micBack();
                boolean rests = barMic && Json.bool(m, "standby");
                if (rests != standby) {
                    standby = rests;
                    resting = false;
                    if (sound.recording() && !openMic(this::micFailed)) {
                        micOff();
                        micFailed();
                    }
                }
                break;
            }
            case "web":
                web = new Web(Json.bool(m, "on"), Json.bool(m, "running"), m.get("port") instanceof Double n ? n.intValue() : 0,
                        cut(Json.str(m, "url"), 500), m.get("browsers") instanceof Double n ? n.intValue() : 0,
                        cut(Json.str(m, "error"), 500));
                break;
            case "models":
                guideModels = models(m.get("guide"));
                agentModels = models(m.get("agent"));
                guideSelected = Json.str(m, "guideSelected");
                agentSelected = Json.str(m, "agentSelected");
                break;
            case "usage":
                fiveHour = Json.percent(m, "fiveHour");
                week = Json.percent(m, "week");
                usage = cut(Json.str(m, "text"), 300);
                break;
            case "heard": {
                String text = cut(Json.str(m, "text"), 20000);
                boolean fin = Json.bool(m, "final");
                if (fin && openHeard == null && echoes.remove(text)) return; // a queued request, shown as sent
                if (fin && openHeard == null && text.equals(typed)) {
                    typed = null; // the echo of what was typed
                    return;
                }
                if (openHeard == null) {
                    lastAnswer = lastError = "";
                    boolean goesOn = spoken != null && SystemClock.elapsedRealtime() - spokenAt < PAUSE;
                    before = goesOn ? spoken.text + " " : "";
                    openHeard = spoken = goesOn ? spoken : add(Item.USER);
                }
                openHeard.text = before + text;
                openHeard.done = fin || !before.isEmpty(); // else it would turn grey again
                openHeard.version++;
                lastHeard = openHeard.text;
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
                lastAnswer = openAnswer.text;
                if (openAnswer.done) {
                    message(openAnswer.text);
                    openAnswer = null;
                }
                break;
            }
            case "ask":
                if (localAsks()) local.answer(false); // one question at a time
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
            case "tasks": {
                List<Task> told = new ArrayList<>();
                for (Map<String, Object> o : objects(m.get("items"), 200)) {
                    Task t = new Task();
                    t.id = Json.str(o, "id");
                    t.name = cut(Json.str(o, "name"), 200);
                    t.state = cut(Json.str(o, "state"), 20);
                    t.meta = cut(Json.str(o, "meta"), 200);
                    t.line = cut(Json.str(o, "line"), 500);
                    told.add(t);
                }
                taskList = told;
                break;
            }
            case "task":
                if (!Json.str(m, "id").equals(openTask)) return;
                chat = new ArrayList<>();
                for (Map<String, Object> o : objects(m.get("chat"), 100)) // shortcut: one TextView each, long ones are cut
                    chat.add(List.of(Json.str(o, "who"), cut(Json.str(o, "text"), 20000)));
                for (Sent s : sent)
                    if (!s.shown && s.task.equals(openTask)) s.shown = times(s.text, s.pictures.size()) > s.before;
                break;
            case "companion":
                pad = m;
                break;
            case "plans": {
                List<Plan> told = new ArrayList<>();
                for (Map<String, Object> o : objects(m.get("items"), 4))
                    told.add(new Plan(cut(Json.str(o, "name"), 40), Json.percent(o, "fiveHour"), Json.percent(o, "week"),
                            cut(Json.str(o, "text"), 300)));
                plans = told;
                break;
            }
            case "notes": {
                List<Note> told = new ArrayList<>();
                for (Map<String, Object> o : objects(m.get("items"), 200))
                    told.add(new Note(cut(Json.str(o, "name"), 200), cut(Json.str(o, "text"), 100000)));
                notes = told;
                break;
            }
            case "kept":
            case "keeps":
            case "later":
                fromStore(ev, m);
                break;
            case "notepad":
                if (!Json.bool(m, "on")) notesClosed++;
                else if (visible()) context.startActivity(new Intent(context, NotesActivity.class)
                        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP));
                break;
            default:
                return;
        }
        changed();
    }

    @SuppressWarnings("unchecked")
    private static List<Map<String, Object>> objects(Object list, int most) {
        List<Map<String, Object>> out = new ArrayList<>();
        if (list instanceof List<?> all)
            for (Object o : all)
                if (o instanceof Map && out.size() < most) out.add((Map<String, Object>) o);
        return out;
    }

    private static String cut(String s, int max) { return s.length() <= max ? s : s.substring(0, max) + "\u2026"; }
}
