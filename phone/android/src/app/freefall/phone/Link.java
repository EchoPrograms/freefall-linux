package app.freefall.phone;

import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.concurrent.*;
import java.util.function.Supplier;

/** The protocol over one socket at a time, reconnecting while retry is set. Callbacks come on the reader thread. */
final class Link {
    interface Listener {
        void json(Link link, Map<String, Object> event);
        void audio(Link link, byte[] pcm);
        void file(Link link, Map<String, Object> header, byte[] data);
        void down(Link link, Exception why, boolean willRetry);
    }

    static final int MAX_FRAME = 32 << 20;
    static int connectMs = 8000, pingMs = 15000, timeoutMs = 45000, pairMs = 300000;
    private static final byte[] END = new byte[0];

    private static final class Conn {
        final Socket socket = new Socket();
        final BlockingQueue<byte[]> out = new LinkedBlockingQueue<>();
        volatile boolean welcomed, pairing;
        Thread writer;
    }

    /** Whether to connect again after this connection ends. Only a paired phone may: each unpaired hello shows a new code. */
    volatile boolean retry;
    private volatile boolean closed;
    private volatile Conn conn;
    private final String host;
    private final int port;
    private final Supplier<Map<String, Object>> hello;
    private final Listener listener;
    private final Object pause = new Object();

    Link(String host, int port, boolean retry, Supplier<Map<String, Object>> hello, Listener listener) {
        this.host = host;
        this.port = port;
        this.retry = retry;
        this.hello = hello;
        this.listener = listener;
    }

    void start() {
        Thread t = new Thread(this::run, "link");
        t.setDaemon(true);
        t.start();
    }

    /** Dropped unless welcomed: apart from hello and ping nothing may be sent before. */
    void send(Map<String, Object> m) {
        Conn c = conn;
        if (c != null && c.welcomed) c.out.add(json(m));
    }

    /** The second hello of a pairing, on the same connection. False if there is none. */
    boolean sendHello(Map<String, Object> m) {
        Conn c = conn;
        if (c == null || closed) return false;
        c.out.add(json(m));
        return true;
    }

    /** A file frame. Dropped like send() unless welcomed. */
    void sendFile(Map<String, Object> header, byte[] data) {
        Conn c = conn;
        if (c == null || !c.welcomed) return;
        byte[] head = Json.write(header).getBytes(StandardCharsets.UTF_8);
        byte[] body = new byte[2 + head.length + data.length];
        body[0] = (byte) (head.length >> 8);
        body[1] = (byte) head.length;
        System.arraycopy(head, 0, body, 2, head.length);
        System.arraycopy(data, 0, body, 2 + head.length, data.length);
        c.out.add(frame('B', body, body.length));
    }

    void sendAudio(byte[] pcm, int length) {
        Conn c = conn;
        // a stalled network must not pile up sound without end
        if (c != null && c.welcomed && c.out.size() < 100) c.out.add(frame('A', pcm, length));
    }

    void close(boolean bye) {
        closed = true;
        synchronized (pause) { pause.notifyAll(); }
        Conn c = conn;
        if (c == null) return;
        if (bye && c.welcomed) c.out.add(json(Json.of("op", "bye")));
        c.out.add(END);
        new Thread(() -> {
            try { if (c.writer != null) c.writer.join(2000); } catch (InterruptedException ignored) { }
            shut(c.socket);
        }).start();
    }

    private void run() {
        int wait = 1;
        while (!closed) {
            Conn c = new Conn();
            conn = c;
            Exception why;
            try {
                session(c);
                why = new EOFException();
            } catch (IOException | RuntimeException e) {
                why = e;
            } catch (OutOfMemoryError e) {
                why = new IOException("frame does not fit in memory");
            }
            c.out.add(END);
            shut(c.socket);
            if (c.welcomed) wait = 1;
            c.welcomed = false;
            if (closed) break;
            boolean again = retry;
            listener.down(this, why, again);
            if (!again) break;
            synchronized (pause) {
                try { if (!closed) pause.wait(wait * 1000L); } catch (InterruptedException e) { break; }
            }
            wait = Math.min(wait * 2, 15);
        }
        conn = null;
    }

    private void session(Conn c) throws IOException {
        if (closed) return;
        c.socket.connect(new InetSocketAddress(host, port), connectMs);
        c.socket.setTcpNoDelay(true);
        c.socket.setSoTimeout(timeoutMs);
        OutputStream out = c.socket.getOutputStream();
        c.out.add(json(hello.get()));
        c.writer = new Thread(() -> write(c, out), "link-out");
        c.writer.setDaemon(true);
        c.writer.start();
        DataInputStream in = new DataInputStream(new BufferedInputStream(c.socket.getInputStream(), 65536));
        while (!closed) {
            int length = in.readInt();
            if (length < 1 || length > MAX_FRAME) throw new ProtocolException("frame too large");
            int type = in.readUnsignedByte();
            byte[] body = new byte[length - 1];
            in.readFully(body);
            if (closed) return;
            if (type == 'J') {
                Map<String, Object> m = Json.object(new String(body, StandardCharsets.UTF_8));
                String ev = Json.str(m, "ev");
                if (ev.equals("welcome")) {
                    c.welcomed = true;
                    c.socket.setSoTimeout(timeoutMs);
                } else if (ev.equals("pair")) {
                    // the laptop says nothing while the user types; our pings keep it from hanging up
                    c.pairing = true;
                    c.socket.setSoTimeout(pairMs);
                }
                if (!ev.equals("ping")) listener.json(this, m);
            } else if (type == 'A' && c.welcomed) {
                listener.audio(this, body);
            } else if (type == 'B' && c.welcomed) {
                if (body.length < 2) throw new ProtocolException("short file frame");
                int n = (body[0] & 255) << 8 | body[1] & 255;
                if (n > body.length - 2) throw new ProtocolException("bad file header");
                Map<String, Object> header = Json.object(new String(body, 2, n, StandardCharsets.UTF_8));
                listener.file(this, header, Arrays.copyOfRange(body, 2 + n, body.length));
            }
        }
    }

    private void write(Conn c, OutputStream out) {
        try {
            while (true) {
                byte[] f = c.out.poll(pingMs, TimeUnit.MILLISECONDS);
                if (f == null) {
                    if (!c.welcomed && !c.pairing) continue;
                    f = json(Json.of("op", "ping"));
                }
                if (f == END) break;
                out.write(f);
            }
        } catch (IOException | InterruptedException ignored) {
            // the reader reports the end
        }
        shut(c.socket);
    }

    private static void shut(Socket s) {
        try { s.close(); } catch (IOException ignored) { }
    }

    private static byte[] json(Map<String, Object> m) {
        byte[] b = Json.write(m).getBytes(StandardCharsets.UTF_8);
        return frame('J', b, b.length);
    }

    private static byte[] frame(char type, byte[] body, int length) {
        byte[] f = new byte[5 + length];
        int n = length + 1;
        f[0] = (byte) (n >>> 24);
        f[1] = (byte) (n >>> 16);
        f[2] = (byte) (n >>> 8);
        f[3] = (byte) n;
        f[4] = (byte) type;
        System.arraycopy(body, 0, f, 5, length);
        return f;
    }

    /** A received name, reduced to a plain file name that fits any file system. */
    static String plainName(String name) {
        name = name.substring(Math.max(name.lastIndexOf('/'), name.lastIndexOf('\\')) + 1);
        StringBuilder b = new StringBuilder();
        int bytes = 0;
        for (int k = 0; k < name.length(); ) {
            int c = name.codePointAt(k);
            k += Character.charCount(c);
            int t = Character.getType(c);
            if (t == Character.CONTROL || t == Character.FORMAT || t == Character.SURROGATE || (b.length() == 0 && (c == '.' || c == ' '))) continue;
            bytes += c < 128 ? 1 : c < 2048 ? 2 : c < 65536 ? 3 : 4;
            if (bytes > 180) break;
            b.appendCodePoint(c);
        }
        return b.length() == 0 ? "file" : b.toString();
    }
}
