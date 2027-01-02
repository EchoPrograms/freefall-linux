"""Desktop execution backend for Freefall's approved wire commands."""

import asyncio
import base64
import json
import re
import shutil
import time
from contextlib import suppress
from itertools import groupby
from pathlib import Path

from freefall.open_links import link_error
from freefall.instant import NOTCH_PX

import compositor
from compositor import query

HERE = Path(__file__).resolve().parent
HELPERS = HERE.parent / "hypr"


def helper(name):
    """The one that came with Freefall, else the distribution's."""
    if compositor.kind() == "windows":
        return str(HERE.parent / "windows-bin" / name)
    return str(HELPERS / name) if (HELPERS / name).exists() else shutil.which(name) or name
BUTTONS = {"left": 272, "right": 273, "middle": 274}
MODS = {"shift": 1, "control": 4, "option": 8, "cmd": 64}
KEYS = {
    "escape": 1,
    "delete": 14,
    "tab": 15,
    "return": 28,
    "space": 57,
    "capslock": 58,
    "home": 102,
    "up": 103,
    "pageup": 104,
    "left": 105,
    "right": 106,
    "end": 107,
    "down": 108,
    "pagedown": 109,
    "forwarddelete": 111,
    "mute": 113,
    "volumedown": 114,
    "volumeup": 115,
    "f11": 87,
    "f12": 88,
    "+": 13,
    "\\": 43,
}
for first, row in (
    (2, "1234567890-="),
    (16, "qwertyuiop[]"),
    (30, "asdfghjkl;'\u0060"),
    (44, "zxcvbnm,./"),
):
    KEYS.update({c: first + i for i, c in enumerate(row)})
# The character keys of a US keyboard, which the helper has whatever the user's layout is: code and modifiers.
TYPED = {c: (code, 0) for c, code in KEYS.items() if len(c) == 1 and c != "+"} | {
    " ": (57, 0), "\n": (28, 0), "\t": (15, 0),
    **{chr(ord(c) - 32): (KEYS[c], 1) for c in "abcdefghijklmnopqrstuvwxyz"},
    **{up: (KEYS[c], 1) for c, up in zip("1234567890-=[]\\;'`,./", '!@#$%^&*()_+{}|:"~<>?')},
}
KEYS.update({f"f{i}": 58 + i for i in range(1, 11)})
# These work inside the field that has the focus and never open another.
EDITS = {"control", "shift", "delete", "forwarddelete", "home", "end", "left", "right", "up", "down", *"acvxyz"}
TERMINALS = re.compile(r"kitty|foot|alacritty|ghostty|wezterm|konsole|term", re.I)  # They paste with Shift as well.
TRANSFORMS = [
    "Normal",
    "90",
    "180",
    "270",
    "Flipped",
    "Flipped90",
    "Flipped180",
    "Flipped270",
]


async def call(*args, data=None, timeout=3):
    p = await asyncio.create_subprocess_exec(
        *args,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        out, _ = await asyncio.wait_for(p.communicate(data), timeout)
        if p.returncode:
            raise RuntimeError(f"{Path(args[0]).name} failed")
        return out
    finally:
        if p.returncode is None:
            with suppress(ProcessLookupError):
                p.kill()
            await p.wait()


def simple(name):
    return re.sub("[^a-z0-9]", "", name.lower().split(".")[-1])


def running(pid):
    """Whether a program runs in this terminal, so typed text would not reach a prompt."""

    def children(p):
        with suppress(OSError):
            return Path(f"/proc/{p}/task/{p}/children").read_text().split()
        return []

    return any(children(c) for c in children(pid))


class Access:
    """What accessibility says about the screen. None when it cannot tell."""

    def __init__(self):
        self.proc = None
        self.off = False
        self.serial = 0
        self.lock = asyncio.Lock()

    async def ask(self, op, wait=0.3, **fields):
        if compositor.kind() == "windows":
            from winbridge import request
            try:
                return await asyncio.wait_for(asyncio.to_thread(request, "access", fields=dict(op=op, **fields)), wait)
            except (OSError, ValueError):
                return {}
        async with self.lock:
            if self.off:
                return {}
            try:
                async with asyncio.timeout(wait if self.proc else 3):
                    if not self.proc:
                        self.proc = await asyncio.create_subprocess_exec(
                            "/usr/bin/python3",
                            HERE / "access.py",
                            stdin=asyncio.subprocess.PIPE,
                            stdout=asyncio.subprocess.PIPE,
                            stderr=asyncio.subprocess.DEVNULL,
                            limit=1 << 22,
                        )
                        hello = await self.proc.stdout.readline()
                        self.off = not (hello and json.loads(hello).get("ready"))
                        if self.off:
                            return {}
                    self.serial += 1
                    out = json.dumps(dict(id=self.serial, op=op, **fields))
                    self.proc.stdin.write(out.encode() + b"\n")
                    await self.proc.stdin.drain()
                    while line := await self.proc.stdout.readline():
                        # A reply that came too late for an earlier question is skipped.
                        if (d := json.loads(line)).get("id") == self.serial:
                            return d
            except (TimeoutError, OSError, ValueError):
                return {}
            self.proc = None  # It died. The next question starts it again.
            return {}

    async def close(self):
        p, self.proc = self.proc, None
        if p and p.returncode is None:
            with suppress(ProcessLookupError):
                p.kill()
            await p.wait()


def mark_virtual_input(seconds=0):
    # Tell the OLED curtain that this input came from Freefall, and how long it goes on.
    import os
    if runtime := os.environ.get("XDG_RUNTIME_DIR"):
        with suppress(OSError):
            mark = Path(runtime) / "freefall-virtual-input"
            mark.touch()
            os.utime(mark, (time.time() + seconds,) * 2)


class Desktop:
    def __init__(self, output):
        self.access = Access()
        self.output = output
        self.dev = None
        self.held = set()
        self.focus = {}
        self.title = None  # Of the window in front before this turn acted.
        self.acted = 0  # When the last input went out.
        self.before = None  # Windows that were there when the task began.
        self.apps = None  # What the last failed open could have meant.
        self.moving = None  # When and where a key or click may have moved the focus.
        self.monitor = None
        self.geometry = None

    async def state(self):
        if not compositor.kind():
            raise RuntimeError(compositor.MISSING)
        monitors, win = await asyncio.gather(query("monitors"), query("activewindow"))
        m = next((x for x in monitors if x["name"] == self.output), None)
        if not m or not m.get("focused"):
            raise RuntimeError("Selected monitor is no longer focused")
        geometry = tuple(
            m[k] for k in ("name", "width", "height", "scale", "transform", "x", "y")
        )
        if self.geometry and geometry != self.geometry:
            raise RuntimeError("Display geometry changed. Reopen Freefall.")
        self.geometry = geometry
        self.monitor = m
        self.focus = win
        return {
            "frontmost_app": win.get("class", ""),
            "frontmost_bundle": win.get("class", ""),
            "held": sorted(self.held),
        }

    async def cursor(self, w, h):
        m = self.monitor
        pos = await query("cursorpos")
        if not pos:
            return None
        a, b = m["width"], m["height"]
        if m["transform"] % 2:
            a, b = b, a
        return {
            "x": round((pos["x"] - m["x"]) * m["scale"] * w / a),
            "y": round((pos["y"] - m["y"]) * m["scale"] * h / b),
            "width": w,
            "height": h,
            "display": 0,
        }

    async def send(self, op, **fields):
        if compositor.kind() == "windows" and (op == "press" or op == "key" and fields.get("down")):
            fields["address"] = self.focus.get("address")
        if not self.dev:
            self.dev = await asyncio.create_subprocess_exec(
                helper("freefall-wayland"),
                "--output",
                self.output,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            if await asyncio.wait_for(self.dev.stdout.readline(), 2) != b"ready\n":
                raise RuntimeError("Wayland virtual input unavailable")
        mark_virtual_input()
        self.dev.stdin.write(json.dumps(dict(op=op, **fields)).encode() + b"\n")
        await self.dev.stdin.drain()
        if await asyncio.wait_for(self.dev.stdout.readline(), 2) != b"ok\n":
            raise RuntimeError("Wayland rejected input")

    async def release(self):
        p, self.dev = self.dev, None
        self.held.clear()
        if p and p.returncode is None:
            mark_virtual_input(2)  # That its devices go away counts as input too.
            p.stdin.close()
            try:
                await asyncio.wait_for(p.wait(), 1)
            except TimeoutError:
                p.kill()
                await p.wait()
            mark_virtual_input()

    @staticmethod
    async def can_open(name):
        if compositor.kind() == "windows":
            from winbridge import request
            return bool(await asyncio.to_thread(request, "check", name=name))
        out = await call(
            "/usr/bin/python3",
            HERE / "launch_app.py",
            "--check",
            data=name.encode(),
        )
        return bool(json.loads(out))

    async def element(self, x, y, w, h):
        """The control under a screenshot pixel, or None."""
        m = self.monitor
        if not m:
            return None
        a, b = m["width"], m["height"]
        if m["transform"] % 2:
            a, b = b, a
        px = m["x"] + x * a / w / m["scale"]
        py = m["y"] + y * b / h / m["scale"]
        # The focused window first: it is on top of tiled ones.
        for win in [self.focus, *await query("clients")]:
            at, size = win.get("at"), win.get("size")
            if (
                at
                and win.get("mapped", True)
                and win.get("workspace", {}).get("id") == m["activeWorkspace"]["id"]
                and at[0] <= px < at[0] + size[0]
                and at[1] <= py < at[1] + size[1]
            ):
                d = await self.access.ask(
                    "at", address=win.get("address"), pid=win["pid"], title=win["title"], x=round(px - at[0]), y=round(py - at[1])
                )
                return d.get("el")
        return None

    async def focused(self):
        """The control that keys go to, or None."""
        win = self.focus
        if not win.get("pid"):
            return None
        return (await self.access.ask("focus", pid=win["pid"], title=win["title"])).get("el")

    async def text(self):
        """The text of the window in front, with what is scrolled out of view."""
        win = self.focus
        if not win.get("pid"):
            return {}
        return await self.access.ask("text", 2.5, pid=win["pid"], title=win["title"], max=30000)

    async def focus_app(self, *names, idle=False):
        """Focus this display's most recent window of an app, if it has one."""
        names = [simple(n.removesuffix(".desktop")) for n in names]
        matches = [
            w
            for w in await query("clients")
            if w.get("mapped")
            and simple(w.get("class", "")) in names
            and w.get("monitor") == self.monitor["id"]
            and not (idle and running(w["pid"]))
        ]
        if not matches:
            return None
        match = min(matches, key=lambda w: w.get("focusHistoryID", 10000))
        address = match["address"]
        await call(*compositor.command("focus", address))
        await asyncio.sleep(0.08)
        if (await query("activewindow")).get("address") == address:
            return match["class"]
        return None

    async def open(self, name, typing=False):
        """typing: the model goes on in it, so never in a terminal that is busy."""
        self.apps = None
        if link_error(name):
            raise ValueError("Invalid link")
        if compositor.kind() == "windows":
            from winbridge import request
            names = await asyncio.to_thread(request, "check", name=name)
            if isinstance(names, list) and not typing:  # To type, a new window: what runs in a terminal cannot be seen from here.
                with suppress(RuntimeError):
                    if found := await self.focus_app(name, *names):
                        return {"open": "app", "opened_app": found}
            before = self.focus
            result = await asyncio.to_thread(request, "open", name=name)
            if not result["open"]:
                self.apps = result
                raise ValueError("open_not_found")
            for _ in range(50):
                await asyncio.sleep(.1)
                current = await query("activewindow")
                if current.get("address") and (current["address"] != before.get("address")
                                               # A link opens in the browser that may be in front already.
                                               or result["open"] == "url" and current["title"] != before.get("title")):
                    break
            else:
                if typing:
                    raise RuntimeError("stale_target")
            return result
        alias, terminal = name, False
        if re.fullmatch(r"[\w +'-]{1,60}", name):
            result = await call(
                "/usr/bin/python3",
                HERE / "launch_app.py",
                "--lookup",
                data=name.encode(),
            )
            alias, terminal = json.loads(result) or (name, False)
        if ":" not in name and "." not in name:
            if found := await self.focus_app(name, alias, idle=typing and terminal):
                return {"open": "app", "opened_app": found}
        before = {w["title"] for w in await query("clients")}
        front = await query("activewindow")
        out = await call(
            "/usr/bin/python3", HERE / "launch_app.py", data=name.encode(), timeout=10
        )
        obs = json.loads(out)
        if not obs or not obs["open"]:
            self.apps = obs
            raise ValueError("open_not_found")
        if obs["open"] == "url":
            # Hyprland leaves the browser in the background when it gets a link.
            for _ in range(25):
                if found := await self.focus_app(*obs["browser"]):
                    obs["opened_app"] = found
                    break
                await asyncio.sleep(0.1)
            # The title changes when the page has answered. Looking sooner
            # shows a blank tab and costs a whole model turn to wait.
            for _ in range(25):
                title = (await query("activewindow")).get("title", "")
                if title not in before and re.search(r" [—-] ", title):
                    await asyncio.sleep(0.25)
                    break
                await asyncio.sleep(0.1)
        if obs["open"] in ("app", "folder"):
            for i in range(100):
                await asyncio.sleep(0.08)
                w = await query("activewindow")
                if not w.get("title"):
                    continue  # A splash screen: the app is still starting.
                # A running app may show it in the window that is in front already.
                if w.get("address") and (
                    (w["address"], w["title"]) != (front.get("address"), front.get("title"))
                    or (i > 10 and w["title"] in before)
                ):
                    # The window that came up is what opened: "files" is nemo.
                    obs["opened_app"] = w["class"]
                    break
        return obs

    async def reacted(self):
        """Give the last input time to show."""
        await asyncio.sleep(max(0, self.acted + 0.35 - time.monotonic()))

    def at_prompt(self):
        """The window in front is a terminal whose shell waits for a command."""
        if compositor.kind() == "windows":
            return False  # A Windows PID must never be looked up in the WSL process table.
        pid = self.focus.get("pid")
        if not pid or running(pid):
            return False
        shells = {Path(s).name for s in Path("/etc/shells").read_text().split() if s.startswith("/")}
        with suppress(OSError):
            kids = Path(f"/proc/{pid}/task/{pid}/children").read_text().split()
            return any(Path(f"/proc/{k}/comm").read_text().strip() in shells for k in kids)
        return False

    async def place(self):
        """Where keys go: the window in front and the control in it."""
        el = await self.focused() or {}
        return self.focus.get("address"), el.get("role"), el.get("title")

    async def arrive(self):
        """Let the last key or click open its dialog or field, or typing goes to the old one."""
        if self.moving:
            since, place, wait = self.moving
            self.moving = None
            while time.monotonic() - since < wait and await self.place() == place:
                await asyncio.sleep(0.03)
                await self.state()

    async def write(self, text):
        """Type text. wtype numbers its keys by first use, so characters come from the codes of Escape, Backspace and so on,
        and Chromium then drops some, like every space of live dictation. So what a US keyboard has comes from its real keys."""
        if compositor.kind() == "windows":
            from winbridge import request
            return await asyncio.to_thread(request, "text", text=text, address=self.focus.get("address"))
        for plain, part in ((k, "".join(g)) for k, g in groupby(text, TYPED.__contains__)):
            if plain:
                for c in part:
                    code, mods = TYPED[c]
                    await self.send("press", code=code, mods=mods)
            else:
                # A key without a use takes Escape's code.
                # shortcut: Chromium takes no emoji from a key. Paste them if that is ever needed.
                mark_virtual_input(25)
                try:
                    await call(helper("wtype"), "-k", "XF86Launch9", "-", data=part.encode(), timeout=25)
                finally:
                    mark_virtual_input()

    async def rewrite(self, window, old, new):
        """Change text that was typed into a field, from its end. shortcut: it does not see what the user types there themselves."""
        await self.state()
        if window and self.focus.get("address") != window:
            await call(*compositor.command("focus", window))
            await asyncio.sleep(0.08)
            await self.state()
            if self.focus.get("address") != window:
                raise RuntimeError("stale_target")
        same = 0
        while same < min(len(old), len(new)) and old[same] == new[same]:
            same += 1
        for _ in old[same:]:
            await self.send("press", code=KEYS["delete"], mods=0)
        for i, part in enumerate(new[same:].split("\n")):
            if i:
                await self.send("press", code=KEYS["return"], mods=MODS["shift"])  # Return alone would send it.
            if part:
                await self.write(part)

    async def execute(self, cmd, frame, item, typing=False):
        v, a = cmd.verb, cmd.args
        before = self.focus
        await self.state()
        if v == "type":
            await self.arrive()
        elif v in ("click", "double"):
            self.moving = time.monotonic(), await self.place(), 0.3
        elif v == "press" and not EDITS.issuperset(a["keys"]):
            self.moving = time.monotonic(), await self.place(), 0.6
        if v == "open":
            obs = await self.open(a["text"], typing)
            await self.state()  # Keys in the same turn belong to the new window.
            return obs
        if v == "copy":
            await call(
                "wl-copy",
                "--type",
                "image/png",
                data=base64.b64decode(item["image"]["png"]),
            )
            return {}
        if v in ("type", "press", "hold") and (
            not self.focus.get("address")
            # A dialog of the same app is where the keys belong.
            or self.focus.get("pid") != before.get("pid")
        ):
            raise RuntimeError("stale_target")
        if v == "type":
            if self.held:
                raise RuntimeError("Release held input before typing")
            if "paste" in a:
                await call("wl-copy", "--type", "text/plain;charset=utf-8", data=a["paste"].encode())
                terminal = TERMINALS.search(self.focus.get("class", ""))
                await self.send("press", code=KEYS["v"], mods=MODS["control"] | (MODS["shift"] if terminal else 0))
                return {}
            await self.write(a["text"])
            return {}
        if v == "press" and sorted(a["keys"]) in (["alt", "f4"], ["f4", "option"]):
            # Apps leave this one to the compositor. They still ask about unsaved work.
            await call(*compositor.command("close"))
            return {}
        if v == "press":
            mods = 0
            normal = []
            for key in a["keys"]:
                k = (
                    key.removeprefix("right")
                    if key.startswith("right") and key != "right"
                    else key
                )
                if k in MODS:
                    mods |= MODS[k]
                elif k in KEYS:
                    normal.append(k)
                else:
                    raise ValueError("Unsupported key")
            if len(normal) != 1:
                raise ValueError("Expected one nonmodifier key")
            if mods & 64 and normal[0] == "escape":
                raise ValueError("Reserved Freefall stop key")
            await self.send("press", code=KEYS[normal[0]], mods=mods)
            return {}
        if v in ("hold", "release"):
            down = v == "hold"
            key = a["key"]
            if key == "all":
                await self.release()
                return {}
            if key == "mouse":
                key = "mouse_" + a["button"]
                await self.send("button", code=BUTTONS[a["button"]], down=down)
            elif key in MODS:
                held = self.held | {key} if down else self.held - {key}
                await self.send("modifiers", mods=sum(MODS.get(k, 0) for k in held))
            else:
                await self.send("key", code=KEYS[key], down=down)
            (self.held.add if down else self.held.discard)(key)
            return {}

        async def move(x, y):
            await self.send(
                "move",
                x=x,
                y=y,
                width=frame.width,
                height=frame.height,
                transform=TRANSFORMS[self.monitor["transform"]],
            )
            m = self.monitor
            a, b = (m["height"], m["width"]) if m["transform"] % 2 else (m["width"], m["height"])
            compositor.moved = {"x": m["x"] + x * a / frame.width / m["scale"], "y": m["y"] + y * b / frame.height / m["scale"]}

        if v == "drag":
            x, y = a["x1"], a["y1"]
            await move(x, y)
            await self.send("button", code=272, down=True)
            try:
                for i in range(1, 17):
                    await asyncio.sleep(0.012)
                    await move(
                        round(x + (a["x2"] - x) * i / 16),
                        round(y + (a["y2"] - y) * i / 16),
                    )
            finally:
                await self.send("button", code=272, down=False)
        elif v in ("move", "click", "double", "scroll"):
            await move(a["x"], a["y"])
            if v == "scroll":

                def ticks(n):
                    return round(n / NOTCH_PX) or (1 if n > 0 else -1 if n else 0)

                await self.send("scroll", dx=ticks(a["dx"]), dy=ticks(a["dy"]))
            if v in ("click", "double"):
                code = BUTTONS[a.get("button", "left")]
                for _ in range(a.get("count", 2)):
                    await self.send("button", code=code, down=True)
                    await self.send("button", code=code, down=False)
                    await asyncio.sleep(0.05)
        else:
            raise ValueError("Unsupported input: " + v)
        return {}
