"""The installed worker with a timeline. It changes nothing about how it runs."""

import asyncio
import faulthandler
import json
import runpy
import signal
import sys
import time
from pathlib import Path

GUI = Path.home() / ".local/opt/freefall/gui"
sys.path.insert(0, str(GUI))
import alexa
import claude_cli
import native
import spend

log = open(Path.home() / "out/trace.jsonl", "a", buffering=1)
faulthandler.register(signal.SIGUSR2)  # Shows where a stuck worker waits.


alexa.PYTHON, alexa.SCRIPT = Path("/usr/bin/python3"), Path(__file__).resolve().with_name("fake_alexa.py")


def note(kind, **data):
    log.write(json.dumps(dict(t=time.time(), kind=kind, **data)) + "\n")


count = spend.spent


def spent(*args, **kwargs):
    note("spent", **dict(zip(("model", "input", "cached", "output", "seconds", "first"), args), **kwargs))
    count(*args, **kwargs)


spend.spent = spent


def traced(cls):
    original = cls.stream

    async def stream(self, messages, *args, **kwargs):
        start = time.monotonic()
        first = None
        text = ""
        try:
            async for token in original(self, messages, *args, **kwargs):
                first = first or time.monotonic() - start
                text += token
                yield token
        finally:
            note("model", first=first, total=time.monotonic() - start, text=text,
                 context=messages[-1].content[-2500:])

    cls.stream = stream


traced(claude_cli.Claude)
try:
    from freefall.providers import chatgpt

    # System files belong to "nobody" in a sandbox, which fails the owner check.
    chatgpt._safe_owner = lambda path: True
    traced(chatgpt.ChatGPTProvider)

    class Watched(asyncio.Queue):
        """Codex retries quietly. Without this a throttled run looks like a slow model."""

        def put_nowait(self, msg):
            if msg and msg.get("method") == "error":
                note("retry", why=msg["params"].get("error"))
            super().put_nowait(msg)

    def subscribe(self, tid):
        queue = self._threads[tid] = Watched()
        return queue

    chatgpt.CodexClient.subscribe = subscribe
    import conversation

    traced(conversation.Conversation)
except ImportError:
    pass

import desktop

if "LAB_TRACE" in __import__("os").environ:
    post, query = desktop.Desktop.send, desktop.query

    async def send(self, op, **fields):
        await post(self, op, **fields)
        note("post", op=op, **fields)

    async def ask(which):
        out = await query(which)
        if which == "activewindow":
            note("focus", window=out.get("address"), title=out.get("title"))
        return out

    desktop.Desktop.send, desktop.query = send, ask

ask = native.HyprlandGate.ask


async def noted_ask(self, cmd, verdict):
    note("ask", line=cmd.raw, reason=verdict.reason, on=self.el)
    return await ask(self, cmd, verdict)


native.HyprlandGate.ask = noted_ask
dispatch = native.Connection.dispatch


async def run_line(self, item):
    start = time.monotonic()
    error = ""
    try:
        return await dispatch(self, item)
    except BaseException as exc:
        error = str(exc) or type(exc).__name__
        raise
    finally:
        note("run", line=item["line"], took=round(time.monotonic() - start, 3), error=error)


native.Connection.dispatch = run_line
sys.argv[0] = str(GUI / "guide.py")
runpy.run_path(str(GUI / "guide.py"), run_name="__main__")
