"""Pauses: thinking starts at once, but nothing is said or done while the user may go on, and both halves become one request.

Needs a Wayland session. No mic, model or sound. Run: GDK_BACKEND=wayland /usr/bin/python3 test_pause.py
"""

import io
import json
import os
import tempfile
import threading
import time
from pathlib import Path

tmp = Path(tempfile.mkdtemp())
os.environ["FREEFALL_CREW_SOCK"] = str(tmp / "crew.sock")

import app
import transcript


class Process:
    def __init__(self, gone=None):
        self.stdin, self.stdout, self.pid, self.gone = io.BytesIO(), None, 0, gone

    def poll(self):
        return self.gone

    def wait(self):
        return 0


transcript.FILE = tmp / "conversation"
app.STATE, app.PREFERENCE, app.VOICE_PREFERENCE, app.FAST = tmp, tmp / "model", tmp / "voice", tmp / "fast"
app.launch = lambda *a, **k: Process()
app.stop = lambda p: None
app.background = lambda fn: None
app.SETTLE, app.DOUBT = 0.3, 0.5
g = app.init()
g.worker, g.warming, g.sharing, g.brain = Process(), False, True, "codex"
g.transcript.clear()
say, g.say = g.say, lambda text: None
mic = Process()


def sent():
    """What went to the worker since the last look: requests and cancels."""
    out = [json.loads(line) for line in g.worker.stdin.getvalue().splitlines()]
    g.worker.stdin = io.BytesIO()
    return [(m["op"], m.get("question"), m.get("settle")) for m in out if m["op"] in ("ask", "steer", "cancel")]


def hear(**ev):
    g.event(mic, ev)


def worker(**ev):
    g.response(g.worker, dict(dict(id=g.epoch, answer="", ink=[], size=[1, 1]), **ev))


def fresh(mode="drive"):
    g.cancel_turn()
    g.transcript.clear()
    g.history = []
    g.mode, g.accepted, g.listening, g.standby, g.voice = mode, True, True, False, mic
    sent()


def users():
    return [text for _, who, text, _ in g.transcript.said if who == transcript.USER]


for mode in ("guide", "drive"):
    # Words after a pause belong to the request before it.
    fresh(mode)
    hear(text="Find me a flight to")  # Cannot have ended: it is not even asked yet.
    assert sent() == []
    hear(speaking=True)
    hear(text="Denver.")
    assert sent()[-1] == ("ask", "Find me a flight to Denver.", 0.3)
    hear(speaking=True)
    hear(text="That leaves before noon")
    assert sent() == [("cancel", None, None), ("ask", "Find me a flight to Denver That leaves before noon", 0.5)], mode  # No full stop.
    assert users() == ["Find me a flight to Denver That leaves before noon"]  # Once.

    # A cough: the same request again, not half of it.
    hear(speaking=True)
    hear(speaking=False)
    assert sent() == [("cancel", None, None), ("ask", "Find me a flight to Denver That leaves before noon", 0)]

    # An answer that nobody has heard yet does not count, also in the history.
    fresh(mode)
    hear(text="How tall is it?")
    worker(answer="Tall.", written="Tall.", done=True)
    assert len(g.history) == 2
    hear(speaking=True)
    hear(text="The Eiffel Tower.")
    assert sent()[-1] == ("ask", "How tall is it? The Eiffel Tower.", 0.3) and not g.history

    # Enough silence: the next words are a new request.
    fresh(mode)
    hear(text="How tall is it?")
    worker(answer="Tall.", written="Tall.", done=True)
    time.sleep(0.3 + 0.4)
    hear(speaking=True)
    hear(text="What time is it?")
    assert sent()[-1] == ("ask", "What time is it?", 0.3) and users() == ["How tall is it?", "What time is it?"]

    # "Stop" never waits, and takes the first half with it.
    fresh(mode)
    hear(text="Open the editor.")
    hear(speaking=True)
    hear(text="Stop.")
    assert [op for op, *_ in sent()] == ["ask", "cancel", "cancel"] and not g.pending and not g.held

# What already happened is not asked for again: the running task hears the rest.
fresh()
hear(text="Open the editor.")
worker(action="open", label="Opening", detail="editor")
hear(speaking=True)
hear(text="Then make a new file.")
assert sent() == [("ask", "Open the editor.", 0.3), ("steer", "Then make a new file.", None)]

# A typed request does not wait.
fresh()
g.ask("What is this?")
assert g.quiet_until <= time.monotonic() and g.request and g.joining is None

# The voice is made at once, and heard when the user has been quiet for long enough.
g.say = say
app.background = lambda fn: threads.append(threading.Thread(target=fn)) or threads[-1].start()


def spoken(gone):
    """When a first piece is heard, and what is left in the voice's pipe."""
    global threads
    threads = []
    mouth, player, heard = Process(), Process(gone), []
    mouth.stdout = io.BytesIO(b"\2\0\0\0ab\2\0\0\0cd\0\0\0\0\1\0\0\0x")
    player.stdin = type("Pipe", (), dict(write=lambda s, pcm: heard.append((time.monotonic(), pcm)), flush=lambda s: None, close=lambda s: None))()
    g.ensure_mouth = lambda: mouth
    app.launch = lambda *a, **k: player
    return mouth, player, heard


mouth, player, heard = spoken(None)
g.joining, start = ("words", []), time.monotonic()
g.quiet_until = start + 0.3
g.say("Hello.")
threads[0].join()
assert [pcm for _, pcm in heard] == [b"ab", b"cd"] and heard[0][0] - start >= 0.3 and g.joining is None, heard

mouth, player, heard = spoken(None)
g.quiet_until = time.monotonic() + 5
g.say("Hello.")
time.sleep(0.1)
player.gone = -15  # The user went on speaking.
threads[0].join(1)
assert not threads[0].is_alive() and not heard and mouth.stdout.read() == b"\1\0\0\0x"  # The next answer starts clean.
print("ok")
