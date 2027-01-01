"""Requests missed on standby, with the real bar, worker and model in the lab. No microphone: finished sentences are handed to the bar.

    LAB_OUT=<dir> LAB_MODEL=codex ../lab/enter.sh env GDK_BACKEND=wayland python3 ~/.local/opt/freefall/lab/live_standby.py missed|other|busy
"""
import json
import os
import subprocess as sp
import sys
import threading
import time
from pathlib import Path

os.environ["FREEFALL_CREW_SOCK"] = "/tmp/no-crew.sock"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gui"))
import app
from overlay import Gtk
from gi.repository import GLib

LAB, OUT = Path.home() / ".local/opt/freefall/lab", Path.home() / "out"
page = LAB / "pages/report.html"
CASES = {
    # What is said on standby, then what wakes the bar.
    "missed": (["So my sister called this morning.", "Highlight the word results in the heading on this page.", "And say how many rows the table has."],
               ["Freefall", "Can you implement what I just said?"]),
    "other": (["Honey, close the browser and open the calculator.", "Then turn the volume all the way up."],
              ["Freefall, highlight the main heading of this page again"]),
    "busy": (["Highlight the word results in the heading on this page."], ["Freefall, also do what I just said"]),  # While a task runs.
}
standby, awake = CASES[sys.argv[1]]
sp.Popen(["firefox", f"file://{page}"], stdout=sp.DEVNULL, stderr=sp.DEVNULL)
time.sleep(5)
launch, out = app.launch, open(OUT / "live.log", "w")


def quiet(cmd, log=None, **k):
    cmd = [str(LAB / "worker.py") if str(c).endswith("guide.py") else str(c) for c in cmd]
    return launch(["sleep", "1000"] if any(c.endswith(("speak.py", "listen.py")) for c in cmd) else cmd, **k)


app.launch = quiet
app.PREFERENCE.parent.mkdir(parents=True, exist_ok=True)
app.PREFERENCE.write_text(os.environ["LAB_MODEL"])
g = app.init()
g.tts, g.accepted, g.listening = False, True, True
g.voice = type("Mic", (), dict(stdin=None, stdout=None, poll=lambda s: 0, send_signal=lambda s, n: None))()
g.ensure_worker()
response, send = g.response, g.send
g.response = lambda proc, ev: (out.write(f"< {json.dumps(ev)[:500]}\n"), out.flush(), response(proc, ev))[2]
g.send = lambda **k: (out.write(f"> {k.get('op')} {k.get('question', k.get('text', ''))}\n"), out.flush(), send(**k))[2]


def say(text):
    for ev in ({"speaking": True}, {"speaking": False}, {"text": text}):
        GLib.idle_add(g.event, g.voice, ev)
    time.sleep(1)
    end = time.time() + 35
    while (g.judging or g.pending or g.acting) and time.time() < end:
        time.sleep(0.1)


def play():
    while g.warming:
        time.sleep(0.1)
    if sys.argv[1] == "busy":
        GLib.idle_add(g.event, g.voice, {"text": "Open a new tab, close it, open another one, close that too and then scroll to the bottom of this page."})
        time.sleep(0.5)
    GLib.idle_add(g.rest)
    time.sleep(0.3)
    for text in standby:
        GLib.idle_add(g.event, g.voice, {"text": text})
    time.sleep(0.3)
    assert g.standby and g.pending == (sys.argv[1] == "busy")
    for text in awake:
        say(text)
    sp.run(["grim", OUT / "live.png"])
    print("standby", g.standby, "| marks", len(g.ink.strokes), "| written:", g.ink.written, "| history:", g.history, "| windows:",
          sp.check_output(["hyprctl", "clients"], text=True).count("class: "), "| kept:", [t for _, t in g.overheard])
    print((OUT / "live.log").read_text())
    sys.stdout.flush()
    os._exit(0)


threading.Thread(target=play, daemon=True).start()
Gtk.main()
