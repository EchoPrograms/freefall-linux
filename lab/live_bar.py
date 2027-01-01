"""The real bar, overlay and worker together, with a real model. No sound, no microphone: finished sentences are handed to the bar.

    LAB_OUT=<dir> LAB_MODEL=codex ./enter.sh env GDK_BACKEND=wayland python3 ~/.local/opt/freefall/lab/live_bar.py marks|erase|instant|memory|notepad|pictures|lights|override|then|dictate|talk|run|text
"""

import json
import os
import subprocess as sp
import sys
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

LAB = Path(__file__).resolve().parent
OUT = Path.home() / "out"
os.environ["FREEFALL_CREW_SOCK"] = "/tmp/no-crew.sock"
sys.path.insert(0, str(LAB.parent / "gui"))
import app
from overlay import Gtk
from gi.repository import GLib

sent = []


class Pages(SimpleHTTPRequestHandler):
    def do_POST(self):
        sent.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(204)
        self.end_headers()

    def log_message(self, *a):
        pass


port = int(os.environ["LAB_PORT"])
threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", port), partial(Pages, directory=str(LAB / "pages"))).serve_forever, daemon=True).start()
STEPS = {  # what is said (or a pause), and the picture taken after it
    "marks": ("report.html", [("Highlight the adjectives in the last message", 9, "marks"), ("Clear the drawings", 1, "cleared"),
                              ("Circle the results heading and underline the sentence about the cost", 8, "looks")]),
    "dictate": ("agent.html", [("Dictate what I'm saying to this agent: add a dark mode to my site and", 0.3, ""), ("Fix the footer on small screens.", 6, "writing"),
                               ("No wait, the header, not the footer.", 4, "edited"), ("Freefall, scroll down.", 7, "command"),
                               ("Also run the tests.", 4, "more"), ("Okay send it", 3, "sent")]),
    "talk": ("agent.html", [("Dictate what I'm saying to this agent, but phrase it well: do something about my site", 5, "opened"),
                            ("So um it's really hard to read at night, like way too bright.", 4, "notes"), ("Hey, you're just writing down what I say.", 4, "told"),
                            ("The button on phones is also cut off I think.", 4, "more"), ("Freefall, stop.", 2, "stopped"), ("What does it say in the box right now?", 7, "asked")]),
    "run": ("shop.html", [("How big is my Documents folder? Work it out in the background", 3.2, "running"), ("", 5, "answer"), ("", 9, "gone")]),
    "erase": ("report.html", [("Highlight the adjectives in the last message", 8, "marks"),
                              ("Clear your highlights, then look again and tell me if anything on the page is still highlighted", 9, "looked"),
                              ("Highlight the results heading", 6, "heading"), ("Undo that", 1, "undone"), ("Is anything highlighted now?", 7, "asked")]),
    # Needs the NPU: LAB_LOCAL=1.
    "instant": ("report.html", [("Slide over to workspace 3 please", 5, "moved"), ("and back to the one on the left", 6, "back"), ("Reload this page.", 3, "reload"),
                                ("Move this window to desktop two, go there and make it full screen", 8, "steps"),
                                ("Remember this: with super plus x I bring up my notes board", 7, "learned"), ("could you show me the notes board", 3, "used")]),
    "notepad": ("agent.html", [("Draft a message to my landlord that the kitchen tap is leaking and ask when he can come", 7, "draft"),
                               ("Make it a bit friendlier and say I am home on Friday after three", 7, "edited"), ("Show me the notepad", 5, "shown"),
                               ("Change Friday to Saturday", 6, "live"), ("Move it to the left side of the screen", 5, "moved"),
                               ("Also start a shopping list with milk and eggs", 6, "list"), ("Paste the message to my landlord into the text box on this page, but don't send it", 9, "pasted"),
                               ("Hide the notepad", 5, "hidden"), ("What is on my shopping list?", 6, "asked")]),
    # NEW is a new session: the conversation is gone, only memory.json stays.
    "memory": ("notice.html", [("My sister Anna has her birthday on the fourth of March by the way", 5, "fact"), ("Summarise this page in one sentence", 6, "page"),
                               ("It is really raining a lot today", 4, "chatter"), ("When I say my report I mean the page report.html on this same site, keep that in mind", 6, "how"),
                               ("NEW", 4, ""), ("When is my sister's birthday?", 5, "known"), ("Open my report", 8, "used"),
                               ("I was wrong, Anna's birthday is on the fifth of March", 5, "changed"), ("Forget what I told you about my report", 5, "forgotten")]),
    "pictures": ("report.html", [("Put the picture sunset from my Pictures folder in the top right corner, quite small", 1, "file"),
                                 ("Make it about twice as big and move it to the middle", 1, "moved"), ("Undo that", 1, "undone"),
                                 ("Take a screenshot of just the table and pin it large at the bottom right", 1, "cutout"),
                                 ("Now show the image I copied across the whole screen", 1, "whole"), ("Take the big one away again", 1, "removed"),
                                 ("Clear the drawings", 1, "cleared")]),
    # Alexa is a stand-in, see fake_alexa.py. The first one is instant with LAB_LOCAL=1.
    "lights": ("report.html", [("Turn off the living room lights", 1, "instant"), ("Turn off the lights in the kitchen and dim the bedroom lamp to thirty percent", 1, "two"),
                               ("Unlock the front door", 1, "asked"), ("No", 1, "no"), ("Tell Alexa to get me more paper towels", 1, "sale"),
                               ("Yes, order them with Alexa", 1, "insisted"), ("Turn on dark mode on this page", 1, "other")]),
    "override": ("report.html", [("Unlock the front door", 1, "asks"), ("PRESS", 1, "done"), ("Unlock the front door again", 1, "again")]),
    "then": ("report.html", [("Scroll to the bottom of this page, open a new tab, and when that is finished go into standby mode", 14, "asleep"),
                             ("I told her that the weather is nice", 2, "ignored"), ("Freefall, close this tab", 8, "called")]),
    "text": ("report.html", [("Summarise this page in about fifty words", 9, "written")]),  # Pictures while it is written.
}
page, steps = STEPS[sys.argv[1]]
if sys.argv[1] in ("lights", "override"):
    (Path.home() / ".config/freefall/alexa").mkdir(parents=True)
    (Path.home() / ".config/freefall/alexa/login.json").write_text("{}")
if sys.argv[1] == "pictures":
    import cairo

    for name, color, size in ((Path.home() / "Pictures/sunset.png", (0.9, 0.4, 0.1), (600, 400)), ("/tmp/copied.png", (0.1, 0.4, 0.8), (1600, 1000))):
        image = cairo.ImageSurface(cairo.FORMAT_RGB24, *size)
        c = cairo.Context(image)
        c.set_source_rgb(*color)
        c.paint()
        c.set_source_rgb(1, 1, 0.8)
        c.arc(size[0] / 2, size[1] / 2, size[1] / 4, 0, 7)
        c.fill()
        image.write_to_png(str(name))
    sp.Popen(["wl-copy", "--type", "image/png"], stdin=open("/tmp/copied.png", "rb"), stdout=sp.DEVNULL, stderr=sp.DEVNULL)
browser = os.environ.get("LAB_BROWSER", "firefox").split()
sp.Popen([*browser, f"http://127.0.0.1:{port}/{page}"], stdout=sp.DEVNULL, stderr=sp.DEVNULL)
time.sleep(5)
launch = app.launch


def quiet(cmd, log=None, **k):
    cmd = [str(c) for c in cmd]
    if len(cmd) > 2 and cmd[2].endswith("guide.py"):
        cmd[2] = str(LAB / "worker.py")
        return sp.Popen(cmd, stderr=open(OUT / "worker.log", "a"), **k)
    if any(c.endswith("speak.py") for c in cmd):
        cmd = ["sleep", "1000"]  # Silent.
    return launch(cmd, **k)


app.launch = quiet
app.PREFERENCE.parent.mkdir(parents=True, exist_ok=True)
app.PREFERENCE.write_text(os.environ["LAB_MODEL"])
g = app.init()
g.tts = False
g.accepted = g.listening = True


class Mic:
    stdin = stdout = None

    def poll(self):
        return 0


g.voice = Mic()
log = open(OUT / "bar.log", "w")
response, send = g.response, g.send
g.response = lambda proc, ev: (log.write(f"{time.time():.2f} < {json.dumps(ev)[:400]}\n"), log.flush(), response(proc, ev))[2]
g.send = lambda **k: (log.write(f"{time.time():.2f} > {json.dumps({**k, 'history': None})[:300]}\n"), log.flush(), send(**k))[2]


def film():
    while not g.ink.written:
        time.sleep(0.01)
    start = time.time()
    for i in range(16):
        sp.run(["grim", "-t", "jpeg", OUT / f"film-{i:02}.jpg"])
        print(f"{time.time() - start:.2f} s: {int(g.ink.told)} of {len(g.ink.written)} characters")


def go():
    if sys.argv[1] == "text":
        threading.Thread(target=film, daemon=True).start()

    def play():
        while g.warming:
            time.sleep(0.2)
        if sys.argv[1] in ("instant", "lights", "override"):
            time.sleep(6)  # The decision model loads.
        for text, wait, name in steps:
            if text == "NEW":
                GLib.idle_add(g.clear)
            elif text == "PRESS":  # The button of the permission override, as the user does it.
                GLib.idle_add(lambda: g.set_override(True) and None)
            elif text:
                GLib.idle_add(lambda: g.event(g.voice, {"speaking": True}))
                words = text.split()
                for i in range(1, len(words)):  # As the recogniser hears them, word by word.
                    time.sleep(0.15)
                    GLib.idle_add(lambda t=" ".join(words[:i]): g.event(g.voice, {"heard": t}))
                time.sleep(0.15)
                GLib.idle_add(lambda t=text: g.event(g.voice, {"text": t}))
            if sys.argv[1] in ("memory", "notepad", "pictures", "lights", "override") and text != "NEW":  # No picture in between is needed: go on when it is done.
                time.sleep(1)
                end = time.time() + 12
                while (g.pending or g.acting) and not g.confirmation and time.time() < end:
                    time.sleep(0.1)
                wait = 0.7
            time.sleep(wait)
            if name:
                sp.run(["grim", OUT / f"{sys.argv[1]}-{name}.png"])
                print(name, "| written:", g.ink.written[:80], "| marks", len(g.ink.strokes), "| line:", g.line.get_child().get_text()[:80], "| status:", g.status.get_text(), "| dictating", g.dictating, *([g.ink.inventory()] if sys.argv[1] == "pictures" else []))
        if (kept := Path.home() / ".config/freefall/memory.json").exists():
            print(kept.read_text())
        for note in (Path.home() / ".local/state/freefall/notepad").glob("*.txt"):
            print(f"{note.stem}: {note.read_text()!r}")
        print([s.get("sent") for s in sent if s.get("sent")][-1:])
        GLib.idle_add(Gtk.main_quit)

    threading.Thread(target=play, daemon=True).start()
    return False


GLib.idle_add(go)
Gtk.main()
sys.stdout.flush()
os._exit(0)
