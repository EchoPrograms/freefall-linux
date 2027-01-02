package app.freefall.phone;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.regex.Pattern;

/**
 * Notes, memories and the requests for the laptop. base is what the laptop told last, changes are what the phone did since;
 * both together are what the user has now. Main thread only.
 */
final class Store {
    static final int NOTES = 12000, MEMORIES = 60, MEMORY = 300, REQUESTS = 20, REQUEST = 2000; // as on the laptop
    private static final Pattern NAME = Pattern.compile("[\\p{L}\\p{N}_][\\p{L}\\p{N}_ '-]{0,39}"),
            CARD = Pattern.compile("(?:\\d[ -]?){13,}");

    /** The message is a sentence for the user or the model. */
    static final class Refused extends RuntimeException {
        Refused(String why) { super(why); }
    }

    record Note(String name, String text) {}

    /** A note or memory changed here. was null: new. text null: deleted. sent: the laptop may have it already. */
    static final class Change {
        String id, name, was, text; // name: "" for a memory
        boolean memory, sent;
    }

    static final class Request {
        String id, text;
        boolean sent;
    }

    private final Path file;
    private final List<Note> baseNotes = new ArrayList<>(); // last changed first
    private final List<String> baseMemories = new ArrayList<>();
    final List<Change> changes = new ArrayList<>();
    final List<Request> queue = new ArrayList<>();
    boolean online; // the laptop is there and may be starting a sent request right now
    private final Set<String> told = new HashSet<>(); // changes whose error was shown in this run

    Store(String path) {
        file = Path.of(path);
        load();
    }

    boolean waiting() { return !changes.isEmpty() || !queue.isEmpty(); }

    // ---- what the user has now ----

    List<Note> notes() {
        List<Note> out = new ArrayList<>(baseNotes);
        for (Change c : changes)
            if (!c.memory) put(out, c.name, c.text);
        return out;
    }

    List<String> memories() {
        List<String> out = new ArrayList<>(baseMemories);
        for (Change c : changes)
            if (c.memory) swap(out, c.was, c.text);
        return out;
    }

    Note note(String name) { return find(notes(), name); }

    private static Note find(List<Note> all, String name) {
        for (Note n : all) if (n.name().equalsIgnoreCase(name)) return n;
        return null;
    }

    private static void put(List<Note> all, String name, String text) {
        all.remove(find(all, name));
        if (text != null) all.add(0, new Note(name, text));
    }

    private static void swap(List<String> all, String was, String text) {
        int i = was == null ? -1 : all.indexOf(was);
        if (was == null) {
            if (!all.contains(text)) all.add(text); // at the end, as on the laptop
        } else if (i >= 0) {
            if (text == null || all.contains(text)) all.remove(i);
            else all.set(i, text);
        }
    }

    // ---- notes and memories ----

    void noteWrite(String name, String text) {
        name = name.trim();
        if (!NAME.matcher(name).matches()) throw new Refused("A note's name has up to 40 letters, digits and spaces.");
        Note old = note(name);
        if (old != null) name = old.name();
        int all = text.length();
        for (Note n : notes()) if (n != null && !n.name().equalsIgnoreCase(name)) all += n.text().length();
        if (all > NOTES) throw new Refused("All notes together have at most " + NOTES + " characters. One has to go first.");
        if (old != null && old.text().equals(text)) return;
        editNote(name, text);
    }

    void noteDelete(String name) {
        Note old = note(name.trim());
        if (old == null) throw new Refused("There is no note \"" + name + "\".");
        editNote(old.name(), null);
    }

    private void editNote(String name, String text) {
        Change last = null;
        for (Change c : changes) if (!c.memory && c.name.equalsIgnoreCase(name)) last = c;
        Note base = find(baseNotes, name);
        edit(last, false, name, last != null ? last.text : base != null ? base.text() : null, text);
    }

    /** Joins the waiting change of the same thing, but never a sent one: the laptop may already have that. */
    private void edit(Change last, boolean memory, String name, String was, String text) {
        if (last != null && !last.sent) {
            last.text = text;
            if (Objects.equals(last.was, text)) changes.remove(last);
        } else if (!Objects.equals(was, text)) {
            Change c = new Change();
            c.id = UUID.randomUUID().toString();
            c.memory = memory;
            c.name = name;
            c.was = was;
            c.text = text;
            changes.add(c);
        }
        save();
    }

    private static String memoryText(String text) {
        text = text.replaceAll("[\\s\\p{Z}]+", " ").trim();
        int length = text.codePointCount(0, text.length());
        if (length < 3 || length > MEMORY) throw new Refused("A memory has 3 to " + MEMORY + " characters.");
        if (CARD.matcher(text).find()) throw new Refused("Card and account numbers are not kept.");
        return text;
    }

    /** False if it is there already. */
    boolean remember(String text) {
        text = memoryText(text);
        List<String> now = memories();
        if (now.contains(text)) return false;
        if (now.size() >= MEMORIES) throw new Refused(MEMORIES + " memories are the most. Join or forget some first.");
        for (Change c : changes)
            if (c.memory && !c.sent && c.text == null && text.equals(c.was)) { // forgotten a moment ago
                changes.remove(c);
                save();
                return true;
            }
        edit(null, true, "", null, text);
        return true;
    }

    /** text null: forget it. */
    void memoryChange(String old, String text) {
        if (!memories().contains(old)) throw new Refused("That memory is not there any more.");
        if (text != null) text = memoryText(text);
        Change last = null;
        for (Change c : changes) if (c.memory && old.equals(c.text)) last = c;
        edit(last, true, "", old, text);
    }

    // ---- the laptop ----

    void kept(List<Note> notes, List<String> memories) {
        baseNotes.clear();
        baseNotes.addAll(notes);
        baseMemories.clear();
        baseMemories.addAll(memories);
        save();
    }

    /** The answer to a change. The error to show, or null. */
    String ack(String id, String error) {
        for (Change c : changes) {
            if (!c.id.equals(id)) continue;
            if (error.isEmpty()) {
                // not over something newer that kept has brought in the meantime
                if (c.memory) swap(baseMemories, c.was, c.text);
                else {
                    Note base = find(baseNotes, c.name);
                    if (Objects.equals(base == null ? null : base.text(), c.was)) put(baseNotes, c.name, c.text);
                }
                changes.remove(c);
            } else c.sent = false; // it is not there: tried again, and further edits may join it
            save();
            return !error.isEmpty() && told.add(id) ? error : null;
        }
        return null;
    }

    /** Before they go out, so that a later edit knows. */
    void markSent() {
        for (Change c : changes) c.sent = true;
        for (Request r : queue) r.sent = true;
        save();
    }

    /** What the laptop told goes; what the phone did stays, as new things for the next laptop. */
    void forgetLaptop() {
        List<Change> keep = new ArrayList<>();
        for (Change c : changes) {
            keep.removeIf(a -> a.memory == c.memory && (c.memory ? a.text != null && a.text.equals(c.was) : a.name.equalsIgnoreCase(c.name)));
            keep.add(c);
        }
        keep.removeIf(c -> c.text == null);
        for (Change c : keep) {
            c.was = null;
            c.sent = false;
        }
        changes.clear();
        changes.addAll(keep);
        for (Request r : queue) r.sent = false;
        baseNotes.clear();
        baseMemories.clear();
        save();
    }

    // ---- requests for the laptop ----

    private static String requestText(String text) {
        text = text.trim();
        if (text.isEmpty() || text.length() > REQUEST) throw new Refused("A request for the laptop has 1 to " + REQUEST + " characters.");
        return text;
    }

    void later(String text) {
        text = requestText(text);
        if (queue.size() >= REQUESTS) throw new Refused(REQUESTS + " requests for the laptop are the most.");
        Request r = new Request();
        r.id = UUID.randomUUID().toString();
        r.text = text;
        queue.add(r);
        save();
    }

    private Request unsent(String id) {
        for (Request r : queue)
            if (r.id.equals(id)) {
                if (r.sent) throw new Refused("That request is already on its way to the laptop.");
                return r;
            }
        throw new Refused("That request is not waiting any more.");
    }

    void laterChange(String id, String text) {
        text = requestText(text);
        unsent(id).text = text;
        save();
    }

    void laterRemove(String id) {
        // one that was sent on a connection that is gone may be dropped: at worst it has run already
        if (online) unsent(id);
        queue.removeIf(r -> r.id.equals(id));
        save();
    }

    /** The laptop has started it. Its text, or null if it was dropped already. */
    String laterDone(String id) {
        for (Request r : queue)
            if (r.id.equals(id)) {
                queue.remove(r);
                save();
                return r.text;
            }
        return null;
    }

    // ---- the file ----

    private void load() {
        baseNotes.clear();
        baseMemories.clear();
        changes.clear();
        queue.clear();
        try {
            Map<String, Object> m = Json.object(new String(Files.readAllBytes(file), StandardCharsets.UTF_8));
            for (Object o : (List<?>) m.get("notes")) {
                Map<?, ?> n = (Map<?, ?>) o;
                baseNotes.add(new Note((String) n.get("name"), (String) n.get("text")));
            }
            for (Object o : (List<?>) m.get("memories")) baseMemories.add((String) o);
            for (Object o : (List<?>) m.get("changes")) {
                Map<?, ?> v = (Map<?, ?>) o;
                Change c = new Change();
                c.id = (String) v.get("id");
                c.memory = (Boolean) v.get("memory");
                c.name = (String) v.get("name");
                c.was = (String) v.get("was");
                c.text = (String) v.get("text");
                c.sent = (Boolean) v.get("sent");
                changes.add(c);
            }
            for (Object o : (List<?>) m.get("queue")) {
                Map<?, ?> v = (Map<?, ?>) o;
                Request r = new Request();
                r.id = (String) v.get("id");
                r.text = (String) v.get("text");
                r.sent = (Boolean) v.get("sent");
                queue.add(r);
            }
        } catch (NoSuchFileException e) {
            // nothing kept yet
        } catch (IOException | RuntimeException e) { // damaged: set aside, never written over
            baseNotes.clear();
            baseMemories.clear();
            changes.clear();
            queue.clear();
            Path aside = Path.of(file + ".damaged");
            for (int n = 2; Files.exists(aside); n++) aside = Path.of(file + ".damaged" + n);
            try {
                Files.move(file, aside);
            } catch (IOException ignored) {
                // the next save fails then too
            }
        }
    }

    private void save() {
        List<Object> notes = new ArrayList<>(), edits = new ArrayList<>(), requests = new ArrayList<>();
        for (Note n : baseNotes) notes.add(Json.of("name", n.name(), "text", n.text()));
        for (Change c : changes)
            edits.add(Json.of("id", c.id, "memory", c.memory, "name", c.name, "was", c.was, "text", c.text, "sent", c.sent));
        for (Request r : queue) requests.add(Json.of("id", r.id, "text", r.text, "sent", r.sent));
        Path temp = Path.of(file + ".tmp");
        try {
            try (FileOutputStream out = new FileOutputStream(temp.toFile())) {
                out.write(Json.write(Json.of("notes", notes, "memories", baseMemories, "changes", edits, "queue", requests))
                        .getBytes(StandardCharsets.UTF_8));
                out.getFD().sync();
            }
            Files.move(temp, file, StandardCopyOption.ATOMIC_MOVE);
        } catch (IOException e) {
            load(); // back to what is on disk
            throw new Refused("This could not be saved on the phone.");
        }
    }
}
