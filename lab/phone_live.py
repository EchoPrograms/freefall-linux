"""A stand-in for the phone on the real bar with a real model. Everything it gets is written to ~/out.

    LAB_OUT=<dir> LAB_MODEL=codex ./enter.sh env GDK_BACKEND=wayland python3 ~/.local/opt/freefall/lab/phone_live.py files|screen
"""
import json
import os
import re
import socket
import subprocess as sp
import sys
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

LAB, HOME = Path(__file__).resolve().parent, Path.home()
OUT = HOME / "out"
sys.path.insert(0, str(LAB.parent / "gui"))
(HOME / ".config/freefall/guide-model").write_text(os.environ["LAB_MODEL"])
import cairo

(HOME / "Documents/trip").mkdir()
(HOME / "Documents/trip/packing.md").write_text("# Packing for Oslo\n\n- [ ] Wool socks\n- [ ] Passport\n\nThe train leaves at **9:42**.\n")
image = cairo.ImageSurface(cairo.FORMAT_RGB24, 600, 400)
c = cairo.Context(image)
c.set_source_rgb(0.9, 0.4, 0.1)
c.paint()
image.write_to_png(str(HOME / "Pictures/sunset.png"))

import app
from gi.repository import GLib
from overlay import Gtk
from remote import frame

STEPS = {
    "files": ["Open my packing list on my phone", "When does the train leave, according to that list?", "Show me the sunset picture", "Put the sunset picture in the top right corner, small"],
    "screen": ["What is on my screen right now?", "Send me a screenshot", "Circle the results heading", "Clear that and draw me a simple house"],
}[sys.argv[1]]
port = int(os.environ["LAB_PORT"])
threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", port), partial(SimpleHTTPRequestHandler, directory=str(LAB / "pages"))).serve_forever, daemon=True).start()
sp.Popen(["firefox", "--kiosk", f"http://127.0.0.1:{port}/report.html"], stderr=sp.DEVNULL)
time.sleep(5)
launch = app.launch
app.launch = lambda cmd, log=None, **k: launch(
    ["sleep", "1000"] if str(cmd[-1]).endswith("speak.py")  # Silent.
    else [LAB / "worker.py" if str(c).endswith("guide.py") else c for c in cmd], log, **k)
g = app.init()
g.say = lambda text: None
last = {}


def phone():
    while g.warming:
        time.sleep(0.2)
    link = socket.socket(socket.AF_UNIX)
    link.connect(str(app.STATE / "phone.sock"))

    def read():
        pipe = link.makefile("rb")
        n = 0
        while head := pipe.read(4):
            data = pipe.read(int.from_bytes(head, "big"))
            if data[:1] == b"J":
                ev = json.loads(data[1:])
                last[ev["ev"]] = ev
                if ev["ev"] in ("error", "ask", "stage") or ev["ev"] == "text" and ev["done"]:
                    print("   ", ev, flush=True)
            elif data[:1] == b"B":
                size = 3 + int.from_bytes(data[1:3], "big")
                h, n = json.loads(data[3:size]), n + 1
                name = f"{sys.argv[1]}-{n:02}-{h.get('part') or re.sub(r'[^a-z.]', '', h['name'])}"
                (OUT / (name + "." + h["mime"].split("/")[1])).write_bytes(data[size:])
                if h["kind"] == "file":
                    print("   ", h, len(data) - size, "bytes", flush=True)

    threading.Thread(target=read, daemon=True).start()
    for text in STEPS:
        print(">", text, flush=True)
        start = time.time()
        link.sendall(frame(b"J", json.dumps(dict(op="say", text=text)).encode()))
        time.sleep(1)
        while (last["state"]["busy"] or g.pending) and time.time() - start < 45:
            time.sleep(0.1)
        print(f"    {time.time() - start:.1f} s", flush=True)
        time.sleep(1.5)
    GLib.idle_add(Gtk.main_quit)


threading.Thread(target=phone, daemon=True).start()
Gtk.main()
sys.stdout.flush()
os._exit(0)
