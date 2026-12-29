"""A failed step in Drive: retried only if nothing was sent. No model, no real input.

Run: ../squashfs-root/python/bin/python3 -I test_recovery.py
"""

import asyncio
import io
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import desktop
import native
from freefall.providers.base import StreamTiming
from freefall.types import Frame
from PIL import Image, ImageDraw

jpeg = io.BytesIO()
Image.new("RGB", (1280, 800), "white").save(jpeg, "JPEG")


class Desktop(native.Desktop):
    error = ""

    def __init__(self, output):
        self.output, self.focus = output, {"class": "firefox", "title": ""}
        self.access = desktop.Access()
        self.access.off = True
        self.apps = {"fit": True, "apps": ["Vim", "Neovim"]}
        self.acted, self.before, self.title = 0, None, None
        self.monitor = dict(width=1280, height=800, scale=1, transform=0, x=0, y=0)

    async def state(self):
        return dict(frontmost_app="firefox", frontmost_bundle="firefox", held=[])

    async def release(self):
        pass

    async def reacted(self):
        pass

    async def text(self):
        return dict(text="It says 7", before=0, after=0)

    async def execute(self, cmd, frame, item, typing=False):
        ran.append(item["line"])
        if len(ran) == 1 and self.error:
            raise ValueError(self.error)
        return {"open": "url"}


class Screen:
    local = False

    def sample(self, output):
        pass

    clear = lambda self: None

    async def current(self, output):
        return Frame(jpeg.getvalue(), 1280, 800, time.monotonic())


class Planner:
    name = "claude-cli:test"
    supports_images = True
    timing = StreamTiming()

    async def stream(self, messages, **_):
        prompts.append(messages[-1].content)
        if "dropped line" in messages[-1].content:
            yield ['press f5\ngio trash x\ndone "ok"\n', 'done "ok"\n'][min(len(prompts), 2) - 1]
            return
        if "ignored shortcut" in messages[-1].content:
            yield ['press ctrl+shift+q\ndone "Closed it"\n', 'done "It is still open"\n'][min(len(prompts), 2) - 1]
            return
        if "look first" in messages[-1].content:
            yield ['inspect 0 0 900 700\ndone "I will read it"\n', 'done "It says 7"\n'][min(len(prompts), 2) - 1]
            return
        plan = ['open "zorblax"\n', 'open "https://example.com"\ndone "ok"\n', 'done "ok"\n']
        yield plan[min(len(prompts), 3) - 1]


async def cursor(what):
    return [] if what == "clients" else dict(x=9, y=9)


native.Desktop, native.query = Desktop, cursor


async def attempt(error, question="show me the zorblax"):
    ran.clear(), prompts.clear()
    Desktop.error = error
    events = []
    c = native.Connection(Screen(), Planner(), lambda **k: events.append(k))
    request = dict(id=1, mode="drive", drive_consent=True, output="x", history=[])
    await asyncio.wait_for(c.run(dict(request, question=question)), 12)
    await c.close()
    return events[-1]


ran, prompts = [], []


def patch(text, ink="black", paper="white", quality=80):
    im = Image.new("RGB", (100, 60), paper)
    ImageDraw.Draw(im).text((40, 24), text, ink)
    out = io.BytesIO()
    im.save(out, "JPEG", quality=quality)
    return Frame(t=0, seq=1, width=100, height=60, jpeg=out.getvalue())


def moved(a, b, line="click 50 30"):
    return native.stale(native.agents.parse_line(line, width=100, height=60), a, b, 9)


def stale():
    save = patch("Save")
    assert not moved(save, patch("Save", quality=60)), "JPEG noise"
    assert not moved(save, patch("Save", "white", "navy")), "selected"
    assert moved(save, patch("Quit")), "another button"
    assert moved(save, patch("")), "gone"
    assert moved(patch(""), save), "something came up under it"
    assert not moved(save, patch(""), "scroll 50 30 0 300"), "scroll"


async def main():
    stale()
    end = await attempt("open_not_found")
    assert ran == ['open "zorblax"', 'open "https://example.com"'], ran
    assert "Work out what was meant" in prompts[1]
    assert "open one of them: Vim, Neovim" in prompts[1], prompts[1]
    assert not end.get("failure") and not end["written"], end

    # Input may have gone out: stop, and say so on screen.
    end = await attempt("Wayland rejected input")
    assert len(ran) == 1 and end["failure"] and end["written"], (ran, end)

    # A line that is no command did nothing, so "done" after it is not true.
    await attempt("", "a dropped line")
    assert len(prompts) > 1 and "did nothing: gio trash x" in prompts[1], prompts

    # The shortcut went out but the same window is still in front: not closed.
    await attempt("", "close it, ignored shortcut")
    assert len(prompts) > 1 and "changed nothing on screen" in prompts[1], prompts

    # Asked for a closer look and called it finished without having seen it.
    end = await attempt("", "look first")
    assert len(prompts) == 2 and "have not seen the result" in prompts[1], prompts
    assert end["answer"] == "It says 7", end
    print("ok")


asyncio.run(main())
