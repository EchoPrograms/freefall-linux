package app.freefall.phone;

import java.nio.file.*;
import java.util.*;

/** The notes, memories and the queue, on the desktop JVM. */
public class StoreTest {
    private static void check(boolean ok, String what) {
        if (!ok) throw new AssertionError(what);
    }

    private static void refused(Runnable r, String what) {
        try {
            r.run();
        } catch (Store.Refused e) {
            return;
        }
        throw new AssertionError("allowed: " + what);
    }

    public static void main(String[] args) throws Exception {
        Path dir = Files.createTempDirectory("store");
        String path = dir.resolve("local.json").toString();
        Store s = new Store(path);

        // edits of the same thing join; back to where it was, nothing is left
        s.kept(List.of(new Store.Note("Shopping", "milk")), List.of("The bike code is blue"));
        s.noteWrite("shopping", "milk, eggs");
        s.noteWrite("SHOPPING", "milk, eggs, jam");
        check(s.changes.size() == 1 && s.changes.get(0).was.equals("milk") && s.changes.get(0).name.equals("Shopping"), "joined");
        s.noteWrite("Shopping", "milk");
        check(s.changes.isEmpty(), "back to was");
        s.noteWrite("New", "a");
        s.noteDelete("new");
        check(s.changes.isEmpty() && s.notes().size() == 1, "new and deleted");
        s.memoryChange("The bike code is blue", "The bike code is red");
        s.memoryChange("The bike code is red", null);
        check(s.changes.size() == 1 && s.changes.get(0).text == null && s.memories().isEmpty(), "memory joined");
        check(s.remember("The bike code is blue") && s.changes.isEmpty(), "forgotten and remembered");
        check(!s.remember("The  bike code\nis blue"), "known, whitespace collapsed");

        // a sent change is never joined
        s.noteWrite("Shopping", "one");
        s.remember("Call Bo");
        s.markSent();
        s = new Store(path);
        check(s.changes.size() == 2 && s.changes.get(0).sent, "sent is saved");
        s.noteWrite("Shopping", "two");
        s.memoryChange("Call Bo", "Call Bo today");
        check(s.changes.size() == 4 && s.changes.get(2).was.equals("one") && s.changes.get(3).was.equals("Call Bo"), "new change after a sent one");
        check(s.note("shopping").text().equals("two") && s.memories().contains("Call Bo today"), "view");

        // acks, also twice; errors shown once and tried again
        String first = s.changes.get(0).id, second = s.changes.get(1).id;
        check(s.ack(first, "") == null && s.ack(first, "") == null && s.changes.size() == 3, "ack twice");
        check("No room.".equals(s.ack(second, "No room.")) && s.ack(second, "No room.") == null && s.changes.size() == 3, "error once");
        check(!s.changes.get(0).sent, "a refused one waits again");
        check(s.note("Shopping").text().equals("two"), "the later change still lies on top");

        // what kept brought in the meantime is not written over by an ack
        s = new Store(dir.resolve("b.json").toString());
        s.kept(List.of(new Store.Note("A", "x")), List.of());
        s.noteWrite("A", "phone");
        s.markSent();
        s.kept(List.of(new Store.Note("A phone", "phone"), new Store.Note("A", "laptop")), List.of());
        s.ack(s.changes.get(0).id, "");
        check(s.note("A").text().equals("laptop") && s.note("A phone").text().equals("phone"), "kept before ack");

        // another laptop
        s = new Store(dir.resolve("c.json").toString());
        s.kept(List.of(new Store.Note("Old", "laptop"), new Store.Note("Gone", "g")), List.of("from the laptop"));
        s.noteWrite("Mine", "1");
        s.markSent();
        s.noteWrite("Mine", "2");
        s.noteDelete("Gone");
        s.later("Start an agent that fixes the build");
        s.markSent();
        s.forgetLaptop();
        check(s.notes().size() == 1 && s.note("Mine").text().equals("2") && s.memories().isEmpty(), "own stay");
        check(s.changes.size() == 1 && s.changes.get(0).was == null && !s.changes.get(0).sent && !s.queue.get(0).sent, "as new");

        // a damaged file is set aside
        Path bad = dir.resolve("d.json");
        Files.write(bad, "{\"notes\": [".getBytes());
        s = new Store(bad.toString());
        check(s.notes().isEmpty() && new String(Files.readAllBytes(dir.resolve("d.json.damaged"))).equals("{\"notes\": ["), "set aside");
        s.remember("something");
        Files.write(bad, "nonsense".getBytes());
        new Store(bad.toString());
        check(Files.exists(dir.resolve("d.json.damaged2")), "second one");

        // limits
        Store l = new Store(dir.resolve("e.json").toString());
        refused(() -> l.noteWrite("a/b", "x"), "name");
        refused(() -> l.noteWrite("x".repeat(41), "x"), "long name");
        l.noteWrite("Bob's list", "x".repeat(11999));
        refused(() -> l.noteWrite("two", "xx"), "total");
        l.noteWrite("two", "x");
        refused(() -> l.remember("ab"), "short");
        refused(() -> l.remember("a".repeat(301)), "long");
        refused(() -> l.remember("card 4111 1111-1111 1111"), "card");
        for (int i = 0; i < 60; i++) l.remember("memory " + i);
        refused(() -> l.remember("one more"), "61");
        refused(() -> l.later("x".repeat(2001)), "long request");
        for (int i = 0; i < 20; i++) l.later("request " + i);
        refused(() -> l.later("one more"), "21");

        // the queue
        String id = l.queue.get(0).id;
        l.laterChange(id, "changed");
        l.laterRemove(l.queue.get(1).id);
        l.markSent();
        refused(() -> l.laterChange(id, "no"), "change sent");
        l.online = true;
        refused(() -> l.laterRemove(id), "remove sent");
        check("changed".equals(l.laterDone(id)) && l.laterDone(id) == null && l.queue.size() == 18, "done");
        System.out.println("StoreTest: ok");
    }
}
