package app.freefall.phone;

import java.util.*;

/** org.json is a stub off the phone, and Link is tested on the desktop. */
final class Json {
    private final String s;
    private int i, depth;

    private Json(String s) { this.s = s; }

    @SuppressWarnings("unchecked")
    static Map<String, Object> object(String text) {
        Json j = new Json(text);
        Object o = j.value();
        j.space();
        if (!(o instanceof Map) || j.i != text.length()) throw new IllegalArgumentException("not an object");
        return (Map<String, Object>) o;
    }

    static Map<String, Object> of(Object... pairs) {
        Map<String, Object> m = new LinkedHashMap<>();
        for (int k = 0; k < pairs.length; k += 2) m.put((String) pairs[k], pairs[k + 1]);
        return m;
    }

    static String str(Map<String, Object> m, String key) {
        Object o = m.get(key);
        return o instanceof String ? (String) o : "";
    }

    /** 0 to 100, or -1. */
    static int percent(Map<String, Object> m, String key) {
        Object o = m.get(key);
        return o instanceof Double ? (int) Math.max(0, Math.min(100, (Double) o)) : -1;
    }

    static boolean bool(Map<String, Object> m, String key) { return Boolean.TRUE.equals(m.get(key)); }

    static String write(Map<String, Object> m) {
        StringBuilder b = new StringBuilder();
        value(b, m);
        return b.toString();
    }

    private static void value(StringBuilder b, Object o) {
        if (o instanceof String s) quote(b, s);
        else if (o instanceof Map<?, ?> m) {
            char sep = '{';
            for (Map.Entry<?, ?> e : m.entrySet()) {
                quote(b.append(sep), (String) e.getKey());
                value(b.append(':'), e.getValue());
                sep = ',';
            }
            b.append(m.isEmpty() ? "{}" : "}");
        } else if (o instanceof List<?> l) {
            char sep = '[';
            for (Object e : l) {
                value(b.append(sep), e);
                sep = ',';
            }
            b.append(l.isEmpty() ? "[]" : "]");
        } else if (o instanceof Double d && d == Math.rint(d) && Math.abs(d) < 1e15) b.append(d.longValue()); // as it was read
        else b.append(o);
    }

    private static void quote(StringBuilder b, String v) {
        b.append('"');
        for (int k = 0; k < v.length(); k++) {
            char c = v.charAt(k);
            if (c == '"' || c == '\\') b.append('\\').append(c);
            else if (c < 32) b.append("\\u").append(Integer.toHexString(0x10000 + c).substring(1));
            else b.append(c);
        }
        b.append('"');
    }

    private void space() { while (i < s.length() && " \t\r\n".indexOf(s.charAt(i)) >= 0) i++; }

    private char next() {
        space();
        if (i >= s.length()) throw new IllegalArgumentException("short JSON");
        return s.charAt(i++);
    }

    private Object value() {
        char c = next();
        if (c == '"') return string();
        if (c == '{' || c == '[') {
            if (++depth > 32) throw new IllegalArgumentException("too deep");
            Map<String, Object> map = new HashMap<>();
            List<Object> list = new ArrayList<>();
            char end = c == '{' ? '}' : ']';
            if (next() != end) {
                i--;
                char sep;
                do {
                    if (c == '{') {
                        if (next() != '"') throw new IllegalArgumentException("key expected");
                        String key = string();
                        if (next() != ':') throw new IllegalArgumentException("colon expected");
                        map.put(key, value());
                    } else list.add(value());
                    sep = next();
                } while (sep == ',');
                if (sep != end) throw new IllegalArgumentException("bad separator");
            }
            depth--;
            return c == '{' ? map : list;
        }
        int start = i - 1;
        while (i < s.length() && ",}] \t\r\n".indexOf(s.charAt(i)) < 0) i++;
        String word = s.substring(start, i);
        if (word.equals("true")) return true;
        if (word.equals("false")) return false;
        if (word.equals("null")) return null;
        return Double.valueOf(word);
    }

    private String string() {
        StringBuilder b = new StringBuilder();
        while (i < s.length()) {
            char c = s.charAt(i++);
            if (c == '"') return b.toString();
            if (c == '\\' && i < s.length()) {
                c = s.charAt(i++);
                int k = "bfnrt".indexOf(c);
                if (k >= 0) c = "\b\f\n\r\t".charAt(k);
                else if (c == 'u' && i + 4 <= s.length()) {
                    c = (char) Integer.parseInt(s.substring(i, i + 4), 16);
                    i += 4;
                }
            }
            b.append(c);
        }
        throw new IllegalArgumentException("open string");
    }
}
