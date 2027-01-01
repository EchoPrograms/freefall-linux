"""Standby without the name, with the real bar, worker, main model and decision model. No microphone: sentences are handed to the bar, with pauses.

    LAB_OUT=<dir> LAB_MODEL=codex ./enter.sh env GDK_BACKEND=wayland LAB_D3=<port of a running flm serve --decision> python3 ~/.local/opt/freefall/lab/live_implicit.py wake|leave
"""
import json
import os
import subprocess as sp
import sys
import threading
import time
from pathlib import Path

if len(sys.argv) > 1 and sys.argv[1] == "worker":  # The worker, with a decision model that runs already.
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gui"))
    import abilities

    async def start(self):
        self.url = f"http://127.0.0.1:{os.environ['LAB_D3']}/v1/"

    abilities.Abilities.start = start
    import runpy
    sys.argv = [str(Path(__file__).with_name("worker.py")), *sys.argv[2:]]
    runpy.run_path(sys.argv[0], run_name="__main__")
    sys.exit()

os.environ["FREEFALL_CREW_SOCK"] = "/tmp/no-crew.sock"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gui"))
import app
from overlay import Gtk
from gi.repository import GLib

LAB, OUT = Path.home() / ".local/opt/freefall/lab", Path.home() / "out"
sp.Popen(["firefox", f"file://{LAB}/pages/report.html"], stdout=sp.DEVNULL, stderr=sp.DEVNULL)
time.sleep(4)
launch, out, began = app.launch, open(OUT / "live.log", "w"), time.time()


def quiet(cmd, log=None, **k):
    cmd = [str(c) for c in cmd]
    if any(c.endswith(("speak.py", "listen.py")) for c in cmd):
        cmd = ["sleep", "1000"]
    elif at := [i for i, c in enumerate(cmd) if c.endswith("guide.py")]:
        cmd[at[0]:at[0] + 1] = [str(LAB / "live_implicit.py"), "worker"]
        return sp.Popen(cmd, stderr=open(OUT / "worker.log", "a"), **k)
    return launch(cmd, **k)


app.launch = quiet
app.PREFERENCE.parent.mkdir(parents=True, exist_ok=True)
app.PREFERENCE.write_text(os.environ["LAB_MODEL"])
g = app.init()
g.tts, g.accepted, g.listening = False, True, True
g.voice = type("Mic", (), dict(stdin=None, stdout=None, poll=lambda s: None, send_signal=lambda s, n: None))()
g.reader = type("Mic", (), dict(poll=lambda s: None, pid=0))()
g.ensure_worker()
response, send = g.response, g.send


def note(mark, d):
    out.write(f"{time.time() - began:5.1f} {mark} {json.dumps({k: v for k, v in d.items() if k not in ('history', 'ink', 'size')})[:420]}\n")
    out.flush()


g.response = lambda proc, ev: (note("<", ev), response(proc, ev))[1]
g.send = lambda **k: (note(">", k), send(**k))[1]


def say(text, pause=0.35):
    note("#", dict(said=text))
    GLib.idle_add(g.event, g.voice, {"speaking": True})
    time.sleep(0.08 * len(text.split()) + 0.2)
    GLib.idle_add(g.event, g.voice, {"text": text})
    GLib.idle_add(g.event, g.voice, {"speaking": False})
    time.sleep(pause)


def settle(seconds=25):
    time.sleep(1)
    end = time.time() + seconds
    while (g.judging or g.pending or g.acting or g.lull or g.guess) and time.time() < end:
        time.sleep(0.05)


results = []


def check(what, ok):
    results.append(bool(ok))
    print("ok  " if ok else "FAIL", what, "| standby", g.standby, "dozed", g.dozed, "| marks", len(g.ink.strokes), "| written:", repr(g.ink.written[:80]), flush=True)


def play():
    while g.warming:
        time.sleep(0.1)
    if sys.argv[1] == "wake":
        GLib.idle_add(g.rest, True)
        time.sleep(0.5)
        say("Honey, did you feed the cat already?", 1.6)
        say("Could you close the door behind you, please?")
        settle()
        check("talk with others leaves it on standby", g.standby and not g.ink.strokes)
        time.sleep(1)
        say("Highlight the word results in the heading on this page.", 0.9)  # A pause in the middle.
        say("And tell me how many rows the table has.")
        settle()
        check("a request in two parts was carried out whole", not g.standby and g.ink.strokes and g.ink.written)
        GLib.idle_add(g.rest)  # Asked for: only the name ends it.
        time.sleep(0.5)
        say("Scroll to the bottom of this page.")
        settle()
        check("standby that was asked for stays", g.standby and not g.dozed)
        say("Freefall, scroll to the bottom of this page.")
        settle()
        check("the name ends it", not g.standby)
    else:
        say("Highlight the word results in the heading on this page.")
        settle()
        check("a request", g.ink.strokes and not g.standby)
        marks = len(g.ink.strokes)
        say("Now underline the first sentence below it as well.")
        settle()
        check("an addition is no unrelated talk", len(g.ink.strokes) > marks and not g.standby)
        say("Mom, I'm upstairs, can you bring me the laundry?")
        settle()
        check("unrelated talk: standby at once", g.standby and g.dozed and not g.ink.written)
        say("Clear the drawings on the page.")
        settle()
        check("a request without the name", not g.standby and not g.ink.strokes)
    print(f"{sum(results)}/{len(results)}", flush=True)
    os._exit(0)


threading.Thread(target=play, daemon=True).start()
Gtk.main()
