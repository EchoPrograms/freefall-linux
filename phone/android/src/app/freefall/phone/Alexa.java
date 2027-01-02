// The Amazon sign-in and requests are ported from aioamazondevices, Copyright 2024 Simone Chemelli and contributors,
// SPDX-License-Identifier: Apache-2.0. The rules for what Alexa may be told are those of Freefall's gui/alexa.py.
package app.freefall.phone;

import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.util.*;
import java.util.function.Consumer;
import java.util.regex.*;
import java.util.zip.GZIPInputStream;

/** Lights and songs through Alexa without the laptop: Alexa gets the plain sentence a person would say to an Echo. */
final class Alexa {
    record Device(String name, String kind, String state, boolean switchable) {}
    record Echo(String name, String serial, boolean online) {}

    // What Alexa may be told. Keep in step with gui/alexa.py: test/alexa_reference.py compares the two.

    private static final int FLAGS = flags();

    /** Python's \b, \w, \s and dot. Android's engine has the first three anyway and refuses the flag for them. */
    private static int flags() {
        try {
            Pattern.compile("", Pattern.UNICODE_CHARACTER_CLASS);
            return Pattern.UNICODE_CHARACTER_CLASS | Pattern.UNIX_LINES;
        } catch (IllegalArgumentException android) {
            return Pattern.UNIX_LINES;
        }
    }

    private static Pattern re(String source) { return Pattern.compile(source, FLAGS); }

    private static final String LIGHT_SOURCE = "\\b(?:(?:head|night|spot|flood|down|up|back|porch|desk|table|floor|ceiling|bed|side|wall)?(?:light|lamp)s?"
            + "|light ?(?:bulb|strip)s?|bulbs?|leds?|chandeliers?|lanterns?)\\b";
    private static final Pattern LIGHT = re(LIGHT_SOURCE), OWNED_LIGHT = re("(?:\\b\\w+ )?" + LIGHT_SOURCE),
            // Not open, start or activate: they begin skills and routines.
            ORDER = re("(?:turn|switch|dim|brighten|darken|set|make|put|change|raise|lower|increase|decrease|close|shut|stop|pause|resume|play|(?:un)?mute)\\b"),
            LEAD = re("^(?:(?:please|can you|could you|will you|would you|hey|alexa)\\b[ ,]*)+"),
            // Where a word that was misheard could let somebody in, do damage or reach other people.
            MORE = re("\\b(?:(?:un)?lock|(?:front|back)?door|garage|gate|window|alarm|(?:dis)?arm|security|camera|oven|stove|cooker|heater|heating"
                    + "|thermostat|fire|fireplace|plug|outlet|socket|freezer|fridge|water|valve|pump|kettle|iron|router|call|message|text|send"
                    + "|announce|drop(?:ping)?[ -]?in|skill|routine|delete|remove|everything|(?:all|every) (?:\\w+ )?device)(?:s|es|ed|ing)?\\b"),
            // Nothing may be bought. A list of buying words never ends, so an order must also start like one for a device.
            DEVICE = re("(?:turn|switch|dim|brighten|darken|set|make|put|change|raise|lower|increase|decrease|open|close|shut|(?:un)?lock"
                    + "|(?:dis)?arm|start|stop|pause|resume|play|(?:un)?mute|activate|deactivate|announce)\\b"),
            BUY = re("\\b(?:(?:re|pre)?-?(?:buy|order|purchas)\\w*|bought|shop\\w*|cart|basket|check ?out|pay\\w*|paid|spend\\w*|subscri\\w*|trial|membership"
                    + "|rent\\w*|donat\\w*|tip|gift\\w*|reserv\\w*|book(?! ?(?:light|lamp|shelf|case))\\w*|deliver\\w*|deals?|upgrade|add|get|grab|need|want)\\b"),
            SECOND = re("[.!?;\\n]\\s*\\S");
    private static final String ECHO = "(?:[\\w'-]+ ){0,4}?(?:dot|alexa|echo(?: (?:dot|show|pop|spot|studio|flex|plus))?)";
    private static final Pattern
            SONG = re("(?:(?:tell|ask) alexa to )?(?:play (?<song>.+) on (?<echo>" + ECHO + ")|on (?<echo2>" + ECHO + "),? play (?<song2>.+))"),
            HUSH = re("(?:(?:tell|ask) alexa to )?(?:(?:(?:stop|pause)(?: playing)?|turn off|shut off)(?: (?:the |my |this |that )?(?:music|songs?|playback|spotify))? on (?<echo>" + ECHO + ")"
                    + "|on (?<echo2>" + ECHO + "),? (?:stop|pause)(?: playing)?(?: (?:the |my )?(?:music|songs?|playback|spotify))?)"),
            SPOTIFY = re(",? (?:on|from|with|using) spotify\\b"),
            OTHERS = re("\\b(?:on|from|with|using) (?:amazon music|i ?heart ?radio|tune ?in|my library|apple music|youtube|pandora)\\b"),
            // What needs to know the conversation, and what is no music.
            NO_SONG = re("(?:it|this|that|these|those|them)(?: (?:songs?|ones?|tracks?|again|now))*|the (?:next|previous|last|same) (?:song|one|track)(?: again)?"
                    + "|.*\\b(?:podcast|audio ?book|radio|news|movie|video|episode|game)s?"),
            PLEASE = re(",? please$"), COMMA_AFTER_ECHO = re("^(on " + ECHO + "), "), ON_ECHO = re("\\bon " + ECHO + "\\b"),
            SENTENCES = re("[!?;\\n]|(?<!\\b[mds][rst])(?<!\\bmrs)(?<!\\bft)(?<!\\bvs)(?<!\\bfeat)\\.\\s");
    // steps() of gui/ahead.py, as far as it takes to count them.
    private static final String VERB = "open|launch|start|go|switch|bring|show|scroll|zoom|click|press|select|search|find|look|play|pause|focus|minimi[sz]e|maximi[sz]e"
            + "|type|write|enter|send|submit|reply|close|quit|delete|remove|copy|paste|drag|move|save|download|create|make|add|turn|set|draw|tell|read|check|change";
    private static final Pattern MARK = re("[.,;!?]+(?=\\s|$)"), THEN = re("\\s*\\|\\s*(and|then)\\b"),
            NEXT = re("\\s+(?:and then|and|then|after that)\\s+(?=(?:please |also |just )*(?:" + VERB + ")\\b)|\\s*\\|\\s*(?=(?:" + VERB + ")\\b)"),
            GAP = re("[\\s|]+"), SPACES = re("\\s+");

    private static String trim(String s, String off) {
        int a = 0, b = s.length();
        while (a < b && off.indexOf(s.charAt(a)) >= 0) a++;
        while (b > a && off.indexOf(s.charAt(b - 1)) >= 0) b--;
        return s.substring(a, b);
    }

    private static String order(String text) {
        return LEAD.matcher(trim(text.toLowerCase(Locale.ROOT).replace('’', '\''), " .!?,")).replaceAll("");
    }

    private static int steps(String text) {
        text = text.toLowerCase(Locale.ROOT).replace('’', '\'').replace("after that", "then");
        text = trim(MARK.matcher(text).replaceAll(" | "), " |");
        text = THEN.matcher(text).replaceAll(" $1");
        int n = 0;
        for (String part : NEXT.split(text, -1))
            if (!GAP.matcher(part).replaceAll(" ").isBlank()) n++;
        return n;
    }

    private static int length(String s) { return s.codePointCount(0, s.length()); }

    /** {"thriller", "the master dot"} of "play Thriller on the Master Dot", or null. It only ever becomes a search in Spotify. */
    static String[] song(String text) {
        String order = SPOTIFY.matcher(PLEASE.matcher(order(text)).replaceAll("")).replaceAll("");
        order = COMMA_AFTER_ECHO.matcher(order).replaceAll("$1 "); // This comma begins no second step.
        if (length(text) > 120 || OTHERS.matcher(order).find() || steps(order) != 1 || SENTENCES.matcher(order).find()) return null;
        Matcher m = SONG.matcher(order);
        if (!m.matches()) return null;
        String title = trim(m.group("song") != null ? m.group("song") : m.group("song2"), " ,");
        String echo = m.group("echo") != null ? m.group("echo") : m.group("echo2");
        // Two Echos are two orders, or a correction.
        return title.isEmpty() || NO_SONG.matcher(title).matches() || ON_ECHO.matcher(title).find() ? null : new String[] {title, echo};
    }

    /** "the master dot" of "stop the music on the Master Dot", or null. */
    static String hush(String text) {
        Matcher m = HUSH.matcher(PLEASE.matcher(order(text)).replaceAll(""));
        return !m.matches() ? null : m.group("echo") != null ? m.group("echo") : m.group("echo2");
    }

    /** What may reach Alexa at all, even after a yes. */
    static boolean allowed(String text) {
        if (song(text) != null || hush(text) != null) return true;
        String order = order(text);
        return DEVICE.matcher(order).lookingAt() && !BUY.matcher(order).find() && !SECOND.matcher(order).find();
    }

    /** An order that runs without a question: they gave it already. */
    static boolean harmless(String text) {
        if (song(text) != null || hush(text) != null) return true;
        String order = order(text);
        // "The garage light" is a light.
        return length(text) <= 120 && allowed(text) && ORDER.matcher(order).lookingAt() && !MORE.matcher(OWNED_LIGHT.matcher(order).replaceAll("light")).find();
    }

    /** What is left of an Echo's name once the words every one has are gone. */
    private static String key(String name) {
        return words(name.toLowerCase(Locale.ROOT).replaceAll("['’]", "").replaceAll("\\b(?:the|my|echo|dot|alexa)\\b", ""));
    }

    private static String words(String s) { return SPACES.matcher(s).replaceAll(" ").strip(); }

    /** difflib's SequenceMatcher: the characters in matching blocks. */
    private static int matching(String a, String b) {
        int best = 0, i = 0, j = 0;
        int[] run = new int[b.length() + 1];
        for (int x = 0; x < a.length(); x++)
            for (int y = b.length() - 1; y >= 0; y--) {
                run[y + 1] = a.charAt(x) == b.charAt(y) ? run[y] + 1 : 0;
                int k = run[y + 1];
                // The longest, then the one that starts first in a, then in b.
                if (k > best || k == best && k > 0 && x - k + 1 == i && y - k + 1 < j) {
                    best = k;
                    i = x - k + 1;
                    j = y - k + 1;
                }
            }
        return best == 0 ? 0 : best + matching(a.substring(0, i), b.substring(0, j)) + matching(a.substring(i + best), b.substring(j + best));
    }

    /** get_close_matches(spoken, names, 1, 0.75) of Python, on keys: the closest name, or null. */
    static String close(String spoken, Collection<String> names) {
        String found = null;
        double top = 0.75;
        for (String name : names) {
            int length = name.length() + spoken.length();
            double ratio = length == 0 ? 1 : 2.0 * matching(name, spoken) / length;
            if (ratio > top || ratio == top && (found == null || name.compareTo(found) > 0)) {
                top = ratio;
                found = name;
            }
        }
        return found;
    }

    // Amazon

    private static final String UNSURE = "Alexa did not confirm it, so it may or may not have happened.",
            SILENT = "Alexa did not answer. Nothing was sent.", UNREACHABLE = "Amazon cannot be reached.",
            REFUSED = "Amazon did not accept the login. Sign in again.", GARBLED = "Amazon gave an answer that Freefall could not read.";
    private static final String APP_VERSION = "2.2.798175.0", APP_NAME = "Amazon Alexa", BUNDLE = "com.amazon.echo",
            DEVICE_TYPE = "A2IVLV5VM2W81", OS = "27.3.1", SDK = "6.20.0", LIBRARY = "AioAmazonDevices",
            APP_AGENT = "AmazonWebView/" + APP_NAME + "/" + APP_VERSION + "/iOS/" + OS + "/iPhone",
            BROWSER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/152.0.0.0 Safari/537.36 Edg/152.0.0.0";
    /** Devices with a microphone that take no orders: apps, headsets, cars, televisions of others. */
    private static final Set<String> IGNORED = Set.of((DEVICE_TYPE + " A133UZ2CB0IB8 A14AIWB3T3AS1Z A15ERDAKK5HQQG A18BI6KPKDOEI4 A189LTZOO5ZTGA A1L4KDRIILU6N9 A1NPP2J03FTS0I"
            + " A1NQ0LXWBGVQS9 A1P7E7V3FCZKU6 A1RTAM01W29CUP A1X5IB2CRN3E8G A21Z3CGI8UIP0F A23ZD3FSVQM5EE A28X5U5THTXXM1 A2IJJ9QXVOSYK0 A2M9HB23M9MSSM A2QDHDQIWC2LTG"
            + " A2TF17PFR55MTB A2Y04QPFCANLPQ A31PMVIWCRNTX2 A3BW5ZVFHRCQPO A3GZUE7F9MEB4U A3HVREY4JWAZ6K A3KOTUS4DKHU1W A3PAHYZLPKL73D A3SSG6GR8UU7SN A7S41FQ5TWBC9"
            + " AHL4H6CKH3AUP AKOAGQTKAS9YB AN630UQPG2CA4 APHEAY6LX7T13 AYHO3NTIQQ04G").split(" "));
    private static final String DEVICE_QUERY = "query getDevicesBaseData { listEndpoints(listEndpointsInput: {includeHouseholdDevices: true}) { endpoints {"
            + " endpointId: id friendlyNameObject { value { text } } model { value { text } } serialNumber { value { text } } displayCategories { primary { value } }"
            + " alexaEnabledMetadata { category } legacyIdentifiers { dmsIdentifier { deviceType { value { text } } } } } } }",
            FEATURE_QUERY = "query getEndpointFeatures($endpointIds: [String]!) { listEndpoints(listEndpointsInput: {latencyTolerance: LOW, endpointIds: $endpointIds,"
            + " includeHouseholdDevices: true}) { endpoints { endpointId: id features { name properties { name error { type message }"
            + " ... on Reachability { reachabilityStatusValue } ... on Power { powerStateValue } ... on Brightness { brightnessStateValue } } } } } }";
    /** What the Alexa app says it can do, told once at sign-in. */
    private static final String CAPABILITIES = """
{"legacyFlags":{"SUPPORTS_COMMS":true,"SUPPORTS_ARBITRATION":true,"SCREEN_WIDTH":1170,"SUPPORTS_SCRUBBING":true,"SPEECH_SYNTH_SUPPORTS_TTS_URLS":false,"SUPPORTS_HOME_AUTOMATION":true,"SUPPORTS_DROPIN_OUTBOUND":true,"FRIENDLY_NAME_TEMPLATE":"VOX","SUPPORTS_SIP_OUTBOUND_CALLING":true,"VOICE_PROFILE_SWITCHING_DISABLED":true,"SUPPORTS_LYRICS_IN_CARD":false,"SUPPORTS_DATAMART_NAMESPACE":"Vox","SUPPORTS_VIDEO_CALLING":true,"SUPPORTS_PFM_CHANGED":true,"SUPPORTS_TARGET_PLATFORM":"TABLET","SUPPORTS_SECURE_LOCKSCREEN":false,"AUDIO_PLAYER_SUPPORTS_TTS_URLS":false,"SUPPORTS_KEYS_IN_HEADER":false,"SUPPORTS_MIXING_BEHAVIOR_FOR_AUDIO_PLAYER":false,"AXON_SUPPORT":true,"SUPPORTS_TTS_SPEECHMARKS":true},"envelopeVersion":"20160207","capabilities":[{"version":"0.1","interface":"CardRenderer","type":"AlexaInterface"},{"interface":"Navigation","type":"AlexaInterface","version":"1.1"},{"type":"AlexaInterface","version":"2.0","interface":"Alexa.Comms.PhoneCallController"},{"type":"AlexaInterface","version":"1.1","interface":"ExternalMediaPlayer"},{"type":"AlexaInterface","interface":"Alerts","configurations":{"maximumAlerts":{"timers":2,"overall":99,"alarms":2}},"version":"1.3"},{"version":"1.0","interface":"Alexa.Display.Window","type":"AlexaInterface","configurations":{"templates":[{"type":"STANDARD","id":"app_window_template","configuration":{"sizes":[{"id":"fullscreen","type":"DISCRETE","value":{"value":{"height":1440,"width":3200},"unit":"PIXEL"}}],"interactionModes":["mobile_mode","auto_mode"]}}]}},{"type":"AlexaInterface","interface":"AccessoryKit","version":"0.1"},{"type":"AlexaInterface","interface":"Alexa.AudioSignal.ActiveNoiseControl","version":"1.0","configurations":{"ambientSoundProcessingModes":[{"name":"ACTIVE_NOISE_CONTROL"},{"name":"PASSTHROUGH"}]}},{"interface":"PlaybackController","type":"AlexaInterface","version":"1.0"},{"version":"1.0","interface":"Speaker","type":"AlexaInterface"},{"version":"1.0","interface":"SpeechSynthesizer","type":"AlexaInterface"},{"version":"1.0","interface":"AudioActivityTracker","type":"AlexaInterface"},{"type":"AlexaInterface","interface":"Alexa.Camera.LiveViewController","version":"1.0"},{"type":"AlexaInterface","version":"1.0","interface":"Alexa.Input.Text"},{"type":"AlexaInterface","interface":"Alexa.PlaybackStateReporter","version":"1.0"},{"version":"1.1","interface":"Geolocation","type":"AlexaInterface"},{"interface":"Alexa.Health.Fitness","version":"1.0","type":"AlexaInterface"},{"interface":"Settings","type":"AlexaInterface","version":"1.0"},{"configurations":{"interactionModes":[{"dialog":"SUPPORTED","interactionDistance":{"value":18,"unit":"INCHES"},"video":"SUPPORTED","keyboard":"SUPPORTED","id":"mobile_mode","uiMode":"MOBILE","touch":"SUPPORTED"},{"video":"UNSUPPORTED","dialog":"SUPPORTED","interactionDistance":{"value":36,"unit":"INCHES"},"uiMode":"AUTO","touch":"SUPPORTED","id":"auto_mode","keyboard":"UNSUPPORTED"}]},"type":"AlexaInterface","interface":"Alexa.InteractionMode","version":"1.1"},{"type":"AlexaInterface","configurations":{"catalogs":[{"type":"IOS_APP_STORE","identifierTypes":["URI_HTTP_SCHEME","URI_CUSTOM_SCHEME"]}]},"version":"0.2","interface":"Alexa.Launcher"},{"interface":"System","version":"1.4","type":"AlexaInterface"},{"interface":"Alexa.IOComponents","type":"AlexaInterface","version":"1.4"},{"type":"AlexaInterface","interface":"Alexa.FavoritesController","version":"1.0"},{"version":"1.1","type":"AlexaInterface","interface":"Alexa.Mobile.Push","configurations":{"supportedEventFormats":[{"name":"smarthome-events","version":"1.0.0"}]}},{"type":"AlexaInterface","interface":"Alexa.Notifications.Multipart","version":"1.0"},{"type":"AlexaInterface","interface":"Alexa.Notifications.External","version":"1.0"},{"type":"AlexaInterface","interface":"InteractionModel","version":"1.2"},{"interface":"Alexa.PlaylistController","type":"AlexaInterface","version":"1.0"},{"interface":"SpeechRecognizer","type":"AlexaInterface","version":"2.1"},{"interface":"AudioPlayer","type":"AlexaInterface","version":"1.3"},{"type":"AlexaInterface","version":"3.1","interface":"Alexa.RTCSessionController"},{"interface":"VisualActivityTracker","version":"1.1","type":"AlexaInterface"},{"interface":"Alexa.PlaybackController","version":"1.0","type":"AlexaInterface"},{"type":"AlexaInterface","interface":"Alexa.SeekController","version":"1.0"},{"interface":"Alexa.Comms.MessagingController","type":"AlexaInterface","version":"1.0"}]}
""";

    private static final class Refused extends IOException {
        private static final long serialVersionUID = 1;
        Refused() { super(REFUSED); }
    }

    private static final class NoConnect extends IOException {
        private static final long serialVersionUID = 1;
        NoConnect() { super(UNREACHABLE); }
    }

    private record Reply(int code, String body) {}
    /** An Echo, or another device that can be spoken to. */
    record Unit(String name, String serial, String type, String family, List<String> members, boolean online) {}
    private interface Call<T> { T run() throws IOException; }

    private final Consumer<String> save;
    private volatile Map<String, Object> data; // the login, never changed in place; null when signed out
    private Map<String, String> first = Map.of(); // the cookies before there is a login
    private String csrf;
    Map<String, Unit> units; // by serial, as last seen
    String origin; // tests only: requests go to origin/host/path

    Alexa(String saved, Consumer<String> save) {
        this.save = save;
        if (saved != null)
            try {
                data = Json.object(saved);
            } catch (IllegalArgumentException e) {
                data = null; // sign in anew
            }
    }

    boolean signedIn() {
        Map<String, Object> d = data;
        return d != null && d.get("refresh_token") instanceof String && d.get("website_cookies") instanceof Map;
    }

    boolean ready() { return signedIn() && !echoName().isEmpty(); }

    String echoName() {
        Map<String, Object> d = data;
        return d == null || Json.str(d, "echo").isEmpty() ? "" : Json.str(d, "echoName");
    }

    private void keep(Object... pairs) {
        Map<String, Object> d = new LinkedHashMap<>(data);
        for (int k = 0; k < pairs.length; k += 2) d.put((String) pairs[k], pairs[k + 1]);
        data = d;
        if (first.isEmpty()) save.accept(Json.write(d)); // a sign-in saves once, at its end
    }

    private static Object at(Object o, String... path) {
        for (String key : path) o = o instanceof Map<?, ?> m ? m.get(key) : null;
        return o;
    }

    private static String str(Object o, String... path) { return at(o, path) instanceof String s ? s : ""; }

    private static List<?> list(Object o, String... path) { return at(o, path) instanceof List<?> l ? l : List.of(); }

    private String domain() {
        Map<String, Object> d = data;
        String site = d == null ? "" : Json.str(d, "site");
        String domain = site.replace("https://www.amazon.", "").toLowerCase(Locale.ROOT);
        return amazon("amazon." + domain) ? domain : "com";
    }

    static boolean amazon(String host) {
        return host != null && host.matches("(?:[a-z0-9-]+\\.)*amazon\\.(?:com|ca|com\\.mx|com\\.br|co\\.uk|de|fr|it|es|in|co\\.jp|com\\.au|nl|se|pl|com\\.tr|ae|sa|eg|sg|com\\.be)");
    }

    private String language() {
        return switch (domain()) {
            case "ca" -> "en-CA";
            case "com.mx" -> "es-MX";
            case "com.br" -> "pt-BR";
            case "co.uk" -> "en-GB";
            case "de" -> "de-DE";
            case "fr" -> "fr-FR";
            case "it" -> "it-IT";
            case "es" -> "es-ES";
            case "in" -> "hi-IN";
            case "co.jp" -> "ja-JP";
            case "com.au" -> "en-AU";
            case "nl" -> "nl-NL";
            case "se" -> "sv-SE";
            case "pl" -> "pl-PL";
            case "com.tr" -> "tr-TR";
            case "ae" -> "ar-AE";
            case "sa" -> "ar-SA";
            case "eg" -> "ar-EG";
            case "sg" -> "en-SG";
            case "com.be" -> "nl-BE";
            default -> "en-US";
        };
    }

    private String cookies() {
        Map<String, Object> d = data;
        Map<String, Object> all = new LinkedHashMap<>(first);
        if (d != null && d.get("website_cookies") instanceof Map<?, ?> m) {
            all.clear();
            m.forEach((k, v) -> all.put((String) k, v));
            String session = str(d, "store_authentication_cookie", "cookie");
            if (!session.isEmpty()) all.put("session-token", session);
            all.put("lc-acbit", language());
        }
        if (csrf != null) all.put("csrf", csrf);
        StringJoiner out = new StringJoiner("; ");
        all.forEach((k, v) -> out.add(k + "=" + v));
        return out.toString();
    }

    /** One request, never repeated. NoConnect: nothing was sent. Another IOException: it may have arrived. */
    private Reply http(String method, String url, String body, String type, String agent, String bearer, boolean wantBody) throws IOException {
        URL real = URI.create(url).toURL();
        HttpURLConnection c;
        try {
            c = (HttpURLConnection) (origin == null ? real : URI.create(origin + "/" + real.getHost() + real.getFile()).toURL()).openConnection();
            c.setConnectTimeout(8000);
            c.setReadTimeout(12000);
            c.setInstanceFollowRedirects(false);
            c.setRequestMethod(method);
            c.setRequestProperty("User-Agent", agent);
            c.setRequestProperty("Accept-Charset", "utf-8");
            c.setRequestProperty("Accept-Encoding", "gzip");
            c.setRequestProperty("Accept-Language", language());
            c.setRequestProperty("Connection", "close");
            c.setRequestProperty("x-amzn-client", "github.com/chemelli74/aioamazondevices");
            c.setRequestProperty("x-amzn-build-version", "18.6.0");
            if (bearer != null) c.setRequestProperty("Authorization", "Bearer " + bearer);
            if (csrf != null) c.setRequestProperty("csrf", csrf);
            // Cookies are the login: only for https hosts of the account's own Amazon.
            if (real.getProtocol().equals("https") && real.getHost().endsWith(".amazon." + domain())) c.setRequestProperty("Cookie", cookies());
            byte[] out = body == null ? null : body.getBytes(StandardCharsets.UTF_8);
            if (out != null) {
                c.setDoOutput(true);
                c.setRequestProperty("Content-Type", type);
                c.setFixedLengthStreamingMode(out.length); // also keeps the platform from sending it a second time
            }
            c.connect();
        } catch (IOException e) {
            throw new NoConnect();
        }
        try {
            if (body != null)
                try (OutputStream o = c.getOutputStream()) {
                    o.write(body.getBytes(StandardCharsets.UTF_8));
                }
            int code = c.getResponseCode();
            if (code < 0) throw new IOException("no reply");
            for (Map.Entry<String, List<String>> h : c.getHeaderFields().entrySet())
                if ("set-cookie".equalsIgnoreCase(h.getKey()))
                    for (String v : h.getValue())
                        if (v.startsWith("csrf=")) csrf = v.substring(5).split(";", 2)[0];
            String location = c.getHeaderField("Location");
            if (code == 401 || code == 403 || code / 100 == 3 && location != null && location.contains("/ap/signin")) throw new Refused();
            String text = "";
            InputStream in = wantBody ? code < 400 ? c.getInputStream() : c.getErrorStream() : null;
            if (in != null)
                try (InputStream plain = "gzip".equalsIgnoreCase(c.getContentEncoding()) ? new GZIPInputStream(in) : in) {
                    text = new String(plain.readAllBytes(), StandardCharsets.UTF_8);
                }
            return new Reply(code, text);
        } finally {
            c.disconnect();
        }
    }

    private static String busy(int code) {
        return code == 429 ? "Amazon got too many requests. Try again in a moment." : "Alexa failed (error " + code + ").";
    }

    /** The JSON of a good reply; an array comes as "list". */
    private static Map<String, Object> json(Reply r) throws IOException {
        if (r.code() != 200) throw new IOException(busy(r.code()));
        String body = r.body().strip();
        return Json.object(body.startsWith("[") ? "{\"list\":" + body + "}" : body);
    }

    private Reply ask(String method, String url, String body, String type, String agent, String bearer) throws IOException {
        try {
            return http(method, url, body, type, agent, bearer, true);
        } catch (Refused | NoConnect e) {
            throw e;
        } catch (IOException e) {
            throw new IOException("Alexa did not answer.");
        }
    }

    private Map<String, Object> get(String path) throws IOException {
        return json(ask("GET", "https://alexa.amazon." + domain() + "/" + path, null, null, BROWSER_AGENT, null));
    }

    private static String form(Map<String, String> fields) {
        StringJoiner out = new StringJoiner("&");
        fields.forEach((k, v) -> out.add(URLEncoder.encode(k, StandardCharsets.UTF_8) + "=" + URLEncoder.encode(v, StandardCharsets.UTF_8)));
        return out.toString();
    }

    private Map<String, Object> token(String wanted) throws IOException {
        Map<String, String> f = new LinkedHashMap<>();
        f.put("app_name", APP_NAME);
        f.put("app_version", APP_VERSION);
        f.put("di.sdk.version", SDK);
        f.put("source_token", Json.str(data, "refresh_token"));
        f.put("package_name", BUNDLE);
        f.put("di.hw.version", "iPhone");
        f.put("platform", "iOS");
        f.put("requested_token_type", wanted);
        f.put("source_token_type", "refresh_token");
        f.put("di.os.name", "iOS");
        f.put("di.os.version", OS);
        f.put("current_version", SDK);
        f.put("previous_version", SDK);
        f.put("domain", "www.amazon." + domain());
        Reply r = ask("POST", "https://api.amazon.com/auth/token", form(f), "application/x-www-form-urlencoded", BROWSER_AGENT, null);
        if (r.code() == 400) throw new Refused();
        return json(r);
    }

    /** New website cookies from the token that lasts. */
    private void renew() throws IOException {
        Object domains = at(token("auth_cookies"), "response", "tokens", "cookies");
        Map<String, Object> cookies = new LinkedHashMap<>();
        String session = null;
        if (domains instanceof Map<?, ?> m)
            for (Object one : m.values())
                for (Object cookie : (List<?>) one) {
                    String name = str(cookie, "Name"), value = str(cookie, "Value").replace("\"", "");
                    cookies.put(name, value);
                    if (name.equals("session-token")) session = value;
                }
        if (cookies.isEmpty()) throw new Refused();
        csrf = null;
        units = null;
        if (session == null) keep("website_cookies", cookies);
        else keep("website_cookies", cookies, "store_authentication_cookie", Json.of("cookie", session));
    }

    /** A refusal or no connection means nothing happened: renew the login and try once more. */
    private <T> T retried(Call<T> call) throws IOException {
        if (!signedIn()) throw new IOException("Alexa is not set up.");
        try {
            try {
                return call.run();
            } catch (Refused | NoConnect e) {
                renew();
                return call.run();
            }
        } catch (RuntimeException e) {
            throw new IOException(GARBLED);
        }
    }

    private List<?> graphql(String operation, String query, Map<String, Object> variables) throws IOException {
        Map<String, Object> one = Json.of("operationName", operation, "variables", variables, "query", query);
        String body = Json.write(Json.of("list", List.of(one)));
        body = body.substring(8, body.length() - 1); // the array alone
        Map<String, Object> reply = json(ask("POST", "https://alexa.amazon." + domain() + "/nexus/v1/graphql", body,
                "application/json; charset=utf-8", APP_AGENT, null));
        if (at(list(reply, "list").get(0), "data", "listEndpoints", "endpoints") instanceof List<?> l) return l;
        throw new IOException(GARBLED);
    }

    private Map<Object, List<?>> features(List<String> ids) throws IOException {
        Map<Object, List<?>> found = new HashMap<>();
        if (!ids.isEmpty())
            for (Object s : graphql("getEndpointFeatures", FEATURE_QUERY, Json.of("endpointIds", ids)))
                found.put(at(s, "endpointId"), list(s, "features"));
        return found;
    }

    private static String text(Object o, String key) {
        String t = words(str(o, key, "value", "text"));
        return t.substring(0, t.offsetByCodePoints(0, Math.min(60, length(t))));
    }

    private static Object value(List<?> features, String key) {
        Object found = null;
        for (Object f : features)
            for (Object p : list(f, "properties"))
                if (at(p, key) != null) found = at(p, key);
        return found;
    }

    /** One device in plain words, or null for what is no device, like the apps on a television. */
    static Device device(Map<?, ?> endpoint, List<?> features) {
        String category = str(endpoint, "displayCategories", "primary", "value"), name = text(endpoint, "friendlyNameObject");
        if (category.isEmpty()) category = "OTHER";
        if (name.isEmpty() || category.equals("APPLICATION")) return null;
        boolean power = features.stream().anyMatch(f -> "power".equals(at(f, "name")));
        Object on = value(features, "powerStateValue"), reach = value(features, "reachabilityStatusValue"),
                level = value(features, "brightnessStateValue");
        String state;
        if ("UNREACHABLE".equals(reach)) state = "offline";
        else if (on instanceof String s && !s.isEmpty()) {
            state = s.toLowerCase(Locale.ROOT);
            if (s.equals("ON") && level instanceof Double d) state += ", brightness " + Math.round(d) + "%";
        } else state = "OK".equals(reach) && !power ? "online" : "unknown";
        String kind;
        if (category.equals("LIGHT") || power && LIGHT.matcher(name.toLowerCase(Locale.ROOT)).find()) kind = "light";
        else if (category.equals("ALEXA_VOICE_ENABLED")) kind = text(endpoint, "model").isEmpty() ? "Alexa device" : text(endpoint, "model");
        else kind = category.equals("SMARTPLUG") ? "plug" : category.toLowerCase(Locale.ROOT).replace('_', ' ');
        return new Device(name, kind, state, power);
    }

    /** Every device with its state right now, what can be switched first, then by name. */
    synchronized List<Device> devices() throws IOException {
        return retried(() -> {
            Map<String, Map<?, ?>> found = new LinkedHashMap<>();
            for (Object e : graphql("getDevicesBaseData", DEVICE_QUERY, Map.of()))
                if (e instanceof Map<?, ?> m && device(m, List.of()) != null) found.put(str(m, "endpointId"), m);
            Map<Object, List<?>> states = features(new ArrayList<>(found.keySet()));
            List<Device> all = new ArrayList<>();
            found.forEach((id, e) -> all.add(device(e, states.getOrDefault(id, List.of()))));
            all.sort(Comparator.comparing((Device d) -> !d.switchable()).thenComparing(d -> d.name().toLowerCase(Locale.ROOT)));
            return all;
        });
    }

    /** What can be spoken to: in the endpoints and in the device list, with a microphone. */
    private Map<String, Unit> load() throws IOException {
        Map<String, Map<?, ?>> endpoints = new LinkedHashMap<>(), base = new HashMap<>();
        for (Object e : graphql("getDevicesBaseData", DEVICE_QUERY, Map.of()))
            if (e instanceof Map<?, ?> m && !str(m, "alexaEnabledMetadata", "category").equals("APP") && !str(m, "serialNumber", "value", "text").isEmpty())
                endpoints.put(str(m, "serialNumber", "value", "text"), m);
        for (Object d : list(get("api/devices-v2/device"), "devices"))
            if (d instanceof Map<?, ?> m && !IGNORED.contains(str(m, "deviceType")) && list(m, "capabilities").contains("MICROPHONE"))
                base.put(str(m, "serialNumber"), m);
        endpoints.keySet().retainAll(base.keySet());
        List<String> ids = new ArrayList<>();
        for (Map<?, ?> e : endpoints.values()) ids.add(str(e, "endpointId"));
        Map<Object, List<?>> states = features(ids);
        Map<String, Unit> all = new LinkedHashMap<>();
        endpoints.forEach((serial, e) -> {
            Map<?, ?> b = base.get(serial);
            String family = str(b, "deviceFamily"), name = str(e, "friendlyNameObject", "value", "text"),
                    type = str(e, "legacyIdentifiers", "dmsIdentifier", "deviceType", "value", "text");
            if (family.equals("WHA")) return; // a speaker group
            Object reach = null;
            for (Object f : states.getOrDefault(at(e, "endpointId"), List.of()))
                for (Object p : list(f, "properties"))
                    if (at(p, "error") == null && at(p, "reachabilityStatusValue") != null) reach = at(p, "reachabilityStatusValue");
            List<String> members = new ArrayList<>();
            for (Object m : list(b, "clusterMembers")) members.add((String) m);
            all.put(serial, new Unit(name.isEmpty() ? str(b, "accountName") : name, serial, type.isEmpty() ? str(b, "deviceType") : type, family,
                    members.isEmpty() ? List.of(serial) : members, reach != null ? reach.equals("OK") : !Boolean.FALSE.equals(at(b, "online"))));
        });
        return all;
    }

    /** Every Echo that takes orders, offline ones too. */
    synchronized List<Echo> echos() throws IOException {
        return retried(() -> {
            units = load();
            return units.values().stream().map(u -> new Echo(u.name(), u.serial(), u.online())).toList();
        });
    }

    synchronized void choose(Echo echo) { keep("echo", echo.serial(), "echoName", echo.name()); }

    private Unit chosen() throws IOException {
        Unit u = units.get(Json.str(data, "echo"));
        if (u == null) throw new IOException("The chosen Echo is gone. Choose another one.");
        return u;
    }

    /** The Echo of that name, also when it was misheard a little. "My Echo Dot" is the chosen one. */
    Unit echo(String spoken) throws IOException {
        if (key(spoken).isEmpty()) return chosen();
        Map<String, Unit> names = new LinkedHashMap<>();
        for (Unit u : units.values())
            if (!u.family().equals("TABLET") && !u.family().equals("FIRE_TV")) names.put(key(u.name()), u);
        String found = close(key(spoken), names.keySet());
        if (found == null) {
            StringJoiner there = new StringJoiner(", ");
            names.values().forEach(u -> there.add(u.name()));
            throw new IOException("No Echo is called " + spoken + ". There are " + there + ".");
        }
        if (!names.get(found).online()) throw new IOException(names.get(found).name() + " is offline.");
        return names.get(found);
    }

    private Map<String, Object> node(String type, Unit u, Object... more) {
        Map<String, Object> payload = Json.of("deviceType", u.type(), "deviceSerialNumber", u.serial(), "locale", language(),
                "customerId", Json.str(data, "account_customer_id"));
        payload.putAll(Json.of(more));
        return Json.of("@type", "com.amazon.alexa.behaviors.model.OpaquePayloadOperationNode", "type", type, "operationPayload", payload);
    }

    /** The order as Alexa's behaviors want it, for one Echo, or side by side for the Echos of a pair. */
    private List<Map<String, Object>> nodes(String order) throws IOException {
        String spoken = hush(order);
        String[] song = song(order);
        if (spoken == null && song != null) {
            Unit u = echo(song[1]);
            if (list(get("api/behaviors/entities?skillId=amzn1.ask.1p.music"), "list").stream().noneMatch(p -> "SPOTIFY".equals(at(p, "id"))
                    && "AVAILABLE".equals(at(p, "availability")) && list(p, "supportedProperties").contains("Alexa.Music.PlaySearchPhrase")))
                throw new IOException("Spotify is not linked to your Alexa account.");
            return List.of(node("Alexa.Music.PlaySearchPhrase", u, "searchPhrase", song[0], "sanitizedSearchPhrase", song[0], "musicProviderId", "SPOTIFY"));
        }
        Unit target = spoken != null ? echo(spoken) : chosen();
        List<Map<String, Object>> out = new ArrayList<>();
        for (String member : target.members()) {
            Unit u = units.get(member);
            if (u == null) continue;
            out.add(spoken != null
                    ? node("Alexa.DeviceControls.Stop", u, "devices", List.of(Json.of("deviceSerialNumber", u.serial(), "deviceType", u.type())),
                            "skillId", "amzn1.ask.1p.alexadevicecontrols")
                    : node("Alexa.TextCommand", u, "skillId", "amzn1.ask.1p.tellalexa", "text", order));
        }
        if (out.isEmpty()) throw new IOException("The chosen Echo takes no orders.");
        if (out.size() > 1) return List.of(Json.of("@type", "com.amazon.alexa.behaviors.model.ParallelNode", "nodesToExecute", out));
        return out;
    }

    /** The last stop before Amazon, whoever asks. */
    synchronized void send(String order) throws IOException {
        if (!allowed(order)) throw new IOException("Freefall only sends Alexa an order for a device, and never one that buys something.");
        retried(() -> {
            if (Json.str(data, "account_customer_id").isEmpty()) keep("account_customer_id", str(get("api/users/me"), "id"));
            List<Map<String, Object>> nodes;
            try {
                boolean old = units != null;
                if (!old) units = load();
                try {
                    nodes = nodes(order);
                } catch (Refused | NoConnect e) {
                    throw e;
                } catch (IOException e) {
                    if (!old) throw e;
                    units = load(); // renamed or switched on since
                    nodes = nodes(order);
                }
            } catch (Refused | NoConnect e) {
                throw e;
            } catch (IOException e) {
                throw new IOException(e.getMessage().equals("Alexa did not answer.") ? SILENT : e.getMessage());
            }
            String sequence = Json.write(Json.of("@type", "com.amazon.alexa.behaviors.model.Sequence",
                    "startNode", Json.of("@type", "com.amazon.alexa.behaviors.model.SerialNode", "nodesToExecute", nodes)));
            Reply r;
            try {
                r = http("POST", "https://alexa.amazon." + domain() + "/api/behaviors/preview",
                        Json.write(Json.of("behaviorId", "PREVIEW", "sequenceJson", sequence, "status", "ENABLED")),
                        "application/json; charset=utf-8", BROWSER_AGENT, null, false);
            } catch (Refused | NoConnect e) {
                throw e;
            } catch (IOException e) {
                throw new IOException(UNSURE);
            }
            if (r.code() >= 500) throw new IOException(UNSURE);
            if (r.code() / 100 != 2) throw new IOException(busy(r.code()));
            return null;
        });
    }

    // Signing in: Amazon's own page asks for the password, and hands back a code for this verifier.

    private static String base64(byte[] bytes) { return Base64.getUrlEncoder().withoutPadding().encodeToString(bytes); }

    private static byte[] random(int n) {
        byte[] b = new byte[n];
        new SecureRandom().nextBytes(b);
        return b;
    }

    static String verifier() { return base64(random(32)); }

    static String serial() { return UUID.randomUUID().toString().replace("-", "").toUpperCase(Locale.ROOT); }

    /** The cookies the Alexa app has from the start, which mostly spare a captcha. */
    static Map<String, String> startCookies() {
        Base64.Encoder b = Base64.getEncoder().withoutPadding();
        String map = Json.write(Json.of("device_user_dictionary", List.of(), "device_registration_data", Json.of("software_version", "1"),
                "app_identifier", Json.of("app_version", APP_VERSION.substring(0, APP_VERSION.lastIndexOf('.')), "bundle_id", BUNDLE)));
        return Map.of("frc", b.encodeToString(random(313)), "map-md", b.encodeToString(map.getBytes(StandardCharsets.UTF_8)));
    }

    private static String clientId(String serial) {
        StringBuilder hex = new StringBuilder();
        for (byte b : (serial + "#" + DEVICE_TYPE).getBytes(StandardCharsets.UTF_8)) hex.append(String.format("%02x", b));
        return hex.toString();
    }

    static String signInUrl(String serial, String verifier) {
        String challenge;
        try {
            challenge = base64(MessageDigest.getInstance("SHA-256").digest(verifier.getBytes(StandardCharsets.US_ASCII)));
        } catch (NoSuchAlgorithmException e) {
            throw new AssertionError(e);
        }
        Map<String, String> q = new LinkedHashMap<>();
        q.put("openid.return_to", "https://www.amazon.com/ap/maplanding");
        q.put("openid.oa2.code_challenge_method", "S256");
        q.put("openid.assoc_handle", "amzn_dp_project_dee_ios");
        q.put("openid.identity", "http://specs.openid.net/auth/2.0/identifier_select");
        q.put("pageId", "amzn_dp_project_dee_ios");
        q.put("accountStatusPolicy", "P1");
        q.put("openid.claimed_id", "http://specs.openid.net/auth/2.0/identifier_select");
        q.put("openid.mode", "checkid_setup");
        q.put("openid.ns.oa2", "http://www.amazon.com/ap/ext/oauth/2");
        q.put("openid.oa2.client_id", "device:" + clientId(serial));
        q.put("language", "en-US");
        q.put("openid.ns.pape", "http://specs.openid.net/extensions/pape/1.0");
        q.put("openid.oa2.code_challenge", challenge);
        q.put("openid.oa2.scope", "device_auth_access");
        q.put("openid.ns", "http://specs.openid.net/auth/2.0");
        q.put("openid.pape.max_auth_age", "0");
        q.put("openid.oa2.response_type", "code");
        return "https://www.amazon.com/ap/signin?" + form(q);
    }

    /** The code of the sign-in page becomes a device in the account, as the library does it. */
    synchronized void register(String serial, String verifier, String code, Map<String, String> cookies) throws IOException {
        data = null;
        csrf = null;
        units = null;
        first = cookies;
        try {
            String body = Json.write(Json.of(
                    "requested_extensions", List.of("device_info", "customer_info"),
                    "cookies", Json.of("website_cookies", List.of(), "domain", ".amazon.com"),
                    "registration_data", Json.of("domain", "Device", "app_version", APP_VERSION, "device_type", DEVICE_TYPE,
                            "device_name", "%FIRST_NAME%'s%DUPE_STRATEGY_1ST%" + LIBRARY, "os_version", OS, "device_serial", serial,
                            "device_model", "iPhone", "app_name", LIBRARY, "software_version", "1"),
                    "auth_data", Json.of("use_global_authentication", "true", "client_id", clientId(serial), "authorization_code", code,
                            "code_verifier", verifier, "code_algorithm", "SHA-256", "client_domain", "DeviceLegacy"),
                    "user_context_map", Json.of("frc", cookies.get("frc")),
                    "requested_token_type", List.of("bearer", "mac_dms", "website_cookies", "store_authentication_cookie")));
            Reply r = ask("POST", "https://api.amazon.com/auth/register", body, "application/json; charset=utf-8", BROWSER_AGENT, null);
            if (r.code() != 200) {
                String said = str(Json.object(r.body()), "response", "error", "message").replaceAll("\\S*://\\S+|\\S+@\\S+", "");
                throw new IOException("Amazon did not accept the sign-in: " + (said.isBlank() ? "error " + r.code() : words(said)));
            }
            Object success = at(json(r), "response", "success");
            Object tokens = at(success, "tokens");
            Map<String, Object> website = new LinkedHashMap<>();
            for (Object c : list(tokens, "website_cookies")) website.put(str(c, "Name"), str(c, "Value").replace("\"", ""));
            data = Json.of("adp_token", at(tokens, "mac_dms", "adp_token"), "device_private_key", at(tokens, "mac_dms", "device_private_key"),
                    "access_token", at(tokens, "bearer", "access_token"), "refresh_token", at(tokens, "bearer", "refresh_token"),
                    "website_cookies", website, "store_authentication_cookie", at(tokens, "store_authentication_cookie"),
                    "device_info", at(success, "extensions", "device_info"), "customer_info", at(success, "extensions", "customer_info"));
            if (!signedIn()) throw new IOException(GARBLED);
            // The account's own Amazon. Nothing is saved until the end.
            String site = "https://www.amazon.co.jp";
            if (!str(data, "customer_info", "home_region").equals("FE")) {
                String host = str(get("api/welcome"), "alexaHostName");
                site = host.isEmpty() ? "https://www.amazon.com" : host.replace("alexa", "https://www");
            }
            keep("site", site);
            if (!domain().equals("com")) renew();
            Object access = at(token("access_token"), "access_token");
            if (ask("PUT", "https://api.amazonalexa.com/v1/devices/@self/capabilities", CAPABILITIES.strip(), "application/json; charset=utf-8",
                    BROWSER_AGENT, (String) access).code() != 204) throw new IOException("Amazon did not add Freefall to your devices.");
            String customer = str(get("api/users/me"), "id");
            first = Map.of();
            keep("access_token", access, "account_customer_id", customer);
        } catch (RuntimeException e) {
            data = null;
            throw new IOException(GARBLED);
        } catch (IOException e) {
            data = null;
            throw e;
        } finally {
            first = Map.of();
        }
    }
}
