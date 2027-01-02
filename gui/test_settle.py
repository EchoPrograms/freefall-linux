"""Acting waits until the user has been quiet for long enough, answers do not. No model or desktop.

Run: ../squashfs-root/python/bin/python3 -I test_settle.py
"""

import asyncio
import sys
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import native
from native import Connection


async def main():
    did = []
    c = Connection(None, None, lambda **ev: did.append(("fast", time.monotonic())))
    c.session = s = SimpleNamespace(stopping=False, mode="drive", cmd_id=1, planning=None, consent=True,
                                    ring=SimpleNamespace(newest=lambda: SimpleNamespace(width=100, height=100)))

    async def draw(cmd):
        did.append(("answer", time.monotonic()))

    c.draw = draw
    item = lambda line: dict(mode="drive", cmd_id=1, line=line)

    async def took(line):
        start = time.monotonic()
        await c.dispatch(item(line))
        return did.pop()[1] - start

    c.free = time.monotonic() + 0.3
    assert await took('answer "Paris."') < 0.1
    assert 0.2 < await took("fast on") < 0.5
    assert await took("fast on") < 0.1  # Only once.

    c.free = time.monotonic() + 0.3
    waiting = asyncio.create_task(c.dispatch(item("fast on")))
    await asyncio.sleep(0.1)
    s.stopping = True  # The user went on speaking.
    try:
        await waiting
        raise AssertionError("it acted")
    except ValueError:
        assert not did

    # An instant command is complete as it is, and does not wait.
    async def window(*_):
        return {}

    async def take(text, app):
        return native.abilities.LIGHTS, text

    async def say(text):
        did.append(("light", time.monotonic()))

    async def same(text):
        return text, None

    native.query, c.session, c.screen = window, None, SimpleNamespace(clear=lambda: None, local=False)
    c.abilities, c.alexa, c.shortcuts = SimpleNamespace(take=take), SimpleNamespace(say=say), SimpleNamespace(translate=same)
    start = time.monotonic()
    await c.run(dict(id=1, question="Turn off the lamp", mode="drive", drive_consent=True, free=start + 2))
    assert [at - start < 0.5 for what, at in did if what == "light"] == [True], did


asyncio.run(main())
print("ok")
