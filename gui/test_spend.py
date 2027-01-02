"""Offline check of token reporting, with stand-ins for Codex, Claude and a local server. No quota used.

Run: ../squashfs-root/python/bin/python3 -I test_spend.py
"""

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import httpx
import spend
from claude_cli import Worker
import conversation
from conversation import Conversation
from local import Local
from freefall.types import Message

MESSAGES = [Message("system", "s"), Message("user", "hi")]
seen = []


def got():
    d = seen.pop()
    assert not seen
    return d["input"], d["cached"], d["output"]


def usage(turn, total, last):
    part = lambda i, c, o: dict(inputTokens=i, cachedInputTokens=c, outputTokens=o)
    return dict(method="thread/tokenUsage/updated", params=dict(turnId=turn, tokenUsage=dict(total=part(*total), last=part(*last))))


class Codex:
    closed = False

    def __init__(self):
        self.asked = []
        self.queue = asyncio.Queue()

    def subscribe(self, tid):
        return self.queue

    def unsubscribe(self, tid):
        pass

    async def request(self, method, params, **_):
        if method == "thread/start":
            return dict(thread=dict(id="t"))
        self.asked.append(method)
        for event in self.events.pop(0) if self.events and isinstance(self.events[0], list) else self.events:
            self.queue.put_nowait(event)
        return dict(turn=dict(id="u"))


async def codex():
    client = Codex()

    async def connect():
        return client

    chat = Conversation(SimpleNamespace(model="m", effort=None, _client=connect, _thread_params=lambda s: {}))
    delta = dict(method="item/agentMessage/delta", params=dict(delta="Hi", itemId="a"))
    done = dict(method="turn/completed", params=dict(turn=dict(id="u", status="completed")))

    async def ask():
        return "".join([t async for t in chat.stream(MESSAGES)])

    # Before completion: two requests in one turn, one repeated, in a thread that already used tokens.
    one, two = usage("u", (150, 40, 15), (50, 0, 5)), usage("u", (250, 90, 25), (100, 50, 10))
    client.events = [delta, one, two, two, done]
    assert await ask() == "Hi"
    assert got() == (150, 50, 15)
    client.events = [delta, done, usage("u", (400, 190, 30), (150, 100, 5))]
    assert await ask() == "Hi"
    assert got() == (150, 100, 5)
    client.events = [delta, done]  # Never sent: nothing to report, and a short wait.
    assert await asyncio.wait_for(ask(), 0.5) == "Hi" and not seen

    # A dead connection: asked again, once. After the first word a pause is not one.
    conversation.STALL = 0.1
    client.asked.clear()
    client.events = [[], [], [delta, done]]  # The second is for the interrupt.
    assert await asyncio.wait_for(ask(), 1) == "Hi" and client.asked == ["turn/start", "turn/interrupt", "turn/start"]
    client.asked.clear()
    client.events = [[delta]]
    asyncio.get_running_loop().call_later(0.3, client.queue.put_nowait, done)
    assert await asyncio.wait_for(ask(), 1) == "Hi" and client.asked == ["turn/start"]


def claude():
    w = Worker(SimpleNamespace(stdin=SimpleNamespace(write=lambda b: None)))
    result = dict(type="result", usage=dict(input_tokens=3, cache_read_input_tokens=100, cache_creation_input_tokens=7, output_tokens=9))
    w.write(dict(type="user"))
    w.count(dict(type="stream_event", event=dict(delta=dict(type="text_delta", text="Hi"))))
    w.control("interrupt")
    w.count(result)
    assert seen[0]["first"] is not None and got() == (110, 100, 9)
    w.count(result)  # No turn running.
    assert not seen


async def local_server():
    async def ask(*chunks):
        body = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
        local = Local("local:m")
        local.url, local.warm = "http://local/v1", lambda: asyncio.sleep(0)
        local.http = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, text=body)))
        assert "".join([t async for t in local.stream(MESSAGES, [])]) == "12345678"

    text = dict(choices=[dict(delta=dict(content="12345678"))])
    await ask(text, dict(choices=[], usage=dict(prompt_tokens=20, completion_tokens=4)))
    assert got() == (20, 0, 4)
    await ask(text)
    assert got() == (0, 0, 2)


async def main():
    spend.report = seen.append
    await codex()
    claude()
    await local_server()
    spend.report = lambda d: 1 / 0
    spend.spent("m", 1, 0, 1, 1, None)
    print("ok")


asyncio.run(asyncio.wait_for(main(), 20))
