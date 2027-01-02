"""Computer mode on a real desktop: pointer, clicks, keys, shortcuts, text, and the password on the real lock screen.

    LAB_PAM="auth required pam_exec.so quiet expose_authtok $HOME/out/check" LAB_OUT=<dir> ./enter.sh python3 ~/.local/opt/freefall/lab/control_probe.py
"""
import asyncio
import json
import socket
import subprocess as sp
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gui"))
import phone

OUT = Path.home() / "out"
PASSWORD = "Gr\u00fcn &7 pass"
(OUT / "check").write_text(f"#!/bin/sh\n[ \"$(tr -d '\\000')\" = '{PASSWORD}' ]\n")
(OUT / "check").chmod(0o755)
(Path.home() / ".config/hypr").mkdir(parents=True, exist_ok=True)
(Path.home() / ".config/hypr/hyprlock.conf").write_text("background {\n  color = rgb(20, 30, 60)\n}\ninput-field {\n  size = 300, 50\n}\n")
with socket.socket() as probe:
    probe.bind(("127.0.0.1", 0))
    phone.PORT = probe.getsockname()[1]


async def here():
    return "127.0.0.1"


async def same(peer):
    return "lab"


def ask(what):
    return json.loads(sp.check_output(["hyprctl", "-j", what]))


async def main():
    phone.address, phone.identify, phone.mains = here, same, lambda: False
    daemon = phone.Daemon()
    job = asyncio.create_task(daemon.serve())
    assert await phone.until(lambda: daemon.server, 5)
    token = "t"
    phone.store(dict(node="lab", token=phone.digest(token), key="", device="lab"))
    reader, writer = await asyncio.open_connection("127.0.0.1", phone.PORT)
    got = dict(live=0, errors=[])

    def send(**m):
        writer.write(phone.message(**m))

    async def read():
        while True:
            kind, data = await phone.read_frame(reader)
            if kind == b"B":
                got["live"] += 1
                (OUT / "live.jpg").write_bytes(data[2 + int.from_bytes(data[:2], "big"):])
                send(op="seen")
            elif (m := json.loads(data))["ev"] == "error":
                got["errors"].append(m["text"])
            else:
                got[m["ev"]] = m

    async def wait(condition, what, seconds=10):
        assert await phone.until(condition, seconds), f"{what}; {got['errors']}"
        print("ok", what, flush=True)

    def press(key, *held):
        for k in (*held, key):
            send(op="input", kind="key", key=k, down=True)
        for k in (key, *reversed(held)):
            send(op="input", kind="key", key=k, down=False)

    send(op="hello", version=1, device="lab", token=token)
    reading = asyncio.create_task(read())
    sp.Popen(["kitty", "sh", "-c", "cat > ~/out/left"], stdout=-3, stderr=-3)
    await wait(lambda: len(ask("clients")) == 1, "first window")
    send(op="live", on=True, fast=True)
    await wait(lambda: got["live"], "live view")
    press("KeyT", "AltLeft")  # The lab's own shortcut for a terminal.
    await wait(lambda: len(ask("clients")) == 2, "a shortcut of the desktop")
    left = min(ask("clients"), key=lambda c: c["at"][0])
    assert ask("activewindow")["address"] != left["address"]
    for down in (True, False):
        send(op="input", kind="button", button="left", down=down, x=0.25, y=0.5)
    await wait(lambda: ask("activewindow").get("address") == left["address"], "a click")
    position = ask("cursorpos")
    assert abs(position["x"] - 480) <= 2 and abs(position["y"] - 600) <= 2, position
    press("KeyA")
    press("KeyB", "ShiftLeft")
    press("Digit7", "ShiftLeft")
    send(op="input", kind="text", text="h\u00e9 \u20ac")
    press("KeyC")
    press("Enter")
    await wait(lambda: (OUT / "left").read_text() == "aB&h\u00e9 \u20acc\n", "keys and text")
    before = got["live"]
    for i in range(50):
        send(op="input", kind="text", text="x")
        await asyncio.sleep(0.04)
    print("pictures a second while typing:", (got["live"] - before) / 2.5)

    sp.Popen(["hyprctl", "dispatch", 'hl.dsp.exec_cmd("hyprlock")'], stdout=-3)
    await wait(lambda: got.get("lock", {}).get("locked"), "locked")
    await asyncio.sleep(1)
    send(op="password", text="wrong")
    await wait(lambda: got["errors"], "a wrong password", 15)
    assert phone.locked()
    await asyncio.sleep(2)
    send(op="password", text=PASSWORD)
    await wait(lambda: not got["lock"]["locked"] and not phone.locked(), "the right password", 15)
    press("KeyQ")
    send(op="bye")
    await wait(phone.locked, "locks again when it goes", 15)
    reading.cancel()
    daemon.stop.set()
    await job
    print("all ok")


asyncio.run(main())
