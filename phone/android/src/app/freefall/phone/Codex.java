package app.freefall.phone;

import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.time.*;
import java.time.format.DateTimeFormatter;
import java.time.format.FormatStyle;
import java.util.*;
import java.util.function.Consumer;

/** Sign-in with the ChatGPT subscription, as the Codex CLI does it, and the model behind it. Tokens are never logged. */
final class Codex {
    static final String MODEL = "gpt-6.1-terra";
    private static final String CLIENT = "app_EMoamEEZ73f0CkXaXp7hrann", SIGNED_OUT = "Your Codex sign-in ended. Connect Codex again.",
            OFFLINE = "Codex cannot be reached. Check the internet connection.";
    static int[] ports = {1455, 1457};
    static int waitMs = 600000;

    private final String auth, api, version;
    private final Consumer<String> save; // null: erase
    private final Object renewing = new Object();
    // guarded by this
    private String refresh = "", access = "", account = "";

    Codex(String saved, Consumer<String> save, String auth, String api, String version) {
        this.save = save;
        this.auth = auth;
        this.api = api;
        this.version = version;
        if (saved == null) return;
        try {
            Map<String, Object> m = Json.object(saved);
            refresh = Json.str(m, "refresh");
            access = Json.str(m, "access");
            account = Json.str(m, "account");
        } catch (IllegalArgumentException e) {
            // damaged: signed out
        }
    }

    synchronized boolean signedIn() { return !refresh.isEmpty(); }

    synchronized void signOut() {
        refresh = access = account = "";
        save.accept(null);
    }

    private synchronized void store() { save.accept(Json.write(Json.of("refresh", refresh, "access", access, "account", account))); }

    // ---- sign-in ----

    /** One attempt: listen() for the address to open, then await() for the browser to come back. */
    final class SignIn {
        private final String state = random(), verifier = random();
        private volatile ServerSocket server;
        private volatile boolean cancelled;

        String listen() throws IOException {
            IOException failed = null;
            for (int port : ports) {
                try {
                    // not getLoopbackAddress(): that is ::1 on Android, and localhost may mean 127.0.0.1
                    server = new ServerSocket(port, 4, InetAddress.getByName("127.0.0.1"));
                    break;
                } catch (IOException e) {
                    failed = e;
                }
            }
            if (server == null) throw new IOException("The sign-in could not start: " + failed.getMessage() + ".");
            if (cancelled) {
                server.close();
                throw new IOException("The sign-in was cancelled.");
            }
            String challenge;
            try {
                challenge = base64(MessageDigest.getInstance("SHA-256").digest(verifier.getBytes(StandardCharsets.US_ASCII)));
            } catch (GeneralSecurityException e) {
                throw new IOException(e);
            }
            return auth + "/oauth/authorize?" + form("response_type", "code", "client_id", CLIENT, "redirect_uri", redirect(),
                    "scope", "openid profile email offline_access", "code_challenge", challenge, "code_challenge_method", "S256",
                    "id_token_add_organizations", "true", "codex_cli_simplified_flow", "true", "state", state, "originator", "freefall");
        }

        private String redirect() { return "http://localhost:" + server.getLocalPort() + "/auth/callback"; }

        void cancel() {
            cancelled = true;
            try {
                if (server != null) server.close();
            } catch (IOException ignored) { }
        }

        void await() throws IOException {
            long end = System.currentTimeMillis() + waitMs;
            try (ServerSocket s = server) {
                while (true) {
                    long left = end - System.currentTimeMillis();
                    if (left <= 0) throw new SocketTimeoutException();
                    s.setSoTimeout((int) left);
                    try (Socket c = s.accept()) {
                        if (answer(c)) return;
                    }
                }
            } catch (SocketTimeoutException e) {
                throw new IOException("The sign-in took too long. Try again.");
            } catch (SocketException e) {
                throw new IOException(cancelled ? "The sign-in was cancelled." : "The sign-in failed: " + e.getMessage() + ".");
            }
        }

        /** True when signed in. A stray connection is ignored. */
        private boolean answer(Socket c) throws IOException {
            String line;
            try {
                c.setSoTimeout(3000); // browsers open spare connections and say nothing
                line = new BufferedReader(new InputStreamReader(c.getInputStream(), StandardCharsets.US_ASCII)).readLine();
            } catch (IOException e) {
                return false;
            }
            String[] parts = line == null ? new String[0] : line.split(" ");
            if (parts.length < 2 || !parts[0].equals("GET") || !parts[1].startsWith("/auth/callback?")) {
                page(c, 404, "Not here.");
                return false;
            }
            Map<String, String> q = new HashMap<>();
            for (String pair : parts[1].substring(parts[1].indexOf('?') + 1).split("&")) {
                int at = pair.indexOf('=');
                if (at > 0) q.put(decode(pair.substring(0, at)), decode(pair.substring(at + 1)));
            }
            if (!state.equals(q.get("state"))) {
                page(c, 400, "This is not the sign-in that Freefall waits for.");
                return false;
            }
            try {
                if (q.get("code") == null)
                    throw new IOException("The sign-in failed: " + q.getOrDefault("error_description", q.getOrDefault("error", "no code")) + ".");
                exchange(q.get("code"));
            } catch (IOException e) {
                page(c, 200, e.getMessage());
                throw e;
            }
            page(c, 200, "You are signed in. Go back to Freefall.");
            return true;
        }

        private void exchange(String code) throws IOException {
            Reply r = post(auth + "/oauth/token", "application/x-www-form-urlencoded", form("grant_type", "authorization_code",
                    "code", code, "redirect_uri", redirect(), "client_id", CLIENT, "code_verifier", verifier));
            if (r.status != 200) throw new IOException("The sign-in failed with error " + r.status + ".");
            Map<String, Object> m = object(r.body);
            Object claim = claims(Json.str(m, "id_token")).get("https://api.openai.com/auth");
            String id = claim instanceof Map<?, ?> a && a.get("chatgpt_account_id") instanceof String s ? s : "";
            if (Json.str(m, "refresh_token").isEmpty() || Json.str(m, "access_token").isEmpty() || id.isEmpty())
                throw new IOException("The sign-in gave no ChatGPT account.");
            synchronized (Codex.this) {
                if (cancelled) throw new IOException("The sign-in was cancelled.");
                refresh = Json.str(m, "refresh_token");
                access = Json.str(m, "access_token");
                account = id;
                store();
            }
        }
    }

    private static void page(Socket c, int status, String words) {
        byte[] body = ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'><title>Freefall</title><p>"
                + words.replace("&", "&amp;").replace("<", "&lt;")).getBytes(StandardCharsets.UTF_8);
        try {
            OutputStream out = c.getOutputStream();
            out.write(("HTTP/1.1 " + status + " .\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: " + body.length
                    + "\r\nConnection: close\r\n\r\n").getBytes(StandardCharsets.US_ASCII));
            out.write(body);
            out.flush();
        } catch (IOException ignored) { }
    }

    /** The access token, renewed if it is about to run out, or if it is the one that was just refused. */
    private String[] token(String refused) throws IOException {
        synchronized (renewing) {
            String old;
            synchronized (this) {
                if (refresh.isEmpty()) throw new IOException("Connect Codex first.");
                if (!access.equals(refused) && !expiring(access)) return new String[] {access, account};
                old = refresh;
            }
            Reply r = post(auth + "/oauth/token", "application/json",
                    Json.write(Json.of("client_id", CLIENT, "grant_type", "refresh_token", "refresh_token", old)));
            synchronized (this) {
                if (!refresh.equals(old)) throw new IOException(SIGNED_OUT); // signed out meanwhile
                if (r.status == 400 || r.status == 401) {
                    signOut();
                    throw new IOException(SIGNED_OUT);
                }
                if (r.status != 200) throw new IOException("The Codex sign-in could not be renewed, error " + r.status + ".");
                Map<String, Object> m = object(r.body);
                if (Json.str(m, "access_token").isEmpty()) throw new IOException("The Codex sign-in could not be renewed.");
                access = Json.str(m, "access_token");
                if (!Json.str(m, "refresh_token").isEmpty()) refresh = Json.str(m, "refresh_token");
                store();
                return new String[] {access, account};
            }
        }
    }

    private static boolean expiring(String jwt) {
        return claims(jwt).get("exp") instanceof Double exp && exp * 1000 < System.currentTimeMillis() + 300000;
    }

    /** The payload of a token, empty if it is none. */
    private static Map<String, Object> claims(String jwt) {
        try {
            return Json.object(new String(Base64.getUrlDecoder().decode(jwt.split("\\.")[1]), StandardCharsets.UTF_8));
        } catch (RuntimeException e) {
            return Map.of();
        }
    }

    // ---- the model ----

    /** One question, which another thread may stop. */
    static final class Call {
        private volatile boolean stopped;
        private volatile HttpURLConnection connection;

        void stop() {
            stopped = true;
            HttpURLConnection c = connection;
            if (c != null) new Thread(c::disconnect).start(); // closing a socket is not for the main thread
        }
    }

    /** The finished items of the answer. delta gets the text as it comes. */
    List<Map<String, Object>> ask(String instructions, List<?> input, List<?> tools, Consumer<String> delta, Call call) throws IOException {
        byte[] body = Json.write(Json.of("model", MODEL, "instructions", instructions, "input", input, "tools", tools,
                "tool_choice", "auto", "parallel_tool_calls", true, "store", false, "stream", true,
                "reasoning", Json.of("effort", "low"), "include", List.of("reasoning.encrypted_content")))
                .getBytes(StandardCharsets.UTF_8);
        String[] token = token(null);
        try {
            HttpURLConnection c = send(body, token, call);
            if (c.getResponseCode() == 401) {
                c.disconnect();
                c = send(body, token(token[0]), call);
            }
            try {
                int status = c.getResponseCode();
                if (status != 200) throw new Said(trouble(status, read(c.getErrorStream())));
                return events(c.getInputStream(), delta, call);
            } finally {
                c.disconnect();
            }
        } catch (Said e) {
            throw e;
        } catch (IOException | RuntimeException e) { // disconnect() from another thread may throw anything
            throw new IOException(call.stopped ? "Stopped." : OFFLINE);
        }
    }

    /** Its message is for the user as it is. */
    private static final class Said extends IOException {
        Said(String words) { super(words); }
    }

    private HttpURLConnection send(byte[] body, String[] token, Call call) throws IOException {
        HttpURLConnection c = open(api + "/responses", 180000); // it may think for long before the first word
        call.connection = c;
        if (call.stopped) throw new Said("Stopped.");
        c.setRequestProperty("Authorization", "Bearer " + token[0]);
        c.setRequestProperty("chatgpt-account-id", token[1]);
        c.setRequestProperty("originator", "freefall");
        c.setRequestProperty("User-Agent", "freefall/" + version);
        c.setRequestProperty("Content-Type", "application/json");
        c.setRequestProperty("Accept", "text/event-stream");
        c.setFixedLengthStreamingMode(body.length);
        try (OutputStream out = c.getOutputStream()) { out.write(body); }
        return c;
    }

    @SuppressWarnings("unchecked")
    private static List<Map<String, Object>> events(InputStream stream, Consumer<String> delta, Call call) throws IOException {
        List<Map<String, Object>> items = new ArrayList<>();
        try (BufferedReader in = new BufferedReader(new InputStreamReader(stream, StandardCharsets.UTF_8))) {
            for (String line; (line = in.readLine()) != null && !call.stopped; ) {
                if (!line.startsWith("data:")) continue;
                String data = line.substring(5).trim();
                if (data.isEmpty() || data.equals("[DONE]")) continue;
                Map<String, Object> m = Json.object(data);
                switch (Json.str(m, "type")) {
                    case "response.output_text.delta" -> delta.accept(Json.str(m, "delta"));
                    case "response.output_item.done" -> {
                        if (m.get("item") instanceof Map<?, ?> item) {
                            item.remove("id"); // nothing is stored there, so an id would point nowhere
                            items.add((Map<String, Object>) item);
                        }
                    }
                    case "response.completed" -> { return items; }
                    case "response.failed", "error" -> {
                        Object r = m.get("response") instanceof Map<?, ?> x ? x.get("error") : m.get("error");
                        Object why = r instanceof Map<?, ?> x ? x.get("message") : m.get("message");
                        throw new Said("Codex could not answer" + (why instanceof String s ? ": " + s : "."));
                    }
                    default -> { }
                }
            }
        }
        throw new Said("The answer from Codex was cut off.");
    }

    private static String trouble(int status, String body) {
        Map<?, ?> error = Map.of();
        try {
            if (Json.object(body).get("error") instanceof Map<?, ?> e) error = e;
        } catch (IllegalArgumentException ignored) { }
        if (status == 429 || String.valueOf(error.get("type")).contains("usage_limit")) {
            Instant at = error.get("resets_at") instanceof Double d ? Instant.ofEpochSecond(d.longValue())
                    : error.get("resets_in_seconds") instanceof Double s ? Instant.now().plusSeconds(s.longValue()) : null;
            if (at == null) return "Your ChatGPT usage limit is reached. Try again later.";
            ZonedDateTime when = at.atZone(ZoneId.systemDefault());
            return "Your ChatGPT usage limit is reached. It resets " + (when.toLocalDate().equals(LocalDate.now())
                    ? "at " + when.format(DateTimeFormatter.ofLocalizedTime(FormatStyle.SHORT))
                    : "on " + when.format(DateTimeFormatter.ofLocalizedDateTime(FormatStyle.MEDIUM, FormatStyle.SHORT))) + ".";
        }
        if (status == 401) return SIGNED_OUT;
        return "Codex answered with error " + status + (error.get("message") instanceof String s ? ": " + s : ".");
    }

    // ---- plain HTTP ----

    private record Reply(int status, String body) {}

    private static HttpURLConnection open(String address, int readMs) throws IOException {
        HttpURLConnection c = (HttpURLConnection) new URL(address).openConnection();
        c.setConnectTimeout(15000);
        c.setReadTimeout(readMs);
        c.setInstanceFollowRedirects(false);
        c.setRequestMethod("POST");
        c.setDoOutput(true);
        return c;
    }

    private static Reply post(String address, String type, String body) throws IOException {
        try {
            HttpURLConnection c = open(address, 30000);
            c.setRequestProperty("Content-Type", type);
            try (OutputStream out = c.getOutputStream()) { out.write(body.getBytes(StandardCharsets.UTF_8)); }
            int status = c.getResponseCode();
            return new Reply(status, read(status < 400 ? c.getInputStream() : c.getErrorStream()));
        } catch (IOException e) {
            throw new IOException(OFFLINE);
        }
    }

    private static String read(InputStream in) throws IOException {
        if (in == null) return "";
        try (in) { return new String(in.readNBytes(1 << 20), StandardCharsets.UTF_8); }
    }

    private static Map<String, Object> object(String body) throws IOException {
        try {
            return Json.object(body);
        } catch (IllegalArgumentException e) {
            throw new IOException("The sign-in server gave an answer that cannot be read.");
        }
    }

    private static String form(String... pairs) {
        StringBuilder b = new StringBuilder();
        for (int i = 0; i < pairs.length; i += 2)
            b.append(i == 0 ? "" : "&").append(pairs[i]).append('=').append(URLEncoder.encode(pairs[i + 1], StandardCharsets.UTF_8));
        return b.toString();
    }

    private static String decode(String s) {
        try {
            return URLDecoder.decode(s, StandardCharsets.UTF_8);
        } catch (IllegalArgumentException e) {
            return "";
        }
    }

    private static String random() {
        byte[] b = new byte[32];
        new SecureRandom().nextBytes(b);
        return base64(b);
    }

    private static String base64(byte[] b) { return Base64.getUrlEncoder().withoutPadding().encodeToString(b); }
}
