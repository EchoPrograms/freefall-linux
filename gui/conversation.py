"""Reuse completed Codex turns. Keep Freefall's transport, tool restrictions and parser."""

import asyncio
import effort
import time
from contextlib import aclosing, suppress
from pathlib import Path
from freefall.providers.base import StreamTiming
from freefall.providers.chatgpt import ALLOWED_ITEMS, ProviderError
from spend import spent
from transcript import once

FAST = Path.home() / ".config/freefall/guide-fast"  # The bar makes and removes it.


STALL = 30  # Seconds. First words take 1 to 3. Codex itself waits 300 for a dead connection before it tries again.


class Stalled(Exception):
    pass


class Thread:
    """One ephemeral thread per stable instruction set and permission boundary."""

    def __init__(self):
        self.lock = asyncio.Lock()
        self.clear()

    def clear(self):
        self.client = self.params = self.id = self.told = None
        self.turns = 0

    async def start(self, client, params):
        async with self.lock:
            return await self._open(client, params)

    async def _open(self, client, params):
        if (
            self.client is client
            and self.params == params
            and self.id
            and self.turns < 12
        ):
            return self.id
        self.clear()
        # Codex describes its own read-only sandbox to the model, which then
        # refused to change files on the user's desktop. The sandbox stays.
        quiet = dict(params.get("config") or {}, include_permissions_instructions=False, include_environment_context=False)
        result = await client.request("thread/start", dict(params, config=quiet))
        tid = result["thread"]["id"]
        if not tid:
            raise ProviderError("Codex returned no thread ID")
        self.client, self.params, self.id = client, params, tid
        return tid


def count(usage, base, d):
    """Codex gives the thread's totals and the last request. Both are needed for this turn's share."""
    total, last = d["tokenUsage"]["total"], d["tokenUsage"]["last"]
    keys = ("inputTokens", "cachedInputTokens", "outputTokens")
    base = base or {k: total[k] - last[k] for k in keys}
    return {k: total[k] - base[k] for k in keys}, base


class Conversation:
    """Replies as plain text, as soon as Codex emits it. Through its command tool all lines came at the end of
    the turn, which made every step about twice as slow."""

    def __init__(self, provider):
        self.provider = provider
        self.thread = Thread()

    def __getattr__(self, key):
        return getattr(self.provider, key)

    async def prepare(self, instructions):
        client = await self.provider._client()
        params = self.provider._thread_params(instructions)
        params.update(dynamicTools=[], environments=[], selectedCapabilityRoots=[])
        return client, await self.thread.start(client, params)

    async def stream(self, messages, *, images=(), max_tokens=800):
        try:
            async with aclosing(self.reply(messages, images, STALL)) as reply:
                async for piece in reply:
                    yield piece
            return
        except Stalled:
            pass
        # Long thinking can be silent too, so this one may take its time.
        async with aclosing(self.reply(messages, images, None)) as reply:
            async for piece in reply:
                yield piece

    async def reply(self, messages, images, patience):
        self.timing = StreamTiming()
        p = self.provider
        client, tid = await self.prepare(messages[0].content)
        queue = client.subscribe(tid)
        turn_id = None
        complete = False
        said = first = start = None
        usage = base = None
        try:
            text = messages[-1].content
            if not self.thread.turns and len(messages) > 2:
                text = (
                    "Prior conversation for context only:\n"
                    + "\n".join(f"{m.role}: {m.content[:400]}" for m in messages[1:-1])
                    + "\nCurrent question: "
                    + text
                )
            text, told = once(text, self.thread.told)
            start = time.monotonic()
            result = await client.request(
                "turn/start",
                dict(
                    threadId=tid,
                    input=[
                        *(dict(type="image", url=f.data_url()) for f in images),
                        dict(type="text", text=text, text_elements=[]),
                    ],
                    effort=effort.current(p.effort or "low"),
                    summary="none",  # Nothing shows it, and it delays the reply.
                    **({"serviceTier": "priority"} if FAST.exists() else {}),
                ),
            )
            self.timing.mark_headers()
            turn_id = result["turn"]["id"]
            while True:
                try:
                    msg = await asyncio.wait_for(queue.get(), None if said else patience)
                except TimeoutError:
                    raise Stalled from None
                if not msg:
                    raise ProviderError("Codex disconnected")
                d = msg.get("params", {})
                if "id" in msg:
                    await p._deny(client, msg)
                    raise ProviderError("Unexpected tool request in voice chat")
                if d.get("turnId", turn_id) != turn_id:
                    continue
                method = msg.get("method")
                if method == "thread/tokenUsage/updated":
                    with suppress(KeyError, TypeError):
                        usage, base = count(usage, base, d)
                if method == "item/started" and d["item"][
                    "type"
                ] not in ALLOWED_ITEMS - {"dynamicToolCall"}:
                    raise ProviderError("Unexpected action in voice chat")
                if method == "item/agentMessage/delta" and d.get("delta"):
                    self.timing.mark_token()
                    first = first or time.monotonic() - start
                    if said and d.get("itemId") != said:
                        yield "\n"
                    said = d.get("itemId")
                    yield d["delta"]
                if method == "error" and d.get("willRetry") and not said:
                    continue
                if method == "error":  # A retry would write commands that already ran again.
                    raise ProviderError(
                        str(d.get("error", {}).get("message", "Codex error"))[:180]
                    )
                if method == "turn/completed" and d["turn"]["id"] == turn_id:
                    if d["turn"].get("status") != "completed":
                        raise ProviderError("Codex did not finish this reply")
                    complete = True
                    self.thread.turns += 1
                    self.thread.told = told
                    seconds = time.monotonic() - start
                    if not usage:  # It can follow the completion.
                        with suppress(TimeoutError, KeyError, TypeError):
                            async with asyncio.timeout(0.05):
                                while msg := await queue.get():
                                    d = msg.get("params", {})
                                    if msg.get("method") == "thread/tokenUsage/updated" and d.get("turnId") == turn_id:
                                        usage, base = count(usage, base, d)
                                        break
                    break
        finally:
            self.timing.mark_done()
            if usage:
                spent(p.model, *usage.values(), seconds if complete else time.monotonic() - start, first)
            client.unsubscribe(tid)
            if not complete:
                self.thread.clear()
                if turn_id and not client.closed:
                    with suppress(Exception):
                        await client.request(
                            "turn/interrupt",
                            dict(threadId=tid, turnId=turn_id),
                            timeout=1,
                        )
