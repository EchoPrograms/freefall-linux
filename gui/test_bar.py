"""The bar against a fake worker: command line, details, fading text, dictation, fast mode.

Needs a Wayland session. No mic, model or sound. Run: GDK_BACKEND=wayland /usr/bin/python3 test_bar.py
"""

import io
import json
import os
import tempfile
import time
from pathlib import Path

tmp = Path(tempfile.mkdtemp())
os.environ["FREEFALL_CREW_SOCK"] = str(tmp / "crew.sock")

import app
import name
from details import remaining
from overlay import Gtk


class Process:
    def __init__(self):
        self.stdin, self.stdout, self.pid = io.BytesIO(), None, 0

    def poll(self):
        return 0


name.FILE = tmp / "name"
app.STATE, app.PREFERENCE, app.VOICE_PREFERENCE, app.FAST = tmp, tmp / "model", tmp / "voice", tmp / "fast"
app.launch = lambda *a, **k: Process()
app.stop = lambda p: None
app.background = lambda fn: None
app.PER_WORD, app.MIN_READ, app.AFTER_READ, app.QUESTION = 0.05, 0.3, 0.2, 1.5
app.LINGER, app.HOLD, app.TICK = 0.4, 0.3, 0.02
g = app.init()


def running():
    p = Process()
    p.poll = lambda: None  # Or the bar starts another one.
    return p


g.worker = running()
said = []
g.say = said.append
g.warming = False
log = []


def sent(*ops):
    """What went to the worker since the last look."""
    out = [json.loads(line) for line in g.worker.stdin.getvalue().splitlines()]
    g.worker.stdin = io.BytesIO()
    return [m for m in out if not ops or m["op"] in ops]


def idle(seconds=0.05):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        while Gtk.events_pending():
            Gtk.main_iteration()
        time.sleep(0.005)


def worker(**ev):
    g.response(g.worker, {"id": g.epoch, **ev})
    idle()


def done(**ev):
    worker(**{"done": True, "answer": "", "ink": [], "size": [1, 1], **ev})


mic = g.voice = Process()


def hear(**ev):
    g.event(mic, ev)
    idle(0.01)


def task(text="Do it"):
    g.cancel_turn()
    g.accepted = g.listening = True
    g.voice = mic
    g.tts = False
    hear(text=text)
    sent()


line = lambda: g.line.get_child().get_text()
idle(0.3)
width = g.win.get_size()[0]

# The command being run, on one line under the bar.
task()
assert not g.line.get_visible()
command = "du -sh ~/Downloads | sort -h\n" + "&& echo a very long command " * 30
worker(action="run", label="Running", detail=command)
assert g.status.get_text() == "Running…" and g.line.get_visible()
assert "\n" not in line() and line().startswith("du -sh") and g.line.get_tooltip_text() == command.strip()
assert g.win.get_size()[0] == width, (g.win.get_size(), width)
worker(action="click", label="Clicking", detail="")
assert g.line.get_visible() and line() == "Clicking…"  # No jumping.
worker(action="run", label="Running", detail=command)
g.line.clicked()
idle(0.2)
assert g.details.get_visible() and g.details.scroll.get_visible()
assert g.details.full.get_text() == command.strip() and g.details.scroll.get_allocated_height() <= 130
assert g.win.get_size()[0] == width, (g.win.get_size(), width)
done()
idle(0.2)
assert g.line.get_visible()
idle(0.4)
assert not g.line.get_visible() and not g.details.scroll.get_visible()

# Numbers. Totals survive a change of model.
d = g.details
assert d.speed.get_text() == "No call yet" and d.note.get_text() == "Codex usage not read yet"
g.response(g.worker, dict(spent=dict(model="t", input=45000, cached=30000, output=3200, seconds=4.8, first=0.8)))
g.snapshot = dict(usage=dict(codex=dict(plan="plus", windows=[dict(name="5h", used=12, resets=None), dict(name="week", used=81, resets=None)]),
                             claude=dict(windows=[dict(name="5h", used=3, resets=None), dict(name="week", model="Opus", used=50, resets=None)])))
g.update_details()
assert d.speed.get_text() == "800 tokens/s · first token 0.8 s", d.speed.get_text()
assert d.tokens.get_text() == "48.2k · in 45.0k · cached 30.0k · out 3.2k", d.tokens.get_text()


def labels(widget):
    if isinstance(widget, Gtk.Label):
        yield widget.get_text()
    elif isinstance(widget, Gtk.Container):
        for child in widget.get_children():
            yield from labels(child)


assert list(labels(d.usage)) == ["Codex Plus", "5h 88% left", "week 19% left"] and not d.note.get_visible()
# The ring around the drop.
g.update_left()
assert g.left == {"5h": 88, "week": 19} and g.handle.get_tooltip_text().startswith("Codex usage\n5-hour: 88% left\nWeekly: 19% left\n")
windows = [dict(name="5h", used=99.8, resets=50), dict(name="week", used=30), dict(name="week", model="haiku", used=60.4), dict(name="week", model="opus", used=90)]
assert remaining("claude", dict(claude=dict(windows=windows)), 40)[0] == {"5h": 0, "week": 40}
assert remaining("claude", dict(claude=dict(windows=windows)), 60)[0] == {"5h": 100, "week": 40}  # It was reset meanwhile.
assert remaining("codex", dict(codex=dict(error="x"))) == remaining("codex", None) == ({}, "")
g.brain = "claude"
g.update_model()
g.response(g.worker, dict(spent=dict(model="h", input=1000, cached=0, output=100, seconds=1, first=None)))
g.update_details()
assert d.speed.get_text() == "100 tokens/s" and d.tokens.get_text().endswith("\nClaude Haiku: 1.1k")
assert d.tokens.get_text().startswith("49.3k") and list(labels(d.usage)) == ["Claude", "5h 97% left"]
g.brain = "local"
g.update_model()
assert d.note.get_text() == "Runs locally, no limit" and not d.usage.get_visible()
g.update_left()
assert g.left == {} and "left" not in g.handle.get_tooltip_text()
g.brain = "codex"
g.update_model()
clock = d.session.get_text()
idle(1.1)
assert d.session.get_text() != clock
g.show_details(False)


# Written text goes once it was read. Drawings stay. Every clearing is reported.
def text(words, **ev):
    task()
    done(written=words, answer=words, **ev)
    sent()


def gone(within):
    end = time.monotonic() + within
    while g.ink.written:
        assert time.monotonic() < end, "still there: " + g.ink.written
        idle()
    idle(0.2)


mark = ("line", [0, 0, 10, 10], "", {})
text("Paris.", ink=[mark])
g.send(op="ask")
m = sent()[0]
assert m["shown"]["text"] == "Paris." and m["shown"]["keep"] is False and m["fast"] is False
gone(1)
assert g.ink.strokes and [m["op"] for m in sent()] == ["ink-gone"]
done(written="Paris.", ink=[mark])
assert not g.ink.written  # Repeated by the task, it stays gone.
text("Keep this.", keep=True)
idle(1)
assert g.ink.written == "Keep this."
worker(hide=True)
idle(0.3)
assert not g.ink.written and [m["op"] for m in sent()] == ["ink-gone"]
text("Which one?")
idle(1)
assert g.ink.written
gone(1)
g.speech = Process()  # Being spoken.
done(written="Reading aloud.")
idle(1)
assert g.ink.written
g.speech = None
gone(0.6)
text("Waits for a yes.")
worker(confirm=dict(confirm_id=1, summary="Buy?"))
idle(1)
assert g.ink.written
done()
gone(1)
task()
worker(edit=dict(verb="clear", args={}), written="", ink=[], size=[1, 1], answer="")
idle(0.3)
assert [m["op"] for m in sent()] == ["ink-gone"]
g.clear()
idle(0.3)
assert "ink-gone" in [m["op"] for m in sent()]

# A message being asked for: nothing said before dictation begins is classified.
task("Prompt this agent to fix the bar")
for words in ["It should be quiet.", "What are you doing?", "No, actually make it blue.", "Yeah that looks good."]:
    hear(text=words)
assert [m["text"] for m in sent("called")] == ["It should be quiet."]
worker(called=None, n=g.judgements)
assert [(m["op"], m["now"]) for m in sent()] == [("steer", False)] * 4
hear(text="Stop.")
assert "cancel" in [m["op"] for m in sent()]

# An unfinished sentence waits for the rest of it.
task("Open the editor")
hear(text="Search for cats and.")
assert not sent()
hear(speaking=True)
idle(0.5)
assert not sent("steer", "ask")  # Still talking.
hear(heard="dogs")
hear(text="Dogs.")
hear(speaking=False)
assert [m["question"] for m in sent("steer")] == ["Search for cats and Dogs."]
hear(text="Then go to the")
idle(0.5)
assert [m["question"] for m in sent("steer", "ask")] == ["Then go to the"]  # Nothing followed.
hear(text="Open the")
hear(speaking=True)
hear(speaking=False)  # A cough: no words.
assert [m["question"] for m in sent("steer")] == ["Open the"]
hear(text="Do that")
hear(text="Stop.")
idle(0.5)
assert not [m for m in sent() if m["op"] in ("steer", "ask")]

# Dictation.
task("Message Bob")
g.history.clear()
hear(text="Say I'm late and")
idle(0.5)
hear(text="First steer")
assert g.steered == g.epoch
sent()
epoch = g.epoch
worker(dictating=True)
assert g.status.get_text() == "Writing" and line() == app.DICTATING
g.response(g.worker, dict(id=epoch, unheard="First steer"))
hear(speaking=True)
hear(heard="open the")
hear(candidate="stop")
hear(text="Open the.")
hear(text="Stop.")
hear(text="Clear the drawings")
idle(0.5)
assert [(m["op"], m.get("text"), m.get("final")) for m in sent()] == [  # No sample, steer or cancel.
    ("dictate", "First steer", True), ("dictate", "open the", False), ("dictate", "Open the.", True),
    ("dictate", "Stop.", True), ("dictate", "Clear the drawings", True)]
assert g.epoch == epoch
worker(dictating=True, command="scroll down")
m = sent()
assert [(x["op"], x.get("question"), x["id"]) for x in m] == [("ask", "scroll down", epoch)], m
assert g.status.get_text() == "Thinking…"
worker(action="scroll", label="Scrolling", detail="down")
assert g.status.get_text() == "Scrolling…" and line() == "down"
hear(text="More words.")
assert [m["op"] for m in sent()] == ["dictate"]
done()
assert g.status.get_text() == "Writing" and line() == app.DICTATING
worker(dictating=False, sent=True, text="I'm late.")
assert g.history[-2:] == [("user", "I'm late."), ("assistant", "Sent.")] and not g.line.get_visible() and not g.dictating
hear(text="What time is it?")
assert [m["op"] for m in sent()] == ["ask"]

task("Message Bob")
worker(dictating=True)
hear(text="Half a message")
sent()
g.ensure_worker = lambda: None
g.cancel()
assert not g.dictating and sent()[0]["op"] == "cancel"
assert g.history[-2:] == [("user", "Half a message"), ("assistant", "Not sent.")]
task("Message Bob")
worker(dictating=True)
hear(text="Stop listening.")
worker(called="yes", n=g.judgements)
assert g.dictating and g.listening and g.standby
g.wake()
hear(text="Stop Freefall.")
assert not g.dictating

# Fast mode.
g.brain = "codex"
task()
g.response(g.worker, dict(fast=True))
assert app.FAST.exists() and g.ink.written.startswith("Fast mode is on")
g.ink.clear()
g.response(g.worker, dict(fast=True))
assert not g.ink.written  # Nothing changed.
g.response(g.worker, dict(fast=False))
assert not app.FAST.exists() and g.ink.written == "Fast mode is off."
hear(text="Fast mode on.")
assert app.FAST.exists()
g.brain = "claude"
g.response(g.worker, dict(fast=False))
assert app.FAST.exists() and g.ink.written == "Only Terra has a fast mode."

# Muting is not stopping: the task goes on, asks, and gets its answer after unmuting.
g.brain = "codex"
g.cancel()


def microphone():
    g.voice, g.reader, g.echo = mic, Process(), Process()
    mic.stdin, mic.poll = io.BytesIO(), lambda: None
    g.listening = True


task("Buy the red mug")
microphone()
hear(speaking=True)
sent()
g.toggle()
assert not g.listening and g.acting and g.pending and g.voice and not g.reader and not g.echo and not sent()
hear(text="And gift wrap it.")  # Was being said when the microphone went off.
assert [m["question"] for m in sent("steer")] == ["And gift wrap it."]
hear(exit=True, reader=Process())
assert g.pending and g.voice
worker(confirm=dict(confirm_id=5, summary="Buy the Red Classic for $12?"))
assert g.confirmation and "Turn on the microphone" in g.hint.get_text()
g.toggle()
assert g.listening and g.confirmation and g.notice.get_visible() and g.hint.get_text().endswith("Say “yes” or “no”.")
hear(speaking=True)
hear(text="Yes.")
assert [m["approved"] for m in sent("confirm")] == [True] and g.acting
for words in ("Stop listening", "Hey, can you stop listening?", "Mute for a second"):
    microphone()
    sent()
    hear(text=words)
    assert sent("called")[0]["text"] == words
    hear(text="This conversation should be ignored.")
    worker(called="yes", n=g.judgements)
    assert g.listening and g.standby and g.reader and g.acting
    assert g.mic.get_style_context().has_class("standby")
    sent()
    hear(speaking=True)
    hear(heard="open a browser")
    hear(candidate="open a browser")
    hear(text="open a browser")
    assert not [m for m in sent() if m["op"] != "ink-gone"]  # Text may fade meanwhile.
    hear(text="I'm working on this Freefall thing")
    worker(called=None, n=g.judgements)
    assert g.standby and not sent("ask","steer")
    hear(text="Freefall")
    worker(called="listen", n=g.judgements)
    assert not g.standby and not sent("ask","steer")
g.rest()
hear(text="Freefall, open Firefox")
worker(called="do", n=g.judgements)
assert not g.standby and [m["question"] for m in sent("steer")] == ["open Firefox"]
g.rest()
hear(text="Start listening again")
g.wake()
worker(called="do", n=g.judgements)
assert not g.standby and not sent("ask","steer")
g.rest()
g.signal_toggle()
assert not g.listening and not g.reader and not g.standby
for words in ("Please mute the microphone.", "turn my mic off"):
    microphone()
    hear(text=words)
    assert not g.listening and g.acting and not sent("cancel"), words
done(answer="Which color?", written="Which color?")
idle(app.QUESTION + 0.4)
assert g.ink.written == "Which color?" and g.status.get_text() == "Muted"  # Waits until it can be answered.
microphone()
hear(exit=True, reader=g.reader)
assert not g.listening and g.status.get_text() == "Error"
g.cancel()
assert not g.voice

# Hovering over "Error" shows what really went wrong.
(tmp / "worker.log").write_text("Traceback (most recent call last):\nModuleNotFoundError: No module named 'spend'\n")
g.response(g.worker, {"exit": True})
assert g.status.get_text() == "Error" and g.status.get_tooltip_text().endswith("No module named 'spend'"), g.status.get_tooltip_text()
# On standby by itself: not while it works, asks or hears someone, and the recogniser is told.
app.IDLE, told, g.worker = 0.3, [], running()
asked = []
g.crew.request = lambda m, *a: asked.append(m)


def begin(text="Write a long report"):
    g.cancel()
    microphone()
    g.voice.send_signal = told.append
    g.paced, g.accepted = False, True
    hear(text=text)
    assert g.acting and not g.standby
    sent()


begin()
hear(speaking=True)
idle(0.4)
assert not g.standby  # Still talking.
hear(speaking=False)
idle(0.4)
assert g.standby and g.reader and g.acting and g.pending and told[-1] == app.signal.SIGUSR1  # The work goes on.
assert g.status.get_text() == "Thinking…" and (tmp / "status").read_text() == "Standby · Thinking…"
hear(text="The weather is nice.")
assert not sent("cancel", "steer", "ask", "discard")
done(answer="It is written.", written="It is written.")
assert not g.standby and told[-1] == app.signal.SIGUSR2  # Its end is news.
idle(0.15)
assert not g.standby
idle(0.4)
assert g.standby
g.snapshot = dict(agents=[dict(id="a1", name="Site", state="working")])
g.crew_event(dict(event="request", id="e1", agent="a1", request=dict(id="r1", type="approval", text="run npm")))
g.snapshot["agents"][0]["requests"] = [dict(id="r1")]
idle(0.6)
assert not g.standby and g.confirmation  # An agent asks, and "yes" is enough.
hear(speaking=True)
hear(text="Yes.")
assert asked[-2]["yes"] is True or asked[-1].get("yes") is True, asked
g.snapshot["agents"][0]["requests"] = []
idle(0.5)
assert g.standby
g.crew_event(dict(event="answer", id="e2", agent="a1", question="?", text="Half done."))
idle(0.2)
assert not g.standby and g.ink.written.endswith("Half done.")
begin()
idle(0.4)
worker(confirm=dict(confirm_id=9, summary="Buy it?"))
assert not g.standby and g.confirmation
# "Do this, then go on standby": asked for, so the end of the work does not end it.
for early in (True, False):
    begin()
    idle(0.4 if early else 0.05)
    assert g.standby is early
    g.response(g.worker, dict(standby=True))
    done(answer="Done.")
    idle(0.1)
    assert g.standby

# The microphone button is only that. What was said before the click still counts, what was said on standby does not.
begin()
hear(text="Do three things and then go on standby")
g.toggle()
hear(text="And be quick")
worker(called=None, n=g.judgements)
assert not g.listening and g.acting and [m["question"] for m in sent("steer")] == ["Do three things and then go on standby", "And be quick"]
assert not sent("cancel") and g.abort.get_sensitive()
begin()
g.rest()
hear(text="Freefall, open Firefox")
g.toggle()
worker(called="do", n=g.judgements)
assert not g.listening and not g.standby and [m["question"] for m in sent("steer")] == ["open Firefox"]
begin()
g.rest()
g.toggle()
hear(text="So anyway, she said")
assert not g.listening and g.acting and not sent("steer", "ask", "cancel")

# Stop ends the conversation first, then what is left in the background.
g.snapshot = dict(agents=[dict(id="a1", state="working"), dict(id="a2", state="done")], jobs=[dict(id="job-1", state="working")])
g.abort.clicked()
idle()
assert not g.acting and "cancel" in [m["op"] for m in sent()] and g.abort.get_sensitive() and "(2)" in g.abort.get_tooltip_text()
asked.clear()
g.abort.clicked()
assert asked == [dict(op="stop", agent="a1"), dict(op="stop", agent="job-1")], asked
g.snapshot = {}
g.refresh()
assert not g.abort.get_sensitive()
app.IDLE = 20

# Another name: a bad one says why, a good one is saved, and the bar starts anew once nothing runs.
g.show_details(True)
g.brain = "local"
g.update_model()
assert d.name.get_visible() and not d.effort.get_visible() and not d.name_note.get_visible()
d.name.set_text("R2D2")
assert d.name_note.get_text() == "Press Enter to apply. Freefall starts anew."
d.name.activate()
assert d.name_note.get_text().startswith("Use 2 to 30 letters") and not g.renaming and not name.FILE.exists()
d.name.emit("focus-out-event", app.Gdk.Event.new(app.Gdk.EventType.FOCUS_CHANGE))
assert d.name.get_text() == "Freefall" and not d.name_note.get_visible()
d.name.activate()
assert not g.renaming  # Unchanged.
quits = []
g.quit = lambda: quits.append(1)
g.pending = True
d.name.set_text("Jarvis")
d.name.activate()
idle(0.1)
assert name.FILE.read_text() == "Jarvis" and g.renaming and not quits
assert d.name_note.get_text() == "Applies when the current task is done."
g.pending = False
idle(0.1)
assert quits == [1] and g.restart == ""
print("ok")
