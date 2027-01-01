"""Only listen to me: the settings, recording the voice and the orders to the listener. No mic, model or sound.

Needs a Wayland session. Run: GDK_BACKEND=wayland /usr/bin/python3 test_only_me.py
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
import details
import myvoice
import name
from overlay import Gtk


class Process:
    def __init__(self, running=False):
        self.stdin, self.stdout, self.pid = io.BytesIO(), None, 0
        self.running = running

    def poll(self):
        return None if self.running else 0

    def send_signal(self, _):
        pass


started, pipes = [], []


def launch(cmd, log=None, **how):
    cmd = [str(c) for c in cmd]
    if "listen.py" in cmd[1]:
        read = int(cmd[cmd.index("--control") + 1])
        assert how["pass_fds"] == (read,)
        pipes.append(os.dup(read))  # What the listener would read.
        os.set_blocking(pipes[-1], False)
        started.append(read)
    return Process(running=True)


name.FILE = tmp / "name"
details.SPEECH_SPEED = tmp / "speed"
myvoice.DIR, myvoice.SWITCH = tmp, tmp / "only-me"
app.STATE, app.PREFERENCE, app.VOICE_PREFERENCE, app.FAST = tmp, tmp / "model", tmp / "voice", tmp / "fast"
app.launch, app.stop, app.background = launch, lambda p: None, lambda fn: None
g = app.init()
g.warming = False
asked = []
g.send = lambda **k: asked.append(k["op"])
d = g.details


def idle():
    while Gtk.events_pending():
        Gtk.main_iteration()


def orders():
    """What the listener was told since the last look. None: its pipe was closed."""
    try:
        data = os.read(pipes[-1], 4096)
    except BlockingIOError:
        return []
    return [json.loads(line) for line in data.splitlines()] if data else None


def hear(**ev):
    g.event(g.voice, ev)


def ready():
    g.capture(g.voice)


def closed(fd):
    try:
        os.fstat(fd)
    except OSError:
        return True
    return False


g.show_details(True)
idle()
# No recording: the switch is off and cannot be used.
assert not d.only.get_sensitive() and not d.only.get_active() and not d.forget.get_visible()
assert d.record.get_label() == "Record" and not d.voice_note.get_visible() and not d.voice_bar.get_visible()
assert d.voice_title.get_text() == "My voice" and myvoice.enabled()

# Record from muted, and back to muted.
g.listening = True
g.start_voice()
ready()
assert orders() == [{"mic": "laptop", "on": False}]
assert closed(started[-1])  # The read end belongs to the listener.
g.mute()
stopped = []
talking = g.speech = Process()
app.stop = stopped.append
d.record.clicked()
assert g.learning and g.listening and talking in stopped and d.record.get_label() == "Cancel"
assert g.status.get_text() == "Learning voice" and d.voice_note.get_text() == details.READ and d.voice_bar.get_visible()
assert orders() == []  # Not before the microphone is in.
ready()
assert orders() == [{"mic": "laptop", "on": False}, {"learn": True}]
asked.clear()
# Nothing read aloud is a request, and nothing is said.
for ev in (dict(speaking=True), dict(heard="open"), dict(candidate="stop freefall"), dict(text="Stop freefall."),
           dict(text="Open my calendar."), dict(speaking=False)):
    hear(**ev)
g.speech = None
g.say("News.")
assert asked == [] and g.listening and g.learning and not g.partial and g.speech is None
g.active = time.monotonic() - 1000
g.expire()
assert not g.standby
hear(learning=0.5)
assert d.voice_bar.get_fraction() == 0.5
myvoice.recording("laptop").write_bytes(b"x")
hear(learned=True)
assert not g.learning and not g.listening and not g.reader and g.voice
assert orders() == []  # Saved: nothing to give up.
assert d.voice_note.get_text() == "Done. Freefall now listens only to you." and not d.voice_bar.get_visible()
assert d.record.get_label() == "Record again" and d.forget.get_visible() and d.only.get_sensitive() and d.only.get_active()

# The switch and Forget tell the listener at once.
d.only.set_active(False)
assert not myvoice.enabled() and orders() == [{"mic": "laptop", "on": False}]
d.only.set_active(True)
assert myvoice.enabled() and orders() == [{"mic": "laptop", "on": True}]
d.forget.clicked()
assert not myvoice.recording("laptop").exists() and orders() == [{"mic": "laptop", "on": False}]
assert not d.only.get_sensitive() and not d.only.get_active() and not d.forget.get_visible() and myvoice.enabled()

# Failure says why. A microphone that was off and not loaded is that again.
g.cancel()
assert g.voice is None and g.control is None and orders() is None
d.record.clicked()
hear(ready=True)
ready()
assert orders()[-1] == {"learn": True}
hear(learned=False, why="It is too loud here.")
assert not g.learning and not g.listening and g.voice is None and g.control is None
assert d.voice_note.get_text() == "It is too loud here." and d.record.get_label() == "Record"
assert g.status.get_text() == "Ready"

# Cancel from listening: it goes on listening, and the rest of the text read aloud is no request.
g.listening = True
g.start_voice()
ready()
orders()
d.record.clicked()
assert orders() == [{"learn": True}]
d.record.clicked()
assert orders() == [{"learn": False}] and g.listening and g.reader and not g.learning and d.record.get_label() == "Record"
asked.clear()
hear(speaking=True)
hear(text="and play some quiet music while I work.")
hear(speaking=False)
assert asked == [] and g.tail == 0
hear(speaking=True)
hear(text="What time is it?")
assert "ask" in asked
g.cancel_turn()

# From standby, back to standby. A task may still ask for standby meanwhile.
g.rest()
d.record.clicked()
assert not g.standby
d.record.clicked()
assert g.standby and g.listening
g.wake()
d.record.clicked()
g.rest()
assert not g.standby
d.record.clicked()
assert g.standby
g.wake()
orders()

# Every other way out.
def learn():
    g.tail = 0
    d.record.clicked()
    assert g.learning
    if not g.reader:
        ready()
    orders()


def over():
    idle()
    assert not g.learning and (not d.get_visible() or d.record.get_label() == "Record")


learn()
g.toggle()  # Mute.
over()
assert not g.listening and orders() == [{"learn": False}]
learn()
g.show_details(False)
over()
assert not g.listening and orders() == [{"learn": False}]
g.show_details(True)
learn()
g.cancel()  # The session is stopped.
over()
assert orders() == [{"learn": False}] and orders() is None
g.listening = True
g.start_voice()
ready()
learn()
hear(exit=True)  # The microphone fails.
over()
assert not g.listening and g.control is None and g.status.get_text() == "Error"
g.listening = True
g.start_voice()
ready()
learn()
g.remote.link, g.remote.here, g.remote.tts = True, True, True
g.remote.to_phone()  # The voice moves to the phone.
over()
assert not g.listening and g.control is None and orders() == [{"learn": False}]
g.refresh()
assert g.remote.on and d.voice_title.get_text() == "My voice (phone)"
g.remote.microphone = lambda target: Process(running=True)
learn()
assert g.listening
g.remote.to_laptop()  # And back.
over()
assert not g.remote.on and d.voice_title.get_text() == "My voice"
g.remote.link = None

# The filter cannot start: an error, and everybody is heard.
g.listening = True
g.start_voice()
ready()
hear(unfiltered=True)
assert g.status.get_text() == "Error" and g.listening
learn()
hear(unfiltered=True)
hear(learned=True)
assert g.status.get_text() == "Error" and "could not start" in d.voice_note.get_text() and g.listening

# A listener that died is replaced without leaking its pipe.
g.reader = g.echo = None
g.voice.running = False
before = len(os.listdir("/proc/self/fd"))
g.start_voice()
assert len(os.listdir("/proc/self/fd")) == before + 1  # Only the test's own copy of the read end.
g.cancel()
print("ok")
