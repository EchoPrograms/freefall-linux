package app.freefall.phone;

import com.sun.net.httpserver.HttpServer;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.security.MessageDigest;
import java.util.*;
import java.util.concurrent.*;

/** Codex and the agent against a fake server on the desktop JVM. */
public class CodexTest {
    private static void check(boolean ok, String what) {
        if (!ok) throw new AssertionError(what);
    }

    // ---- the fake ----

    private record Answer(int status, String body, boolean slow, boolean hold) {}
    private static final BlockingQueue<Answer> model = new LinkedBlockingQueue<>(), tokens = new LinkedBlockingQueue<>();
    private static final BlockingQueue<String> asked = new LinkedBlockingQueue<>(), tokenAsked = new LinkedBlockingQueue<>();
    private static final BlockingQueue<String> auths = new LinkedBlockingQueue<>();
    private static String base;

    private static void server() throws IOException {
        HttpServer s = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        s.setExecutor(Executors.newCachedThreadPool(r -> {
            Thread t = new Thread(r);
            t.setDaemon(true);
            return t;
        }));
        s.createContext("/", x -> {
            String body = new String(x.getRequestBody().readAllBytes(), StandardCharsets.UTF_8);
            boolean token = x.getRequestURI().getPath().equals("/oauth/token");
            (token ? tokenAsked : asked).add(body);
            if (!token) auths.add(x.getRequestHeaders().getFirst("Authorization") + " " + x.getRequestHeaders().getFirst("chatgpt-account-id")
                    + " " + x.getRequestHeaders().getFirst("User-Agent"));
            Answer a = (token ? tokens : model).poll();
            if (a == null) a = new Answer(500, "{}", false, false);
            byte[] out = a.body.getBytes(StandardCharsets.UTF_8);
            x.sendResponseHeaders(a.status, 0);
            try (OutputStream o = x.getResponseBody()) {
                if (a.slow)
                    for (byte b : out) { // pieces that split lines and letters
                        o.write(b);
                        o.flush();
                    }
                else o.write(out);
                o.flush();
                if (a.hold) Thread.sleep(3000);
            } catch (InterruptedException | IOException ignored) { }
        });
        s.start();
        base = "http://127.0.0.1:" + s.getAddress().getPort();
    }

    private static String jwt(Map<String, Object> claims) {
        return "e30." + Base64.getUrlEncoder().withoutPadding().encodeToString(Json.write(claims).getBytes(StandardCharsets.UTF_8)) + ".x";
    }

    private static final String FRESH = jwt(Json.of("exp", System.currentTimeMillis() / 1000 + 3600));

    private static Codex codex(String access, String[] kept) {
        kept[0] = Json.write(Json.of("refresh", "r1", "access", access, "account", "acc"));
        return new Codex(kept[0], v -> kept[0] = v, base, base, "9.9");
    }

    private static String sse(Object... events) {
        StringBuilder b = new StringBuilder();
        for (Object e : events) {
            @SuppressWarnings("unchecked") Map<String, Object> m = (Map<String, Object>) e;
            b.append("event: ").append(m.get("type")).append("\ndata: ").append(Json.write(m)).append("\n\n");
        }
        return b.toString();
    }

    private static Map<String, Object> delta(String s) { return Json.of("type", "response.output_text.delta", "delta", s); }
    private static Map<String, Object> done(Map<String, Object> item) { return Json.of("type", "response.output_item.done", "item", item); }
    private static final Map<String, Object> END = Json.of("type", "response.completed");

    private static Map<String, Object> message(String text) {
        return Json.of("type", "message", "id", "msg_1", "role", "assistant", "content",
                List.of(Json.of("type", "output_text", "text", text, "annotations", List.of(Json.of("start_index", 3)))));
    }

    private static Map<String, Object> call(String id, String name, Object... args) {
        return Json.of("type", "function_call", "id", "fc_" + id, "call_id", id, "name", name, "arguments", Json.write(Json.of(args)));
    }

    private static void reply(Object... events) { model.add(new Answer(200, sse(events), false, false)); }

    @SafeVarargs
    private static void calls(Map<String, Object>... calls) {
        List<Object> all = new ArrayList<>();
        all.add(done(Json.of("type", "reasoning", "id", "rs_1", "encrypted_content", "secret", "summary", List.of())));
        for (Map<String, Object> c : calls) all.add(done(c));
        all.add(END);
        reply(all.toArray());
    }

    private static void says(String text) { reply(delta(text), done(message(text)), END); }

    // ---- Codex ----

    private static int status(String url) throws IOException {
        HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
        return c.getResponseCode();
    }

    private static void signIn() throws Exception {
        Codex.ports = new int[] {0};
        String[] kept = {null};
        Codex c = new Codex(null, v -> kept[0] = v, base, base, "9.9");
        Codex.SignIn s = c.new SignIn();
        String url = s.listen();
        Map<String, String> q = new HashMap<>();
        for (String p : url.substring(url.indexOf('?') + 1).split("&"))
            q.put(p.split("=")[0], URLDecoder.decode(p.split("=")[1], StandardCharsets.UTF_8));
        check(url.startsWith(base + "/oauth/authorize?") && q.get("originator").equals("freefall")
                && q.get("scope").equals("openid profile email offline_access") && q.get("code_challenge_method").equals("S256"), url);
        String callback = q.get("redirect_uri").replace("localhost", "127.0.0.1");
        tokens.add(new Answer(200, Json.write(Json.of("refresh_token", "r0", "access_token", FRESH,
                "id_token", jwt(Json.of("https://api.openai.com/auth", Json.of("chatgpt_account_id", "acc7"))))), false, false));
        FutureTask<Void> waiting = new FutureTask<>(() -> { s.await(); return null; });
        new Thread(waiting).start();
        check(status(callback + "?code=x&state=wrong") == 400, "wrong state");
        check(status(callback.replace("/auth/callback", "/favicon.ico")) == 404, "other path");
        check(!c.signedIn() && tokenAsked.isEmpty(), "nothing yet");
        check(status(callback + "?code=the+code&state=" + q.get("state")) == 200, "callback");
        waiting.get(5, TimeUnit.SECONDS);
        String form = tokenAsked.take();
        String verifier = form.replaceAll(".*code_verifier=([^&]*).*", "$1");
        check(form.contains("grant_type=authorization_code") && form.contains("code=the+code"), form);
        check(Base64.getUrlEncoder().withoutPadding().encodeToString(MessageDigest.getInstance("SHA-256")
                .digest(verifier.getBytes())).equals(q.get("code_challenge")), "PKCE");
        check(c.signedIn() && kept[0].contains("acc7") && kept[0].contains("r0"), "kept " + kept[0]);
        c.signOut();
        check(!c.signedIn() && kept[0] == null, "sign out erases");

        Codex.SignIn again = c.new SignIn();
        again.listen();
        FutureTask<Void> cancelled = new FutureTask<>(() -> { again.await(); return null; });
        new Thread(cancelled).start();
        Thread.sleep(100);
        again.cancel();
        try {
            cancelled.get(3, TimeUnit.SECONDS);
            check(false, "not cancelled");
        } catch (ExecutionException e) {
            check(e.getCause().getMessage().contains("cancelled"), e.toString());
        }
    }

    private static List<Map<String, Object>> ask(Codex c, StringBuilder said) throws IOException {
        return c.ask("i", List.of(), List.of(), said::append, new Codex.Call());
    }

    private static String fails(Codex c) {
        try {
            ask(c, new StringBuilder());
        } catch (IOException e) {
            return e.getMessage();
        }
        throw new AssertionError("no error");
    }

    private static void codex() throws Exception {
        String[] kept = {null};
        Codex c = codex(FRESH, kept);
        model.add(new Answer(200, sse(delta("Grü"), delta("ße \ud83d\ude00"), done(message("x")), END), true, false));
        StringBuilder said = new StringBuilder();
        List<Map<String, Object>> items = ask(c, said);
        check(said.toString().equals("Grüße \ud83d\ude00"), "UTF-8 " + said);
        check(items.size() == 1 && !items.get(0).containsKey("id"), "id dropped");
        check(Json.write(items.get(0)).contains("\"start_index\":3}"), "whole numbers stay whole");
        String body = asked.take();
        check(body.contains("\"model\":\"gpt-6.1-terra\"") && body.contains("\"store\":false") && body.contains("reasoning.encrypted_content"), body);
        check(auths.take().equals("Bearer " + FRESH + " acc freefall/9.9"), "headers");

        // 401 once: renewed and asked again
        model.add(new Answer(401, "{}", false, false));
        says("ok");
        tokens.add(new Answer(200, Json.write(Json.of("access_token", FRESH + "2", "refresh_token", "r2")), false, false));
        ask(c, new StringBuilder());
        String renew = tokenAsked.take();
        check(renew.contains("\"grant_type\":\"refresh_token\"") && renew.contains("\"refresh_token\":\"r1\""), renew);
        check(kept[0].contains("r2") && tokenAsked.isEmpty(), "new refresh token kept");

        // nearly run out: renewed first; a server error or no network is not signed out, 400 is
        String old = jwt(Json.of("exp", System.currentTimeMillis() / 1000 + 10));
        c = codex(old, kept);
        tokens.add(new Answer(503, "", false, false));
        check(fails(c).contains("503") && c.signedIn(), "503");
        Codex offline = new Codex(Json.write(Json.of("refresh", "r", "access", old, "account", "a")), v -> check(false, "erased"),
                "http://127.0.0.1:1", base, "1");
        check(fails(offline).contains("cannot be reached") && offline.signedIn(), "offline");
        tokens.add(new Answer(400, "{\"error\":\"invalid_grant\"}", false, false));
        check(fails(c).contains("Connect Codex again") && !c.signedIn() && kept[0] == null, "signed out");
        tokenAsked.clear();

        c = codex(FRESH, kept);
        reply(delta("half"), done(message("half")));
        check(fails(c).contains("cut off"), "cut off");
        model.add(new Answer(429, "{\"error\":{\"type\":\"usage_limit_reached\",\"resets_in_seconds\":7200}}", false, false));
        String limit = fails(c);
        check(limit.contains("usage limit") && limit.matches("(?s).*resets (at|on) .*\\d.*"), limit);
        reply(Json.of("type", "response.failed", "response", Json.of("error", Json.of("message", "overloaded"))));
        check(fails(c).contains("overloaded"), "failed");
        asked.clear();
        auths.clear();
    }

    // ---- the agent ----

    private static final class Home implements Local.Home {
        final BlockingQueue<String> orders = new LinkedBlockingQueue<>();
        boolean ready = true;
        @Override public boolean ready() { return ready; }
        @Override public boolean allowed(String o) { return !o.startsWith("buy"); }
        @Override public boolean harmless(String o) { return !o.contains("door"); }
        @Override public void send(String o) { orders.add(o); }
        @Override public List<Local.Device> devices() { return List.of(new Local.Device("Desk", "light", "on", true)); }
        @Override public String echo() { return "Dot"; }
    }

    private static final class Agent implements Local.Host {
        final ExecutorService main = Executors.newSingleThreadExecutor(r -> {
            Thread t = new Thread(r);
            t.setDaemon(true);
            return t;
        });
        final BlockingQueue<String> seen = new LinkedBlockingQueue<>();
        final Home home = new Home();
        final Store store;
        final Local local;

        Agent() throws IOException {
            store = new Store(Files.createTempDirectory("agent").resolve("s.json").toString());
            local = new Local(store, codex(FRESH, new String[1]), () -> home, main, this);
        }

        @Override public void answer(String text, boolean done) { if (done) seen.add("said " + text); }
        @Override public void problem(String s) { seen.add("problem " + s); }
        @Override public void ask(String q) { seen.add("ask " + q); }
        @Override public void working() { if (!local.busy()) seen.add("idle"); }
        @Override public void stored() {}

        void say(String text) throws Exception { main.submit(() -> local.say(text, List.of())).get(); }

        void expect(String what) throws Exception {
            String got = seen.poll(8, TimeUnit.SECONDS);
            check(what.equals(got), "wanted " + what + ", got " + got);
        }

        String history() throws Exception {
            return main.submit(() -> Json.write(Json.of("h", local.history()))).get();
        }
    }

    @SuppressWarnings("unchecked")
    private static void agent() throws Exception {
        // remember, later and Alexa in one turn; the results go back
        Agent a = new Agent();
        calls(call("c1", "remember", "text", "Call Bo"), call("c2", "later", "request", "Start an agent that fixes X"),
                call("c3", "alexa", "order", "turn on the light"), call("c4", "alexa", "order", "turn on the light"),
                call("c5", "alexa", "order", "buy milk"), call("c6", "alexa_devices"));
        says("Saved.");
        a.say("do it all");
        a.expect("said Saved.");
        a.expect("idle");
        check(a.store.memories().equals(List.of("Call Bo")) && a.store.queue.get(0).text.equals("Start an agent that fixes X"), "stored");
        check(a.home.orders.size() == 1 && a.home.orders.take().equals("turn on the light"), "sent once");
        String first = asked.take(), second = asked.take();
        check(first.contains("web_search") && first.contains("later_change") && first.contains("alexa_devices"), "tools");
        check(second.contains("\"encrypted_content\":\"secret\"") && !second.contains("rs_1") && !second.contains("fc_c1"), "items back without id");
        for (String want : new String[] {"Queued.", "Sent to Alexa. No result", "not sent twice", "Refused", "Desk (light): on", "1. Call Bo"})
            check(second.contains(want), want + " in " + second);

        // numbers mean the list of that round
        a = new Agent();
        a.store.remember("first one");
        a.store.remember("second one");
        a.store.remember("third one");
        calls(call("c1", "memory_forget", "number", 1), call("c2", "memory_forget", "number", 2), call("c3", "memory_forget", "number", 9));
        says("Done.");
        a.say("forget");
        a.expect("said Done.");
        a.expect("idle");
        check(a.store.memories().equals(List.of("third one")), "snapshot " + a.store.memories());
        asked.clear();

        // a risky order waits for yes
        a = new Agent();
        calls(call("c1", "alexa", "order", "unlock the door"));
        says("Sent.");
        a.say("open up");
        a.expect("ask Tell Alexa: \"unlock the door\"?");
        check(a.home.orders.isEmpty(), "not before yes");
        a.say("Yes.");
        a.expect("ask null");
        a.expect("said Sent.");
        a.expect("idle");
        check("unlock the door".equals(a.home.orders.poll()), "sent after yes");

        // anything else means no and is a new request
        calls(call("c2", "alexa", "order", "unlock the back door"));
        a.say("open the back");
        a.expect("ask Tell Alexa: \"unlock the back door\"?");
        says("It is noon.");
        a.say("what time is it");
        a.expect("ask null");
        a.expect("idle"); // the old turn
        a.expect("said It is noon.");
        a.expect("idle");
        check(a.home.orders.isEmpty() && a.history().contains("Not sent"), "not sent");
        asked.clear();

        // stopped in the middle: what was done stays in the history with its result
        a = new Agent();
        calls(call("c1", "remember", "text", "keep this"));
        model.add(new Answer(200, sse(delta("Thi")), false, true));
        a.say("remember");
        asked.poll(8, TimeUnit.SECONDS);
        check(asked.poll(8, TimeUnit.SECONDS) != null, "second round");
        Agent b = a;
        a.main.submit(() -> b.local.stop()).get();
        a.expect("idle");
        check(a.history().contains("\"output\":\"Done.\""), a.history());
        says("Fine.");
        a.say("and now");
        a.expect("said Fine.");
        a.expect("idle");
        check(asked.take().contains("\"output\":\"Done.\"") && a.store.memories().size() == 1, "in the next request, not twice");

        // twelve rounds at most
        a = new Agent();
        for (int i = 0; i < 12; i++) calls(call("c" + i, "nothing"));
        a.say("loop");
        a.expect("problem I stopped after 12 steps.");
        a.expect("idle");
        asked.clear();

        // history is cut at whole turns of the user
        a = new Agent();
        for (int i = 0; i < 30; i++) {
            calls(call("c" + i, "later_remove", "number", 1));
            says("ok " + i);
            a.say("turn " + i);
            a.expect("said ok " + i);
            a.expect("idle");
        }
        Agent d = a;
        List<Map<String, Object>> h = a.main.submit(() -> List.copyOf(d.local.history())).get();
        check(h.size() <= 45 && "user".equals(h.get(0).get("role")), "cut " + h.size());
        long in = h.stream().filter(m -> "function_call".equals(m.get("type"))).count();
        long out = h.stream().filter(m -> "function_call_output".equals(m.get("type"))).count();
        check(in == out && in > 0, "pairs");

        check(Local.speakable("**See** [here](https://a.b/c) or https://x.y/z. `ok`").equals("See here or . ok"), "speakable");
        check(Local.speakable("In 1889. ([a.fr](https://a.fr/x?y=1))").equals("In 1889."), "sources");
        check(Local.sentenceEnd("One. Two 3.5 and", 0) == 4 && Local.sentenceEnd("no end", 0) == 0, "sentences");
    }

    public static void main(String[] args) throws Exception {
        server();
        signIn();
        codex();
        agent();
        System.out.println("CodexTest: ok");
        System.exit(0);
    }
}
