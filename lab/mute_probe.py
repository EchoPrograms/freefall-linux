"""Mute and unmute with a real, private PipeWire and echo canceller. No hardware, model or sound.

    LAB_OUT=<dir> ./enter.sh env GDK_BACKEND=wayland python3 ~/.local/opt/freefall/lab/mute_probe.py
"""

import os
import subprocess as sp
import sys
import time
from pathlib import Path

os.environ["FREEFALL_CREW_SOCK"] = "/tmp/no-crew.sock"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gui"))
for cmd in ("pipewire", "wireplumber", "pipewire-pulse"):
    sp.Popen([cmd], stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    time.sleep(0.7)
import app
from overlay import Gtk

EARS = "import sys;print('{\"ready\":true}',flush=True);n=0\nwhile b:=sys.stdin.buffer.read(16000):\n n+=1;print('{\"candidate\":\"\",\"n\":%d}'%n,flush=True)"
launch, n = app.launch, [0]


def fake(cmd, **k):
    cmd = [str(c) for c in cmd]
    if cmd[-1].endswith(("guide.py", "speak.py")):
        cmd = ["sleep", "100"]
    elif any(c.endswith("listen.py") for c in cmd):
        cmd = ["python3", "-c", EARS]
    return launch(cmd, **k)


app.launch, app.start_crew = fake, lambda: None
g = app.init()
g.warming = False
event = g.event
g.event = lambda p, ev: (n.__setitem__(0, ev.get("n", n[0])), event(p, ev))[1]


def idle(s):
    end = time.monotonic() + s
    while time.monotonic() < end:
        while Gtk.events_pending():
            Gtk.main_iteration()
        time.sleep(0.01)


nodes = lambda: b"ffguide_in" in sp.run(["pactl", "list", "short", "sources"], capture_output=True).stdout
for i in range(4):
    began = time.monotonic()
    g.toggle()
    voice = g.voice
    while not g.reader and time.monotonic() - began < 4:
        idle(0.02)
    took = time.monotonic() - began
    before = n[0]
    idle(1.5)
    assert g.reader and g.reader.poll() is None and n[0] > before, (i, g.status.get_text(), g.status.get_tooltip_text(), n[0], before)
    print(f"on {i}: {took:.2f} s, status {g.status.get_text()}")
    g.toggle()
    idle([0.6, 0.05, 0.6, 0.6][i])  # Once at the speed of a double click.
    assert g.voice is voice and not g.reader and g.status.get_text() == "Muted", g.status.get_text()
    if i != 1:
        assert not nodes(), "the microphone is still open"
print("ok", flush=True)  # _exit drops what is still buffered.
os._exit(0)
