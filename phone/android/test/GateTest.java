package app.freefall.phone;

import java.util.Random;

/** Silence stays on the phone, quiet speech gets out whole, also in a noisy room. */
class GateTest {
    static int sent;

    static int play(Gate g, int frames, double loud) {
        Random r = new Random(1);
        int before = sent;
        for (int f = 0; f < frames; f++) {
            byte[] b = new byte[1280];
            for (int i = 0; i < b.length; i += 2) {
                int s = (int) (r.nextGaussian() * loud);
                b[i] = (byte) s;
                b[i + 1] = (byte) (s >> 8);
            }
            g.pass(b, b.length);
        }
        return sent - before;
    }

    static void check(boolean ok, String what) { if (!ok) throw new AssertionError(what); }

    public static void main(String[] a) {
        for (double room : new double[] {5, 60, 200}) {
            Gate g = new Gate((b, n) -> sent++);
            play(g, 250, room);
            check(play(g, 1500, room) == 0, "a room at " + room + " is silence");
            check(play(g, 50, room * 3 + 60) == 65, "speech with what came before it, room " + room);
            check(play(g, 1500, room) < 60, "it closes again, room " + room);
            check(play(g, 50, room * 3 + 60) == 65, "a second time, room " + room);
        }
        Gate loud = new Gate((b, n) -> sent++);
        check(play(loud, 500, 1500) == 500, "loud all the time");
        System.out.println("GateTest: ok");
    }
}
