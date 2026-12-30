package app.freefall.phone;

import java.io.*;
import java.util.*;
import java.util.concurrent.*;

/** Link against test/fake_laptop.py on the desktop JVM. */
public class LinkTest implements Link.Listener {
    private final BlockingQueue<Object> seen = new LinkedBlockingQueue<>();
    private volatile String token, code;

    @Override public void json(Link l, Map<String, Object> m) {
        if (Json.str(m, "ev").equals("welcome") && !Json.str(m, "token").isEmpty()) {
            token = Json.str(m, "token");
            l.retry = true;
        }
        seen.add(m);
    }
    @Override public void audio(Link l, byte[] pcm) { seen.add(pcm); }
    @Override public void file(Link l, Map<String, Object> header, byte[] data) { seen.add(new Object[] {header, data}); }
    @Override public void down(Link l, Exception why, boolean again) { seen.add(why); }

    private Map<String, Object> hello() {
        Map<String, Object> m = Json.of("op", "hello", "version", 1, "device", "Test \"S25\" \u00e4");
        if (token != null) m.put("token", token);
        else if (code != null) {
            m.put("code", code);
            m.put("key", "a2V5");
        }
        return m;
    }

    private Object next() throws Exception {
        Object o = seen.poll(8, TimeUnit.SECONDS);
        check(o != null, "nothing came");
        return o;
    }

    @SuppressWarnings("unchecked")
    private Map<String, Object> event(String ev) throws Exception {
        while (true) {
            Object o = next();
            if (o instanceof Map && Json.str((Map<String, Object>) o, "ev").equals("got") && !ev.equals("got")) continue;
            check(o instanceof Map && Json.str((Map<String, Object>) o, "ev").equals(ev), "wanted " + ev + ", got " + o);
            return (Map<String, Object>) o;
        }
    }

    private static void check(boolean ok, String what) {
        if (!ok) throw new AssertionError(what);
    }

    private static void say(Link l, String text) { l.send(Json.of("op", "say", "text", text)); }

    public static void main(String[] args) throws Exception {
        String odd = "a\"b\\c\nd\u0001\u00e4\ud83d\ude00";
        check(Json.str(Json.object(Json.write(Json.of("t", odd))), "t").equals(odd), "JSON round trip");
        for (String bad : new String[] {"[1]", "{", "{\"a\":}", "{\"a\":1}x", "{\"a\":" + "[".repeat(100000)}) {
            try {
                Json.object(bad);
                check(false, "accepted " + bad.substring(0, Math.min(20, bad.length())));
            } catch (IllegalArgumentException expected) { }
        }
        check(Link.plainName("../../etc/passwd").equals("passwd"), "path");
        check(Link.plainName("..").equals("file") && Link.plainName("C:\\x\\.hidden").equals("hidden"), "dots");
        check(Link.plainName("\u00e4".repeat(500)).length() == 90, "long name");

        Process p = new ProcessBuilder("python3", "-I", args[0]).redirectError(ProcessBuilder.Redirect.INHERIT).start();
        BufferedReader out = new BufferedReader(new InputStreamReader(p.getInputStream()));
        int port = Integer.parseInt(out.readLine());
        try {
            run(port);
            check("bye".equals(out.readLine()), "no bye");
        } finally {
            p.destroy();
        }
        System.out.println("LinkTest: ok");
    }

    private static void run(int port) throws Exception {
        Link.pingMs = 300;
        Link.timeoutMs = 1500;
        LinkTest t = new LinkTest();

        // denied: the old token is thrown away
        t.token = "old";
        Link l = new Link("127.0.0.1", port, false, t::hello, t);
        l.start();
        check(Json.bool(t.event("denied"), "forget"), "forget");
        check(t.next() instanceof Exception, "closed after denied");

        // pairing on one connection; nothing but hello before welcome
        t.token = null;
        l = new Link("127.0.0.1", port, false, t::hello, t);
        l.start();
        t.event("pair");
        say(l, "too early");
        Thread.sleep(1200);
        t.code = "000000";
        check(l.sendHello(t.hello()), "second hello");
        check(!t.event("denied").containsKey("forget"), "wrong code");
        check(t.next() instanceof Exception, "closed after a wrong code");

        // the next code goes in the first frame of a new connection
        t.code = "123456";
        l = new Link("127.0.0.1", port, false, t::hello, t);
        l.start();
        check(Json.bool(t.event("welcome"), "locked") && "secret".equals(t.token), "token");

        say(l, "h\u00e4llo \"there\"\n");
        t.event("unknown");
        check(Json.str(t.event("text"), "text").equals("h\u00e4llo \"there\"\n"), "text");

        byte[] sound = new byte[1280];
        new Random(1).nextBytes(sound);
        l.sendAudio(sound, sound.length);
        Object echo = t.next();
        while (echo instanceof Map) echo = t.next();
        check(Arrays.equals(sound, (byte[]) echo), "sound both ways");

        t.event("got"); // a ping after silence

        l.sendFile(Json.of("kind", "picture", "name", "a.jpg"), new byte[70000]);
        say(l, "pictures");
        check(Json.str(t.event("text"), "text").equals("[70000]"), "a picture goes before its message");

        say(l, "file");
        Object o = t.next();
        while (o instanceof Map) o = t.next();
        Object[] file = (Object[]) o;
        byte[] data = (byte[]) file[1];
        @SuppressWarnings("unchecked") Map<String, Object> header = (Map<String, Object>) file[0];
        check(data.length == 1024000 && data[255] == -1 && data[256] == 0, "file bytes");
        check(Link.plainName(Json.str(header, "name")).equals("notes.md"), "file name " + Json.str(header, "name"));

        for (String trouble : new String[] {"drop", "big", "quiet"}) {
            long from = System.currentTimeMillis();
            say(l, trouble);
            Object why = t.next();
            while (why instanceof Map) why = t.next();
            check(why instanceof IOException, trouble + ": " + why);
            if (trouble.equals("big")) check(why.toString().contains("too large"), why.toString());
            t.event("welcome"); // reconnected by itself, with the token
            check(System.currentTimeMillis() - from < 6000, "slow reconnect");
        }

        byte[] again = new byte[1280];
        l.sendAudio(again, again.length);
        o = t.next();
        while (o instanceof Map) o = t.next();
        l.close(true);
    }
}
