"""The expandable part of the bar: the last command in full, speed, session, tokens and plan usage."""

import math
import time
from pathlib import Path

from overlay import Gtk, cairo, drop
import effort
import myvoice
from name import DEFAULT, NAME, clean
from panel import Panel, css, providers, put, text_label, vbox, when

SPEECH_SPEED = Path.home() / ".config/freefall/guide-speech-speed"


def saved_speed():
    try:
        percent = int(SPEECH_SPEED.read_text())
        if percent in range(75, 201, 5):
            return percent
    except (OSError, ValueError):
        pass
    return 100


READ = (
    f'Read this aloud in your normal voice, in a quiet room: "Hey {NAME}, open my calendar and tell me what is '
    'planned for today. Then write a short message to a friend, and play some quiet music while I work."'
)
RECORD = {"Record": "Record my voice", "Record again": "Record my voice again", "Cancel": "Cancel recording my voice"}
PLANS = {"codex": "Codex", "claude": "Claude"}
MODELS = {"codex": "terra", "claude": "haiku"}  # Claude has weekly windows for single models.

SPANS = {"5h": "5-hour", "week": "Weekly"}


def remaining(brain, usage, now=None):
    """({"5h": percent left, "week": percent left}, the same in words) for the provider of the chosen model."""
    now = now or time.time()
    left, words = {}, {}
    for w in ((usage or {}).get(brain) or {}).get("windows") or []:
        name, used, resets = w.get("name"), w.get("used"), w.get("resets")
        if name not in SPANS or not isinstance(used, (int, float)) or w.get("model", MODELS[brain]).lower() != MODELS[brain]:
            continue
        if isinstance(resets, (int, float)) and resets <= now:  # Started anew since it was read.
            used, resets = 0, None
        share = max(0, min(100, 100 - round(used)))
        if share < left.get(name, 101):  # The tighter one counts.
            left[name] = share
            words[name] = f"{SPANS[name]}: {share}% left" + (f", resets {when(resets)}" if resets else "")
    return left, "\n".join([f"{PLANS[brain]} usage", *(words[n] for n in SPANS if n in words)]) if left else ""


def ring(widget, c, left, middle=None):
    """The drop or something else in a ring of what is left: the top half for five hours, the bottom half for the week."""
    size, w, h = 36, widget.get_allocated_width(), widget.get_allocated_height()
    scale = min(1, w / size, h / size)
    c.translate((w - size * scale) / 2, (h - size * scale) / 2)
    c.scale(scale, scale)
    c.set_line_width(3)
    c.set_line_cap(cairo.LINE_CAP_ROUND)
    gap = 0.16  # Between the halves, for the round ends too.
    for name, way in (("5h", 1), ("week", -1)):
        if name not in left:
            continue
        for share, color in ((100, (0.27, 0.28, 0.34)), (left[name], level(left[name]))):
            if share:
                c.save()
                c.translate(size / 2, size / 2)
                c.scale(1, way)  # Both halves run from left to right.
                c.new_path()
                c.arc(0, 0, 16, math.pi + gap, math.pi + gap + (math.pi - 2 * gap) * share / 100)
                c.restore()
                c.set_source_rgb(*color)
                c.stroke()
    c.translate(size / 2, size / 2)
    if middle:
        middle(c)
        return
    c.scale(0.8, 0.8)
    c.translate(-14.5, -14.5)  # The middle of the drop.
    drop(widget, c)


def level(left):
    """The same steps as the bars of the panels."""
    return (1, 0.47, 0.6) if left <= 10 else (1, 0.82, 0.4) if left <= 25 else (0.95, 0.96, 0.97)


def count(n):
    return str(n) if n < 1000 else f"{n / 1000:.1f}k" if n < 1e6 else f"{n / 1e6:.1f}M"


def clock(seconds):
    m, s = divmod(int(seconds), 60)
    return f"{m // 60} h {m % 60:02} min" if m >= 60 else f"{m} min {s:02} s"


class Details(Gtk.Box):
    def __init__(self, rename, keyboard, only=lambda on: None, record=lambda: None, forget=lambda: None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.set_name("details")
        self.full = text_label("command", wrap=True)
        self.scroll = css(Gtk.ScrolledWindow(), "full")
        self.scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.scroll.add(self.full)
        self.add(self.scroll)
        grid = Gtk.Grid(column_spacing=12, row_spacing=2)
        self.values = []
        for i, name in enumerate(("Model speed", "Session", "Tokens used")):
            key = css(Gtk.Label(label=name, xalign=0, yalign=0), "key")
            value = text_label("value", wrap=True)
            value.set_width_chars(40)
            value.set_max_width_chars(40)
            grid.attach(key, 0, i, 1, 1)
            grid.attach(value, 1, i, 1, 1)
            self.values.append(value)
        self.speed, self.session, self.tokens = self.values
        self.add(grid)
        self.rename, self.keyboard = rename, keyboard
        self.saved, self.waiting = NAME, False  # waiting: saved, and the bar has not started anew yet.
        self.settings = vbox(4, "settings")
        self.name = Gtk.Entry(text=NAME, max_length=30, placeholder_text=DEFAULT, width_chars=1)
        self.name.get_accessible().set_name("Name of the assistant")
        self.name.set_tooltip_text("Say this name to wake it. Press Enter to apply.")
        self.name.set_size_request(136, -1)
        self.name.connect("changed", lambda *_: self.say_name())
        self.name.connect("activate", self.apply_name)
        self.name.connect("focus-out-event", lambda *_: (self.name.set_text(self.saved), False)[1])
        # The layer surface has no keyboard until asked.
        self.name.connect("button-press-event", lambda *_: (self.keyboard(True), self.name.grab_focus(), False)[2])
        self.row("Name", self.name)
        self.name_note = text_label("meta", wrap=True)
        self.name_note.set_width_chars(40)
        self.name_note.set_max_width_chars(40)
        self.settings.add(self.name_note)
        choice = Gtk.ComboBoxText()
        choice.set_name("effort")
        choice.get_accessible().set_name("Terra effort")
        choice.set_size_request(136, -1)
        for key in effort.LEVELS:
            choice.append(key, "Extra high" if key == "xhigh" else key.title())
        choice.set_active_id(effort.current())
        choice.connect("changed", effort.save)
        self.effort = self.row("Terra effort", choice)
        self.speech_speed = saved_speed()
        rate = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 15, 40, 1)
        rate.set_size_request(220, -1)
        rate.set_digits(0)
        rate.set_value_pos(Gtk.PositionType.RIGHT)
        rate.set_value(self.speech_speed / 5)
        rate.add_mark(20, Gtk.PositionType.BOTTOM, None)
        rate.get_accessible().set_name("Desktop speech speed")
        rate.set_tooltip_text("Spoken replies on this computer only")
        rate.connect("format-value", lambda _, step: f"{step / 20:.2f}×")
        rate.connect("value-changed", self.change_speed)
        self.row("Desktop speech speed", rate)
        self.only = Gtk.Switch(valign=Gtk.Align.CENTER)
        self.only.get_accessible().set_name("Only listen to me")
        self.only.set_tooltip_text("Other voices are not heard. Needs a recording of yours.")
        self.toggled = self.only.connect("notify::active", lambda *_: only(self.only.get_active()))
        self.row("Only listen to me", self.only)
        buttons = Gtk.Box(spacing=6)
        self.forget = Gtk.Button(label="Forget")
        self.forget.get_accessible().set_name("Forget my voice")
        self.forget.connect("clicked", lambda *_: forget())
        buttons.add(self.forget)
        self.record = Gtk.Button(label="Record")
        self.record.set_size_request(136, -1)
        self.record.connect("clicked", lambda *_: record())
        buttons.add(self.record)
        for b in (self.forget, self.record):
            b.get_style_context().add_class("voice")
        self.voice_title = self.row("My voice", buttons).get_children()[0]
        self.voice_note = text_label("meta", wrap=True)
        self.voice_note.set_width_chars(40)
        self.voice_note.set_max_width_chars(40)
        self.settings.add(self.voice_note)
        self.voice_bar = Gtk.ProgressBar()
        self.voice_bar.get_accessible().set_name("How much of your voice is recorded")
        self.settings.add(self.voice_bar)
        self.voice_result, self.voice_mic = "", None  # What the last recording came to.
        self.add(self.settings)
        self.buttons = Gtk.FlowBox(  # Of plugins.
            selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=6, column_spacing=6, row_spacing=4)
        self.add(self.buttons)
        self.usage = vbox(3, "usage")
        self.add(self.usage)
        self.note = text_label("meta")
        self.add(self.note)
        self.shown_usage = None
        self.totals = {}  # model -> [input, cached, output]
        self.last = None  # The last finished call.
        self.show_all()
        self.scroll.hide()
        self.name_note.hide()
        self.voice_note.hide()
        self.voice_bar.hide()
        self.forget.hide()
        self.buttons.hide()
        self.hide()
        self.set_no_show_all(True)

    def row(self, title, control):
        row = Gtk.Box(spacing=16)
        row.pack_start(css(Gtk.Label(label=title, xalign=0), "key"), True, True, 0)
        row.pack_end(control, False, False, 0)
        self.settings.add(row)
        return row

    def update_voice(self, mic, learning):
        """A recording counts for one microphone."""
        has = myvoice.recording(mic).exists()
        with self.only.handler_block(self.toggled):
            self.only.set_active(has and myvoice.enabled())
        self.only.set_sensitive(has)
        if mic != self.voice_mic:
            self.voice_mic, self.voice_result = mic, ""
        self.voice_title.set_text("My voice (phone)" if mic == "phone" else "My voice")
        label = "Cancel" if learning else "Record again" if has else "Record"
        self.record.set_label(label)
        self.record.get_accessible().set_name(RECORD[label])
        self.forget.set_visible(has)
        self.forget.set_sensitive(not learning)
        put(self.voice_note, READ if learning else self.voice_result)
        self.voice_bar.set_visible(learning)

    def change_speed(self, rate):
        self.speech_speed = round(rate.get_value()) * 5
        try:
            SPEECH_SPEED.parent.mkdir(parents=True, exist_ok=True)
            SPEECH_SPEED.write_text(str(self.speech_speed))
        except OSError:
            self.say_name("Could not save speech speed.")

    def say_name(self, error=""):
        typed = self.name.get_text() != self.saved
        waiting = "Applies when the current task is done." if self.waiting else ""
        put(self.name_note, error or (f"Press Enter to apply. {NAME} starts anew." if typed else waiting))

    def apply_name(self, *_):
        try:
            new = clean(self.name.get_text())
            if new != self.saved:
                self.rename(new)
                self.saved, self.waiting = new, True
        except (OSError, ValueError) as e:
            self.say_name(str(e))
            return
        self.name.set_text(new)
        self.say_name()
        self.get_toplevel().set_focus(None)
        self.keyboard(False)

    def show_full(self, text):
        put(self.full, text)
        self.scroll.set_visible(bool(text))
        if text:  # The window takes minimum sizes: say how tall, up to about 8 lines.
            width = self.full.get_allocated_width()
            height = self.full.get_preferred_height_for_width(width if width > 1 else 380)[1]
            self.scroll.set_min_content_height(min(120, height))

    def spent(self, brain, call):
        if (call.get("output") or 0) >= 20:  # A few words say nothing about the speed.
            self.last = call
        total = self.totals.setdefault(brain, [0, 0, 0])
        for i, key in enumerate(("input", "cached", "output")):
            total[i] += call.get(key) or 0

    def update(self, brain, title, usage):
        self.effort.set_visible(brain == "codex")
        call = self.last or {}
        first = call.get("first")
        seconds = (call.get("seconds") or 0) - (first or 0)
        speed = f"{(call.get('output') or 0) / seconds:.0f} tokens/s" if seconds > 0 else "No call yet"
        put(self.speed, speed + (f" · first token {first:.1f} s" if seconds > 0 and first is not None else ""))
        sent, cached, out = (sum(t[i] for t in self.totals.values()) for i in range(3))
        text = f"{count(sent + out)} · in {count(sent)} · cached {count(cached)} · out {count(out)}"
        if set(self.totals) - {brain}:
            mine = self.totals.get(brain, [0, 0, 0])
            text += f"\n{title}: {count(mine[0] + mine[2])}"
        put(self.tokens, text)

        plan = PLANS.get(brain)
        data = [p for p in providers(usage) if plan and p[0].startswith(plan)]
        data = [
            (name, [w for w in windows if " " not in w[0] or MODELS[brain] in w[0].lower()], error)
            for name, windows, error in data
        ]
        Panel.show_usage(self, data)  # Same bars as the agents panel.
        self.usage.set_visible(bool(data))
        put(self.note, "Runs locally, no limit" if not plan else "" if data else f"{plan} usage not read yet")
