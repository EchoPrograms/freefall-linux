"""Mouse and keyboard of a person in the web app's computer mode, put into the desktop by freefall-wayland and wtype."""

import asyncio
import json
import os
import shutil
import time
from contextlib import suppress
from pathlib import Path

HELPERS = Path(__file__).resolve().parent.parent / "hypr"
BUTTONS = {"left": 272, "right": 273, "middle": 274}
# The browser's KeyboardEvent.code to the kernel's key codes.
KEYS = {
    "Escape": 1, "Minus": 12, "Equal": 13, "Backspace": 14, "Tab": 15, "BracketLeft": 26, "BracketRight": 27, "Enter": 28,
    "Semicolon": 39, "Quote": 40, "Backquote": 41, "Backslash": 43, "Comma": 51, "Period": 52, "Slash": 53, "NumpadMultiply": 55,
    "Space": 57, "F11": 87, "F12": 88, "NumpadSubtract": 74, "NumpadAdd": 78, "NumpadDecimal": 83, "IntlBackslash": 86,
    "NumpadEnter": 96, "NumpadDivide": 98, "PrintScreen": 99, "Home": 102, "ArrowUp": 103, "PageUp": 104, "ArrowLeft": 105,
    "ArrowRight": 106, "End": 107, "ArrowDown": 108, "PageDown": 109, "Insert": 110, "Delete": 111, "ContextMenu": 127,
}
KEYS |= {f"Digit{d}": 2 + i for i, d in enumerate("1234567890")} | {f"F{n}": 58 + n for n in range(1, 11)}
for first, row in ((16, "QWERTYUIOP"), (30, "ASDFGHJKL"), (44, "ZXCVBNM")):
    KEYS |= {f"Key{c}": first + i for i, c in enumerate(row)}
for first, row in ((71, "789"), (75, "456"), (79, "1230")):
    KEYS |= {f"Numpad{d}": first + i for i, d in enumerate(row)}
# Key code and the bit of the modifier.
MODIFIERS = {"ShiftLeft": (42, 1), "ShiftRight": (54, 1), "ControlLeft": (29, 4), "ControlRight": (97, 4),
             "AltLeft": (56, 8), "AltRight": (100, 8), "MetaLeft": (125, 64), "MetaRight": (126, 64)}
TRANSFORMS = ["Normal", "90", "180", "270", "Flipped", "Flipped90", "Flipped180", "Flipped270"]
LOCK = 2  # The bit of Caps Lock.


def program(name):
    if os.environ.get("FREEFALL_WINDOWS") == "1":
        return str(HELPERS.parent / "windows-bin" / name)
    return str(HELPERS / name) if (HELPERS / name).exists() else shutil.which(name) or name


def mark(seconds=0):
    """As in desktop.py: tells the OLED curtain that this input is not someone touching the laptop."""
    if runtime := os.environ.get("XDG_RUNTIME_DIR"):
        with suppress(OSError):
            path = Path(runtime) / "freefall-virtual-input"
            path.touch()
            os.utime(path, (time.time() + seconds,) * 2)


def between(value, low, high):
    return min(high, max(low, value)) if isinstance(value, (int, float)) and value == value else low


class Control:
    def __init__(self):
        self.dev = self.output = None
        self.keys, self.buttons, self.caps = {}, set(), 0  # What is held down.
        self.turn = asyncio.Lock()

    async def start(self, monitor):
        if self.dev and self.dev.returncode is None and self.output == monitor["name"]:
            return
        await self.stop()
        mark(2)
        self.dev = await asyncio.create_subprocess_exec(program("freefall-wayland"), "--output", monitor["name"], stdin=-1, stdout=-1, stderr=-3)
        self.output = monitor["name"]
        if await asyncio.wait_for(self.dev.stdout.readline(), 2) != b"ready\n":
            raise OSError("no virtual input")

    async def send(self, op, **fields):
        if os.environ.get("FREEFALL_WINDOWS") == "1" and op == "modifiers":
            fields["browser"] = True
        mark()
        self.dev.stdin.write(json.dumps(dict(op=op, **fields)).encode() + b"\n")
        await self.dev.stdin.drain()
        if await asyncio.wait_for(self.dev.stdout.readline(), 2) != b"ok\n":
            raise OSError("input refused")

    def mods(self):
        bits = self.caps
        for name in self.keys:
            bits |= MODIFIERS.get(name, (0, 0))[1]
        return bits

    async def handle(self, event, monitor):
        """One event of the browser on that monitor. Raises OSError, TimeoutError or ValueError when it cannot be done."""
        async with self.turn:
            try:
                await self.apply(event, monitor)
            except (OSError, TimeoutError, ValueError):
                await self.stop()  # It starts anew with the next event.
                raise

    async def apply(self, event, monitor):
        kind = event.get("kind")
        if kind == "release":
            return await self.release()
        if kind == "text":
            if isinstance(event.get("text"), str):
                await type_text(event["text"][:4000])
            return
        await self.start(monitor)
        if kind in ("move", "button", "scroll") and "x" in event and "y" in event:
            width, height = monitor["width"], monitor["height"]
            if monitor["transform"] % 2:
                width, height = height, width
            await self.send("move", x=round(between(event["x"], 0, 1) * (width - 1)), y=round(between(event["y"], 0, 1) * (height - 1)),
                            width=width, height=height, transform=TRANSFORMS[monitor["transform"]])
        down = event.get("down") is True
        if kind == "button" and event.get("button") in BUTTONS:
            name = event["button"]
            if down != (name in self.buttons):
                (self.buttons.add if down else self.buttons.discard)(name)
                await self.send("button", code=BUTTONS[name], down=down)
        elif kind == "scroll":
            dx, dy = (round(between(event.get(k, 0), -20, 20)) for k in ("dx", "dy"))
            if dx or dy:
                await self.send("scroll", dx=dx, dy=dy)
        elif kind == "key":
            await self.key(event.get("key"), down)

    async def key(self, name, down):
        if name == "CapsLock":
            if down:
                self.caps ^= LOCK
                await self.send("modifiers", mods=self.mods())
            return
        code = MODIFIERS[name][0] if name in MODIFIERS else KEYS.get(name)
        if code is None or down == (name in self.keys):  # Programs repeat a held key themselves.
            return
        if down:
            self.keys[name] = code
        else:
            del self.keys[name]
        await self.send("key", code=code, down=down)
        if name in MODIFIERS:
            await self.send("modifiers", mods=self.mods())

    async def release(self):
        """Nothing stays held when the browser goes away."""
        if not self.dev or self.dev.returncode is not None:
            self.keys, self.buttons, self.caps = {}, set(), 0
            return
        for name in list(self.keys):
            await self.key(name, False)
        for name in list(self.buttons):
            self.buttons.discard(name)
            await self.send("button", code=BUTTONS[name], down=False)
        if self.caps:
            self.caps = 0
            await self.send("modifiers", mods=0)

    async def stop(self):
        with suppress(OSError, TimeoutError):
            await self.release()
        dev, self.dev = self.dev, None
        self.keys, self.buttons, self.caps = {}, set(), 0
        if dev and dev.returncode is None:
            mark(2)  # That its devices go away counts as input too.
            dev.stdin.close()
            try:
                await asyncio.wait_for(dev.wait(), 1)
            except TimeoutError:
                dev.kill()
                await dev.wait()

    async def close(self):
        async with self.turn:
            await self.stop()


async def type_text(text):
    """Any character, whatever the keyboard. On stdin, as others can read the arguments of a program."""
    text = "".join(c for c in text if c in "\n\t" or c.isprintable())
    if not text:
        return
    mark(2)
    process = await asyncio.create_subprocess_exec(program("wtype"), "-", stdin=-1, stdout=-3, stderr=-3)
    try:
        await asyncio.wait_for(process.communicate(text.encode()), 30)
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    if process.returncode:
        raise OSError("typing failed")
