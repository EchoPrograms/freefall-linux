package app.freefall.phone;

import com.sun.net.httpserver.HttpServer;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.Executors;

/** Alexa.java against the Python's verdicts and a fake Amazon. Argument: test/alexa_reference.json. Nothing leaves the computer. */
public class AlexaTest {
    static void check(boolean ok, Object what) {
        if (!ok) throw new AssertionError(String.valueOf(what));
    }

    // The fake Amazon
    static final List<String> asked = new ArrayList<>(), cookies = new ArrayList<>(), bodies = new ArrayList<>();
    static String preview = "ok"; // ok, refused-once, refused, hang, broken
    static int previews;

    static String unit(int n, String name, boolean full) {
        return full
                ? "{'serialNumber':'SERIAL" + n + "','accountName':'" + name + "','deviceType':'TYPE" + n + "','deviceFamily':'ECHO','online':true,'capabilities':['MICROPHONE']"
                        + (n == 2 ? ",'clusterMembers':['SERIAL2','SERIAL3']" : "") + "}"
                : "{'endpointId':'e" + n + "','friendlyNameObject':{'value':{'text':'" + name + "'}},'serialNumber':{'value':{'text':'SERIAL" + n + "'}},"
                        + "'legacyIdentifiers':{'dmsIdentifier':{'deviceType':{'value':{'text':'TYPE" + n + "'}}}},'displayCategories':{'primary':{'value':'ALEXA_VOICE_ENABLED'}}}";
    }

    static String all(boolean full) {
        return String.join(",", unit(1, "Studio Dot", full), unit(2, "Attic Dot", full), unit(3, "Right Half", full), unit(4, "Garage", full));
    }

    static HttpServer serve() throws IOException {
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/", x -> {
            String path = x.getRequestURI().getPath(), body = new String(x.getRequestBody().readAllBytes(), StandardCharsets.UTF_8), reply = "{}";
            int code = 200;
            synchronized (asked) {
                asked.add(path);
                cookies.add(String.valueOf(x.getRequestHeaders().getFirst("Cookie")));
                bodies.add(body);
            }
            if (path.endsWith("/nexus/v1/graphql")) {
                String endpoints = body.contains("getEndpointFeatures")
                        ? "{'endpointId':'e4','features':[{'name':'connectivity','properties':[{'reachabilityStatusValue':'UNREACHABLE'}]}]}"
                        : all(false);
                reply = "[{'data':{'listEndpoints':{'endpoints':[" + endpoints + "]}}}]";
                x.getResponseHeaders().add("Set-Cookie", "csrf=123; Path=/; Secure");
            } else if (path.endsWith("/api/devices-v2/device")) reply = "{'devices':[" + all(true) + "]}";
            else if (path.endsWith("/api/behaviors/entities"))
                reply = "[{'id':'SPOTIFY','availability':'AVAILABLE','supportedProperties':['Alexa.Music.PlaySearchPhrase']}]";
            else if (path.endsWith("/auth/token"))
                reply = body.contains("requested_token_type=auth_cookies")
                        ? "{'response':{'tokens':{'cookies':{'.amazon.com':[{'Name':'at-main','Value':'\\\"new\\\"'},{'Name':'session-token','Value':'fresh'}]}}}}"
                        : "{'access_token':'ACCESS'}";
            else if (path.endsWith("/auth/register")) {
                if (body.contains("BADCODE")) {
                    code = 400;
                    reply = "{'response':{'error':{'message':'Invalid code'}}}";
                } else reply = "{'response':{'success':{'tokens':{'mac_dms':{'adp_token':'a','device_private_key':'k'},'store_authentication_cookie':{'cookie':'st'},"
                        + "'bearer':{'access_token':'x','refresh_token':'r','expires_in':'3600'},'website_cookies':[{'Name':'at-main','Value':'\\\"web\\\"'}]},"
                        + "'extensions':{'device_info':{'device_serial_number':'S'},'customer_info':{'home_region':'NA'}}}}}";
            } else if (path.endsWith("/api/welcome")) reply = "{'alexaHostName':'alexa.amazon.de'}";
            else if (path.endsWith("/api/users/me")) reply = "{'id':'CUSTOMER','countryOfResidence':'DE'}";
            else if (path.endsWith("/capabilities")) code = 204;
            else if (path.endsWith("/api/behaviors/preview")) {
                previews++;
                if (preview.equals("refused") || preview.equals("refused-once") && previews == 1) code = 401;
                if (preview.equals("broken")) code = 500;
                if (preview.equals("hang"))
                    try {
                        Thread.sleep(13000);
                    } catch (InterruptedException e) {
                        return;
                    }
            } else code = 404;
            byte[] out = reply.replace('\'', '"').getBytes(StandardCharsets.UTF_8);
            x.sendResponseHeaders(code, code == 204 ? -1 : out.length);
            if (code != 204) x.getResponseBody().write(out);
            x.close();
        });
        server.setExecutor(Executors.newCachedThreadPool());
        server.start();
        return server;
    }

    static final String LOGIN = Json.write(Json.of("refresh_token", "r", "website_cookies", Json.of("at-main", "old"),
            "store_authentication_cookie", Json.of("cookie", "st"), "account_customer_id", "CUSTOMER", "site", "https://www.amazon.com",
            "echo", "SERIAL1", "echoName", "Studio Dot"));
    static final List<String> saved = new ArrayList<>();

    static Alexa alexa(String login, String origin) {
        Alexa a = new Alexa(login, saved::add);
        a.origin = origin;
        asked.clear();
        cookies.clear();
        bodies.clear();
        saved.clear();
        previews = 0;
        preview = "ok";
        return a;
    }

    static String failed(Alexa a, String order) {
        try {
            a.send(order);
            return "";
        } catch (IOException e) {
            return e.getMessage();
        }
    }

    static long count(String end) { return asked.stream().filter(p -> p.endsWith(end)).count(); }

    static Map<?, ?> sent() {
        Map<String, Object> body = Json.object(bodies.get(asked.lastIndexOf("/alexa.amazon.com/api/behaviors/preview")));
        body.put("sequenceJson", Json.object((String) body.get("sequenceJson")));
        return body;
    }

    @SuppressWarnings("unchecked")
    static void verdicts(Map<String, Object> reference) throws Exception {
        List<List<Object>> sentences = (List<List<Object>>) reference.get("sentences");
        List<String> wrong = new ArrayList<>();
        for (List<Object> row : sentences) {
            String text = (String) row.get(0);
            String[] song = Alexa.song(text);
            List<Object> got = Arrays.asList(text, Alexa.allowed(text), Alexa.harmless(text), song == null ? null : Arrays.asList(song), Alexa.hush(text));
            if (!got.equals(row)) wrong.add(row + " is " + got);
        }
        check(wrong.isEmpty(), String.join("\n", wrong));
        Alexa a = new Alexa(LOGIN, s -> {});
        a.units = new LinkedHashMap<>();
        a.units.put("SERIAL1", new Alexa.Unit("", "SERIAL1", "T", "ECHO", List.of(), true)); // the chosen one
        for (String name : (List<String>) reference.get("names")) a.units.put(name, new Alexa.Unit(name, name, "T", "ECHO", List.of(), true));
        for (List<Object> row : (List<List<Object>>) reference.get("echos")) {
            String got;
            try {
                got = a.echo((String) row.get(0)).name();
            } catch (IOException e) {
                got = null;
            }
            check(Objects.equals(got, row.get(1)), row + " is " + got);
        }
        System.out.println(sentences.size() + " sentences and " + ((List<?>) reference.get("echos")).size() + " Echo names as in Python");
    }

    static void states() {
        String[][] house = {
            // name, category, power, reachability, brightness, kind, state
            {"Lamp A", "SMARTPLUG", "ON", "OK", null, "light", "on"}, {"Foyer", "SMARTPLUG", "OFF", "OK", null, "plug", "off"},
            {"Bed", "LIGHT", "ON", "OK", "40", "light", "on, brightness 40%"}, {"Deck Lights", "SMARTPLUG", "", "UNREACHABLE", null, "light", "offline"},
            {"Front\\nDoor", "CAMERA", null, "OK", null, "camera", "online"}, {"Porch", "LIGHT", "", null, null, "light", "unknown"},
            {"Old", "LIGHT", "ON", "UNREACHABLE", null, "light", "offline"}};
        for (String[] h : house) {
            Map<String, Object> e = Json.object("{\"friendlyNameObject\":{\"value\":{\"text\":\"" + h[0] + "\"}},\"displayCategories\":{\"primary\":{\"value\":\"" + h[1] + "\"}}}");
            List<Object> features = new ArrayList<>();
            if (h[2] != null) features.add(Json.of("name", "power", "properties", List.of(h[2].isEmpty() ? Json.of() : Json.of("powerStateValue", h[2]))));
            if (h[3] != null) features.add(Json.of("name", "connectivity", "properties", List.of(Json.of("reachabilityStatusValue", h[3]))));
            if (h[4] != null) features.add(Json.of("name", "brightness", "properties", List.of(Json.of("brightnessStateValue", Double.valueOf(h[4])))));
            Alexa.Device d = Alexa.device(e, features);
            check(d.kind().equals(h[5]) && d.state().equals(h[6]) && d.switchable() == (h[2] != null), d);
        }
        check(Alexa.device(Json.object("{\"friendlyNameObject\":{\"value\":{\"text\":\"app\"}},\"displayCategories\":{\"primary\":{\"value\":\"APPLICATION\"}}}"), List.of()) == null, "app");
    }

    public static void main(String[] args) throws Exception {
        // The desktop JDK would reuse a connection that the fake has closed; Android honors "Connection: close" by itself.
        System.setProperty("http.keepAlive", "false");
        Map<String, Object> reference = Json.object(new String(Files.readAllBytes(Path.of(args[0]))));
        verdicts(reference);
        states();
        if (args.length > 1) return; // on Android: it has no HttpServer

        String url = Alexa.signInUrl("ABC", "verifier");
        check(url.startsWith("https://www.amazon.com/ap/signin?openid.return_to=https%3A%2F%2Fwww.amazon.com%2Fap%2Fmaplanding&")
                && url.contains("openid.oa2.client_id=device%3A41424323413249564c5635564d32573831&")
                && url.contains("openid.oa2.code_challenge=iMnq5o6zALKXGivsnlom_0F5_WYda32GHkxlV7mq7hQ&"), url);
        check(Alexa.amazon("www.amazon.com") && Alexa.amazon("amazon.co.uk") && !Alexa.amazon("amazon.com.evil.org")
                && !Alexa.amazon("evilamazon.com") && !Alexa.amazon(null), "hosts");

        HttpServer server = serve();
        String origin = "http://127.0.0.1:" + server.getAddress().getPort();

        Map<?, ?> library = (Map<?, ?>) reference.get("bodies");
        String[][] orders = {{"text", "turn off the lights"}, {"song", "Play Thriller by Michael Jackson on the Studio Dot."},
                {"stop", "Stop the music on the Studio Dot."}, {"pair", "turn off the lights"}};
        for (String[] o : orders) {
            Alexa a = alexa(o[0].equals("pair") ? LOGIN.replace("\"SERIAL1\"", "\"SERIAL2\"") : LOGIN, origin);
            a.send(o[1]);
            check(sent().equals(library.get(o[0])), o[0] + ": " + sent() + " not " + library.get(o[0]));
            check(cookies.stream().allMatch(c -> c.contains("at-main=old") && c.contains("session-token=st") && c.contains("lc-acbit=en-US")), cookies);
        }

        Alexa a = alexa(LOGIN, origin);
        check(a.ready() && a.echoName().equals("Studio Dot"), "ready");
        check(a.echos().equals(List.of(new Alexa.Echo("Studio Dot", "SERIAL1", true), new Alexa.Echo("Attic Dot", "SERIAL2", true),
                new Alexa.Echo("Right Half", "SERIAL3", true), new Alexa.Echo("Garage", "SERIAL4", false))), "echos");
        check(failed(a, "order paper towels").startsWith("Freefall only sends") && count("/preview") == 0, "sale");
        check(failed(a, "play Thriller on the garage echo").equals("Garage is offline."), "offline");
        check(failed(a, "stop the music on the kitchen dot").startsWith("No Echo is called the kitchen dot. There are Studio Dot, ")
                && count("/preview") == 0, "unknown echo");
        check(a.devices().size() == 4, "devices");

        a = alexa(LOGIN, origin);
        preview = "refused-once";
        a.send("turn off the lights");
        check(count("/preview") == 2 && count("/auth/token") == 1, asked);
        String cookie = cookies.get(asked.size() - 1);
        check(cookie.contains("at-main=new") && cookie.contains("session-token=fresh") && cookie.contains("csrf=123"), cookie);
        check(saved.size() == 1 && saved.get(0).contains("\"at-main\":\"new\"") && saved.get(0).contains("\"cookie\":\"fresh\""), "save");

        a = alexa(LOGIN, origin);
        preview = "refused";
        check(failed(a, "turn off the lights").equals("Amazon did not accept the login. Sign in again.") && count("/preview") == 2, asked);

        a = alexa(LOGIN, origin);
        preview = "broken";
        check(failed(a, "turn off the lights").startsWith("Alexa did not confirm it") && count("/preview") == 1 && count("/auth/token") == 0, asked);

        a = alexa(LOGIN, "http://127.0.0.1:1");
        check(failed(a, "turn off the lights").equals("Amazon cannot be reached."), "no connection");

        a = alexa(null, origin);
        check(!a.ready() && failed(a, "turn off the lights").equals("Alexa is not set up."), "signed out");
        try {
            a.register("S", "v", "BADCODE", Alexa.startCookies());
            check(false, "bad code");
        } catch (IOException e) {
            check(e.getMessage().equals("Amazon did not accept the sign-in: Invalid code") && !a.signedIn() && saved.isEmpty(), e.getMessage());
        }
        a = alexa(null, origin);
        a.register("S", "v", "CODE", Alexa.startCookies());
        check(a.signedIn() && !a.ready() && saved.size() == 1, "registered");
        Map<String, Object> login = Json.object(saved.get(0));
        check(login.get("site").equals("https://www.amazon.de") && login.get("account_customer_id").equals("CUSTOMER")
                && login.get("refresh_token").equals("r") && login.get("access_token").equals("ACCESS")
                && ((Map<?, ?>) login.get("website_cookies")).get("at-main").equals("new"), "login");
        check(cookies.get(0).contains("frc=") && cookies.get(0).contains("map-md=") && cookies.get(1).contains("at-main=web"), "sign-in cookies");
        check(cookies.get(asked.indexOf("/api.amazonalexa.com/v1/devices/@self/capabilities")).equals("null"), "no cookies to other hosts");
        check(Json.object(bodies.get(asked.indexOf("/api.amazonalexa.com/v1/devices/@self/capabilities"))).containsKey("capabilities"), "capabilities");
        a.choose(new Alexa.Echo("Studio Dot", "SERIAL1", true));
        check(a.ready() && new Alexa(saved.get(1), s -> {}).echoName().equals("Studio Dot"), "chosen");

        // last: the fake is still asleep on this one when it ends
        a = alexa(LOGIN, origin);
        preview = "hang";
        check(failed(a, "turn off the lights").equals("Alexa did not confirm it, so it may or may not have happened."), "timeout");
        check(count("/preview") == 1 && count("/auth/token") == 0, asked);

        server.stop(0);
        System.out.println("AlexaTest: ok");
        System.exit(0);
    }
}
