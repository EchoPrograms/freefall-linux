package app.freefall.phone;

import java.util.ArrayDeque;
import java.util.Arrays;
import java.util.function.ObjIntConsumer;

/**
 * For standby, which may last all day: only sound goes to the laptop, with a little of what came before and after it.
 * It lets through too much rather than too little. What is speech, and what is meant for Freefall, the laptop decides.
 */
final class Gate {
    private static final int BEFORE = 15, AFTER = 30; // frames of 40 ms. The laptop needs 0.64 s of quiet to end a sentence
    private final ObjIntConsumer<byte[]> out;
    private final ArrayDeque<byte[]> before = new ArrayDeque<>();
    private double floor = 500; // how loud it is here when nobody talks
    private int open;

    Gate(ObjIntConsumer<byte[]> out) { this.out = out; }

    void pass(byte[] pcm, int length) {
        double sum = 0;
        for (int i = 0; i + 1 < length; i += 2) {
            int s = pcm[i + 1] << 8 | pcm[i] & 255;
            sum += s * s;
        }
        double loud = Math.sqrt(sum / Math.max(1, length / 2));
        // down at once, up in seconds. Where it is always loud everything passes
        floor = Math.min(500, loud < floor ? (floor + loud) / 2 : floor * 1.003 + 0.01);
        if (loud > Math.max(40, floor * 2) || loud > 1000) open = AFTER;
        if (open == 0) {
            before.add(Arrays.copyOf(pcm, length));
            if (before.size() > BEFORE) before.remove();
            return;
        }
        open--;
        while (!before.isEmpty()) {
            byte[] old = before.remove();
            out.accept(old, old.length);
        }
        out.accept(pcm, length);
    }
}
