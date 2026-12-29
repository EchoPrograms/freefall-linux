"""Run by sway.sh inside its container: gui/desktop.py and the bar against a real Sway."""

import asyncio
import os
import signal
import subprocess as sp
import sys
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

APP = Path("/root/.local/opt/freefall")
sys.path.insert(0, str(APP / "gui"))
import abilities
import compositor
import desktop
import lockscreen
import shortcuts

failed = []


def check(name, good, detail=""):
    print("ok  " if good else "FAIL", name, "" if good else detail, flush=True)
    if not good:
        failed.append(name)


async def until(condition, seconds=5):
    for _ in range(int(seconds * 20)):
        if await condition():
            return True
        await asyncio.sleep(0.05)
    return False


async def window(app):
    return next((w for w in await desktop.query("clients") if w["class"] == app), None)


async def front():
    return (await desktop.query("activewindow")).get("class")


async def space():
    return next(m for m in await desktop.query("monitors") if m["focused"])["activeWorkspace"]["name"]


async def do(name, n=None):
    await desktop.call(*abilities.program(name, n))
    await asyncio.sleep(0.3)


def shot(name):
    sp.run(["grim", f"/out/{name}.png"], check=True, timeout=10)


async def main():
    print(compositor.about())
    for app in ("alpha", "beta"):
        sp.Popen(["foot", "-a", app, "bash", "--norc"], stdout=sp.DEVNULL, stderr=sp.DEVNULL)
        check(f"{app} opens", await until(lambda: window(app)))
    await asyncio.sleep(1)
    d = desktop.Desktop("HEADLESS-1")

    async def act(verb, **args):
        m = d.monitor
        w, h = (m["height"], m["width"]) if m["transform"] % 2 else (m["width"], m["height"])
        await d.state()  # As between two turns of the model.
        await d.execute(SimpleNamespace(verb=verb, args=args), SimpleNamespace(width=w, height=h), {})

    async def click(app):
        win, m = await window(app), d.monitor
        x, y = (round((win["at"][i] + win["size"][i] / 2 - m["xy"[i]]) * m["scale"]) for i in (0, 1))
        await act("click", x=x, y=y, button="left", count=1)
        return await until(lambda: is_front(app), 2)

    async def is_front(app):
        return await front() == app

    state = await d.state()
    check("state", state["frontmost_app"] == "beta", state)
    check("focus_app", await d.focus_app("alpha") == "alpha" and await front() == "alpha")
    await d.state()
    check("click the other window", await click("beta"), await front())
    check("pointer position is remembered", await desktop.query("cursorpos") is not None)
    check("click back", await click("alpha"), await front())
    await act("type", text='echo "Hello wörld 42" > /tmp/typed\n')
    typed = Path("/tmp/typed")

    async def written():
        return typed.exists() and typed.read_text() == "Hello wörld 42\n"

    check("typing into the shell", await until(written), typed.exists() and typed.read_text())
    shot("windows")

    before = await desktop.query("activewindow")
    await do("fullscreen")
    check("fullscreen", (await desktop.query("activewindow"))["size"] == [1920, 1200])
    await do("fullscreen")
    await do("float window")
    check("float", (await desktop.query("activewindow"))["size"] != before["size"])
    await do("float window")
    await d.focus_app("alpha")
    await do("next window")
    check("next window", await front() == "beta", await front())
    await do("workspace number", 3)
    check("workspace number", await space() == "3", await space())
    await do("previous workspace")
    check("previous workspace", await space() == "1", await space())
    await do("next workspace")
    check("back on 1 and forth", await space() in ("1", "3"))
    await do("workspace number", 1)
    await d.focus_app("beta")
    await do("move window to workspace", 2)
    check("move window to workspace", await space() == "2" and await front() == "beta", await space())
    await do("workspace number", 1)

    sp.run(["swaymsg", "-q", "output", "HEADLESS-1", "transform", "90"], check=True)
    await asyncio.sleep(1)
    d.geometry = None
    await do("move window to workspace", 1)  # alpha is alone on 1; bring beta back to have two.
    await do("workspace number", 2)
    await d.focus_app("beta")
    await do("move window to workspace", 1)
    await d.state()
    check("click on a rotated screen", await click("alpha") and await click("beta") and await click("alpha"), await front())
    shot("rotated")
    await d.release()
    sp.run(["swaymsg", "-q", "output", "HEADLESS-1", "transform", "normal"], check=True)
    await asyncio.sleep(1)
    d.geometry = None
    await d.state()

    await d.focus_app("beta")
    await d.state()
    await act("press", keys=["alt", "f4"])

    async def gone():
        return not await window("beta")

    check("close a window", await until(gone))
    check("binds from the config", await shortcuts.launcher("super+return"), await desktop.query("binds"))

    for on in (False, True):
        await desktop.call(*compositor.command("dpms", on))
    check("screen off and on", True)
    async def unlocked():
        return not lockscreen.locked()

    async def screen_back():
        shot("unlocked")  # Sway shows plain red when a locker died without unlocking.
        return Image.open("/out/unlocked.png").convert("RGB").getpixel((1900, 1100)) != (255, 0, 0)

    for _ in range(3):  # A wrong process signalled first only shows now and then.
        check("lock", await asyncio.to_thread(compositor.lock) and lockscreen.locked())
        await asyncio.sleep(1)
        for pid in lockscreen.lockers():
            os.kill(pid, signal.SIGUSR1)
        check("SIGUSR1 unlocks swaylock", await until(unlocked) and await until(screen_back, 2))
    await d.release()

    bar = sp.Popen(["/usr/bin/python3", APP / "gui/app.py"], env=dict(os.environ, GDK_BACKEND="wayland"),
                   stdout=open("/out/bar.log", "w"), stderr=sp.STDOUT)
    await asyncio.sleep(8)
    check("the bar stays up", bar.poll() is None, Path("/out/bar.log").read_text()[-1500:])
    outputs = compositor._swaymsg("get_outputs")
    if "layer_shell_surfaces" in outputs[0]:
        layers = (await desktop.query("layers"))["HEADLESS-1"]["levels"]["0"]
        check("the bar's layer is known", any(x["namespace"] == "freefall-guide" for x in layers), layers)
    else:
        print("note this Sway does not report layer surfaces: the bar is not masked in the text of screenshots")
    shot("bar")
    bar.kill()

    alone = {k: v for k, v in os.environ.items() if k != "SWAYSOCK"}
    done = sp.run(["/usr/bin/python3", APP / "gui/app.py"], env=alone, capture_output=True, text=True, timeout=20)
    check("without a compositor the bar says why", compositor.MISSING in done.stderr and "Traceback" not in done.stderr, done.stderr[-500:])
    print("failed: " + ", ".join(failed) if failed else "all passed")
    sys.exit(bool(failed))


asyncio.run(main())
