"""The bar's side of background agents: crew socket client, the agents panel and the text for the model."""

import json
import queue
import socket
import threading
import time
from contextlib import suppress

from gi.repository import GLib

from overlay import Gtk, Pango

BUSY = ("starting", "working")
OPEN = (*BUSY, "waiting")
LIMIT = 4 << 20
OFF = "The background agents are not running."


def flat(text, limit=200):
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def age(item):
    m = int(max(0, (item.get("ended") or time.time()) - (item.get("started") or time.time())) // 60)
    return f"{m} min" if m < 60 else f"{m // 60} h {m % 60} min"


def when(resets):
    if not isinstance(resets, (int, float)):
        return str(resets or "")
    return time.strftime("%H:%M" if resets - time.time() < 86400 else "%a", time.localtime(resets))


def option(o):
    return str(o.get("label", o) if isinstance(o, dict) else o)


def providers(usage):
    """(title, windows, error) per subscription, from usage.py's reading."""
    out = []
    for key, name in (("codex", "Codex"), ("claude", "Claude")):
        data = (usage or {}).get(key)
        if data is None:
            continue
        title = f"{name} {str(data.get('plan') or '').title()}".strip()
        windows = [
            # Claude also has weekly windows for single models.
            (f"{w.get('name', '')} {w.get('model', '')}".strip(), round(w["used"]), when(w.get("resets")))
            for w in data.get("windows") or []
            if isinstance(w.get("used"), (int, float))
        ]
        error = data.get("error") or (None if windows else "no data")
        out.append((title, windows, error))
    return out


def usage_text(usage):
    lines = []
    for title, windows, error in providers(usage):
        if error:
            lines.append(f"{title} usage: unavailable")
            continue
        parts = [f"{name} {max(0, 100 - used)}% left" + (f", resets {at}" if at else "") for name, used, at in windows]
        lines.append(f"{title} usage: " + "; ".join(parts))
    speed = [
        f"{name.title()} {w['name']} {w['speed']:g}%"
        for name in ("codex", "claude")
        for w in ((usage or {}).get(name) or {}).get("windows") or []
        if w.get("speed") and "model" not in w
    ]
    if speed:
        lines.append("Speed of use now, share of the window per hour: " + ", ".join(speed))
    burn = [
        f"{model} {b['five_hour_per_hour']}%"
        for model, b in ((usage or {}).get("burn") or {}).items()
        if "five_hour_per_hour" in b
    ]
    if burn:
        lines.append("Burn per hour of work, share of the 5h window: " + ", ".join(burn))
    return "\n".join(lines)


def agent_line(a):
    s = (
        f"- {flat(a.get('name'), 60)} (id {a.get('id')}): {a.get('label')} {a.get('effort')}, {a.get('state')}, {age(a)}"
        f", activity: {flat(a.get('activity'), 90)}, folder: {a.get('dir')}, task: {flat(a.get('task'), 120)}"
    )
    if a.get("state") == "done" and a.get("result"):
        s += f", result: {flat(a['result'], 300)}"
    for r in a.get("requests") or []:
        s += f", open {r.get('type')} {r.get('id')}: {flat(r.get('text'), 200)}"
    return s


def words(item, job):
    """Name, meta and current line of an agent or command, for the panel and the phone."""
    state = item.get("state", "working")
    if job:
        code = "" if state == "working" else f" · {state}" + (f", exit {item['code']}" if state == "failed" and item.get("code") is not None else "")
        last = (str(item.get("output") or "").strip().splitlines() or [""])[-1]
        return flat(item.get("command")), f"Command · {age(item)}{code}", flat(last)
    threads = item.get("threads") or 1
    meta = [item.get("label") or item.get("model"), item.get("effort"), age(item)]
    meta += [f"{threads} threads"] * (threads > 1)
    if state in ("done", "failed", "stopped"):
        line = f"{state.title()} · {item['result']}" if item.get("result") else state.title()
    else:
        line = "Waiting for you" if item.get("requests") else item.get("activity") or state.title()
    return flat(item.get("name") or item.get("id"), 80), " · ".join(str(m) for m in meta if m), flat(line)


def tasks(snapshot):
    """id -> (item, whether it is a command): open ones first, then the newest."""
    items = {a["id"]: (a, False) for a in snapshot.get("agents") or []} | {j["id"]: (j, True) for j in snapshot.get("jobs") or []}
    return dict(sorted(items.items(), key=lambda i: (i[1][0].get("state") not in OPEN, -(i[1][0].get("started") or 0))))


def question(kind, text, options):
    return (("Wants to: " if kind == "approval" else "Asks: ") + str(text)[:1500]
            + ("\nOptions: " + " · ".join(options) if options else ""))


def hook_line(h):
    s = f'- hook "{flat(h.get("name"), 60)}": when {flat(h.get("when"), 100)}, then: {flat(h.get("do"), 120)}'
    return s + " (repeats)" * bool(h.get("repeat")) + (f" (until {when(h['until'])})" if h.get("until") else "")


def summary(snapshot):
    """What the model is told about the agents and hooks. "" when there are none."""
    agents, jobs, hooks = (snapshot.get(k) or [] for k in ("agents", "jobs", "hooks"))
    if not agents and not jobs and not hooks:
        return ""
    lines = [(a, agent_line(a)) for a in agents]
    lines += [
        (j, f"- {j.get('id')}: command `{flat(j.get('command'), 120)}`, {j.get('state')}, {age(j)}")
        for j in jobs
    ]
    usage = usage_text(snapshot.get("usage"))
    end = [hook_line(h) for h in hooks] + ([usage] if usage else [])  # Never dropped for finished agents.

    def build():
        return "\n".join([line for _, line in lines] + end)

    finished = sorted((i for i in lines if i[0].get("state") not in OPEN), key=lambda i: i[0].get("started") or 0)
    for item in finished:
        if len(build()) <= 2500:
            break
        lines.remove(item)
    text = build()
    if len(text) > 2500:  # Only open ones are left: cut them, never the hooks or the usage.
        end = "\n".join(end)
        keep = max(0, 2500 - len(end) - 2)
        text = "\n".join([text[:keep] + "…", end])[:2500]
    return text


class Crew:
    """JSON lines to crew.py. Everything but run() happens on the main loop."""

    def __init__(self, path, start, event, error, background):
        self.path, self.start, self.event, self.error = path, start, event, error
        self.out = None
        self.waiting = {}
        self.n = 0
        background(self.run)

    def run(self):
        started = None
        while True:
            with socket.socket(socket.AF_UNIX) as sock:
                try:
                    sock.connect(str(self.path))
                except OSError:
                    if started is None or time.monotonic() - started > 30:
                        started = time.monotonic()
                        with suppress(Exception):  # The bar works without it.
                            self.start()
                else:
                    self.serve(sock)
            time.sleep(2)

    def serve(self, sock):
        out = queue.Queue()

        def write():  # A stuck crew must not block the bar.
            with suppress(OSError):
                for line in iter(out.get, None):
                    sock.sendall(line)

        threading.Thread(target=write, daemon=True).start()
        GLib.idle_add(self.connected, out)
        try:
            with suppress(OSError), sock.makefile("rb") as lines:
                for line in iter(lambda: lines.readline(LIMIT), b""):
                    with suppress(ValueError):
                        GLib.idle_add(self.received, json.loads(line))
        finally:
            out.put(None)
            GLib.idle_add(self.lost)

    def connected(self, out):
        self.out = out
        self.request(
            {"op": "watch"},
            lambda r: r.get("ok") and self.event({"event": "state", "snapshot": r.get("snapshot", r)}),
        )

    def request(self, data, done=None):
        done = done or (lambda r: r.get("ok") or self.error(r.get("error") or "That did not work."))
        if self.out is None:
            done({"ok": False, "error": OFF})
            return
        self.n += 1
        self.waiting[self.n] = done
        self.out.put(json.dumps({**data, "n": self.n}).encode() + b"\n")

    def received(self, msg):
        if "event" in msg:
            self.event(msg)
        elif done := self.waiting.pop(msg.get("n"), None):
            done(msg)

    def lost(self):
        self.out = None
        waiting, self.waiting = self.waiting, {}
        for done in waiting.values():
            done({"ok": False, "error": OFF})
        self.event({"event": "lost"})


def css(widget, name, on=True):
    ctx = widget.get_style_context()
    (ctx.add_class if on else ctx.remove_class)(name)
    return widget


def text_label(cls, wrap=False, select=False):
    w = css(Gtk.Label(xalign=0), cls)
    if wrap:
        w.set_line_wrap(True)
        w.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        # GTK also measures the height at the narrowest width, which must be near the real one.
        w.set_width_chars(55)
        w.set_max_width_chars(55)
    else:
        w.set_ellipsize(Pango.EllipsizeMode.END)
        w.set_max_width_chars(1)  # Long text must not widen the bar.
    w.set_hexpand(True)
    if select:
        w.set_selectable(True)
        w.set_can_focus(False)  # Or opening the panel highlights a whole message.
    return w


def put(label, text):
    if label.get_text() != text:
        label.set_text(text)
    label.set_visible(bool(text))


def plain(text, action, cls="action"):
    b = css(Gtk.Button(label=text), cls)
    b.set_can_focus(False)
    b.connect("clicked", lambda *_: action())
    return b


def vbox(spacing=2, cls=None):
    b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing)
    return css(b, cls) if cls else b


def sync(box, items, make):
    """Show `items` (hashable) in order, keeping the widgets that are already there."""
    old = {w.key: w for w in box.get_children()}
    for key, w in old.items():
        if key not in items:
            w.destroy()
    for i, key in enumerate(dict.fromkeys(items)):
        w = old.get(key)
        if not w:
            w = make(key)
            w.key = key
            box.add(w)
            w.show_all()
        box.reorder_child(w, i)


MARKS = {
    "starting": "media-playback-start",
    "working": "media-playback-start",
    "waiting": "dialog-question",
    "done": "object-select",
    "failed": "dialog-error",
    "stopped": "media-playback-stop",
}


def dismiss_button(tooltip, action):
    b = css(Gtk.Button(), "dismiss")
    b.set_can_focus(False)
    b.set_valign(Gtk.Align.CENTER)
    b.add(Gtk.Image.new_from_icon_name("window-close-symbolic", Gtk.IconSize.MENU))
    b.set_tooltip_text(tooltip)
    b.get_accessible().set_name("Dismiss")
    b.connect("clicked", action)
    return b


class Row(Gtk.Box):
    def __init__(self, panel, key, job):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        css(self, "row")
        self.panel, self.key, self.job = panel, key, job
        self.item = {}
        self.detail = None
        head = css(Gtk.Button(), "head")
        head.set_can_focus(False)
        head.connect("clicked", lambda *_: self.toggle())
        line = Gtk.Box(spacing=8)
        self.mark = css(Gtk.Image(), "mark")
        self.mark.set_valign(Gtk.Align.START)
        line.add(self.mark)
        words = vbox(0)
        self.name = text_label("command" if job else "agent")
        self.meta = text_label("meta")
        self.line = text_label("activity")
        for w in (self.name, self.meta, self.line):
            words.add(w)
        line.pack_start(words, True, True, 0)
        head.add(line)
        header = Gtk.Box(spacing=8)
        header.pack_start(head, True, True, 0)
        self.dismiss = dismiss_button("Dismiss command" if job else "Dismiss agent", self.forget)
        header.pack_end(self.dismiss, False, False, 0)
        self.add(header)
        self.asks = vbox(4, "asks")
        self.add(self.asks)
        self.show_all()
        self.asks.hide()

    def forget(self, *_):
        def finished(reply):
            if self.panel.rows.get(self.key) is not self:
                return
            if not reply.get("ok"):
                self.dismiss.set_sensitive(True)
                put(self.panel.title, reply.get("error") or "Could not dismiss this item.")
        self.dismiss.set_sensitive(False)
        self.panel.request(dict(op="forget", agent=self.key, completed_only=True), finished)

    def update(self, item):
        self.item = item
        state = item.get("state", "working")
        self.dismiss.set_visible(state not in OPEN)
        if self.mark.get_tooltip_text() != state:
            self.mark.set_from_icon_name(MARKS.get(state, "media-playback-start") + "-symbolic", Gtk.IconSize.MENU)
            self.mark.set_tooltip_text(state)
            for name in MARKS:
                css(self.mark, name, name == state)
        for label, text in zip((self.name, self.meta, self.line), words(item, self.job)):
            put(label, text)
        css(self.line, "bad", state == "failed")
        css(self.line, "ask", state == "waiting")
        ids = [
            (r.get("id"), r.get("type"), r.get("text"), tuple(map(option, r.get("options") or [])))
            for r in item.get("requests") or []
        ]
        sync(self.asks, ids, self.ask_box)
        self.asks.set_visible(bool(ids))
        if self.detail and self.detail.get_visible():
            self.fill()

    def ask_box(self, key):
        rid, kind, text, _ = key
        box = vbox(4)
        options = list(key[3])
        label = text_label("ask", wrap=True, select=True)
        label.set_text(question(kind, text, options))
        box.add(label)

        def answer(**data):
            self.panel.request({"op": "reply", "agent": self.key, "request": rid, **data})

        if kind == "approval":
            buttons = Gtk.Box(spacing=6, halign=Gtk.Align.END)
            buttons.add(plain("Decline", lambda: answer(yes=False)))
            buttons.add(plain("Allow", lambda: answer(yes=True), "primary"))
            box.add(buttons)
        else:
            box.add(self.panel.entry_row("Your answer…", lambda t, done: self.panel.request(
                {"op": "reply", "agent": self.key, "request": rid, "text": t}, done)))
        return box

    def toggle(self):
        if not self.detail:
            self.build()
        if self.detail.get_visible():
            self.detail.hide()
            self.panel.keyboard(False)
        else:
            self.fill()
            self.detail.show()
        self.panel.fit()

    def build(self):
        d = self.detail = vbox(6, "detail")
        self.folder = plain("", lambda: self.panel.open_folder(self.item["dir"]), "folder")
        self.folder.set_halign(Gtk.Align.START)
        self.folder.set_tooltip_text("Open folder")
        self.plan, self.log = vbox(1), vbox(3)
        self.result = text_label("result", wrap=True, select=True)
        for w in (self.folder, self.plan, self.log, self.result):
            d.add(w)
        self.tell = None
        if not self.job:
            self.tell = self.panel.entry_row("Tell this agent…", lambda t, done: self.panel.request(
                {"op": "tell", "agent": self.key, "text": t}, done))
            d.add(self.tell)
        buttons = css(Gtk.Box(spacing=12), "controls")
        self.stop = plain("Stop", lambda: self.panel.request({"op": "stop", "agent": self.key}))
        self.open = plain("Open in T3", lambda: self.panel.request({"op": "open", "agent": self.key}))
        buttons.pack_start(css(self.open, "open-thread"), False, False, 0)
        buttons.pack_end(css(self.stop, "stop-task"), False, False, 0)
        self.controls = buttons
        d.add(buttons)
        self.add(d)
        d.show_all()
        d.hide()

    def fill(self):
        item = self.item
        state = item.get("state")
        folder = str(item.get("dir") or "")
        if self.folder.get_label() != folder:
            self.folder.set_label(folder)
            self.folder.get_child().set_ellipsize(Pango.EllipsizeMode.MIDDLE)
            self.folder.get_child().set_max_width_chars(60)
        self.folder.set_visible(bool(folder))

        def step(key):
            text, status = key
            mark = {"done": "✓", "doing": "▸"}.get(status, "○")
            w = text_label("done" if status == "done" else "doing" if status == "doing" else "todo", wrap=True)
            w.set_text(f"{mark}  {flat(text, 300)}")
            return w

        def entry(key):
            _, kind, text = key
            w = text_label(kind if kind in ("user", "activity") else "message", wrap=kind != "activity", select=True)
            w.set_text(("You: " if kind == "user" else "") + (flat(text) if kind == "activity" else text[:1500]))
            return w

        sync(self.plan, [(str(p[0]), p[1]) for p in item.get("plan") or []], step)
        log = [(e.get("t"), e.get("kind"), str(e.get("text") or "").strip()) for e in (item.get("log") or [])[-12:]]
        result = str(item.get("result") or "").strip()
        if result and log and log[-1][1] == "message" and log[-1][2] == result:
            log.pop()  # Shown once, as the result.
        sync(self.log, log, entry)
        self.plan.set_visible(bool(item.get("plan")))
        self.log.set_visible(bool(log))
        if self.job:
            put(self.result, str(item.get("output") or "").rstrip()[-3000:])
        else:
            put(self.result, ("Result\n" + result[:4000]) if result and state not in OPEN else "")
        self.stop.set_visible(state in OPEN)
        self.open.set_visible(item.get("engine") == "t3")
        self.controls.set_visible(state in OPEN or item.get("engine") == "t3")


class Panel(Gtk.Box):
    def __init__(self, request, keyboard, open_folder, resized):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.set_name("agents")
        self.request, self.keyboard = request, keyboard
        self.open_folder, self.resized = open_folder, resized
        self.rows = {}
        self.shown_usage = None
        self.height = 0
        self.title = text_label("title")
        self.add(self.title)
        scroll = self.scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_max_content_height(420)
        self.list, self.hooks = vbox(0), vbox(0)
        self.body = vbox(0)
        self.body.add(self.list)
        self.body.add(self.hooks)
        scroll.add(self.body)
        self.add(scroll)
        self.usage = vbox(3, "usage")
        self.add(self.usage)
        self.set_size_request(500, -1)
        self.show_all()
        self.hide()
        self.set_no_show_all(True)
        self.fitting = False
        self.connect("map", lambda *_: self.fit())
        GLib.timeout_add_seconds(15, self.tick)

    def fit(self):
        """The window takes minimum sizes, so tell the list how tall its rows are."""
        if not self.fitting:
            self.fitting = True
            GLib.idle_add(self.measure)

    def measure(self):
        self.fitting = False
        width = max(self.body.get_allocated_width(), 480)
        self.scroll.set_min_content_height(min(420, self.body.get_preferred_height_for_width(width)[1]))
        height = self.get_preferred_height()[0]
        if height != self.height:  # A layer surface only shrinks when asked.
            self.height = height
            self.resized()

    def tick(self):
        if self.get_visible():
            for row in self.rows.values():
                row.update(row.item)
        return True

    def entry_row(self, hint, send):
        box = Gtk.Box(spacing=4)
        entry = Gtk.Entry()
        entry.set_placeholder_text(hint)
        entry.set_max_length(3000)
        entry.set_width_chars(10)

        def submit(*_):
            text = entry.get_text().strip()
            if not text:
                return

            def done(r):
                if r.get("ok"):
                    if entry.get_text().strip() == text:
                        entry.set_text("")
                    self.keyboard(False)
                else:  # The words stay in the field.
                    entry.set_tooltip_text(r.get("error"))
                    put(self.title, r.get("error") or "Not sent.")

            send(text, done)

        entry.connect("activate", submit)
        # The layer surface has no keyboard until asked.
        entry.connect("button-press-event", lambda *_: (self.keyboard(True), entry.grab_focus(), False)[2])
        box.pack_start(entry, True, True, 0)
        box.add(plain("Send", submit, "primary"))
        return box

    def hook_row(self, key):
        id, name, trigger = key
        row = css(Gtk.Box(spacing=8), "row")
        lines = vbox(0)
        for cls, text in (("agent", name), ("meta", f"When {trigger}")):
            label = text_label(cls)
            label.set_text(flat(text))
            lines.add(label)
        row.pack_start(lines, True, True, 0)

        def failed(reply):
            if not reply.get("ok"):
                button.set_sensitive(True)
                put(self.title, reply.get("error") or "Could not dismiss this hook.")

        def stop(*_):
            button.set_sensitive(False)
            self.request(dict(op="unhook", hook=id), failed)

        button = dismiss_button("Stop watching", stop)
        row.pack_end(button, False, False, 0)
        return row

    def update(self, snapshot):
        hooks = snapshot.get("hooks") or []
        sync(self.hooks, [(h.get("id"), h.get("name"), h.get("when")) for h in hooks], self.hook_row)
        agents, jobs = snapshot.get("agents") or [], snapshot.get("jobs") or []
        items = tasks(snapshot)
        for key in [k for k in self.rows if k not in items]:
            self.rows.pop(key).destroy()
        for i, (key, (item, job)) in enumerate(items.items()):
            if key not in self.rows:
                self.rows[key] = Row(self, key, job)
                self.list.add(self.rows[key])
            self.list.reorder_child(self.rows[key], i)
            self.rows[key].update(item)

        working = [a for a in agents if a.get("state") in BUSY]
        threads = sum(a.get("threads") or 1 for a in working)
        parts = []
        if working:
            parts.append(f"{len(working)} agent{'s' * (len(working) > 1)} working in {threads} thread{'s' * (threads > 1)}")
        if waiting := sum(a.get("state") == "waiting" or bool(a.get("requests")) for a in agents):
            parts.append(f"{waiting} waiting for you")
        if running := sum(j.get("state") == "working" for j in jobs):
            parts.append(f"{running} command{'s' * (running > 1)} running")
        if hooks:
            parts.append(f"{len(hooks)} hook{'s' * (len(hooks) > 1)}")
        put(self.title, " · ".join(parts) or ("Recent activity" if items else "No agents"))
        self.show_usage(providers(snapshot.get("usage")))
        self.fit()

    def show_usage(self, data):
        if data == self.shown_usage:
            return
        self.shown_usage = data
        for child in self.usage.get_children():
            child.destroy()
        for title, windows, error in data:
            line = Gtk.Box(spacing=12)
            name = css(Gtk.Label(label=title, xalign=0), "provider")
            name.set_width_chars(13)
            name.set_valign(Gtk.Align.START)
            line.add(name)
            if error:
                label = text_label("meta")
                label.set_text("unavailable")
                label.set_tooltip_text(str(error))
                line.add(label)
            for window, used, resets in [] if error else windows:
                box = vbox(2)
                label = text_label("meta")
                label.set_text(f"{window} {max(0, 100 - used)}% left" + (f" · resets {resets}" if resets else ""))
                bar = css(Gtk.ProgressBar(), "quota")
                bar.set_fraction(max(0, min(1, 1 - used / 100)))
                css(bar, "warn", 75 <= used < 90)
                css(bar, "crit", used >= 90)
                css(label, "warn", 75 <= used < 90)
                css(label, "crit", used >= 90)
                box.add(label)
                box.add(bar)
                line.pack_start(box, True, True, 0)
            self.usage.add(line)
        self.usage.show_all()
        self.usage.set_visible(bool(data))
