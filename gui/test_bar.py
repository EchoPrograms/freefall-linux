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
app.TUCKED = tmp / "tucked"
app.TUCKED.write_text("left 300")
g = app.init()
assert g.tab.get_visible() and not g.panel.get_visible() and g.side == "left"  # As the last bar was left.
g.tuck(False)
assert g.panel.get_visible() and not g.tab.get_visible() and not app.TUCKED.exists()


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
    g.joining = None  # It is at work: what is said now is no rest of the request.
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

# A light is switched while a task runs, or while it waits for a yes: both go on.
task("Fill in the form")
hear(text="Turn off the lamp.")
assert [(m["op"], m["question"]) for m in sent()] == [("steer", "Turn off the lamp.")]
worker(beside="Turn off the lamp.", name="house lights", failed="")
assert g.acting and g.prompt == "Fill in the form" and g.transcript.said[-1][2] == "Done: house lights."
worker(confirm=dict(confirm_id=7, summary="Send the form?"))
hear(speaking=True)
hear(text="Turn off the lamp.")
assert [(m["op"], m.get("confirm_id")) for m in sent()] == [("beside", 7)] and g.confirmation == 7
worker(beside="Turn off the lamp.", name="house lights", failed="")
assert g.confirmation == 7 and g.notice.get_visible() and [e[2] for e in g.transcript.said[-2:]] == ["Turn off the lamp.", "Done: house lights."]
hear(text="Turn on light mode.")
sent()
worker(other="Turn on light mode.", confirm_id=7)  # It was an answer after all.
assert not g.confirmation and [(m["op"], m.get("approved")) for m in sent()] == [("confirm", False), ("steer", None)]
worker(confirm=dict(confirm_id=8, summary="Send the form?"))
hear(text="Yes but add my name")
assert [(m["op"], m.get("approved")) for m in sent()] == [("confirm", False), ("steer", None)]
g.cancel_turn()
sent()

# A message being asked for: nothing said before dictation begins is classified.
task("Prompt this agent to fix the bar")
phone = []
g.remote.heard = lambda text, final: phone.append((text, final))
sentences = ["It should be quiet.", "What are you doing?", "No, actually make it blue.", "Yeah that looks good."]
for words in sentences:
    hear(text=words)
assert [m["text"] for m in sent("called")] == ["It should be quiet."]
worker(called=None, n=g.judgements)
assert [(m["op"], m["now"]) for m in sent()] == [("steer", False)] * 4
assert phone == [(text, True) for text in sentences], phone
del g.remote.heard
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
    hear(text="I was listening to the radio")
    worker(called=None, n=g.judgements)
    assert g.standby and not sent("ask","steer")
    hear(text="Freefall")  # Its name is enough, without a model.
    assert not g.standby and not sent("ask","steer","called")
g.rest()
phone.clear()
g.remote.heard = lambda text, final: phone.append((text, final))
hear(text="Freefall, open Firefox")
hear(text="Show the bookmarks.")
assert phone == [("open Firefox", True), ("Show the bookmarks.", True)], phone
del g.remote.heard
assert not g.standby and [m["question"] for m in sent("steer")] == ["open Firefox", "Show the bookmarks."]
# The listener hears the name before the sentence ends: awake at once, and the rest is a request.
g.rest()
hear(speaking=True)
hear(called=True)
assert not g.standby and g.partial and not sent("ask", "steer", "called")
hear(text="Free fall, open Firefox")
hear(speaking=False)
assert [m["question"] for m in sent("steer")] == ["open Firefox"]
# Only the name, written wrong in the end. What comes next is a request as it is.
for words in ("Free fall.", "Breathe on."):
    g.rest()
    hear(speaking=True)
    hear(called=True)
    hear(text=words)
    hear(speaking=False)
    assert not g.standby and not g.partial and not sent("ask", "steer", "called"), words
    hear(text="Open Firefox.")
    assert [m["question"] for m in sent("steer")] == ["Open Firefox."]
# A name in a sentence that is never written does not change the next one. Awake or muted, it means nothing.
g.rest()
hear(speaking=True)
hear(called=True)
hear(speaking=False)
hear(called=True)
hear(text="Look up.")
assert [m["question"] for m in sent("steer")] == ["Look up."] and not g.standby
g.rest()
g.mute()
hear(called=True)
assert not g.listening and g.asleep
microphone()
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
    g.joining = None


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
# The permission override: a real press turns it on and answers the open question. The worker can only turn it off.
def press(at=1, virtual=False):
    app.laptop_screen.virtual, was = lambda: virtual, app.laptop_screen.virtual
    event = app.Gdk.Event.new(app.Gdk.EventType.BUTTON_PRESS)
    event.button.button, event.button.window = at, g.allow.get_window()
    g.allow.emit("button-press-event", event)
    app.laptop_screen.virtual = was


begin()
g.allow.clicked()
press(virtual=True)
press(at=3)
worker(override=True)
assert not g.override and not sent("override")
worker(confirm=dict(confirm_id=9, summary="Buy it?"))
press()
assert g.override and not g.confirmation and g.allow.get_style_context().has_class("override")
assert [(m["op"], m.get("on"), m.get("approved")) for m in sent("override", "confirm")] == [("override", True, None), ("confirm", None, True)]
n = len(asked)
g.crew_event(dict(event="request", id="e9", agent="a1", request=dict(id="r9", type="approval", text="run npm")))
g.snapshot["agents"][0]["requests"] = [dict(id="r9")]
idle(0.6)
assert any(a.get("yes") is True and a.get("request") == "r9" for a in asked[n:]) and not g.confirmation, asked[n:]
g.snapshot["agents"][0]["requests"] = []
g.send(op="ask")
assert sent("ask")[0]["override"] is True
worker(override=False)
assert not g.override and [m["on"] for m in sent("override")] == [False]
press()
press()
assert not g.override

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

# A whole request said on standby: kept here, and sent only as a reference when a later one points back to it.
begin()
g.overheard.clear()
g.rest()
hear(text="Make a page about otters.")
hear(text="I want it to have a red title.")
hear(text="And a photo.")
assert g.standby and not sent("steer", "ask", "heard")
hear(text="Freefall, open Firefox")
assert ["overheard" in m for m in sent("steer")] == [False]
g.rest()
hear(text="Freefall")
hear(text="Can you implement what I just said?")
kept = sent("steer")[0]
assert kept["question"] == "Can you implement what I just said?"
assert [line.split(") ")[1] for line in kept["overheard"].splitlines()] == ["Make a page about otters.", "I want it to have a red title.", "And a photo."]
g.cancel()
microphone()
g.accepted = True
g.rest()
hear(text="Freefall, do what I just said")
assert "otters" in sent("ask")[0]["overheard"]  # Also as a new request.
begin()
g.rest()
g.mute()
size = len(g.overheard)
hear(text="Nobody should keep this")
assert len(g.overheard) == size
g.clear()
assert not g.overheard

begin()
g.rest()
g.toggle()
# On standby by itself, a request without the name is judged as a whole after a pause, and only a clear one counts.
app.PAUSE, app.IDLE = 0.15, 30


def doze():
    begin()
    g.response(g.worker, dict(standby="auto"))
    assert g.standby and g.dozed
    g.overheard.clear()
    sent()


def spoken(text):
    hear(speaking=True)
    hear(text=text)
    hear(speaking=False)


def judged(word):
    asked = sent("called")
    assert len(asked) == 1 and asked[0]["guess"], asked
    worker(called=word, n=asked[0]["n"])
    return asked[0]


doze()
spoken("Make a page about otters.")
idle(0.05)
spoken("With a red title.")  # After a short pause.
assert not sent("called")
idle(0.25)
asked_for = judged("do")
assert asked_for["text"] == "Make a page about otters. With a red title." and "Write a long report" in asked_for["about"]
assert not g.standby and [m["question"] for m in sent("steer")] == ["Make a page about otters. With a red title."] and not g.overheard
# The speaker goes on while it is judged: all of it counts, the first verdict does not.
doze()
spoken("Make a page about otters.")
idle(0.25)
first = sent("called")[0]
hear(speaking=True)
worker(called="do", n=first["n"])
assert g.standby
hear(text="And a photo.")
hear(speaking=False)
idle(0.25)
assert judged("do")["text"] == "Make a page about otters. And a photo."
assert not g.standby and [m["question"] for m in sent("steer")] == ["Make a page about otters. And a photo."]
# A sound without words does not cost a second question.
doze()
spoken("Close this window.")
idle(0.25)
first = sent("called")[0]
hear(speaking=True)
worker(called="do", n=first["n"])
assert g.standby
hear(speaking=False)
idle(0.25)
assert not g.standby and not sent("called")
# Unsure or failed: nothing happens, nobody is asked, and it can still be referred to.
for word in (None, "error"):
    doze()
    spoken("Can you send me that?")
    idle(0.25)
    judged(word)
    assert g.standby and not g.ink.written and not sent("ask", "steer") and [t for _, t in g.overheard] == ["Can you send me that?"]
# "Stop listening" makes it the kind that only the name ends. So does saying it while awake.
doze()
spoken("Leave me alone.")
idle(0.25)
judged("stop")
assert g.standby and not g.dozed
spoken("Open Firefox.")
idle(0.25)
assert not sent("called") and g.standby and [t for _, t in g.overheard][-1] == "Open Firefox."
spoken("Freefall, open Firefox.")
assert not g.standby and [(m["op"], m["question"]) for m in sent("called", "steer")] == [("steer", "open Firefox.")]
# The name anywhere in it is a call.
doze()
spoken("Make a page about Freefall.")
assert not g.standby and sent("steer")[0]["question"] == "Make a page about Freefall."
# A lecture is no request.
doze()
spoken("word " * (app.LONGEST + 1))
idle(0.25)
assert not sent("called") and g.standby
# Talk that was not meant for it: standby at once. What was said is kept, and the end of that turn is no news.
begin()
done(answer="Done.")
hear(text="Mom, are you coming?")
sent()
g.response(g.worker, dict(standby="auto"))
done(answer=app.NOT_ME)
assert g.standby and g.dozed and [t for _, t in g.overheard][-1] == "Mom, are you coming?" and not g.pending
assert g.history[-1] == ("assistant", "Done.") and "Mom" not in str(g.history)
assert "Mom" not in g.transcript.told()
# That holds for all that was said in that turn, not only the end of it.
begin()
g.overheard.clear()
g.acting = False
g.ask("The title in the PDF is too small", voice=True)
hear(text="And the chart on page three is wrong")
g.response(g.worker, dict(standby="auto"))
done(answer=app.NOT_ME)
assert [t for _, t in g.overheard] == ["The title in the PDF is too small", "And the chart on page three is wrong"]
assert "chart" not in g.transcript.told() and "chart" not in app.Transcript().told()
# What is said to it counts when it is heard: stopped, in passing during a task, or with another model. The model gets all of it.
g.wake()
g.transcript.clear()
g.ask("The title in the PDF is too small", voice=True)
hear(text="I like the colours.")
g.cancel_turn()
g.ask("Open the PDF", voice=True)
done(answer="Done.")
g.ask("Tell the agent my feedback", voice=True)
talk = sent("ask")[-1]["talk"]
assert [line.split("] ")[1] for line in talk.splitlines()] == [
    "user: The title in the PDF is too small", "user: I like the colours.", "user: Open the PDF", "you: Done."], talk
g.change_mode(), g.change_mode(), g.change_mode()
assert "colours" in g.transcript.told() and "colours" in app.Transcript().told()
g.brain, brain = "local", g.brain
assert g.talk() == ""
g.brain = brain
g.clear()
assert not g.transcript.told() and not app.Transcript().told()
g.accepted = True
microphone()
# The end of real work still is.
doze()
done(answer="Done.")
assert not g.standby
# A beginning that waited for its rest is not lost.
begin()
hear(text="Make a page about the")
assert g.held
g.response(g.worker, dict(standby="auto"))
spoken("Otters.")
idle(0.25)
assert judged("do")["text"] == "Make a page about the Otters."
begin()
g.rest()
g.toggle()
# Hidden at the side: by button or voice, but never while something is asked.
g.cancel()
for words, away in (("Hide the bar.", True), ("Show the bar", False), ("minimize the bar", True)):
    g.ask(words, voice=True)
    assert g.tucked is away and g.tab.get_visible() is away and g.panel.get_visible() is not away, words
g.pending = True
g.snapshot["usage"] = dict(codex=dict(windows=[dict(name="5h", used=38), dict(name="week", used=81)]))
g.brain = "codex"
g.update_left()
g.refresh()
assert g.tab.kind == "busy" and g.tab.share.get_text() == "19%" and "Weekly: 19% left" in g.stats()
worker(confirm=dict(confirm_id=77, summary="Buy it?"))
assert g.panel.get_visible() and not g.tab.get_visible()
worker(dismiss=True)
assert g.tab.get_visible() and app.TUCKED.exists()
for text in ("hide the bar chart", "show the bars near me", "open the bar tab"):
    assert not app.HIDE_BAR.fullmatch(text), text
g.tuck(False)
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

# The notepad box: shown on request, then it follows every edit.
def pad(name="Draft", text="Hello Bob.", show=False, at=None):
    g.response(g.worker, dict(pad=dict(name=name, text=text, show=show, at=at)))
    idle(0.2)


def shown():
    buf = box.view.get_buffer()
    return buf.get_text(*buf.get_bounds(), False)


def marked():
    buf = box.view.get_buffer()
    it, found = buf.get_start_iter(), ""
    while not it.is_end():
        found += it.get_char() if it.has_tag(box.changed) else ""
        it.forward_char()
    return found


def inside():
    left, top = (app.Layer.get_margin(box.win, e) for e in (app.Layer.Edge.LEFT, app.Layer.Edge.TOP))
    width, height = box.win.get_size()
    return 0 <= left <= box.screen.width - width and 0 <= top <= box.screen.height - height


box = g.pad
g.worker = running()
pad()  # Not shown, so an edit does nothing.
assert not box.win.get_visible() and not box.name
pad(show=True)
assert box.win.get_visible() and box.name == "Draft" and shown() == "Hello Bob." and not marked() and inside()
assert app.Layer.get_margin(box.win, app.Layer.Edge.TOP) == 90 and box.win.get_size()[0] == 460, box.win.get_size()
pad(text="Hello dear Bob.")
assert shown() == "Hello dear Bob." and marked() == "dear ", marked()
pad(show=True, text="Hello dear Bob.")  # Asked again: the mark stays.
assert marked() == "dear "
pad("Other", "Not this one.")
assert shown() == "Hello dear Bob."
sent()
for op in ("ask", "steer", "heard", "aside"):
    g.send(op=op)
assert [m["pad"] for m in sent()] == ["Draft"] * 4
short = box.win.get_size()[1]
pad(text="\n".join(f"Line {i}" for i in range(200)))
tall = box.win.get_size()[1]
assert short < tall <= box.screen.height * 0.6 and inside(), (short, tall)
bar = box.scroll.get_vadjustment()
pad(text=shown() + "\nThe end.")
assert marked() == "\nThe end." and bar.get_value() > bar.get_upper() - bar.get_page_size() - 30, bar.get_value()
pad(text="Hello Bob.")
assert box.win.get_size()[1] == short, (box.win.get_size(), short)
pad(show=True, at=[99, 99])
assert inside() and app.Layer.get_margin(box.win, app.Layer.Edge.LEFT) == box.screen.width - 460
pad(text="Longer.\n" * 20)
assert inside()  # Grown at the bottom edge.
pad("Other", "Second note.", show=True)
assert box.name == "Other" and not marked() and inside()
pad("Draft", None)
assert box.win.get_visible()
pad("Other", None)
assert not box.win.get_visible() and not box.name
pad(show=True)
g.response(g.worker, dict(pad=None))
assert not box.win.get_visible() and not box.name
pad(show=True)
box.button.clicked()
assert not box.win.get_visible() and not box.name
g.send(op="ask")
assert sent()[0]["pad"] == ""
# A voice that was idle is woken, unheard, while the user still speaks. Talk in the room leaves it alone.
woken, real = [], app.background
app.background = lambda fn: fn.__qualname__.startswith("Guide.stir") and woken.append(fn)
g.wake()
g.voice, g.listening, g.tts, g.standby = mic, True, True, True
g.voiced = time.monotonic() - app.UNUSED - 1
hear(speaking=True)
assert g.standby and not woken
hear(called=True)
assert not g.standby and len(woken) == 1
hear(speaking=True)
assert len(woken) == 1  # Not for every sentence.
g.voiced, g.standby = time.monotonic() - app.UNUSED - 1, True
g.wake()  # Asked without the name, so known only after the sentence.
assert len(woken) == 2
g.voiced, g.tts = time.monotonic() - app.UNUSED - 1, False
hear(speaking=True)
assert len(woken) == 2  # Replies are not spoken.
hear(speaking=False)
app.background = real
print("ok")
