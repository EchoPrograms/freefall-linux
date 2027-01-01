"""Does what was said at length reach an agent whole? The real bar, worker and model. Sentences are handed to the bar, and a stand-in takes the
place of the background agents and notes what they are told.

    LAB_OUT=<dir> LAB_MODEL=codex ./enter.sh env GDK_BACKEND=wayland python3 ~/.local/opt/freefall/lab/live_memory.py talk|lost|standby
"""
import json
import os
import socket
import subprocess as sp
import sys
import threading
import time
from pathlib import Path

SOCK = "/tmp/stand-in.sock"
os.environ["FREEFALL_CREW_SOCK"] = "/tmp/no-crew.sock"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gui"))
import app
from overlay import Gtk
from gi.repository import GLib

LAB, OUT = Path.home() / ".local/opt/freefall/lab", Path.home() / "out"
told = []
TALK = [  # Sentence, and the word that shows that the point arrived.
    ("Okay so I have been reading through the PDF report and I have a bunch of thoughts about it.", None),
    ("The title on the cover is way too small, I would make it about twice as big.", "title"),
    ("I also do not like that the logo sits in the bottom corner, put it at the top left.", "logo"),
    ("On page three the chart uses red and green, and my dad is color blind, so make that blue and orange.", "orange"),
    ("The table of contents is missing the appendix completely.", "appendix"),
    ("Um, the margins feel really narrow when you print it, give it like an inch on every side.", "inch"),
    ("The second paragraph of the introduction says we started in 2019 but it was 2017.", "2017"),
    ("I love the tone of the summary, so leave that exactly as it is.", "summary"),
    ("The footnotes are in a different font than the rest, that looks sloppy.", "footnote"),
    ("And the phone number on the last page is the old one, take it out.", "phone"),
    ("The photo of the warehouse on page five is blurry, swap it for the one of the office.", "office"),
    ("Oh and every heading should be numbered.", "number"),
]


def crew():
    s = socket.socket(socket.AF_UNIX)
    s.bind(SOCK)
    s.listen()
    while True:
        c = s.accept()[0]
        m = json.loads(c.makefile().readline())
        told.append(m)
        c.sendall(json.dumps(dict(ok=True, n=1, text="Nothing new.", agent=dict(name="PDF report", label="Opus", effort="high", dir="/tmp"))).encode() + b"\n")
        c.close()


threading.Thread(target=crew, daemon=True).start()
sp.Popen(["firefox", f"file://{LAB}/pages/report.html"], stdout=sp.DEVNULL, stderr=sp.DEVNULL)
time.sleep(4)
launch, out, began = app.launch, open(OUT / "live.log", "w"), time.time()


def quiet(cmd, log=None, **k):
    cmd = [str(c) for c in cmd]
    if any(c.endswith(("speak.py", "listen.py")) for c in cmd):
        cmd = ["sleep", "1000"]
    elif at := [i for i, c in enumerate(cmd) if c.endswith("guide.py")]:
        cmd[at[0]:at[0] + 1] = [str(LAB / "worker.py")]
        return sp.Popen(cmd, stderr=open(OUT / "worker.log", "a"), env=dict(os.environ, FREEFALL_CREW_SOCK=SOCK), **k)
    return launch(cmd, **k)


app.launch = quiet
app.PREFERENCE.parent.mkdir(parents=True, exist_ok=True)
app.PREFERENCE.write_text(os.environ["LAB_MODEL"])
agent = []  # None yet while the user talks about the PDF.
app.summary = lambda snapshot: "".join(agent)


def bar():
    """A new one, as after a restart."""
    g = app.init()
    g.tts, g.accepted, g.listening = False, True, True
    g.voice = type("Mic", (), dict(stdin=None, stdout=None, poll=lambda s: None, send_signal=lambda s, n: None))()
    g.reader = type("Mic", (), dict(poll=lambda s: None, pid=0))()
    g.ensure_worker()
    response, send = g.response, g.send

    def note(mark, d):
        out.write(f"{time.time() - began:5.1f} {mark} {json.dumps({k: v for k, v in d.items() if k not in ('history', 'ink', 'size', 'agents')})[:3000]}\n")
        out.flush()

    g.response = lambda proc, ev: (note("<", ev), response(proc, ev))[1]
    g.send = lambda **k: (note(">", k), send(**k))[1]
    return g


g = bar()
results = []


def say(text, pause=0.3):
    GLib.idle_add(g.event, g.voice, {"speaking": True})
    time.sleep(0.03 * len(text.split()) + 0.2)
    GLib.idle_add(g.event, g.voice, {"text": text})
    GLib.idle_add(g.event, g.voice, {"speaking": False})
    time.sleep(pause)


def settle(seconds=30):
    time.sleep(0.6)
    end = time.time() + seconds
    while (g.judging or g.pending or g.acting or g.held) and time.time() < end:
        time.sleep(0.05)


def check(what, ok, more=""):
    results.append(bool(ok))
    print("ok  " if ok else "FAIL", what, more, flush=True)


def passed_on():
    text = " ".join(m.get("text") or "" for m in told if m.get("op") == "tell").lower()
    points = [word for _, word in TALK if word]
    missing = [w for w in points if w not in text]
    check("every point of the feedback reached the agent", not missing, f"{len(points) - len(missing)}/{len(points)} missing {missing}; {len(text)} characters | written: {g.ink.written[:200]!r}")


def play():
    while g.warming:
        time.sleep(0.1)
    if sys.argv[1] in ("talk", "lost"):
        for i, (text, _) in enumerate(TALK):
            say(text, 2.5 if i % 4 == 3 else 0.3)
        settle()
        GLib.idle_add(g.wake)  # It may have taken that for talk with somebody else.
        agent[:] = ['- "PDF report" (id pdf-report), Opus 5.6: makes the PDF report. Working.']
        for text in ("Scroll down on this page.", "How many rows does the table have?", "What is the capital of Norway?", "Scroll back to the top."):
            say(text)
            settle()
            GLib.idle_add(g.wake)
        if sys.argv[1] == "lost":  # The model's own thread ends after some requests, a stopped one or a restart.
            GLib.idle_add(lambda: (app.stop(g.worker), setattr(g, "worker", None), g.ensure_worker()) and False)
            time.sleep(1)
            while g.warming:
                time.sleep(0.1)
        started = time.time()
        say("Okay, now pass all of my feedback about the PDF on to the PDF report agent.")
        settle(45)
        passed_on()
        print(f"     {time.time() - started:.1f} s", flush=True)
        say("What year did I say we started?")
        settle()
        check("a question about it", "2017" in g.ink.written + str(g.history[-1:]), repr(g.ink.written[:120]))
    else:
        GLib.idle_add(g.rest, True)
        time.sleep(0.5)
        g.consider = lambda: False  # No decision model in here: it stays on standby, which is the case to look at.
        for text, _ in TALK:
            say(text, 0.05)
        time.sleep(0.5)
        for i, (at, text) in enumerate(list(g.overheard)):
            g.overheard[i] = (at - 900, text)  # A quarter of an hour ago.
        check("heard on standby", len(g.overheard) == len(TALK) and not told, len(g.overheard))
        agent[:] = ['- "PDF report" (id pdf-report), Opus 5.6: makes the PDF report. Working.']
        GLib.idle_add(g.wake)
        time.sleep(0.3)
        say("Relay my feedback about the PDF to the PDF report agent, please.")
        settle(45)
        passed_on()
    print(f"{sum(results)}/{len(results)}", flush=True)
    os._exit(0)


threading.Thread(target=play, daemon=True).start()
Gtk.main()
