"""Offline check of the Claude process handling, against a stand-in CLI. No quota used.

Run: ../squashfs-root/python/bin/python3 -I test_claude_cli.py
"""

import asyncio
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from claude_cli import TURNS, Claude, child_env
from freefall.providers.base import ProviderError
from freefall.types import Message

FAKE = """#!%s -u
import json, os, sys
def out(**e): print(json.dumps(e), flush=True)
slow = False
for line in sys.stdin:
    m = json.loads(line)
    if m["type"] == "control_request":
        if m["request"]["subtype"] == "interrupt" and slow:
            slow = False
            out(type="result", is_error=True, result=None)
        out(type="control_response")
        continue
    text = m["message"]["content"][-1]["text"]
    out(type="system", subtype="init", tools=["Bash"] if "TOOLS" in text else [], mcp_servers=[])
    out(type="stream_event", event=dict(delta=dict(type="text_delta", text=str(os.getpid()) + "|" + text)))
    slow = "SLOW" in text
    if not slow:
        out(type="result", is_error="FAIL" in text, result="limit reached")
"""


async def ask(c, text, *prior):
    reply = ""
    msgs = [Message("system", "s"), *(Message(*p) for p in prior), Message("user", text)]
    async for token in c.stream(msgs):
        reply += token
    return reply.split("|", 1)


async def main():
    c = Claude()
    await c.prepare("s")
    await asyncio.wait_for(c.prepare("s"), 1)  # A second call must not wait.
    pid, text = await ask(c, "one")
    assert text == "one"

    # Talking over a reply keeps the process and never leaks the old answer.
    job = asyncio.create_task(ask(c, "SLOW"))
    await asyncio.sleep(0.2)
    job.cancel()
    await asyncio.gather(job, return_exceptions=True)
    assert await ask(c, "two") == [pid, "two"]

    # Only context this process has not seen is repeated.
    seen = pid + "|two"
    assert (await ask(c, "x", ("user", "two"), ("assistant", seen)))[1] == "x"
    assert "elsewhere" in (await ask(c, "y", ("assistant", "elsewhere")))[1]

    for bad in ("FAIL", "TOOLS"):
        try:
            await ask(c, bad)
        except ProviderError:
            pass
        else:
            raise AssertionError(bad + " was accepted")
    fresh = (await ask(c, "three"))[0]
    assert fresh != pid

    c.forget()
    assert not c.pool
    first = (await ask(c, "0"))[0]
    pids = [(await ask(c, str(i)))[0] for i in range(TURNS)]
    assert pids[-2] == first != pids[-1]

    os.environ["ANTHROPIC_API_KEY"] = "x"
    assert "ANTHROPIC_API_KEY" not in child_env()
    await c.close()
    print("ok")


with tempfile.TemporaryDirectory() as tmp:
    fake = Path(tmp) / "claude"
    fake.write_text(FAKE % sys.executable)
    fake.chmod(0o700)
    os.environ["PATH"] = tmp + os.pathsep + os.environ["PATH"]
    asyncio.run(asyncio.wait_for(main(), 30))
