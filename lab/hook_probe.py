"""Event hooks against a real desktop: crew.py itself, a window, its text on the screen, a notification, a file. No model.

    ../lab/enter.sh python3 ~/.local/opt/freefall/lab/hook_probe.py
"""

import json
import os
import socket
import subprocess as sp
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sock = os.environ["XDG_RUNTIME_DIR"] + "/freefall-guide/crew.sock"
crew = sp.Popen([ROOT / "squashfs-root/python/bin/python3", "-I", ROOT / "gui/crew.py"])
link = socket.socket(socket.AF_UNIX)
for _ in range(100):
    try:
        link.connect(sock)
        break
    except OSError:
        time.sleep(0.1)
link.settimeout(40)
lines, events, replies = link.makefile("rb"), [], {}


def until(ready):
    while not (found := ready()):
        m = json.loads(lines.readline())
        if "event" in m:
            events.append(m)
        else:
            replies[m["n"]] = m
    return found


def ask(n=[0], **m):
    n[0] += 1
    link.sendall(json.dumps(dict(m, n=n[0])).encode() + b"\n")
    return until(lambda: replies.get(n[0]))


def fired(name):
    event = until(lambda: next((e for e in events if e["event"] == "hook" and e["hook"]["name"] == name), None))
    print(name, event["why"], flush=True)
    return event


def hook(name, when, **more):
    r = ask(op="hook", name=name, when=when, do="x", **more)
    assert r["ok"], r


screen = dict(output=json.loads(sp.check_output(["hyprctl", "-j", "monitors"]))[0]["name"], area=None)
pdf = Path.home() / "Downloads/a.pdf"
ask(op="watch")
hook("words", 'screen shows "Build passed"', screen=screen)
hook("picture", "screen changes", screen=screen)
hook("both", f'message from "Sam" in "Signal" and file "{pdf.parent}/*.pdf" changes', to=["Sam"])
hook("either", 'window "Deploy" opens or in 2h')
time.sleep(5)
ask(op="list")
assert not [e for e in events if e["event"] == "hook"], events

window = sp.Popen(["kitty", "--title", "Deploy", "-o", "font_size=24", "sh", "-c", "echo Build passed; sleep 300"])
for name in ("either", "picture", "words"):
    fired(name)
r = ask(op="hook", name="late", when='screen shows "Build passed"', do="x", screen=screen)
assert "already" in r["error"], r
hook("gone", 'screen loses "Build passed" and window "Deploy" closes', screen=screen)
window.kill()
fired("gone")

pdf.write_text("x")
for who in ("Samantha", "Sam"):
    sp.run(["busctl", "--user", "call", "org.freedesktop.Notifications", "/org/freedesktop/Notifications", "org.freedesktop.Notifications",
            "Notify", "susssasa{sv}i", "Signal", "0", "", who, f"hi from {who}", "0", "0", "1000"], check=False)
both = fired("both")
assert "hi from Sam\"" in both["why"][0] and "Samantha" not in both["why"][0] and both["hook"]["messages"], both
assert ask(op="list")["hooks"] == []
link.close()
crew.terminate()
assert crew.wait(20) == 0
assert sp.run(["pgrep", "-x", "busctl"]).returncode, "the monitor was left running"
print("ok")
