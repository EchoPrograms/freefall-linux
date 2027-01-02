"""The bar with a phone on its socket, against a fake worker, voice and recogniser. Needs a Wayland session (the lab). No sound.

Run: GDK_BACKEND=wayland /usr/bin/python3 test_remote.py
"""

import io
import json
import os
import socket
import stat
import subprocess as sp
import sys
import tempfile
import threading
import time
from pathlib import Path

tmp = Path(tempfile.mkdtemp())
os.environ["FREEFALL_CREW_SOCK"] = str(tmp / "crew.sock")
os.environ["FREEFALL_STATE"] = str(tmp / "state")

import app
import remote
from overlay import Gtk, cairo
from PIL import Image

LISTEN = "import signal, sys\nfor s in (signal.SIGUSR1, signal.SIGUSR2): signal.signal(s, signal.SIG_IGN)\nfor data in iter(lambda: sys.stdin.buffer.read1(4096), b''):\n  open(sys.argv[1], 'ab').write(data)"
SPEAK = "import sys\nfor line in sys.stdin.buffer:\n  sys.stdout.buffer.write((192000).to_bytes(4, 'little') + b'\\1\\2' * 96000); sys.stdout.buffer.flush()"


class Worker:
    pid = 0

    def __init__(self):
        self.stdin = io.BytesIO()

    def poll(self):
        return None


started, launch = [], app.launch
at_laptop = []
app.until_source = lambda old, echo=None: None


def fake(cmd, log=None, **how):
    cmd = [str(c) for c in cmd]
    started.append(cmd)
    if "listen.py" in cmd[1]:
        return sp.Popen([sys.executable, "-c", LISTEN, str(tmp / "mic")], start_new_session=True, stdin=sp.PIPE, stdout=sp.PIPE)
    if "speak.py" in cmd[1]:
        return sp.Popen([sys.executable, "-c", SPEAK], start_new_session=True, stdin=sp.PIPE, stdout=sp.PIPE)
    if "guide.py" in " ".join(cmd):
        p = Worker()
        p.stdout, p.wait = iter(()), lambda: time.sleep(100)
        return p
    if at_laptop and cmd[0] in ("pw-cli", "parec", "paplay"):
        return sp.Popen(["sleep", "100"], start_new_session=True, stdin=sp.PIPE if cmd[0] == "paplay" else None)
    raise AssertionError(cmd)  # Nothing else may be started: no microphone and no loudspeaker of the laptop.


app.launch = fake
stop = app.stop
app.stop = lambda p: None if isinstance(p, Worker) else stop(p)
app.model_preferences.AGENT = tmp / "agent-model"
app.STATE, app.PREFERENCE, app.VOICE_PREFERENCE, app.FAST = tmp, tmp / "model", tmp / "voice", tmp / "fast"
app.TUCKED = tmp / "tucked"  # Not the real one.
remote.GRACE = 1
lock = [False]
remote.locked = lambda: lock[0]
screen = [None]
remote.laptop_screen.visible = lambda: screen[0]
g = app.init()


def idle(seconds=0.05, until=None):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not (until and until()):
        while Gtk.events_pending():
            Gtk.main_iteration()
        time.sleep(0.005)
    assert not until or until(), "too late"


class Phone:
    def __init__(self):
        self.link = socket.socket(socket.AF_UNIX)
        self.link.connect(str(tmp / "phone.sock"))
        self.events, self.sound, self.files, self.gone = [], b"", [], False
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        pipe = self.link.makefile("rb")
        while head := pipe.read(4):
            data = pipe.read(int.from_bytes(head, "big"))
            if data[:1] == b"J":
                self.events.append(json.loads(data[1:]))
            elif data[:1] == b"A":
                self.sound += data[1:]
            else:
                size = 3 + int.from_bytes(data[1:3], "big")
                self.files.append((json.loads(data[3:size]), data[size:]))
        self.gone = True

    def say(self, **data):
        self.link.sendall(remote.frame(b"J", json.dumps(data).encode()))

    def last(self, ev):
        return next((e for e in reversed(self.events) if e["ev"] == ev), {})

    def file(self, part):
        return next((d for h, d in reversed(self.files) if h.get("part") == part), None)


def sent(*ops):
    out = [json.loads(line) for line in g.worker.stdin.getvalue().splitlines()]
    g.worker.stdin = io.BytesIO()
    return [m for m in out if m["op"] in ops]


def worker(**ev):
    g.response(g.worker, {"id": g.epoch, **ev})


assert stat.S_IMODE((tmp / "phone.sock").stat().st_mode) == 0o600
g.warming = False
g.ink.show(dict(id=0, ink=[["box", [10, 10, 50, 50], ""]], size=[100, 100]))  # Was on the laptop before.
idle(0.2)

# It comes, and is told the state once.
p = Phone()
idle(2, lambda: p.last("state"))
state = p.last("state")
assert state["name"] == "Freefall" and state["mic"] is False and state["busy"] is False and state["model"] == "Codex Terra", state
assert state["here"] and not g.ink.away  # Being connected is not using it: no messages pop up there.
idle(0.5)
assert len([e for e in p.events if e["ev"] == "state"]) < 3, p.events

# The usage left, for the ring.
assert p.last("usage") == dict(ev="usage", fiveHour=None, week=None, text="")
g.snapshot = dict(usage=dict(codex=dict(windows=[dict(name="5h", used=50), dict(name="week", used=18)])))
idle(2, lambda: p.last("usage")["week"])
assert p.last("usage") == dict(ev="usage", fiveHour=50, week=82, text="Codex usage\n5-hour: 50% left\nWeekly: 82% left")

# Typed. The worker knows where the user is.
p.say(op="say", text="Show me my notes")
idle(2, lambda: g.pending)
idle(0.2)
ask = sent("ask")[0]
assert ask["question"] == "Show me my notes" and ask["phone"] == "open" and ask["image"] and ask["drive_consent"], ask
assert p.last("heard") == dict(ev="heard", text="Show me my notes", final=True)
assert g.ink.away and g.accepted and not p.last("state")["here"] and (tmp / "on-phone").exists()

# An answer grows, is spoken over there, and nothing plays here.
worker(preview="Here", written="Here’s", ink=[], size=[1, 1])
idle(0.25)
assert p.last("text") == dict(ev="text", text="Here’s", done=False), p.events[-4:]
worker(preview="Here", written="Here's w", ink=[], size=[1, 1])
idle(0.25)
assert not any(e["ev"] == "text" and e["done"] for e in p.events), p.events[-4:]
worker(preview="Here", written="Here they", ink=[], size=[1, 1])
idle(0.25)
assert p.last("text") == dict(ev="text", text="Here they", done=False), p.events[-4:]
(tmp / "notes.md").write_text("# Title\n\n- one <script>alert(1)</script>\n\n| a | b |\n|---|---|\n| 1 | 2 |\n")
worker(done=True, answer="Here they are.", written="Here they are.", ink=[], size=[1, 1], show=[str(tmp / "notes.md"), "notes.md"])
idle(3, lambda: p.files and len(p.sound) > 20000)
idle(0.2)
assert p.last("text") == dict(ev="text", text="Here they are.", done=True)
head, data = p.files[-1]
assert head == dict(kind="file", mime="text/html", name="notes.md") and b"<h1>Title</h1>" in data and b"<table>" in data and b"default-src 'none'" in data
assert g.speech and len(p.sound) < 48000 * 2, len(p.sound)  # Paced like real speech, so a stop is one.
p.say(op="hush")
idle(1, lambda: p.last("hush"))
assert not (g.speech and g.speech.poll() is None)

# Its microphone.
p.say(op="mic", on=True)
idle(2, lambda: g.voice)
g.event(g.voice, {"ready": True})
idle(2, lambda: g.reader)
idle(0.2)
assert p.last("state")["mic"] is True and not g.echo
p.link.sendall(remote.frame(b"A", b"\x05\x06" * 640))
idle(2, lambda: (tmp / "mic").exists() and (tmp / "mic").read_bytes().startswith(b"\x05\x06" * 640))
g.event(g.voice, {"heard": "delete the"})
idle(0.2)
assert p.last("heard") == dict(ev="heard", text="delete the", final=False)

# A question, answered by a button. An answer to another one counts for nothing.
g.event(g.voice, {"text": "Delete the folder"})
idle(0.2)
sent("ask")
worker(confirm=dict(confirm_id="c1", summary="Delete the folder?"))
idle(0.3)
assert p.last("ask") == dict(ev="ask", id="c1", text="Delete the folder?")
p.say(op="answer", id="c0", yes=True)
idle(0.2)
assert g.confirmation and not sent("confirm")
p.say(op="answer", id="c1", yes=True)
idle(1, lambda: not g.confirmation)
idle(0.2)
assert sent("confirm")[0]["approved"] is True and p.last("asked")["id"] == "c1"
g.rest()  # As at the laptop: it waits for its name, and what else it hears is nobody's business.
idle(0.2)
assert p.last("state")["mic"] is True and p.last("state")["standby"] is True and g.reader
told = len(p.events)
g.event(g.voice, {"text": "I will call the dentist tomorrow"})
g.event(g.voice, {"text": "Freefall, what is next"})
idle(0.2)
assert [e["text"] for e in p.events[told:] if e["ev"] == "heard"] == ["what is next"]
assert p.last("state")["standby"] is False
p.say(op="mic", on=True, standby=True)  # Its button: first standby, then off, then on and awake again.
idle(1, lambda: g.standby)
idle(0.2)
assert p.last("state")["mic"] is True and p.last("state")["standby"] is True and g.reader and not g.dozed
p.say(op="mic", on=False)
idle(1, lambda: not g.listening)
idle(0.2)
assert p.last("state")["mic"] is False
p.say(op="mic", on=True, standby=True)  # Too late: it opens nothing.
idle(0.3)
assert not g.listening and not g.standby
p.say(op="mic", on=True)
idle(1, lambda: g.listening)
idle(0.2)
assert p.last("state")["mic"] is True and p.last("state")["standby"] is False
p.say(op="mic", on=False)
idle(1, lambda: not g.listening)
idle(0.2)
assert p.last("state")["mic"] is False
worker(done=True, answer="Done.", written="", ink=[], size=[1, 1])
idle(0.2)
assert p.last("text") == dict(ev="text", text="Done.", done=True)  # Nothing was written, so this says that it is over.

# Marks on the screen lie on a picture of it. A placed picture does not need one.
p.say(op="clear")
idle(1, lambda: not g.ink.strokes)
idle(0.2)
assert p.last("stage") == dict(ev="stage", back=False, ink=False)
p.files.clear()
p.say(op="say", text="Pin the red one")
idle(1, lambda: g.pending)
image = cairo.ImageSurface(cairo.FORMAT_RGB24, 40, 20)
c = cairo.Context(image)
c.set_source_rgb(1, 0, 0)
c.paint()
image.write_to_png(str(tmp / "red.png"))
worker(ink=[["image", [50, 0, 50, 0], "", dict(path=str(tmp / "red.png"), subject="red")]], size=[100, 62], answer="", written="")
idle(3, lambda: p.file("ink"))
idle(0.5)
layer = Image.open(io.BytesIO(p.file("ink")))
assert layer.mode == "RGBA" and layer.width == remote.WIDE, layer
red, clear = layer.getpixel((layer.width * 3 // 4, 100)), layer.getpixel((layer.width // 4, 100))
assert red[0] > 230 and red[2] < 30 and red[3] > 240 and clear[3] == 0, (red, clear)
assert not p.file("back") and p.last("stage") == dict(ev="stage", back=False, ink=True)
worker(ink=[["image", [50, 0, 50, 0], "", dict(path=str(tmp / "red.png"), subject="red")], ["box", [10, 10, 30, 30], "here"]],
       size=[100, 62], answer="", written="", done=True)
idle(5, lambda: p.file("back"))
idle(0.8)
back, layer = (Image.open(io.BytesIO(p.file(part))) for part in ("back", "ink"))
assert abs(back.width / back.height - layer.width / layer.height) < 0.02, (back.size, layer.size)
if out := os.environ.get("REMOTE_OUT"):
    back.convert("RGBA").save(f"{out}/back.png")
    layer.save(f"{out}/ink.png")
sp.run(["grim", str(tmp / "here.png")], check=True)
here = Image.open(tmp / "here.png").convert("RGB")
assert here.getpixel((here.width * 3 // 4, 100)) != (255, 0, 0)  # Not on the laptop as well.

# Locked: no picture of the screen and no hands on it.
lock[0] = True
idle(1.3)
sent("ask")
p.say(op="say", text="Close the window")
idle(1, lambda: g.pending)
idle(0.2)
ask = sent("ask")[0]
assert ask["phone"] == "locked" and not ask["image"] and not ask["drive_consent"] and not g.acting
worker(done=True, answer="Unlock it first.", written="Unlock it first.", ink=[], size=[1, 1])
lock[0] = False

# An error has its reason.
g.report_error("No internet.")
idle(0.3)
assert p.last("error")["text"] == "No internet."

# The network drops while a task goes on: its answer is there when the phone is back, and its marks as well.
g.ink.hide_text()
p.say(op="say", text="What is new?")
idle(1, lambda: g.pending)
idle(0.2)
strokes = len(g.ink.strokes)
p.link.shutdown(socket.SHUT_RDWR)
idle(1, lambda: not g.remote.on)
said = len(started)
worker(done=True, answer="Nothing.", written="Nothing.", ink=[], size=[1, 1])
idle(0.2)
g.ink.hide_text()
assert len(started) == said  # Silent at the laptop.
p = Phone()
idle(2, lambda: p.last("text"))
assert p.last("text")["text"] == "Nothing." and len(g.ink.strokes) == strokes >= 2 and g.ink.away

# They come back to the laptop and unmute there: its own microphone, its own marks. The phone follows.
p.say(op="mic", on=True)
idle(2, lambda: g.voice)
g.event(g.voice, {"ready": True})
idle(2, lambda: g.reader)
idle(0.2)
assert p.last("state")["mic"] is True and not p.last("state")["here"]
at_laptop.append(1)
count = len(started)
g.mic.clicked()
idle(2, lambda: g.reader)
idle(0.3)
assert [c[0] for c in started[count:]] == ["pw-cli", "parec"] and g.listening and not g.ink.away and not g.remote.on, started[count:]
state = p.last("state")
assert state["here"] and not state["mic"] and state["status"] == "On the computer", state
p.say(op="mic", on=False)  # The phone switches its own off, and what was still under way counts for nothing.
p.link.sendall(remote.frame(b"A", b"\x07\x08" * 640))
idle(0.3)
p.say(op="mic", on=True, standby=True)
idle(0.3)
assert not g.standby and not g.remote.on
assert g.listening and g.reader and b"\x07\x08\x07\x08" not in (tmp / "mic").read_bytes()
g.event(g.voice, {"text": "What is new here"})
idle(0.3)
assert sent("ask")[-1]["phone"] == "" and p.last("heard")["text"] == "What is new here"
worker(done=True, answer="All of it.", written="All of it.", ink=[], size=[1, 1])
idle(0.3)
assert p.last("text")["text"] == "All of it."
g.stop_speech()

# The phone loses the network and comes back by itself: the laptop goes on listening.
p.link.shutdown(socket.SHUT_RDWR)
idle(1, lambda: not g.remote.link)
assert g.listening and g.reader and g.tts
p = Phone()
idle(2, lambda: p.last("state"))
idle(0.3)
assert g.ink.written and not p.last("text"), p.events  # It has that answer already.
p.link.shutdown(socket.SHUT_RDWR)
idle(1, lambda: not g.remote.link)
g.ink.hide_text()
g.history.append(("assistant", "Said at the laptop."))
p = Phone()
idle(2, lambda: p.last("text"))
idle(0.2)
assert p.events[0]["ev"] == "state" and p.events[0]["here"] and p.last("text")["text"] == "Said at the laptop."
assert g.listening and g.reader and not g.remote.on and p.last("state")["here"]

# Until they talk on the phone.
at_laptop.clear()
p.say(op="mic", on=True)
idle(2, lambda: g.remote.on and g.voice)
g.event(g.voice, {"ready": True})
idle(2, lambda: g.reader)
idle(0.2)
assert p.last("state")["mic"] is True and not p.last("state")["here"] and g.ink.away and not g.echo
at_laptop.append(1)
g.entry.set_text("Typed at the laptop")
g.submit()
idle(0.3)
assert g.remote.here and not g.listening and sent("ask")[-1]["phone"] == ""
worker(done=True, answer="", written="", ink=[], size=[1, 1])
at_laptop.clear()

# Gone for longer than the bar waits. It is still the phone's, until they type at the laptop.
p.say(op="say", text="On the phone again")
idle(1, lambda: g.remote.on)
p.link.shutdown(socket.SHUT_RDWR)
idle(3, lambda: not g.remote.link and not g.remote.leaving)
p = Phone()
idle(2, lambda: p.last("state"))
assert not p.last("state")["here"] and remote.Remote(g, tmp / "phone.sock").here is False
p.link.shutdown(socket.SHUT_RDWR)
idle(3, lambda: not g.remote.link and not g.remote.leaving)
at_laptop.append(1)
g.entry.set_text("Typed while no phone is there")
g.submit()
idle(0.2)
worker(done=True, answer="", written="", ink=[], size=[1, 1])
p = Phone()
idle(2, lambda: p.last("state"))
assert p.last("state")["here"] and not (tmp / "on-phone").exists()
at_laptop.clear()

# Background tasks: counted in the state, told in full only when asked for. The screen is left out while unknown.
p.say(op="clear")
idle(0.3)
assert p.last("state")["tasks"] == 0 and p.last("state")["working"] == 0 and "screen" not in p.last("state")
long = [dict(t=1, kind="activity", text="Reading"), dict(t=2, kind="message", text="Looking at **it**")]
agent = dict(id="a1", name="Tidy", label="Opus 5.6", effort="high", state="working", activity="Reading files", started=time.time() - 120,
             request="Tidy the notes", task="Tidy", log=long, requests=[], result="")
job = dict(id="j1", command="make", state="done", output="x" * 4000, started=time.time() - 300, ended=time.time())
active = time.monotonic()
g.snapshot, screen[0] = dict(agents=[agent], jobs=[job]), False
idle(1.4)
assert (p.last("state")["tasks"], p.last("state")["working"], p.last("state")["screen"]) == (2, 1, False), p.last("state")
assert not p.last("tasks") and not p.last("task")
p.say(op="tasks", on=True)
idle(2, lambda: p.last("tasks"))
assert p.last("tasks")["items"] == [dict(id="a1", name="Tidy", state="working", meta="Opus 5.6 · high · 2 min", line="Reading files"),
                                    dict(id="j1", name="make", state="done", meta="Command · 5 min · done", line="x" * 199 + "…")], p.last("tasks")
p.say(op="task", id="a1")
idle(2, lambda: p.last("task"))
assert p.last("task")["chat"] == [dict(who="user", text="Tidy the notes"), dict(who="agent", text="Looking at **it**")], p.last("task")
agent.update(state="done", result="All tidy.", log=[dict(t=0, kind="user", text="Tidy them"), *long])
idle(0.4)
assert p.last("task")["chat"] == [dict(who="user", text="Tidy them"), dict(who="agent", text="Looking at **it**"), dict(who="agent", text="All tidy.")]
agent.update(result="Looking at **it**")
idle(0.4)
assert len(p.last("task")["chat"]) == 2  # Said once.
agent.update(state="waiting", requests=[dict(id="r", type="approval", text="rm x")])
idle(0.4)
assert p.last("task")["chat"][-1] == dict(who="agent", text="Wants to: rm x")
p.say(op="task", id="j1")
idle(2, lambda: p.last("task")["id"] == "j1")
assert p.last("task")["chat"] == [dict(who="output", text="x" * 3000)]
g.snapshot = dict(agents=[agent], jobs=[])
idle(2, lambda: p.last("task")["chat"] == [])
p.say(op="task", id="")
p.say(op="tasks", on=False)
idle(0.3)
told = len(p.events)
g.snapshot, screen[0] = {}, True
idle(1.4)
assert [e["ev"] for e in p.events[told:] if e["ev"] in ("tasks", "task")] == [] and p.last("state")["screen"] is True

# The laptop's own screen, switched from the phone.
switched = []
remote.laptop_screen.change = lambda action: (switched.append(action), screen.__setitem__(0, action == "on"))
here = p.last("state")["here"]
p.say(op="screen", on=False)
idle(1, lambda: p.last("state")["screen"] is False)  # Sooner than the next look.
p.say(op="screen", on=True)
idle(1, lambda: p.last("state")["screen"] is True)
assert switched == ["off", "on"] and p.last("state")["here"] == here


def broken(action):
    raise sp.CalledProcessError(1, "systemctl")


remote.laptop_screen.change = broken
p.say(op="screen", on=False)
idle(1, lambda: "could not be switched" in p.last("error").get("text", ""))

# The notepad: only while it is looked at, every edit, and nothing while locked.
remote.notepad.FOLDER = tmp / "notepad"
remote.notepad.change("Mail", "write", "Hi Bo")
remote.notepad.change("List", "write", "milk")
idle(0.3)
assert not p.last("notes") and not g.remote.noting
p.say(op="notes", on=True)
idle(1, lambda: p.last("notes"))
assert p.last("notes")["items"] == [dict(name="List", text="milk"), dict(name="Mail", text="Hi Bo")]
remote.notepad.change("Mail", "add", "Bye")
idle(1, lambda: p.last("notes")["items"][0] == dict(name="Mail", text="Hi Bo\nBye"))


def pad():
    """What the worker is told about the notepad that is in sight."""
    g.send(op="steer", question="x")
    return json.loads(g.worker.stdin.getvalue().splitlines()[-1])["pad"]


note, was = dict(pad=dict(name="Mail", text="Hi Bo", show=True, at=None)), g.remote.here
g.remote.here = True
g.response(g.worker, note)
assert g.pad.name == "Mail" and pad() == "*" and not p.last("notepad")
g.response(g.worker, dict(pad=None))
g.remote.here = False  # Away: it opens there and not here.
g.response(g.worker, note)
idle(1, lambda: p.last("notepad") == dict(ev="notepad", on=True))
g.response(g.worker, dict(pad=None))
idle(1, lambda: p.last("notepad") == dict(ev="notepad", on=False))
assert not g.pad.name and pad() == "*"
g.remote.noting = False
assert pad() == ""
g.remote.noting, g.remote.here = True, was
lock[0] = True
idle(2, lambda: p.last("notes")["items"] == [])
lock[0] = False
idle(2, lambda: len(p.last("notes")["items"]) == 2)
p.say(op="notes", on=False)
idle(0.3)
assert not g.remote.noting

# The control pad: voice and microphone at the laptop, the bar at the side, and buttons for what is here.
did, sound_now = [], dict(volume=40, muted=False, playing="Song · Band", plays=True)
remote.sp_run, remote.sounds = lambda cmd: did.append(cmd), lambda: dict(sound_now)
g.snapshot = dict(usage=dict(codex=dict(windows=[dict(name="5h", used=30, resets=None)]), claude=dict(windows=[dict(name="5h", used=10, resets=None), dict(name="week", used=60, resets=None)])))
at_laptop.append(True)
p.say(op="mic", on=True)
idle(2, lambda: g.remote.on and g.listening)
assert not g.tucked
p.say(op="companion", on=True)
idle(2, lambda: p.last("companion") and p.last("plans"))
idle(2, lambda: p.last("companion").get("volume") == 40)
assert g.tucked and g.remote.here and g.listening and p.last("companion")["mic"] and p.last("companion")["playing"] == "Song · Band", p.last("companion")
assert [(i["name"], i["fiveHour"], i["week"]) for i in p.last("plans")["items"]] == [("Codex", 70, None), ("Claude", 90, 40)], p.last("plans")
p.say(op="laptop", mic="off")
idle(1, lambda: p.last("companion")["mic"] is False)
assert not g.listening and g.remote.here
p.say(op="laptop", mic="on")
idle(1, lambda: p.last("companion")["mic"])
p.say(op="laptop", mic="standby")
idle(1, lambda: p.last("companion")["standby"])
p.say(op="laptop", mic="on")
idle(1, lambda: not p.last("companion")["standby"])
spoke = g.tts
p.say(op="laptop", sound=not spoke)
idle(1, lambda: p.last("companion")["sound"] is not spoke)
p.say(op="laptop", sound=spoke)
p.say(op="do", name="volume up")
p.say(op="do", name="close window")  # Not one of its buttons.
idle(1, lambda: did)
idle(0.3)
assert len(did) == 1 and did[0][0] == "wpctl", did
lock[0] = True
idle(1.3)
p.say(op="do", name="next workspace")
idle(1, lambda: "locked" in p.last("error").get("text", ""))
lock[0] = False
idle(1.3)
heard, ask_was = [], g.ask
g.ask = lambda text, **how: heard.append(text)
p.say(op="say", text="What time is it?", stay=True)
idle(1, lambda: heard)
assert g.remote.here and g.listening
g.ask = ask_was
p.say(op="override", on=True)
idle(1, lambda: p.last("state")["override"])
assert g.override
p.say(op="override", on=False)
idle(1, lambda: not p.last("state")["override"])
p.say(op="companion", on=False)
idle(1, lambda: not g.tucked)
g.tuck(True)  # Hidden by the user: it stays so.
p.say(op="companion", on=True)
idle(0.3)
p.say(op="companion", on=False)
idle(0.3)
assert g.tucked and not g.remote.companion
g.tuck(False)
p.say(op="companion", on=True)
idle(1, lambda: g.tucked)
p.link.shutdown(socket.SHUT_RDWR)  # Gone without a word.
idle(3, lambda: not g.tucked)
g.mute()
at_laptop.clear()
p = Phone()
idle(1, lambda: p.last("state"))

# Pictures: our own copy without metadata, and the message waits for all of them.
def photo(size=(3000, 1000), data=None):
    if data is None:
        out, exif = io.BytesIO(), Image.Exif()
        exif[0x0112] = 6  # Turned by a quarter.
        Image.new("RGB", size, "red").save(out, "JPEG", exif=exif)
        data = out.getvalue()
    p.link.sendall(remote.packed(dict(kind="picture", mime="image/jpeg", name="../IMG_1.jpg"), data))


asks, tells, ask_before, request_before = [], [], g.ask, g.crew.request
g.ask = lambda text, **how: asks.append((text, how.get("pictures", [])))
g.crew.request = lambda data, done: (tells.append(data), done(dict(ok=data["text"] != "fail", error="No crew.")))
folder = tmp / "state/pictures"
photo()
p.say(op="say", text="", pictures=1)
idle(3, lambda: asks)
text, (path,) = asks.pop()
assert text == "" and path.parent == folder and stat.S_IMODE(path.stat().st_mode) == 0o600 and stat.S_IMODE(folder.stat().st_mode) == 0o700
with Image.open(path) as image:
    assert image.size == (683, 2048) and not image.getexif(), image.size
g.confirmation, g.summary = "q", "Sure?"
photo((10, 10))
p.say(op="say", text="Look", pictures=1)
idle(3, lambda: asks)
assert asks.pop()[0] == "Look" and g.confirmation == "q"  # It is not an answer to the question.
g.confirmation = None
g.snapshot = dict(agents=[agent], jobs=[])
photo((10, 10))
p.say(op="tell", id="a1", text="Like this", pictures=1)
idle(3, lambda: tells)
assert tells[-1]["op"] == "tell" and tells[-1]["agent"] == "a1" and tells[-1]["text"].startswith(f"Like this\nPicture from the user: {folder}/phone-"), tells
p.say(op="tell", id="a1", text="fail")
idle(2, lambda: p.last("error").get("text") == "No crew.")
p.say(op="tell", id="j1", text="Not an agent")
idle(2, lambda: p.last("error").get("text") == "That task is not there any more.")
assert len(tells) == 2
photo(data=b"no picture")
p.say(op="say", text="Broken", pictures=1)
idle(2, lambda: "could not be read" in p.last("error").get("text", ""))
idle(0.3)
before = len(list(folder.iterdir()))
for _ in range(5):
    photo((10, 10))
p.say(op="say", text="Five", pictures=5)
idle(3, lambda: "did not all arrive" in p.last("error").get("text", ""))
assert not asks and len(list(folder.iterdir())) == before + 4
for i in range(remote.KEPT):
    (folder / f"phone-20000101-000000-{i:09}.jpg").touch()
(folder / "mine.jpg").touch()
photo((10, 10))
p.say(op="say", text="Plain")  # A message without them drops what waits.
idle(3, lambda: asks)
assert asks.pop() == ("Plain", []) and not g.remote.pictures
assert len(list(folder.glob("phone-*.jpg"))) == remote.KEPT and (folder / "mine.jpg").exists()
g.ask, g.crew.request, g.snapshot = ask_before, request_before, {}
g.confirmation = None

# A second phone takes over.
q = Phone()
idle(2, lambda: q.last("state") and p.gone)

# Nonsense ends the connection and nothing else.
q.link.sendall((remote.MOST + 2).to_bytes(4, "big"))
idle(2, lambda: q.gone and not g.remote.on)

# Gone for good: the laptop is as it was, without what was put on the phone.
idle(4, lambda: not g.ink.away)
assert g.tts and not g.listening and not g.ink.strokes, g.ink.strokes  # "clear" took the old box too.
# A phone selection waits for the current guide turn and controls the next launch.
p = Phone()
idle(2, lambda: p.last("models"))
assert p.last("models")["guideSelected"] == "codex"
p.say(op="say", text="First model")
idle(2, lambda: g.pending)
first = g.worker
p.say(op="model", scope="guide", id="claude")
idle(2, lambda: p.last("models")["guideSelected"] == "claude")
assert g.worker is first and app.PREFERENCE.read_text().strip() == "claude"
worker(done=True, answer="First answer", written="", ink=[], size=[1, 1])
idle(2, lambda: p.last("state")["model"] == "Claude Haiku")
assert g.worker is not first and "--claude" in started[-1] and not g.history
p.say(op="say", text="Second model")
idle(2, lambda: b'"op": "ask"' in g.worker.stdin.getvalue())
assert sent("ask")[-1]["question"] == "Second model"

p.say(op="model", scope="agent", id="sol")
idle(2, lambda: p.last("models")["agentSelected"] == "sol")
assert app.model_preferences.AGENT.read_text().strip() == "sol"
p.say(op="model", scope="agent", id="unknown")
idle(2, lambda: p.last("error"))
assert g.model_options()["agentSelected"] == "sol"

# What the phone keeps a copy of, and what it changed while the laptop was away.
worker(done=True, answer="", written="", ink=[], size=[1, 1])
remote.notepad.FOLDER, remote.memory.FILE = tmp / "keep-notes", tmp / "memory.json"
remote.notepad.change("Shopping", "write", "milk")
remote.memory.change(None, "Bo likes tea")
p.link.shutdown(socket.SHUT_RDWR)
idle(3, lambda: not g.remote.link and not g.remote.leaving)
p = Phone()
idle(2, lambda: p.last("state"))
at_phone = g.remote.here
p.say(op="kept", on=True)
idle(2, lambda: p.last("kept"))
assert p.last("kept") == dict(ev="kept", notes=[dict(name="Shopping", text="milk")], memories=["Bo likes tea"])


def keeps(key, **change):
    told = len(p.events)
    p.say(op="keep", id=key, **change)
    idle(2, lambda: any(e["ev"] == "keeps" for e in p.events[told:]))
    reply = next(e for e in p.events[told:] if e["ev"] == "keeps")
    assert reply["id"] == key, reply
    return reply["error"]


g.pad.show("Shopping", "milk", None)
for _ in range(2):  # Sent again: nothing changes, and it is acknowledged again.
    assert keeps("c1", note="shopping", was="milk", text="milk, eggs") == ""
    assert remote.notepad.notes() == {"Shopping": "milk, eggs"}
assert g.pad.text == "milk, eggs"
g.pad.close()
idle(2, lambda: p.last("kept")["notes"] == [dict(name="Shopping", text="milk, eggs")])
for _ in range(2):  # Changed on both sides.
    assert keeps("c2", note="Shopping", was="milk", text="milk, jam") == ""
    assert remote.notepad.notes() == {"Shopping": "milk, eggs", "Shopping phone": "milk, jam"}
assert keeps("c3", note="Shopping", was="milk", text="oil") == "" and remote.notepad.read("Shopping phone 2") == "oil"
assert keeps("c4", note="Shopping", was="milk", text=None) == "" and remote.notepad.read("Shopping") == "milk, eggs"  # The change stays.
for _ in range(2):
    assert keeps("c5", note="Shopping phone 2", was="oil", text=None) == "" and remote.notepad.find("Shopping phone 2") is None
assert keeps("c6", note="Gone", was="old", text="new") == "" and remote.notepad.read("Gone") == "new"  # Deleted here, changed there.
assert keeps("c7", note="Fresh", was=None, text="a\r\nb") == "" and remote.notepad.read("Fresh") == "a\nb"
long = "n" * 40
remote.notepad.change(long, "write", "here")
assert keeps("c8", note=long, was="x", text="there") == "" and remote.notepad.read("n" * 34 + " phone") == "there"
assert keeps("c9", note="../x", was=None, text="y") == "A name has up to 40 letters, digits and spaces."
assert keeps("c10", note=5, was=None, text="y") == keeps("c11", note="A", was=[], text="y") == "That change could not be read."
assert keeps("c12", note="Big", was=None, text="x" * 20000).startswith("All notes together")

for _ in range(2):
    assert keeps("m1", memory=True, was=None, text=" The bike  code is blue ") == ""
    assert list(remote.memory.kept().values()) == ["Bo likes tea", "The bike code is blue"]
for _ in range(2):
    assert keeps("m2", memory=True, was="Bo likes tea", text="Bo likes coffee") == ""
    assert list(remote.memory.kept().values()) == ["Bo likes coffee", "The bike code is blue"]
assert keeps("m3", memory=True, was="Bo likes coffee", text="The bike code is blue") == ""
assert list(remote.memory.kept().values()) == ["The bike code is blue"]
for _ in range(2):
    assert keeps("m4", memory=True, was="The bike code is blue", text=None) == "" and not remote.memory.kept()
assert keeps("m5", memory=True, was=None, text="no") == "A memory has 3 to 300 characters."
assert keeps("m6", memory=True, was=None, text=7) == "That change could not be read."
# None of this is using it. The bar's own tick moves "active" too, so look right around the call.
for op in (dict(op="kept", on=True), dict(op="keep", id="u", note="Shopping", was="x", text="milk, eggs"), dict(op="later", items=[])):
    active = g.active
    g.remote.handle(g.remote.link, op)
    assert g.active == active and g.remote.here == at_phone, op

lock[0] = True
idle(1.3)
told = len(p.events)
assert keeps("c13", note="Locked", was=None, text="applied") == ""
idle(1.3)
assert remote.notepad.read("Locked") == "applied" and not [e for e in p.events[told:] if e["ev"] == "kept"]
lock[0] = False
idle(3, lambda: p.last("kept")["notes"][0] == dict(name="Locked", text="applied"))
remote.memory.FILE.write_text("damaged")
told = len(p.events)
remote.notepad.change("Locked", "write", "again")
idle(1.3)
assert not [e for e in p.events[told:] if e["ev"] == "kept"]
assert keeps("m7", memory=True, was=None, text="Not over a damaged file").endswith(".")
assert remote.memory.FILE.read_text() == "damaged"
remote.memory.FILE.unlink()
p.say(op="kept", on=False)

# Requests for later: in order, one at a time, never twice.
asked, ask_before = [], g.ask


def ask_later(text, **how):
    asked.append(text)
    g.pending = True


g.ask = ask_later
later_file = tmp / "state/later.json"


def acks():
    return [e["id"] for e in p.events if e["ev"] == "later"]


items = [dict(id="q1", text="First"), dict(id="q2", text="Second")]
g.pending = False
g.confirmation, g.summary = "q", "Sure?"
p.say(op="later", items=items + items)
idle(0.4)
assert not asked and not later_file.exists() and g.confirmation == "q"
g.confirmation, g.partial = None, True
idle(0.3)
assert not asked
g.partial = False
idle(1, lambda: acks() == ["q1"])
idle(0.3)
assert asked == ["First"] and g.accepted and p.last("heard")["text"] == "First" and not g.remote.here
assert json.loads(later_file.read_text()) == ["q1"] and stat.S_IMODE(later_file.stat().st_mode) == 0o600
p.say(op="later", items=items[:1])  # The ack was lost.
idle(1, lambda: acks() == ["q1", "q1"])
g.pending = False
idle(1, lambda: acks()[-1] == "q2")
assert asked == ["First", "Second"]
g.pending = False
idle(0.3)
assert asked == ["First", "Second"]

# Those still waiting when the link drops are forgotten. Sent again, each runs once.
g.pending = True
items = [dict(id="q2", text="Second"), dict(id="q3", text="Third")]
p.say(op="later", items=items)
idle(0.3)
p.link.shutdown(socket.SHUT_RDWR)
idle(3, lambda: not g.remote.link and not g.remote.leaving)
g.pending = False
idle(0.3)
assert asked == ["First", "Second"] and not g.remote.later
p = Phone()
idle(2, lambda: p.last("state"))
p.say(op="later", items=items)
idle(1, lambda: asked[2:] == ["Third"] and sorted(acks()) == ["q2", "q3"])
g.pending = False

# stay keeps the voice at the laptop, but not while that is locked.
at_laptop.append(1)
g.remote.to_laptop()
p.say(op="later", stay=True, items=[dict(id="q4", text="Fourth")])
idle(1, lambda: asked[-1] == "Fourth")
assert g.remote.here
g.pending = False
lock[0] = True
p.say(op="later", stay=True, items=[dict(id="q5", text="Fifth")])
idle(1, lambda: asked[-1] == "Fifth")
assert not g.remote.here and g.remote.blind
g.pending, lock[0] = False, False
at_laptop.clear()

# Bad input, and a store that fails.
count = len(asked)
p.say(op="later", items="x")
p.say(op="later", items=[None, dict(id=1, text="a"), dict(id="b", text=" "), dict(id="c" * 65, text="a"), dict(id="d", text="a" * 2001)])
idle(0.5)
assert len(asked) == count and p.last("error")["text"] == "A waiting request could not be read."
g.pending = True
p.say(op="later", items=[dict(id=f"n{i}", text="x") for i in range(30)])
idle(0.3)
assert len(g.remote.later) == remote.WAITING
later_file.write_text("damaged")
g.pending = False
idle(1, lambda: "could not be saved" in p.last("error")["text"])
assert len(asked) == count and not g.remote.later
p.say(op="later", items=[dict(id="q6", text="Sixth")])
idle(1, lambda: "could not be checked" in p.last("error")["text"])
assert len(asked) == count and not g.remote.later
later_file.write_text(json.dumps([str(i) for i in range(remote.STARTED)]))
remote.mark_started("new")
assert len(remote.started_ids()) == remote.STARTED and remote.started_ids()[-1] == "new"
g.ask = ask_before

g.quit()
assert not (tmp / "phone.sock").exists()
print("ok")
