"""The crew: a long-lived process that owns background agents, commands and usage. The app starts it."""

import asyncio
import fcntl
import json
import os
import re
import signal
import sys
import time
import uuid
from contextlib import suppress
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hooks
import plugins
import shell
import usage
import workers
import winpaths
from name import fit

BUSY = ("starting", "working", "waiting")
MARK = "To the user:"
LIMIT = 6
EXIT_AFTER = 60
ANSWER_AFTER = 90
EVERY = 0.25  # At most 4 state events a second.
HOW = fit(
    "You were started by Freefall, a voice assistant, for the user of this computer.\n"
    "Work in this folder: {dir}\n\nTask:\n{task}\n{words}\n"
    "Work on your own and make sensible choices instead of asking. Check that the result really works "
    "before you finish. If a decision only the user can make blocks you, end with that one question. "
    "Your last message is read aloud: at most three short plain sentences saying what was done, where it is "
    'and how to open or run it, or the answer itself if the task was to find something out, no markdown. A message starting with "[Freefall]" comes from the user '
    "through the assistant while you work."
)
ASK = (
    '[Freefall] The user asks: "{}". Reply at once with one short message that starts with "To the user:" '
    "(two plain sentences at most, it is read aloud), then go on with your work."
)


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")[:32].strip("-")


def paths():
    state = Path(os.environ.get("FREEFALL_STATE") or Path.home() / ".local/state/freefall")
    sock = os.environ.get("FREEFALL_CREW_SOCK") or f"{os.environ['XDG_RUNTIME_DIR']}/freefall-guide/crew.sock"
    return state, Path(sock)


def t3_module():
    try:
        import t3
    except ImportError as exc:
        print(f"t3: {exc}", file=sys.stderr)
        return None
    return t3


class Crew:
    def __init__(self, state, drivers=None, meter=None, jobs=None):
        self.dir = Path(state)
        self.dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.file = self.dir / "agents.json"
        self.drivers = drivers or {}  # "codex" | "claude" | "t3" -> Driver
        self.meter = meter or usage.Meter(self.dir)
        self.plugins = plugins.Host(self.dir)
        self.noticed = 0  # The reading that plugins saw last.
        self.jobs = jobs or shell.Jobs(lambda job: self.important("job", job=job), self.changed)
        self.agents, self.events = {}, {}
        self.watchers, self.clients = set(), set()
        self.questions, self.turns, self.tasks = {}, {}, set()
        self.engine = os.environ.get("FREEFALL_ENGINE") or "direct"
        self.adopting = asyncio.Lock()
        self.closing = False
        self.sent = 0
        self.pending = self.saving = None
        self.load()
        self.hooks = hooks.Hooks(self.dir, self.hooked, self.changed, lambda name: self.find(name, jobs=True), self.working)
        self.watching = None  # The task that watches for the hooks.

    # Persistence and events

    def load(self):
        try:
            data = json.loads(self.file.read_text())
        except FileNotFoundError:
            return
        except ValueError:
            self.file.replace(self.file.with_suffix(".broken"))  # Keep it for a person to look at.
            return
        self.agents = {a["id"]: a for a in data["agents"]}
        self.events = {e["id"]: e for e in data["events"]}

    def save(self):
        if self.saving:
            self.saving.cancel()
            self.saving = None
        data = json.dumps(dict(agents=list(self.agents.values()), events=list(self.events.values())))
        tmp = self.file.with_suffix(".tmp")
        with open(tmp, "w", opener=lambda p, f: os.open(p, f, 0o600)) as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        tmp.replace(self.file)

    def snapshot(self):
        return dict(agents=list(self.agents.values()), jobs=self.jobs.public(), usage=self.meter.data, engine=self.engine,
                    hooks=self.hooks.public())

    def write(self, writer, data):
        if writer.is_closing():
            return
        if writer.transport.get_write_buffer_size() > 1 << 24:
            writer.close()  # It stopped reading.
            return
        writer.write(json.dumps(data).encode() + b"\n")

    def changed(self):
        loop = asyncio.get_running_loop()
        if not self.saving:
            self.saving = loop.call_later(1, self.save)
        if not self.pending:
            self.pending = loop.call_later(max(0, self.sent + EVERY - loop.time()), self.publish)

    def publish(self):
        self.pending = None
        self.sent = asyncio.get_running_loop().time()
        event = dict(event="state", id=str(uuid.uuid4()), snapshot=self.snapshot())
        for w in self.watchers:
            self.write(w, event)

    def important(self, name, **fields):
        event = dict(event=name, id=str(uuid.uuid4()), **fields)
        self.events[event["id"]] = json.loads(json.dumps(event))  # As it was, not as the agent becomes.
        self.save()
        for w in self.watchers:
            self.write(w, event)

    def hooked(self, hook, why):
        self.important("hook", hook=hook, why=why)

    def drop_requests(self, agent, request=None):
        agent["requests"] = [r for r in agent["requests"] if request and r["id"] != request]
        for id, e in list(self.events.items()):
            if e["event"] == "request" and e["agent"]["id"] == agent["id"] and request in (None, e["request"]["id"]):
                del self.events[id]

    def spawn(self, coro):
        task = asyncio.create_task(coro)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return task

    # Agents

    def working(self):
        return [a for a in self.agents.values() if a["state"] in BUSY]

    def find(self, text, jobs=False):
        items = dict(self.agents)
        if jobs:
            items.update(self.jobs.jobs)
        want = slug(text or "")
        if text in items:
            return items[text]
        exact = [a for a in items.values() if want in (a["id"], slug(a.get("name", "")))]
        found = exact or [a for a in items.values() if want and (want in a["id"] or want in slug(a.get("name", "")))]
        if len(found) == 1:
            return found[0]
        names = ", ".join(a["id"] for a in (found or items.values())) or "none"
        many = "Several agents match" if found else "There is no agent called"
        raise ValueError(f"{many} {text}. Agents: {names}")

    def log(self, agent, kind, text):
        log = agent["log"] = [*agent["log"], dict(t=time.time(), kind=kind, text=text[:4000])]
        if len(log) > 60:  # The chat outlives the steps between.
            del log[next((i for i, e in enumerate(log) if e["kind"] == "activity"), 0)]

    def driver(self, agent):
        name = "t3" if agent["engine"] == "t3" else usage.provider(agent["model"])
        if name not in self.drivers:
            if name == "t3":
                module = t3_module()
                if not module:
                    raise RuntimeError("T3 Code is not available")
                self.drivers[name] = module.T3()
            else:
                self.drivers[name] = {"codex": workers.Codex, "claude": workers.ClaudeCode}[name]()
        return self.drivers[name]

    async def choose_engine(self):
        forced = os.environ.get("FREEFALL_ENGINE")
        if forced in ("t3", "direct"):
            return forced
        if not (module := t3_module()):
            return "direct"
        try:
            return "t3" if await asyncio.wait_for(module.available(), 10) else "direct"
        except Exception as exc:
            print(f"t3: {exc!r}", file=sys.stderr)
            return "direct"

    def on(self, id):
        def handle(event):
            agent = self.agents.get(id)
            if agent and not self.closing:
                self.apply(agent, event)

        return handle

    def apply(self, a, e):
        kind = e["kind"]
        if kind == "state":
            if e["state"] in BUSY:
                a["state"], a["ended"] = e["state"], None
            else:
                self.ended(a, e["state"], e.get("text") or "")
        elif kind == "activity":
            a["activity"] = workers.shorten(e["text"])
            self.log(a, "activity", a["activity"])
        elif kind == "message":
            self.log(a, "message", e["text"])
            if a["id"] in self.questions and MARK in e["text"]:
                self.answer(a, e["text"].split(MARK, 1)[1].strip())
        elif kind == "plan":
            a["plan"] = e["steps"]
        elif kind == "tokens":
            a["tokens"] = e["total"]
        elif kind == "threads":
            a["threads"] = e["count"]
        elif kind == "request":
            request = {k: e[k] for k in ("id", "type", "text", "options") if k in e}
            a["requests"] = [r for r in a["requests"] if r["id"] != e["id"]] + [request]
            a["state"] = "waiting"
            self.important("request", agent=a, request=request)
        elif kind == "request_done":
            self.drop_requests(a, e["id"])
            if a["state"] == "waiting" and not a["requests"]:
                a["state"] = "working"
        self.changed()

    def ended(self, a, state, text):
        if state == "waiting":
            a["state"] = state
            return
        if a["state"] not in BUSY:
            return
        self.drop_requests(a)
        if state == "failed" and re.search(r"(?i)usage.?limit|rate.?limit|hit your .*limit", text):
            text = usage.limit_text(self.meter.data, a["model"])
        elif state == "failed" and re.search(r"(?i)unauthori[sz]ed|not logged in|/login|sign.?in|authenticat", text):
            name = usage.NAMES[usage.provider(a["model"])]
            text = f"{name} is not signed in. Sign in to it again in a terminal"
        before = a.pop("aside", None)
        if a["id"] in self.questions:
            self.answer(a, "")
        if before:  # The turn only answered a question.
            a["state"], a["activity"] = before
            self.save()
            return
        a.update(state=state, ended=time.time(), threads=1)
        a["activity"] = {"done": "Finished", "failed": workers.shorten(text), "stopped": "Stopped"}[state]
        turn = self.turns.pop(a["id"], None)
        if turn:
            self.spawn(self.measure(a["model"], a["effort"], a["tokens"], turn))
        if state in ("done", "failed"):
            a["result"] = text
            self.important("finished", agent=a, status=state, text=text)
        else:
            self.save()

    async def measure(self, key, effort, tokens, turn):
        minutes = (time.time() - turn["at"]) / 60
        await self.meter.get()
        self.meter.record(key, turn["used"], effort=effort, minutes=round(minutes, 2),
                          tokens=max(0, tokens - turn["tokens"]), alone=turn["alone"])
        self.changed()

    def begin(self, a):
        """Note what the meter shows as a turn starts."""
        vendor = usage.provider(a["model"])
        others = [o for o in self.working() if o is not a and usage.provider(o["model"]) == vendor]
        for o in others:
            if o["id"] in self.turns:
                self.turns[o["id"]]["alone"] = False
        self.turns[a["id"]] = dict(at=time.time(), tokens=a["tokens"], used=self.meter.used(a["model"]), alone=not others)

    def answer(self, a, text):
        question, timer = self.questions.pop(a["id"])
        timer.cancel()
        if not text:
            latest = a["activity"] or "nothing to report yet"
            text = f"{a['name']} has not answered. It is {a['state']}, latest: {latest}."
        self.important("answer", agent=a, question=question, text=text)

    async def send(self, a, text):
        """Steer a working agent, or start a new turn of an idle one."""
        old = {k: a[k] for k in ("state", "ended", "activity")}
        if a["state"] not in BUSY:
            if len(self.working()) >= LIMIT:
                raise ValueError(f"{LIMIT} agents are already working. Stop one first")
            a.update(state="working", ended=None)
            self.begin(a)
        try:
            await asyncio.wait_for(self.driver(a).send(a, text, self.on(a["id"])), 90)
        except BaseException:
            if old["state"] not in BUSY:
                a.update(old)
                self.turns.pop(a["id"], None)
            raise
        finally:
            self.changed()

    def folder(self, id, dir):
        home = Path.home()
        dir = winpaths.to_linux(dir)
        if not dir or Path(dir).expanduser() in (home, home / "Freefall", winpaths.projects()):  # Not loose in the home folder.
            path = winpaths.projects() / id
        else:
            path = Path(dir).expanduser()
            path = (path if path.is_absolute() else home / path).resolve()
            if not path.is_dir() and not path.is_relative_to(home.resolve()):
                raise ValueError(f"There is no folder {dir}")
        path.mkdir(parents=True, exist_ok=True)
        return str(path)

    async def usage(self, max_age):
        data = await self.meter.get(max_age)
        if data["at"] > self.noticed:
            self.noticed = data["at"]
            self.spawn(self.ask_plugins("usage"))
        self.changed()
        return data

    # Plugins

    def outlook(self):
        """What a plugin may know about the plans and the work on them. Never what a task is about."""
        busy = {}
        for a in self.working():
            side = usage.provider(a["model"])
            busy[side] = busy.get(side, 0) + 1
        keys = ("model", "effort", "minutes", "five_hour", "week", "alone")
        return dict(windows=usage.outlook(self.meter.data), busy=busy, history=[{k: s.get(k) for k in keys} for s in self.meter.samples[-200:]],
                    models={k: dict(provider=m[1], label=m[2], cost=m[3]) for k, m in usage.MODELS.items()})

    async def ask_plugins(self, hook, only=None):
        for p, r in await self.plugins.hook(hook, self.outlook() if hook == "usage" else {}, only):
            if r["say"]:
                self.important("plugin", plugin=p.name, text=r["say"])

    async def planned(self, key, effort, named):
        """(model, notes, warning) after the plugins had their say. What the user named stays."""
        notes, warnings = [], []
        for _, r in await self.plugins.hook("plan", dict(self.outlook(), effort=effort, named=key if named else None, default=key)):
            if not named and r["model"] in usage.MODELS and r["model"] != key:
                key, notes = r["model"], []
            notes += [r["text"]] * bool(r["text"])
            warnings += [r["say"]] * bool(r["say"])
        return key, notes, " ".join(warnings)[:600]

    async def op_plugin(self, m):
        id, verb = str(m.get("plugin") or ""), str(m.get("command") or "")
        p = plugins.find(id)
        if {"usage", "plan"} & set(p.manifest.get("hooks", ())):
            await self.usage(300)
        r = await self.plugins.command(id, verb, m.get("text"), self.outlook() if {"usage", "plan"} & set(p.manifest.get("hooks", ())) else {})
        return {k: r[k] for k in ("text", "page") if r.get(k)}

    # Operations

    async def op_adopt(self, m):
        query = str(m.get("thread") or "").strip()
        if not query:
            raise ValueError("Give a T3 thread title or ID")
        async with self.adopting, asyncio.timeout(60):
            driver = self.driver({"engine": "t3"})
            fields = await driver.resolve_thread(query)
            tid = fields["native"]["threadId"]
            for existing in self.agents.values():
                if existing["engine"] == "t3" and existing["native"].get("threadId") == tid:
                    return dict(agent=existing)
            name = " ".join(str(m.get("name") or fields["task"]).split())[:60] or "T3 thread"
            now = time.time()
            a = dict(**fields, name=name, label=usage.MODELS[fields["model"]][2], engine="t3",
                     adopted=True, request="", then="", state="done", activity="Idle", started=now, ended=now,
                     tokens=0, threads=1, plan=[], log=[], result="", requests=[])
            # Buffer until the initial snapshot succeeds. Its terminal state is history.
            pending = []
            def receive(event):
                if "id" not in a:
                    pending.append(event)
                elif self.agents.get(a["id"]) is a and not self.closing:
                    self.apply(a, event)
            await driver.attach(a, receive)
            base = slug(name) or "agent"
            key, n = base, 1
            while key in self.agents or re.fullmatch(r"job-\d+", key):
                n += 1
                key = f"{base}-{n}"
            a["id"] = key
            self.agents[key] = a
            for event in pending:
                if event["kind"] == "state" and event["state"] not in BUSY and a["state"] not in BUSY:
                    a.update(state=event["state"], result=event.get("text", ""), activity="Idle")
                else:
                    self.apply(a, event)
            self.save()
            self.changed()
            return dict(agent=a)

    async def op_start(self, m):
        task = str(m.get("task") or "").strip()
        if not task:
            raise ValueError("There is no task")
        if len(self.working()) >= LIMIT:
            raise ValueError(f"{LIMIT} agents are already working. Stop one first")
        notes = []
        effort = str(m.get("effort") or "medium").lower()
        if effort not in usage.EFFORTS:
            notes.append(f"I don't know the effort {effort}, so I used medium.")
            effort = "medium"
        named = m.get("model") and usage.model_key(m["model"])
        data = await self.usage(1800)  # Reading it takes seconds, so an older one decides if need be.
        if time.time() - data["at"] > 120:
            self.spawn(self.usage(120))
        key = named
        if not key:
            key, why = usage.pick(data, effort)
            picked = key
        key, more, warning = await self.planned(key, effort, bool(named))
        if not named:
            notes += more or ([why] if key == picked else [f"I picked {usage.MODELS[key][2]}, as you prefer."])
        planned = key
        if window := usage.full(data, key):
            other = "astra" if usage.provider(key) == "claude" else "opus"
            problem = usage.limit_text(data, key, window)
            if usage.full(data, other):
                raise ValueError(f"{problem}. {usage.limit_text(data, other, usage.full(data, other))}")
            if named:
                raise ValueError(f"{problem}. {usage.MODELS[other][2]} is available instead")
            key = other
            notes = [f"{problem}, so I used {usage.MODELS[other][2]}."]
        if usage.provider(key) == "claude" and effort == "ultra":
            effort = "max"
            notes.append("Claude has no ultra effort, so I used max.")
        # Again, because another start may have got in while usage was read.
        if len(self.working()) >= LIMIT:
            raise ValueError(f"{LIMIT} agents are already working. Stop one first")

        name = " ".join(str(m.get("name") or " ".join(task.split()[:4])).split())[:60]
        base = slug(name) or "agent"
        id, n = base, 1
        while id in self.agents or re.fullmatch(r"job-\d+", id) or (not m.get("dir") and (winpaths.projects() / id).exists()):
            n += 1
            id = f"{base}-{n}"
        engine = await self.choose_engine()
        a = dict(
            id=id, name=name, model=key, label=usage.MODELS[key][2], effort=effort, engine=engine,
            dir=self.folder(id, m.get("dir")), task=task, request=m.get("request") or "", then=m.get("then") or "",
            state="starting", activity="Starting", started=time.time(), ended=None, tokens=0, threads=1,
            plan=[], log=[], result="", requests=[], native={},
        )
        while id in self.agents:  # A parallel start took the name.
            n += 1
            id = a["id"] = f"{base}-{n}"
        self.agents[id] = a
        self.log(a, "user", a["request"] or task)
        self.begin(a)
        prompt = HOW.format(dir=a["dir"], task=task,
                            words=f"\nThe user's own words: {a['request']}\n" if a["request"] else "")
        try:
            try:
                await self.launch(a, prompt)
            except Exception as exc:
                forced = os.environ.get("FREEFALL_ENGINE") == "t3"
                if a["engine"] != "t3" or forced or re.search(r"(?i)model|limit", str(exc)):
                    raise
                notes.append(f"T3 Code failed ({workers.shorten(exc)}), so I run it directly.")
                a.update(engine="direct", native={}, state="starting")
                await self.launch(a, prompt)
        except BaseException:
            with suppress(Exception):
                await asyncio.wait_for(self.driver(a).stop(a), 10)
            del self.agents[id]
            self.turns.pop(id, None)
            self.changed()
            raise
        self.engine = a["engine"]
        self.save()
        self.changed()
        if key != planned:
            warning = ""  # It was about another model.
        return dict(agent=a, **(dict(note=" ".join(notes)) if notes else {}), **(dict(warning=warning) if warning else {}))

    async def launch(self, a, prompt):
        a.update(state="working", activity="Thinking")
        await asyncio.wait_for(self.driver(a).start(a, prompt, self.on(a["id"])), 90)

    async def op_tell(self, m):
        a = self.find(m.get("agent"))
        text = str(m.get("text") or "").strip()
        if not text:
            raise ValueError("There is nothing to tell")
        self.log(a, "user", text)
        a.pop("aside", None)  # This turn is real work now.
        if question := next((r for r in a["requests"] if r["type"] == "question"), None):
            await asyncio.wait_for(self.driver(a).reply(a, question["id"], text=text), 30)
        else:
            await self.send(a, f"[Freefall] {text}")
        self.changed()
        return {}

    async def op_ask(self, m):
        a = self.find(m.get("agent"))
        question = str(m.get("question") or "").strip()
        if not question:
            raise ValueError("There is no question")
        if a["id"] in self.questions:
            self.answer(a, "")
        idle = a["state"] not in BUSY
        before = [a["state"], a["activity"]]
        self.log(a, "user", question)
        timer = asyncio.get_running_loop().call_later(ANSWER_AFTER, self.answer, a, "")
        self.questions[a["id"]] = question, timer
        if idle:
            a["aside"] = before
        try:
            await self.send(a, ASK.format(question))
        except BaseException:
            a.pop("aside", None)
            if held := self.questions.pop(a["id"], None):
                held[1].cancel()
            raise
        return {}

    async def op_read(self, m):
        a = self.find(m.get("agent"), jobs=True)
        if "command" in a:
            self.jobs.public()
            return dict(text=f"$ {a['command']}\n{a['state']}, exit code {a['code']}\n{a['output']}")
        lines = [f"{a['name']} ({a['label']}, {a['effort']}): {a['state']}. {a['activity']}",
                 f"Folder: {a['dir']}", f"Task: {a['task']}"]
        lines += [f"[{status}] {step}" for step, status in a["plan"]]
        lines += [f"{e['kind']}: {e['text']}" for e in a["log"][-int(m.get("limit") or 12):]]
        lines += [f"Waiting for: {r['text']}" for r in a["requests"]]
        if a["result"]:
            lines.append(f"Result: {a['result']}")
        return dict(text="\n".join(lines))

    async def op_stop(self, m):
        a = self.find(m.get("agent"), jobs=True)
        if "command" in a:
            await self.jobs.stop(a["id"])
        elif a["state"] in BUSY:
            await asyncio.wait_for(self.driver(a).stop(a), 30)
            a.pop("aside", None)
            self.ended(a, "stopped", "")  # No-op if the driver already said so.
        self.changed()
        return {}

    async def op_reply(self, m):
        a = self.find(m.get("agent"))
        request = m.get("request")
        if not any(r["id"] == request for r in a["requests"]):
            raise ValueError("That request is no longer open")
        await asyncio.wait_for(self.driver(a).reply(a, request, yes=m.get("yes"), text=m.get("text")), 30)
        return {}

    async def op_forget(self, m):
        key = m.get("agent")
        # Command IDs are reserved and must never fuzzy-match an agent name.
        if isinstance(key, str) and re.fullmatch(r"job-\d+", key):
            self.jobs.dismiss(key)
            self.events = {i: e for i, e in self.events.items() if (e.get("job") or {}).get("id") != key}
            self.save()
            self.changed()
            return {}
        if m.get("completed_only"):
            a = self.agents.get(key)
            if not a:
                return {}
            if a["state"] in (*BUSY, "waiting"):
                raise ValueError("This agent is still active.")
        else:
            a = self.find(key)
        if a.get("adopted"):
            self.driver(a).detach(a)
        elif a["state"] in BUSY:
            with suppress(Exception):
                await self.op_stop(dict(agent=a["id"]))
        self.drop_requests(a)
        if held := self.questions.pop(a["id"], None):
            held[1].cancel()
        self.turns.pop(a["id"], None)
        self.agents.pop(a["id"], None)
        self.events = {i: e for i, e in self.events.items() if (e.get("agent") or {}).get("id") != a["id"]}
        self.save()
        self.changed()
        return {}

    async def op_open(self, m):
        a = self.find(m["agent"]) if m.get("agent") else None
        module = t3_module()
        if not module:
            raise ValueError("T3 Code is not available")
        await asyncio.wait_for(module.open_app(a), 30)
        return {}

    async def op_hook(self, m):
        hook = await self.hooks.add(m)
        self.changed()
        return dict(hook=hook)

    async def op_unhook(self, m):
        names = self.hooks.stop(str(m.get("hook") or ""))
        self.changed()
        return dict(names=names)

    async def op_usage(self, m):
        return dict(usage=await self.usage(0 if m.get("refresh") else 300))

    async def op_screen(self, m):
        """Why the user must say yes to a command first, or None."""
        cwd = os.path.expanduser(m.get("dir") or "~")
        return dict(reason=await shell.screen(str(m.get("command") or ""), cwd, m.get("request")))

    async def op_run(self, m):
        command = str(m.get("command") or "")
        if not command.strip():
            raise ValueError("There is no command")
        return await self.jobs.run(
            command, m.get("dir"), min(float(m.get("wait", 12)), 600), m.get("approved") is True, m.get("request"))

    async def op_list(self, m):
        return self.snapshot()

    async def op_ack(self, m):
        if self.events.pop(m.get("id"), None):
            self.save()
        return {}

    # Socket

    async def request(self, m, writer):
        try:
            if m.get("op") == "watch":
                self.watchers.add(writer)
                self.write(writer, dict(n=m.get("n"), ok=True, **self.snapshot()))
                for event in self.events.values():
                    self.write(writer, event)
                if time.time() - self.meter.data["at"] > 300:
                    self.spawn(self.usage(300))
                return
            op = getattr(self, f"op_{m.get('op')}", None)
            if not op:
                raise ValueError(f"I don't know the request {m.get('op')}")
            reply = dict(ok=True, **await op(m))
        except TimeoutError:
            reply = dict(ok=False, error="That took too long")
        except Exception as exc:
            if not isinstance(exc, (ValueError, RuntimeError)):
                print(f"{m.get('op')}: {exc!r}", file=sys.stderr)
            reply = dict(ok=False, error=str(exc) or type(exc).__name__)
        self.write(writer, dict(n=m.get("n"), **reply))

    async def client(self, reader, writer):
        self.clients.add(writer)
        try:
            while line := await reader.readline():
                try:
                    m = json.loads(line)
                    assert isinstance(m, dict)
                except (ValueError, AssertionError):
                    self.write(writer, dict(n=None, ok=False, error="That is not a request"))
                    continue
                self.spawn(self.request(m, writer))
        except (ValueError, OSError):
            pass  # A line over the limit, or the client went away.
        finally:
            self.clients.discard(writer)
            self.watchers.discard(writer)
            writer.close()

    # Life

    async def resume(self):
        self.engine = await self.choose_engine()
        for a in list(self.agents.values()):
            if a["state"] not in BUSY and not a.get("adopted"):
                continue
            if before := a.pop("aside", None):
                a["state"], a["activity"] = before
                if not a.get("adopted"):
                    continue
            try:
                await asyncio.wait_for(self.driver(a).attach(a, self.on(a["id"])), 30)
                if a["state"] in BUSY and not a.get("adopted"):
                    self.begin(a)
            except Exception as exc:
                print(f"attach {a['id']}: {exc!r}", file=sys.stderr)
                self.drop_requests(a)
                a.update(state="stopped", ended=time.time(), activity="Interrupted when Freefall closed", threads=1)
        self.save()

    async def upkeep(self, done):
        alone = time.monotonic()
        tried = 0
        while not done.is_set():
            busy = self.working() or self.jobs.working()
            if self.clients or busy:
                alone = time.monotonic()
            elif time.monotonic() - alone > EXIT_AFTER:
                done.set()
            now = time.time()
            every = 300 if busy else 1500  # Each reading starts both command line tools.
            if (busy or self.watchers) and now - self.meter.data["at"] > every and now - tried > 60:
                tried = now
                self.spawn(self.usage(every))
            if self.watchers:  # Somebody hears what they say.
                for p in self.plugins.due():
                    self.spawn(self.ask_plugins("tick", [p]))
            with suppress(TimeoutError):
                await asyncio.wait_for(done.wait(), 1)

    async def close(self):
        self.closing = True
        if self.watching:
            self.watching.cancel()
        for _, timer in self.questions.values():
            timer.cancel()
        self.save()
        for coro in [self.jobs.close(), *(d.close() for d in self.drivers.values())]:
            try:
                await asyncio.wait_for(coro, 10)
            except Exception as exc:
                print(f"close: {exc!r}", file=sys.stderr)
        if self.tasks:  # A usage read under way takes a second and then closes its processes itself.
            for task in (await asyncio.wait(self.tasks, timeout=5))[1]:
                task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)  # So their processes are closed too.
        for timer in (self.pending, self.saving):
            if timer:
                timer.cancel()


async def serve(crew, sock, done):
    server = await asyncio.start_unix_server(crew.client, sock, limit=1 << 22)
    os.chmod(sock, 0o600)
    try:
        await crew.resume()
        crew.watching = crew.spawn(crew.hooks.run())
        await crew.upkeep(done)
    finally:
        server.close()
        sock.unlink(missing_ok=True)
        await crew.close()
        for w in list(crew.clients):
            w.close()


async def main():
    state, sock = paths()
    sock.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock = open(f"{sock}.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return  # Another crew is serving.
    sock.unlink(missing_ok=True)  # Stale: whoever made it no longer holds the lock.
    done = asyncio.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(sig, done.set)
    await serve(Crew(state), sock, done)


if __name__ == "__main__":
    asyncio.run(main())
