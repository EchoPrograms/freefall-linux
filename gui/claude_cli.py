"""Claude through the user's signed-in Claude Code CLI. Text and screenshots in, text out.

One warm process per system prompt. It has no tools, MCP servers, user settings
or saved session, so its lines can only reach the desktop through Freefall's
own parser and safety gate.
"""

import asyncio
import json
import os
import shutil
import sys
import tempfile
import time
from contextlib import suppress
from pathlib import Path

from freefall import providers
from freefall.providers.base import ProviderError, StreamTiming
from spend import spent
from transcript import once

MODEL = "claude-haiku-5-5"
SPEC = "claude-cli:" + MODEL
TURNS = 10  # Restart after this many, so old screenshots do not pile up.
KEEP = 3  # Speech, Guide and Drive prompts. Each process holds about 200 MB.

# Let Freefall's Session resolve SPEC like any bundled provider.
providers.VENDORS["claude-cli"] = "claude_cli"
sys.modules["freefall.providers.claude_cli"] = sys.modules[__name__]


def child_env():
    # An inherited API key would bill the API instead of the subscription.
    keep = ("CLAUDE_CONFIG_DIR", "CLAUDE_CODE_OAUTH_TOKEN")
    return {
        k: v
        for k, v in os.environ.items()
        if k in keep or not k.startswith(("ANTHROPIC", "CLAUDE"))
    }


class Worker:
    def __init__(self, proc):
        self.proc = proc
        self.lock = asyncio.Lock()
        self.booted = False
        self.turns = 0
        self.stale = False  # An interrupted turn still has a result to read.
        self.last = self.told = None
        self.model = MODEL
        self.call = None  # [sent, first token, interrupted] of the running turn.

    @classmethod
    async def spawn(cls, model, system):
        exe = shutil.which("claude") or str(Path.home() / ".local/bin/claude")
        cwd = Path(tempfile.gettempdir()) / f"freefall-claude-{os.getuid()}"
        cwd.mkdir(mode=0o700, exist_ok=True)
        try:
            proc = await asyncio.create_subprocess_exec(
                exe,
                "-p",
                *("--input-format", "stream-json"),
                *("--output-format", "stream-json"),
                "--verbose",
                "--include-partial-messages",
                *("--tools", ""),
                "--strict-mcp-config",
                "--disable-slash-commands",
                "--no-session-persistence",
                *("--setting-sources", ""),
                *("--effort", "low"),
                *("--model", model),
                *("--system-prompt", system),
                cwd=cwd,
                env=child_env(),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                limit=1 << 24,
            )
        except OSError as exc:
            raise ProviderError("Claude Code is not installed") from exc
        self = cls(proc)
        self.model = model
        # Answered once the CLI has booted. This sends no model request.
        self.control("initialize")
        return self

    def write(self, data):
        if data["type"] == "user":
            self.call = [time.monotonic(), None, None]
        self.proc.stdin.write(json.dumps(data).encode() + b"\n")

    def count(self, ev):
        if not self.call:
            return
        sent, first, end = self.call
        if ev.get("type") == "stream_event":
            if not first and ev["event"].get("delta", {}).get("type"):
                self.call[1] = time.monotonic()
        elif ev.get("type") == "result":
            self.call = None
            u = ev.get("usage") or {}
            cached = u.get("cache_read_input_tokens") or 0
            total = cached + (u.get("input_tokens") or 0) + (u.get("cache_creation_input_tokens") or 0)
            output = u.get("output_tokens") or 0
            if total or output:
                spent(self.model, total, cached, output, (end or time.monotonic()) - sent, first and first - sent)

    def control(self, kind):
        if kind == "interrupt" and self.call:
            self.call[2] = time.monotonic()  # Its result is only read by the next request.
        self.write(
            dict(type="control_request", request_id=kind, request=dict(subtype=kind))
        )

    async def read(self, kind):
        """Events up to and including the next one of this type."""
        while line := await self.proc.stdout.readline():
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if ev.get("subtype") == "init" and (ev["tools"] or ev["mcp_servers"]):
                raise ProviderError("Claude started with tools enabled")
            self.count(ev)
            yield ev
            if ev.get("type") == kind:
                return
        raise ProviderError("Claude Code stopped. Run claude auth status to check it")

    async def settle(self):
        if self.stale:
            async with asyncio.timeout(1.5):
                async for _ in self.read("result"):
                    pass
            self.stale = False

    def alive(self):
        return self.proc.returncode is None

    def kill(self):
        if self.alive():
            with suppress(ProcessLookupError):
                self.proc.kill()


class Claude:
    supports_images = True
    supports_audio_in = False

    def __init__(self, model=MODEL):
        self.model = model
        self.name = "claude-cli:" + model
        self.timing = StreamTiming()
        self.pool = {}  # System prompt -> Worker, least recently used first.
        self.lock = asyncio.Lock()

    async def warm(self):
        pass  # Workers need a system prompt. See prepare().

    async def worker(self, system):
        async with self.lock:
            w = self.pool.pop(system, None)
            if w is None or not w.alive():
                w = await Worker.spawn(self.model, system)
            self.pool[system] = w
            for key, old in list(self.pool.items())[:-KEEP]:
                if not old.lock.locked():
                    self.drop(key, old)
            return w

    def drop(self, system, w):
        w.kill()
        if self.pool.get(system) is w:
            del self.pool[system]

    async def prepare(self, system):
        """Boot this prompt's process before the first request needs it."""
        w = await self.worker(system)
        async with w.lock:
            if not w.booted and not w.turns:
                async with asyncio.timeout(20):
                    async for _ in w.read("control_response"):
                        pass
                w.booted = True

    async def stream(self, messages, images=(), *, tools=(), max_tokens=800, **_):
        self.timing = timing = StreamTiming()
        system, *prior, question = messages
        system, text = system.content, question.content
        w = await self.worker(system)
        async with w.lock:
            try:
                await w.settle()
            except (TimeoutError, ProviderError):
                self.drop(system, w)
                w = await self.worker(system)
            # The process remembers its own turns. Repeat the conversation only
            # when part of it happened elsewhere, such as in a screen task.
            if prior and prior[-1].content != w.last:
                text = (
                    "Prior conversation for context only:\n"
                    + "\n".join(f"{m.role}: {m.content[:400]}" for m in prior)
                    + "\nCurrent request: "
                    + text
                )
            text, told = once(text, w.told)
            content = [
                dict(
                    type="image",
                    source=dict(type="base64", media_type=f.mime, data=f.b64()),
                )
                for f in images
            ]
            content.append(dict(type="text", text=text))
            reply = ""
            w.last = w.told = None
            w.turns += 1
            finished = False
            try:
                w.write(
                    dict(type="user", message=dict(role="user", content=content))
                )
                async for ev in w.read("result"):
                    if ev.get("type") == "stream_event":
                        timing.mark_headers()
                        delta = ev["event"].get("delta", {})
                        if delta.get("type") == "text_delta" and delta["text"]:
                            timing.mark_token()
                            reply += delta["text"]
                            yield delta["text"]
                    elif ev.get("type") == "result":
                        finished = True
                        if ev.get("is_error"):
                            raise ProviderError(
                                "Claude: " + str(ev.get("result") or "failed")[:180]
                            )
                w.last, w.told = reply.strip(), told
            except (ProviderError, OSError):
                self.drop(system, w)
                raise
            finally:
                timing.mark_done()
                if not finished and w.alive():
                    # Keep the process. The next request reads past this turn.
                    w.stale = True
                    w.control("interrupt")
                elif w.turns >= TURNS:
                    self.drop(system, w)
                    self.next = asyncio.ensure_future(self.worker(system))

    def forget(self):
        """Drop every process that has seen conversation. Unused ones stay warm."""
        for system, w in list(self.pool.items()):
            if w.turns:
                self.drop(system, w)

    async def close(self):
        for system, w in list(self.pool.items()):
            self.drop(system, w)
            await w.proc.wait()


def create(model, config):
    return Claude(model)
