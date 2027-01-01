"""A task goes on after a light is switched, a failure, a no or a stop. No model, no real input, nothing reaches Alexa.

Run: ../squashfs-root/python/bin/python3 -I test_continue.py
"""

import asyncio
import io
import sys
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import desktop
import guide
import native
from ahead import errand, resumes
from freefall.providers.base import StreamTiming
from freefall.types import Frame
from PIL import Image

jpeg = io.BytesIO()
Image.new("RGB", (1280, 800), "white").save(jpeg, "JPEG")
ran, prompts, said, called, events = [], [], [], [], []
fail = set()
plan = iter(())
gate = asyncio.Event()


class Desktop(native.Desktop):
    def __init__(self, output):
        self.output, self.focus = output, {"class": "firefox", "title": ""}
        self.access = desktop.Access()
        self.access.off = True
        self.apps = None
        self.acted, self.before, self.title = 0, None, None
        self.monitor = dict(width=1280, height=800, scale=1, transform=0, x=0, y=0)

    async def state(self):
        return dict(frontmost_app="firefox", frontmost_bundle="firefox", held=[])

    async def release(self):
        pass

    async def reacted(self):
        pass

    async def execute(self, cmd, frame, item, typing=False):
        ran.append(item["line"])
        if item["line"] in fail:
            raise ValueError("Wayland rejected input")
        return {"open": "url"}


class Screen:
    local = False
    sample = lambda self, output: None
    clear = lambda self: None

    async def current(self, output):
        return Frame(jpeg.getvalue(), 1280, 800, time.monotonic())


class Planner:
    name = "claude-cli:test"
    supports_images = True
    timing = StreamTiming()

    async def stream(self, messages, **_):
        if "Ask ONE short" in messages[0].content:
            yield "say nothing"
            return
        prompts.append(messages[-1].content)
        reply = next(plan)
        if reply == "wait":
            await gate.wait()
            reply = next(plan)
        yield reply


class House:
    error = ""
    known = ()

    async def say(self, text):
        said.append(text)
        if self.error:
            raise RuntimeError(self.error)


class Abilities:
    picks = {"turn off the lamp": (native.abilities.LIGHTS, "turn off the lamp"), "turn the volume up": ("volume up", ["wpctl", "up"]),
             "turn on light mode": None}

    async def take(self, text, app=""):
        return self.picks.get(text)


async def query(what):
    return [] if what == "clients" else dict(x=9, y=9)


async def call(*args):
    called.append(args)


async def translate(text):
    return text, ""


native.Desktop, native.query, desktop.call = Desktop, query, call
native.memory.told = lambda: ""
native.notepad.told = lambda shown: ""
guide.emit = lambda **k: events.append(k)


def worker():
    s = guide.Session(False)
    s.provider = Planner()
    s.native = c = native.Connection(Screen(), s.provider, guide.emit)
    c.shortcuts = SimpleNamespace(translate=translate)
    c.abilities, c.alexa = s.abilities, s.alexa = Abilities(), House()
    return s


def begin(s, question, *replies, **extra):
    global plan
    plan = iter(replies)
    for kept in (ran, prompts, said, called, events):
        kept.clear()
    gate.clear()
    s.job = asyncio.create_task(s.drive(dict(id=1, mode="drive", drive_consent=True, output="x", history=[], question=question, **extra)))


async def run(s, question, *replies, **extra):
    begin(s, question, *replies, **extra)
    await asyncio.wait_for(s.job, 15)
    return next(e for e in events if e.get("done"))


async def until(test):
    async with asyncio.timeout(8):
        while not test():
            await asyncio.sleep(0.02)


def steer(s, text, op="steer"):
    return dict(op=op, id=1, question=text, now=True, confirm_id="c")


def words():
    for text in ("Turn off the lamp.", "and turn the volume up", "Freefall, could you switch the lights on?", "make it louder"):
        assert errand(text), text
    for text in ("Then turn off the lamp", "Turn off the lights when it's done", "Actually make it green", "Click the blue one",
                 "Turn off the lamp and open Firefox", "Don't play music"):
        assert not errand(text), text
    for text in ("Continue.", "Yes, go on", "Please try again", "okay keep going", "Finish that", "Pick up where you left off", "Go on with the task"):
        assert resumes(text), text
    for text in ("Yes", "Go on YouTube", "Continue to the checkout", "Try the other one", "Resume the music"):
        assert not resumes(text), text


async def light(s):
    """The task does not notice, and nothing of it is planned again."""
    begin(s, "show me the two pages", 'open "one"\n', "wait", 'open "skipped: they interrupted"\n', 'open "two"\ndone "ok"\n', 'done "ok"\n')
    await until(lambda: len(prompts) == 2)
    await s.steer(steer(s, "Turn off the lamp"))
    await s.steer(steer(s, "And turn the volume up."))
    assert said == ["turn off the lamp"] and called == [("wpctl", "up")], (said, called)
    assert [e["name"] for e in events if "beside" in e] == ["house lights", "volume up"] and not any(e.get("unheard") for e in events)
    assert s.native.words == "show me the two pages" and not s.native.steered
    await s.steer(steer(s, "turn on light mode"))  # No light in the house: for the task.
    assert len(s.native.steered) == 1
    gate.set()
    await asyncio.wait_for(s.job, 10)
    assert ran == ['open "one"', 'open "two"'], ran
    assert events[-1]["done"] and not events[-1].get("failure") and not s.native.left, events[-1]

    s.alexa.error = "Alexa did not answer."
    begin(s, "show me a page", "wait", 'open "one"\ndone "ok"\n', 'done "ok"\n')
    await until(lambda: prompts)
    await s.steer(steer(s, "Turn off the lamp"))
    assert events[-1]["failed"] == s.alexa.error and not s.job.done()
    s.alexa.error = ""
    gate.set()
    await s.job

    # Words of a message are no order, whatever they say.
    begin(s, "Write Maya a message", "wait", 'done "ok"\n', 'done "ok"\n', 'done "ok"\n')
    await until(lambda: prompts)
    await s.steer(steer(s, "Turn off the lamp"))
    assert not said and s.native.steered
    gate.set()
    await s.job


async def errand_by_model(s):
    """A house order that only the model understands does not end the task."""
    for ending in ('done "ok"\n', 'answer "It is off."\n'):
        begin(s, "show me the two pages", 'open "one"\n', "wait", 'open "late"\n', 'alexa "turn off the hall fan"\n' + ending, 'open "two"\ndone "ok"\n', 'done "ok"\n')
        await until(lambda: len(prompts) == 2)
        await s.steer(dict(steer(s, "It is windy in the hall, fan off"), now=False))
        gate.set()
        await asyncio.wait_for(s.job, 15)
        assert ran == ['open "one"', 'open "late"', 'open "two"'] and said == ["turn off the hall fan"], (ending, ran, said)


async def failure(s):
    fail.add('open "two"')
    end = await run(s, "show me all three pages", 'open "one"\n', 'open "two"\n')
    assert end["failure"] and s.native.left["did"][0] == 'open "one"' and "failed" in s.native.left["did"][1], (end, s.native.left)
    fail.clear()
    # Something else in between leaves it alone.
    await run(s, "turn off the lamp")
    assert said and not prompts and s.native.left
    await run(s, "what is on this page", 'answer "Otters."\ndone "ok"\n')
    assert "show me all three pages" in prompts[0] and "your first line is resume" in prompts[0].replace("\n", " ") and s.native.left
    await run(s, 'Event, not the user: your background agent "X" is done.', 'done "ok"\n', event=True)
    assert "Not finished: " not in prompts[0] and s.native.left
    # The model takes it up.
    await run(s, "I have closed the dialog", 'resume\nopen "two"\n', 'open "three"\ndone "ok"\n', 'done "ok"\n')
    assert ran == ['open "two"', 'open "three"'] and not s.native.left and "show me all three pages" in s.native.words, (ran, s.native.left)
    assert "I have closed the dialog" in prompts[1] and "show me all three pages" in prompts[1]


async def stopped(s):
    begin(s, "show me the two pages", 'open "one"\n', "wait")
    await until(lambda: len(prompts) == 2)
    s.job.cancel()
    await asyncio.gather(s.job, return_exceptions=True)
    assert "stopped" in s.native.left["why"]
    end = await run(s, "Continue.", 'open "two"\ndone "ok"\n', 'done "ok"\n')
    assert ran == ['open "two"'] and not end.get("failure") and not s.native.left
    assert 'open "one"' in prompts[0] and "go on with it now" in prompts[0] and "show me the two pages" in prompts[0], prompts[0]
    # A question about it, and an old one.
    await run(s, "show me my page", 'open "one"\n', 'answer "Which one?"\n')
    assert "Which one?" in s.native.left["why"]
    s.native.left["at"] -= native.KEPT + 1
    await run(s, "the blue one", 'open "blue"\ndone "ok"\n', 'done "ok"\n')
    assert "Not finished" not in prompts[0]


async def refused(s):
    """A yes that was not given is not taken from the words of before."""
    begin(s, "unlock the door and tell Maya, send it", 'alexa "unlock the front door"\n')
    await until(lambda: any(e.get("confirm") for e in events))
    ask = next(e["confirm"] for e in events if e.get("confirm"))
    await s.answered(steer(s, "Turn off the lamp", "beside"))
    assert said == ["turn off the lamp"] and s.native.confirm_id == ask["confirm_id"] and not s.job.done()  # Still open.
    await s.answered(steer(s, "Lights are not the point", "beside"))
    assert events[-1]["other"] == "Lights are not the point" and events[-1]["confirm_id"] == "c"
    await s.native.confirm(dict(id=1, confirm_id=ask["confirm_id"], approved=False))
    await asyncio.wait_for(s.job, 10)
    assert s.native.left["declined"] and said == ["turn off the lamp"]
    await run(s, "Continue", 'done "ok"\n', 'done "ok"\n')
    assert "did not allow" in prompts[0] and "send it" not in s.native.words


async def limit(s):
    c = s.native
    await c.close()
    load = native.load_config

    def short():
        cfg = load()
        cfg.max_turns = 2
        return cfg

    native.load_config = short
    end = await run(s, "show me many pages", 'open "one"\n', 'open "two"\n')
    assert end["written"] == "This takes longer than usual. Should I go on?", end
    await run(s, "Yes, go on", 'open "three"\ndone "ok"\n', 'done "ok"\n')
    assert ran == ['open "three"'] and not c.left
    native.load_config = load


async def main():
    words()
    for part in (light, errand_by_model, failure, stopped, refused, limit):
        s = worker()
        await part(s)
        await s.native.close()
        print(part.__name__, "ok")


asyncio.run(main())
