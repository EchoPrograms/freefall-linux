"""Moves the bar and its tab with a real pointer, and takes pictures. No worker, no sound.

    LAB_OUT=<dir> ./enter.sh env GDK_BACKEND=wayland python3 ~/.local/opt/freefall/lab/bar_drag.py
"""
import asyncio
import json
import subprocess as sp
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent.parent / "gui"))
OUT = Path.home() / "out"


async def mouse(points):
    """Pressed at the first point, moved along, released at the last."""
    import desktop

    d = desktop.Desktop(json.loads(sp.check_output(["hyprctl", "-j", "monitors"]))[0]["name"])
    move = lambda x, y: d.send("move", x=round(x), y=round(y), width=1920, height=1200, transform=desktop.TRANSFORMS[0])
    await move(points[0][0] + 4, points[0][1])  # Hyprland notices a surface under a pointer only when it moves.
    await asyncio.sleep(0.05)
    await move(*points[0])
    await asyncio.sleep(0.2)
    await d.send("button", code=272, down=True)
    for (x, y), (u, v) in zip(points, points[1:]):
        for i in range(1, 21):
            await asyncio.sleep(0.016)
            await move(x + (u - x) * i / 20, y + (v - y) * i / 20)
    await asyncio.sleep(0.1)
    await d.send("button", code=272, down=False)
    await asyncio.sleep(0.15)
    await d.release()


if sys.argv[1:2] == ["mouse"]:
    asyncio.run(mouse([tuple(map(float, p.split(","))) for p in sys.argv[2:]]))
    sys.exit()

import app
from gi.repository import GLib, Gtk

app.launch = lambda cmd, log=None, **how: sp.Popen(["sleep", "90"], **how)
g = app.init()
g.ensure_worker = lambda: None
PYTHON = Path.home() / ".local/opt/freefall/squashfs-root/python/bin/python3"


def drag(*points):
    sp.run([PYTHON, "-I", HERE, "mouse", *(f"{x},{y}" for x, y in points)], check=True)
    time.sleep(0.3)


def where():
    """The rectangle of the bar on the screen, from the compositor."""
    for screen in json.loads(sp.check_output(["hyprctl", "-j", "layers"])).values():
        for s in (s for level in screen["levels"].values() for s in level):
            if s["namespace"] == "freefall-guide":
                return s["x"], s["y"], s["w"], s["h"]


def shot(name):
    sp.run(["grim", str(OUT / f"{name}.png")])


results = []


def check(what, ok, more=""):
    results.append(bool(ok))
    print("ok  " if ok else "FAIL", what, more, flush=True)


def later(fn, wait=0.5):
    GLib.idle_add(lambda: fn() and False)
    time.sleep(wait)


def state(**how):
    def do():
        for k, v in how.items():
            setattr(g, k, v)
        g.refresh()
    later(do)


def near(a, b, by=6):
    return all(abs(p - q) <= by for p, q in zip(a, b))


def play():
    time.sleep(2.5)
    x, y, w, h = where()
    drag((x + 24, y + 23), (x + 24 - 300, y + 23 + 400))
    check("the logo drags the bar", near(where(), (x - 300, y + 400)), where())
    x, y, w, h = where()
    drag((x + 24, y + 23), (x + 24 + 100, y + 23 - 50), (x + 24 + 460, y + 23 + 30))
    check("again, with a turn", near(where(), (x + 460, y + 30)), where())
    shot("dragged")
    x, y, w, h = where()
    usage = dict(codex=dict(windows=[dict(name="5h", used=38, resets=time.time() + 9000), dict(name="week", used=81, resets=time.time() + 300000)]))
    later(lambda: g.snapshot.update(usage=usage, agents=[dict(id="a", name="Site", state="working"), dict(id="b", name="Page", state="working")]))
    later(g.update_agents)
    a = g.away.get_allocation()
    x, y, w, h = where()
    drag((x + a.x + a.width / 2, y + a.y + a.height / 2), (x + a.x + a.width / 2, y + a.y + a.height / 2))
    check("a click hides it at the right side", g.tucked and where()[0] + where()[2] == 1920 and where()[2] < 45, where())
    state(warming=False, pending=True, action=None)
    shot("thinking")
    state(pending=False, listening=True, reader=type("R", (), dict(poll=lambda s: None, pid=0))())
    shot("listening")
    state(standby=True)
    shot("standby")
    state(standby=False, listening=False, reader=None)
    shot("ready")
    later(lambda: g.report_error("Something went wrong."))
    shot("error")
    print(repr(g.stats()), flush=True)
    x, y, w, h = where()
    drag((x + 10, y + 30), (x - 500, y + 200), (60, y + 300))
    check("the tab drags to the other side", near(where(), (0, y + 270, w, h), 12), where())
    shot("left")
    later(lambda: g.notice.show())
    check("a question brings the bar back", g.panel.get_visible() and not g.tab.get_visible() and where()[2] > 400, where())
    later(lambda: g.notice.hide())
    check("and then it hides again", g.tab.get_visible() and where()[2] < 45, where())
    x, y, w, h = where()
    later(lambda: g.tuck_again())
    check("the place is kept", near(where(), (x, y)) and app.TUCKED.read_text() == f"left {y}", app.TUCKED.read_text())
    drag((x + 12, y + 30), (x + 13, y + 31))
    check("a click brings it back where it was", not g.tucked and g.panel.get_visible() and where()[2] > 400 and not app.TUCKED.exists(), where())
    shot("back")
    for words, away in (("Hide the bar.", True), ("show the bar", False), ("Can you minimize your bar please", True), ("Bring back the bar", False)):
        later(lambda: g.ask(words, voice=True), 0.3)
        check(words, g.tucked is away)
    print(f"{sum(results)}/{len(results)}", flush=True)
    GLib.idle_add(Gtk.main_quit)


threading.Thread(target=play, daemon=True).start()
Gtk.main()
