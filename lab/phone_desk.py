"""A whole laptop for a real or emulated phone, in the lab: bar, model, phone.py and hyprlock. Port 47615 on 127.0.0.1 (10.0.2.2 in the emulator).

    LAB_OUT=<dir> LAB_MODEL=codex ./enter.sh env GDK_BACKEND=wayland python3 ~/.local/opt/freefall/lab/phone_desk.py

Ends when <dir>/stop exists. A pairing code is written to <dir>/code. <dir>/lock locks it, <dir>/mic clicks the laptop's microphone button.
<dir>/tasks (JSON) stands in for the background agents and commands, <dir>/screen (on or off) for the laptop's own screen. Speech is a soft tone.
"""
import asyncio
import json
import os
import subprocess as sp
import sys
import threading
import time
from contextlib import suppress
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

LAB, HOME = Path(__file__).resolve().parent, Path.home()
OUT = HOME / "out"
sys.path.insert(0, str(LAB.parent / "gui"))

if sys.argv[1:] == ["daemon"]:
    import phone

    async def address():
        return "127.0.0.1"

    async def identify(peer):
        return "emulator"

    def lock_here(run):
        async def runs(*argv, **how):
            if argv[:1] == ("notify-send",):
                (OUT / "code").write_text(argv[-1])
                return b""
            if argv[:1] == ("systemctl",):
                return b""
            return await run(*argv, **how)
        return runs

    phone.address, phone.identify, phone.run = address, identify, lock_here(phone.run)
    phone.mains = lambda: False
    asyncio.run(phone.Daemon().serve())
    sys.exit()

(HOME / ".config/freefall/guide-model").write_text(os.environ["LAB_MODEL"])
if name := os.environ.get("LAB_NAME"):
    (HOME / ".config/freefall/guide-name").write_text(name)
if os.environ.get("LAB_ALEXA"):  # A stand-in, see fake_alexa.py. Unlocking a door always asks.
    (HOME / ".config/freefall/alexa").mkdir(parents=True)
    (HOME / ".config/freefall/alexa/login.json").write_text("{}")
(HOME / ".config/hypr").mkdir(exist_ok=True)
(HOME / ".config/hypr/hyprlock.conf").write_text("background {\n  color = rgb(20, 30, 60)\n}\ninput-field {\n  size = 300, 50\n}\n")
(HOME / "Documents/packing.md").write_text(
    "# Packing for Oslo\n\n- Wool socks\n- Passport\n- **Charger**\n\n| Day | Weather |\n|---|---|\n| Monday | Snow, -4 °C |\n| Tuesday | Sunny |\n\n"
    "The train leaves at `9:42`. See [the station](https://example.com).\n\n```\nprint('hello')\n```\n")
(HOME / "Documents/log.txt").write_text("\n".join(f"{i:05} everything is fine and this is a rather long line that has to wrap somewhere" for i in range(20000)))
import cairo

pdf = cairo.PDFSurface(str(HOME / "Documents/ticket.pdf"), 595, 842)
c = cairo.Context(pdf)
for page in range(3):
    c.set_font_size(40)
    c.move_to(80, 120)
    c.show_text(f"Ticket, page {page + 1}")
    c.show_page()
pdf.finish()
image = cairo.ImageSurface(cairo.FORMAT_RGB24, 1200, 800)
c = cairo.Context(image)
sky = cairo.LinearGradient(0, 0, 0, 800)
sky.add_color_stop_rgb(0, 0.2, 0.2, 0.5)
sky.add_color_stop_rgb(1, 0.95, 0.5, 0.2)
c.set_source(sky)
c.paint()
image.write_to_png(str(HOME / "Pictures/sunset.png"))

import app
import laptop_screen
from gi.repository import GLib
from overlay import Gtk

TONE = """import sys, json, math
for line in sys.stdin.buffer:
    n = int(24000 * max(0.4, len(json.loads(line)[1]) / 15))
    pcm = b"".join(int(1500 * math.sin(i / 24000 * 2764)).to_bytes(2, "little", signed=True) for i in range(n))
    sys.stdout.buffer.write(len(pcm).to_bytes(4, "little") + pcm); sys.stdout.buffer.flush()"""
LISTEN = "import signal, sys\nfor s in (signal.SIGUSR1, signal.SIGUSR2): signal.signal(s, signal.SIG_IGN)\nprint('{\"ready\": true}', flush=True)\nn = 0\nwhile data := sys.stdin.buffer.read1(4096):\n  n += len(data); open(sys.argv[1], 'w').write(str(n))"
launch = app.launch


def lab(cmd, log=None, **how):
    cmd = [str(c) for c in cmd]
    if cmd[0] in ("pw-cli", "parec", "paplay"):  # There is no sound in here.
        cmd = ["sleep", "1000"]
    if cmd[-1].endswith("speak.py"):
        cmd = [sys.executable, "-c", TONE]
    elif "listen.py" in cmd[1]:
        cmd = [sys.executable, "-c", LISTEN, str(OUT / "heard")]
    return launch([str(LAB / "worker.py") if c.endswith("guide.py") else c for c in cmd], log, **how)


def screen():
    with suppress(OSError):
        return (OUT / "screen").read_text().strip() == "on"


laptop_screen.visible = screen
laptop_screen.change = lambda action: (OUT / "screen").write_text(action)
app.launch = lab
app.until_source = lambda old: None
port = int(os.environ["LAB_PORT"])
threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", port), partial(SimpleHTTPRequestHandler, directory=str(LAB / "pages"))).serve_forever, daemon=True).start()
sp.Popen(["firefox", "--kiosk", f"http://127.0.0.1:{port}/report.html"], stdout=sp.DEVNULL, stderr=sp.DEVNULL)
g = app.init()
daemon = sp.Popen([sys.executable, __file__, "daemon"])


crew_request = g.crew.request


def told(data, done=None):  # The crew of the lab does not know the stand-ins, so a message to one is taken here.
    agent = next((a for a in g.snapshot.get("agents") or [] if a["id"] == data.get("agent")), None)
    if data["op"] != "tell" or not agent:
        return crew_request(data, done)
    agent["log"].append(dict(t=time.time(), kind="user", text=data["text"]))
    done(dict(ok=True))


g.crew.request = told


def look():
    if (OUT / "lock").exists():
        (OUT / "lock").unlink()
        lock = sp.Popen(["hyprlock"], stdout=open(OUT / "hyprlock.log", "w"), stderr=sp.STDOUT)
        threading.Thread(target=lock.wait, daemon=True).start()  # A zombie would still count as locked.
    if (OUT / "mic").exists():  # A click on the laptop's own microphone button.
        (OUT / "mic").unlink()
        g.mic.clicked()
    if (text := OUT / "speech").exists():  # A sentence as if the recogniser had heard it.
        words = text.read_text().strip()
        text.unlink()
        for ev in ({"speaking": True}, {"heard": words[: len(words) // 2]}, {"text": words}):
            g.event(g.voice, ev)
    if (tasks := OUT / "tasks").exists():
        snapshot = json.loads(tasks.read_text())
        tasks.unlink()
        g.crew_event(dict(event="state", snapshot=snapshot))
    if (OUT / "stop").exists():
        daemon.terminate()
        daemon.wait(20)
        Gtk.main_quit()
    return True


GLib.timeout_add(200, look)
Gtk.main()
sys.stdout.flush()
os._exit(0)
