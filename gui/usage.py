"""Subscription usage of both providers, what each model burns, and which one to pick."""

import asyncio
import json
import os
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import workers

MODELS = {  # key -> id, provider, label, cost relative to terra
    "astra": ("gpt-6.3-astra", "codex", "Astra 6.3", 8),
    "sol": ("gpt-6.2-sol", "codex", "Sol 6.2", 2),
    "terra": ("gpt-6.1-terra", "codex", "Terra 6.1", 1),
    "opus": ("claude-opus-5-6", "claude", "Opus 5.6", 4),
    "sonnet": ("claude-sonnet-5-6", "claude", "Sonnet 5.6", 2),
    "haiku": ("claude-haiku-5-5", "claude", "Haiku 5.5", 0.1),
}
EFFORTS = ("low", "medium", "high", "xhigh", "max", "ultra")
NAMES = {"codex": "Codex", "claude": "Claude"}
SPANS = {"5h": 5 * 3600, "week": 7 * 86400}
FULL = 98


def provider(key):
    return MODELS[key][1]


def model_key(text):
    text = " ".join(str(text).split()).lower()
    for key, (id, _, label, _) in MODELS.items():
        if text in (key, id, label.lower()):
            return key
    raise ValueError(f"I don't know the model {text}. Use one of: {', '.join(MODELS)}")


async def codex_usage():
    server = workers.AppServer()
    try:
        await server.start()
        limits = (await server.request("account/rateLimits/read", {}))["rateLimits"]
    finally:
        await server.close()
    windows = [
        dict(name="5h" if w.get("windowDurationMins", 0) <= 600 else "week", used=float(w["usedPercent"]), resets=w.get("resetsAt"))
        for w in (limits.get("primary"), limits.get("secondary"))
        if w
    ]
    return dict(plan=limits.get("planType"), windows=windows)


def claude_windows(limits):
    out = []
    for field, w in limits.items():
        if not field.startswith(("five_hour", "seven_day")) or not isinstance(w, dict):
            continue
        used = w.get("utilization_precise", w.get("utilization"))
        if used is None:
            continue
        resets = w.get("resets_at")
        entry = dict(name="5h" if field.startswith("five_hour") else "week", used=float(used),
                     resets=datetime.fromisoformat(resets).timestamp() if resets else None)
        scope = field.removeprefix("five_hour").removeprefix("seven_day").strip("_")
        if scope:
            if scope not in MODELS:
                continue
            entry["model"] = scope
        out.append(entry)
    return out


def fetched(config=Path.home() / ".claude.json"):
    """When Claude Code last really got the limits. Asked too often it repeats its old figures without a word."""
    try:
        return json.loads(config.read_text())["cachedUsageUtilization"]["fetchedAtMs"] / 1000
    except (OSError, ValueError, KeyError, TypeError):
        return 0


def corrected(found, reply):
    """The windows with the exact shares that came with a reply (a rate_limit_event)."""
    now = {"5h" if k == "five_hour" else "week": w for k, w in reply.get("unifiedWindows", {}).items()
           if k in ("five_hour", "seven_day") and w.get("utilization") is not None}
    return [w for w in found if "model" in w or w["name"] not in now] + [
        dict(name=k, used=round(100 * w["utilization"], 1), resets=w.get("resetsAt")) for k, w in now.items()]


async def claude_usage():
    with tempfile.TemporaryDirectory() as cwd:
        proc = workers.Lines()
        try:
            await proc.spawn(
                workers.claude_exe(), "-p", "--input-format", "stream-json", "--output-format", "stream-json",
                "--verbose", "--strict-mcp-config", "--setting-sources", "", "--model", "haiku",
                "--no-session-persistence", "--tools", "", "--system-prompt", "Reply with ok.", cwd=cwd)
            for subtype in ("initialize", "get_usage"):
                proc.write(dict(type="control_request", request_id=subtype, request=dict(subtype=subtype)))
                while True:
                    ev = await proc.read()
                    if ev is None:
                        raise RuntimeError("Claude Code stopped")
                    if ev.get("type") == "control_response":
                        break
            answer = ev["response"]["response"]
            found = claude_windows(answer.get("rate_limits") or {})
            if time.time() - fetched() > 120:  # Every reply brings the current shares, so get a very short one.
                proc.write(dict(type="user", message=dict(role="user", content="ok?"), parent_tool_use_id=None))
                while (ev := await proc.read()) and ev.get("type") != "result":
                    if ev.get("type") == "rate_limit_event":
                        found = corrected(found, ev["rate_limit_info"])
        finally:
            await proc.close()
    if not found:
        raise RuntimeError("no subscription limits reported")
    return dict(plan=answer.get("subscription_type"), windows=found)


async def read():
    async def one(fn):
        try:
            return await asyncio.wait_for(fn(), 30)
        except Exception as exc:
            return dict(error=str(exc)[:200] or type(exc).__name__)

    codex, claude = await asyncio.gather(one(codex_usage), one(claude_usage))
    return dict(codex=codex, claude=claude, at=time.time())


def windows(usage, key):
    return [w for w in usage.get(provider(key), {}).get("windows", ()) if w.get("model", key) == key]


def headroom(usage, key, now):
    """Share left against the share of the window still to run. 1 is exactly on pace."""
    found = windows(usage, key)
    if not found:
        return 0.5  # Unknown: worse than a provider on pace.
    scores = []
    for w in found:
        left = max(0, 100 - w["used"]) / 100
        span = SPANS[w["name"]]
        if w.get("resets") and w["resets"] <= now:
            left = 1
        time_left = (w["resets"] - now) / span if w.get("resets") else 1
        scores.append(0 if left <= (100 - FULL) / 100 else left / min(1, max(0.1, time_left)))
    return min(scores)


def full(usage, key, now=None):
    """The window that is used up for this model, or None."""
    now = now or time.time()
    return next((w for w in windows(usage, key) if w["used"] >= FULL and (w.get("resets") or now + 1) > now), None)


def clock(epoch, now=None):
    if not epoch:
        return "later"
    then = datetime.fromtimestamp(epoch)
    same = then.date() == datetime.fromtimestamp(now or time.time()).date()
    return then.strftime("at %H:%M" if same else "on %A at %H:%M")


def limit_text(usage, key, window=None):
    window = window or max(windows(usage, key), key=lambda w: w["used"], default=None)
    name = NAMES[provider(key)]
    if not window:
        return f"{name}'s usage limit is reached"
    span = "5-hour" if window["name"] == "5h" else "weekly"
    return f"{name}'s {span} limit is reached, it resets {clock(window.get('resets'))}"


def lasts(usage, key):
    """Hours of work until the 5-hour window is used up, once this model's burn was measured."""
    rate = usage.get("burn", {}).get(key, {}).get("five_hour_per_hour")
    window = next((w for w in windows(usage, key) if w["name"] == "5h"), None)
    return (100 - window["used"]) / rate if rate and window else None


def pick(usage, effort="medium", now=None):
    """(model key, one sentence why)."""
    now = now or time.time()
    opus, astra = headroom(usage, "opus", now), headroom(usage, "astra", now)
    bar = 0.7 if effort in ("xhigh", "max", "ultra") else 0.5  # Heavy work needs more room.
    if effort == "low" and headroom(usage, "sol", now) >= bar:
        return "sol", "A small job, so I picked the cheaper Sol 6.2."
    if opus < bar and astra < bar and not full(usage, "sol", now) and headroom(usage, "sol", now) > 0:
        return "sol", "Both subscriptions are running low, so I picked the cheaper Sol 6.2."
    a, b = lasts(usage, "opus"), lasts(usage, "astra")
    if a and b and min(a, b) < 1 and min(opus, astra) >= bar:  # On pace, but one would not see the job through.
        return ("opus", "Opus 5.6 can work longer on what is left right now.") if a > b else (
            "astra", "Astra 6.3 can work longer on what is left right now.")
    if opus >= astra:
        return "opus", "Claude has the most room left right now, so I picked Opus 5.6."
    return "astra", "Codex has the most room left right now, so I picked Astra 6.3."


def burn(samples):
    out = {}
    for key, (_, _, _, cost) in MODELS.items():
        alone = [s for s in samples if s.get("model") == key and s.get("alone") and s.get("minutes", 0) >= 1
                 and s.get("five_hour") is not None]
        out[key] = dict(cost=cost)
        if alone:
            hours = sum(s["minutes"] for s in alone) / 60
            out[key].update(five_hour_per_hour=round(sum(s["five_hour"] for s in alone) / hours, 1), runs=len(alone))
    return out


class Meter:
    """The cached reading, refreshed on demand, plus the burn log."""

    def __init__(self, state, reader=read):
        self.path = Path(state) / "usage.jsonl"
        self.reader = reader
        self.lock = asyncio.Lock()
        self.samples = []
        if self.path.exists():
            for line in self.path.read_text().splitlines()[-500:]:
                try:
                    self.samples.append(json.loads(line))
                except ValueError:
                    pass
        self.data = dict(at=0, burn=burn(self.samples))

    async def get(self, max_age=0):
        asked = time.time()
        async with self.lock:
            # Someone else may have refreshed while this waited for the lock.
            if self.data["at"] < asked - max_age:
                self.data = dict(await self.reader(), burn=burn(self.samples))
        return self.data

    def used(self, key):
        out = dict(five_hour=None, week=None)
        for w in windows(self.data, key):
            if "model" not in w:
                out["five_hour" if w["name"] == "5h" else "week"] = w["used"]
        return out

    def record(self, key, before, **sample):
        after = self.used(key)
        for name, old in before.items():
            new = after[name]
            # A window that reset in between says nothing.
            sample[name] = None if old is None or new is None or new < old else round(new - old, 2)
        sample = dict(model=key, **sample)
        self.samples.append(sample)
        with open(self.path, "a", opener=lambda p, f: os.open(p, f, 0o600)) as f:
            f.write(json.dumps(sample) + "\n")
        self.data["burn"] = burn(self.samples)
