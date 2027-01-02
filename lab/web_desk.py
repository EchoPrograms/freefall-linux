"""The web app against a pretend laptop, to open in a browser or for test_web.mjs. Nothing real is touched.

Run: /usr/bin/python3 lab/web_desk.py [web port] [app port]
The real phone.py daemon listens on 127.0.0.1 with a throwaway HOME, runtime folder and PATH of fake programs, and a
fake bar answers on phone.sock. The first line printed is JSON: url, port, code (to pair with) and root, where
hands (input), bar.log (what the bar got) and log (programs run) are written. A folder root/proc/999999 is a locked
screen. Say "ask", "error", "file", "pdf", "stage" or "speech" to get one. Needs Pillow and cryptography.
"""

import asyncio
import io
import json
import math
import os
import shutil
import socket
import struct
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gui"))
import control
import lockscreen
import phone
import web
from PIL import Image, ImageDraw

temp = tempfile.TemporaryDirectory()
ROOT = Path(temp.name)
BIN, RUN, PROC, SYS = ROOT / "bin", ROOT / "run", ROOT / "proc", ROOT / "sys"
for folder in (BIN, RUN / "freefall-guide", PROC, SYS, ROOT / "home", ROOT / "frames"):
    folder.mkdir(parents=True)

FAKE = r'''#!/usr/bin/python3 -I
import json, os, shutil, sys, time
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
name, args = os.path.basename(__file__), sys.argv[1:]
def note(file, data):
    with open(root + "/" + file, "a") as out:
        out.write(json.dumps(data) + "\n")
if name == "freefall-wayland":
    print("ready", flush=True)
    for line in sys.stdin:
        note("hands", json.loads(line))
        print("ok", flush=True)
elif name == "wtype":
    text = sys.stdin.read()
    note("hands", {"op": "text", "text": text})
    if text == "right":
        shutil.rmtree(root + "/proc/999999", ignore_errors=True)
else:
    note("log", [name, *args])
    if name == "tailscale":
        if args[0] == "status":
            print(json.dumps({"Self": {"UserID": 1, "DNSName": "localhost."}}))
        elif args[0] == "whois":
            print(json.dumps({"Node": {"StableID": "desk"}, "UserProfile": {"ID": 1}}))
    elif name == "hyprctl" and args[:2] == ["-j", "version"]:
        print(json.dumps({"tag": "v0.57.0"}))
    elif name == "hyprctl" and args[:2] == ["-j", "monitors"]:
        print(json.dumps([{"name": n, "focused": n == "eDP-1", "width": 1920, "height": 1200, "transform": 0} for n in ("eDP-1", "DP-1")]))
    elif name == "hyprctl" and "exec_cmd" in args[-1]:
        os.makedirs(root + "/proc/999999", exist_ok=True)
    elif name == "grim":
        frame = int(time.time() * 2) % 4 if "-c" in args else 0
        sys.stdout.buffer.write(open(f"{root}/frames/{frame}.jpg", "rb").read())
    elif name == "systemd-inhibit":
        time.sleep(60)
'''
for name in ("tailscale", "hyprlock", "hyprctl", "loginctl", "grim", "notify-send", "systemctl", "systemd-inhibit", "freefall-wayland", "wtype"):
    (BIN / name).write_text(FAKE)
    (BIN / name).chmod(0o755)


def screen(moving):
    """A 1920x1200 desktop with marks at known places; the square moves."""
    image = Image.new("RGB", (1920, 1200), "#27435c")
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 1920, 48), fill="#11151c")
    draw.rectangle((180, 160, 1100, 900), fill="#f4f1ea")
    draw.rectangle((1180, 320, 1760, 1040), fill="#1b1f27")
    for y in range(220, 840, 44):
        draw.rectangle((240, y, 960 - y % 130, y + 14), fill="#8a8f98")
    draw.rectangle((1300 + moving * 60, 400, 1340 + moving * 60, 440), fill="#ff7246")
    return image


def encoded(image, kind):
    out = io.BytesIO()
    image.save(out, kind)
    return out.getvalue()


for number in range(4):
    (ROOT / f"frames/{number}.jpg").write_bytes(encoded(screen(number), "JPEG"))

os.environ.clear()  # nothing of the real session: no Wayland, no D-Bus
os.environ.update(HOME=str(ROOT / "home"), XDG_RUNTIME_DIR=str(RUN), PATH=str(BIN), HYPRLAND_INSTANCE_SIGNATURE="desk", LANG="C.UTF-8")


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


async def here():
    return "127.0.0.1"


def binary(kind, mime, name, data, **more):
    header = json.dumps(dict(kind=kind, mime=mime, name=name, **more)).encode()
    return phone.frame(b"B", len(header).to_bytes(2, "big") + header + data)


TASKS = [dict(id="a1", name="Tidy the notes", state="working", meta="Opus 5.6 · high · 2 min", line="Reading files"),
         dict(id="c1", name="npm run build", state="done", meta="command · done", line="Done"),
         dict(id="a2", name="Find the invoice from March", state="waiting", meta="Codex · 12 min", line="Waiting · Which folder?")]


class Bar:
    def __init__(self):
        self.state = dict(ev="state", status="Listening", line="", model="Claude Haiku", name="Freefall", mic=False, standby=False,
                          busy=False, here=False, working=1, tasks=3, screen=True, override=False)
        self.guide, self.task, self.asks = "claude", "", 0
        self.chats = {"a1": [dict(who="user", text="Tidy my notes, please."), dict(who="agent", text="I am **reading** them now.")],
                      "c1": [dict(who="output", text="> build\nbuilt in 2.1 s")],
                      "a2": [dict(who="user", text="Find the invoice from March."), dict(who="agent", text="Which folder?")]}
        self.pad = dict(ev="companion", status="Listening", mic=True, standby=False, sound=True, volume=40, muted=False,
                        playing="Holocene · Bon Iver", plays=True)
        self.jobs = set()

    def log(self, **what):
        with open(ROOT / "bar.log", "a") as out:
            out.write(json.dumps(what) + "\n")

    def send(self, **event):
        self.writer.write(phone.message(**event))

    def models(self):
        self.send(ev="models", guide=[dict(id="claude", label="Claude Haiku"), dict(id="terra", label="Codex Terra")],
                  agent=[dict(id="auto", label="Automatic")], guideSelected=self.guide, agentSelected="auto")

    async def connection(self, reader, writer):
        self.writer = writer
        self.send(**self.state)
        self.models()
        self.send(ev="usage", fiveHour=50, week=18, text="Codex usage\n5-hour: 50% left, resets 18:23\nWeekly: 18% left, resets Mon")
        try:
            while True:
                kind, payload = await phone.read_frame(reader)
                if kind == b"A":
                    self.log(op="audio", size=len(payload))
                elif kind == b"B":
                    size = int.from_bytes(payload[:2], "big")
                    data = payload[2 + size:]
                    image = Image.open(io.BytesIO(data))
                    self.log(op="picture", size=len(data), format=image.format, width=image.width, height=image.height)
                else:
                    order = phone.parse(payload)
                    if order.get("op") != "ping":
                        self.log(**order)
                        self.do(order)
        except (EOFError, OSError):
            pass

    async def answer(self, text):
        words = text.split(" ")
        for end in range(1, len(words) + 1):
            self.send(ev="text", text=" ".join(words[:end]), done=end == len(words))
            await asyncio.sleep(0.02)

    def later(self, coroutine):
        job = asyncio.create_task(coroutine)
        self.jobs.add(job)
        job.add_done_callback(self.jobs.discard)

    def say(self, text):
        if "ask" in text:
            self.asks += 1
            self.send(ev="ask", id=f"q{self.asks}", text="Delete the folder Downloads/old?")
        elif "error" in text:
            self.send(ev="error", text="The web search did not answer.")
        elif "pdf" in text:
            self.writer.write(binary("file", "application/pdf", "screen.pdf", encoded(screen(1), "PDF")))
        elif "file" in text:
            self.writer.write(binary("file", "text/html", "notes.md", b"<h1>Shopping</h1><p>Milk and <a href='https://example.org'>bread</a>.</p>"
                                     b"<script>document.body.textContent = 'ran'</script>"))
        elif "stage" in text:
            ink = Image.new("RGBA", (1920, 1200), (0, 0, 0, 0))
            ImageDraw.Draw(ink).ellipse((200, 180, 900, 520), outline="#ff7246", width=14)
            self.writer.write(binary("stage", "image/webp", "back", encoded(screen(0), "WEBP"), part="back"))
            self.writer.write(binary("stage", "image/webp", "ink", encoded(ink, "WEBP"), part="ink"))
            self.send(ev="stage", back=True, ink=True)
        elif "speech" in text:
            tone = b"".join(struct.pack("<h", int(3000 * math.sin(i / 8))) for i in range(2400))
            for _ in range(10):
                self.writer.write(phone.frame(b"A", tone))
        else:
            self.later(self.answer("You said **" + text[:60] + "**. Run `ls` or read https://example.org for more."))

    def do(self, order):
        op, on = order.get("op"), order.get("on")
        if op == "mic":
            self.state.update(mic=on is True, standby=order.get("standby") is True, status="Standby" if order.get("standby") else "Listening")
            self.send(**self.state)
        elif op == "say":
            self.say(str(order.get("text")))
        elif op == "answer":
            self.send(ev="asked", id=order.get("id"))
            self.later(self.answer("Done." if order.get("yes") else "I left it."))
        elif op == "clear":
            self.send(ev="stage", back=False, ink=False)
        elif op == "tasks" and on:
            self.send(ev="tasks", items=TASKS)
        elif op == "task" and order.get("id"):
            self.task = order["id"]
            self.send(ev="task", id=self.task, chat=self.chats.get(self.task, []))
        elif op == "tell":
            pictures = "".join(f"\nPicture from the user: /tmp/{i}.jpg" for i in range(order.get("pictures", 0)))
            self.chats[order["id"]].append(dict(who="user", text=order["text"] + pictures))
            self.send(ev="task", id=order["id"], chat=self.chats[order["id"]])
        elif op == "model" and order.get("scope") == "guide":
            self.guide = order["id"]
            self.models()
        elif op in ("screen", "override"):
            self.state[op] = on is True
            self.send(**self.state)
        elif op == "companion" and on:
            self.send(**self.pad)
            self.send(ev="plans", items=[dict(name="Codex", fiveHour=70, week=18, text="Codex usage"),
                                         dict(name="Claude", fiveHour=8, week=None, text="Claude usage")])
        elif op == "laptop":
            self.pad.update({k: v == "on" if k == "mic" else v for k, v in order.items() if k != "op"})
            self.send(**self.pad)
        elif op == "notes" and on:
            self.send(ev="notes", items=[dict(name="Mail to Bo", text="Hi Bo,\nthe draft is ready. Can you look on Friday?"),
                                         dict(name="Ideas", text="A web app for the phone.")])


async def main():
    web_port, app_port = (list(map(int, sys.argv[1:3])) + [0, 0])[:2]
    web_port, app_port = web_port or free_port(), app_port or free_port()
    vars(phone).update(PORT=app_port, PROC=PROC, SYS=SYS, address=here, ADDRESS_EVERY=0.2, TICK=0.2,
                       locked=lambda: (PROC / "999999").exists())
    lockscreen.PROC = PROC
    control.HELPERS = ROOT / "none"  # never the real input helper beside the code
    phone.store(dict(on=True, port=web_port, browsers=[]), web.config())
    bar = Bar()
    server = await asyncio.start_unix_server(bar.connection, RUN / "freefall-guide/phone.sock")
    daemon = phone.Daemon()
    task = asyncio.create_task(daemon.serve())
    if not await phone.until(lambda: daemon.web or task.done(), 10) or task.done():
        sys.exit("The web app did not start: " + daemon.web_error)
    code = await daemon.show_code("", force=True)
    print(json.dumps(dict(url=f"https://127.0.0.1:{web_port}", port=web_port, code=code, root=str(ROOT))), flush=True)
    try:
        await task
    finally:
        server.close()
        shutil.rmtree(ROOT, ignore_errors=True)


asyncio.run(main())
