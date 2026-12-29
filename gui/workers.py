"""Direct agent drivers: one shared `codex app-server`, one `claude` process per Claude agent."""

import asyncio
import json
import os
import shutil
import signal
import sys
import uuid
from contextlib import suppress
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from claude_cli import child_env

IDLE = 600  # Seconds an idle Claude process is kept.
CALL = 60


def claude_exe():
    return shutil.which("claude") or str(Path.home() / ".local/bin/claude")


def codex_exe():
    return shutil.which("codex") or "/usr/bin/codex"


def shorten(text, n=90):
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 1] + "…"


class Lines:
    """A child process that talks JSON lines."""

    proc = None

    async def spawn(self, *argv, cwd=None):
        self.errors = b""
        self.proc = await asyncio.create_subprocess_exec(
            *argv, cwd=cwd, env=child_env(), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE, limit=1 << 25, start_new_session=True)
        self.drain = asyncio.create_task(self._errors())

    async def _errors(self):
        while data := await self.proc.stderr.read(4096):
            self.errors = (self.errors + data)[-2000:]

    def alive(self):
        return self.proc is not None and self.proc.returncode is None

    def write(self, data):
        if not self.alive():
            raise RuntimeError("The agent process has stopped")
        self.proc.stdin.write(json.dumps(data).encode() + b"\n")

    async def read(self):
        while line := await self.proc.stdout.readline():
            with suppress(ValueError):
                return json.loads(line)
        return None

    async def close(self):
        if not self.proc:
            return
        if self.proc.returncode is None:
            self.proc.stdin.close()
            with suppress(TimeoutError):
                await asyncio.wait_for(self.proc.wait(), 3)
        # The group, so that commands the agent started go too.
        with suppress(ProcessLookupError, PermissionError):
            os.killpg(self.proc.pid, signal.SIGKILL)
        with suppress(TimeoutError):
            await asyncio.wait_for(self.proc.wait(), 3)
        self.drain.cancel()


class AppServer(Lines):
    """JSON-RPC to one `codex app-server`."""

    def __init__(self, message=lambda m: None, gone=lambda: None):
        self.message, self.gone = message, gone
        self.pending, self.ids, self.reader = {}, 0, None

    async def start(self):
        await self.spawn(codex_exe(), "app-server")
        self.reader = asyncio.create_task(self._read())
        await self.request("initialize", dict(clientInfo=dict(name="freefall", version="1")))
        self.write(dict(method="initialized"))

    async def _read(self):
        try:
            while (m := await self.read()) is not None:
                if "method" not in m:
                    future = self.pending.pop(m.get("id"), None)
                    if future and not future.done():
                        future.set_result(m)
                    continue
                try:
                    self.message(m)
                except Exception as exc:  # One odd message must not end the reader.
                    print(f"codex {m['method']}: {exc!r}", file=sys.stderr)
        finally:
            for future in self.pending.values():
                if not future.done():
                    future.set_exception(RuntimeError("Codex stopped"))
            self.gone()

    async def request(self, method, params):
        self.ids += 1
        n = self.ids
        future = self.pending[n] = asyncio.get_running_loop().create_future()
        self.write(dict(id=n, method=method, params=params))
        try:
            reply = await asyncio.wait_for(future, CALL)
        except TimeoutError:
            raise RuntimeError(f"Codex did not answer {method}") from None
        finally:
            self.pending.pop(n, None)
        if "error" in reply:
            raise RuntimeError(f"Codex: {reply['error'].get('message', 'failed')}"[:300])
        return reply["result"]

    async def close(self):
        if self.reader:
            self.reader.cancel()
            with suppress(asyncio.CancelledError):
                await self.reader
        await super().close()


class Driver:
    async def start(self, agent, prompt, on): raise NotImplementedError
    async def attach(self, agent, on):
        # The process died with the crew that owned it.
        raise RuntimeError("It is not running any more")
    async def send(self, agent, text, on): raise NotImplementedError
    async def stop(self, agent): pass
    async def reply(self, agent, request, yes=None, text=None): raise NotImplementedError
    async def close(self): pass


STEPS = {"pending": "todo", "inProgress": "doing", "completed": "done", "in_progress": "doing"}
ACCESS = dict(approvalPolicy="on-request", approvalsReviewer="auto_review", sandbox="workspace-write")


def words(text):
    return dict(type="text", text=text)


class Codex(Driver):
    def __init__(self):
        self.server = None
        self.lock = asyncio.Lock()
        self.threads = {}  # thread id -> state
        self.children = {}  # sub-agent thread id -> parent thread id

    async def connect(self):
        async with self.lock:
            if not self.server or not self.server.alive():
                server = AppServer(self.message, lambda: self.gone(server))
                try:
                    await server.start()
                except BaseException:
                    await server.close()
                    raise
                self.server = server
                for state in self.threads.values():
                    state["loaded"] = False
            return self.server

    def gone(self, server):
        if server is not self.server:
            return
        for state in self.threads.values():
            if state["turn"]:
                state["turn"] = None
                state["on"](dict(kind="state", state="failed", text="Codex stopped unexpectedly"))

    def track(self, thread, on, loaded):
        state = self.threads.setdefault(thread, dict(turn=None, last="", requests={}, ended=set()))
        state.update(on=on, loaded=loaded)
        return state

    async def start(self, agent, prompt, on):
        server = await self.connect()
        from usage import MODELS

        result = await server.request(
            "thread/start", dict(cwd=agent["dir"], model=MODELS[agent["model"]][0], ephemeral=False, **ACCESS))
        thread = result["thread"]["id"]
        agent["native"] = dict(thread=thread)
        self.track(thread, on, True)
        with suppress(RuntimeError):
            await server.request("thread/name/set", dict(threadId=thread, name=agent["name"]))
        await self.turn(agent, prompt)

    async def turn(self, agent, text):
        thread = agent["native"]["thread"]
        state = self.threads[thread]
        state["last"] = ""
        result = await self.server.request(
            "turn/start", dict(threadId=thread, input=[words(text)], effort=agent["effort"]))
        turn = result["turn"]["id"]
        if turn not in state["ended"]:
            state["turn"] = turn

    async def send(self, agent, text, on):
        server = await self.connect()
        thread = agent["native"]["thread"]
        state = self.track(thread, on, self.threads.get(thread, {}).get("loaded", False))
        if state["turn"]:
            try:
                await server.request(
                    "turn/steer", dict(threadId=thread, expectedTurnId=state["turn"], input=[words(text)]))
                return
            except RuntimeError:
                if state["turn"]:
                    raise  # Not the race with the turn's end.
        if not state["loaded"]:
            from usage import MODELS

            await server.request("thread/resume", dict(
                threadId=thread, cwd=agent["dir"], model=MODELS[agent["model"]][0], excludeTurns=True, **ACCESS))
            state["loaded"] = True
        await self.turn(agent, text)

    async def stop(self, agent):
        thread = (agent.get("native") or {}).get("thread")
        state = self.threads.get(thread)
        if state and state["turn"]:
            await self.server.request("turn/interrupt", dict(threadId=thread, turnId=state["turn"]))

    async def reply(self, agent, request, yes=None, text=None):
        state = self.threads.get(agent["native"]["thread"])
        if not state or request not in state["requests"]:
            raise RuntimeError("That request is no longer open")
        id, method, params = state["requests"].pop(request)
        if method == "item/tool/requestUserInput":
            result = dict(answers={q["id"]: dict(answers=[text or ("yes" if yes else "no")]) for q in params["questions"]})
        elif method == "item/permissions/requestApproval":
            result = dict(permissions=params["permissions"] if yes else {}, scope="turn")
        else:
            result = dict(decision="accept" if yes else "decline")
        self.server.write(dict(id=id, result=result))
        state["on"](dict(kind="request_done", id=request))

    async def close(self):
        if self.server:
            server, self.server = self.server, None
            await server.close()

    def message(self, m):
        method, p = m["method"], m.get("params") or {}
        thread = p.get("threadId") or (p.get("thread") or {}).get("id")
        root = self.children.get(thread, thread)
        state = self.threads.get(root)
        if "id" in m:
            return self.ask(m["id"], method, p, state)
        if not state:
            return
        on = state["on"]
        if method == "serverRequest/resolved":
            for request, (id, _, _) in list(state["requests"].items()):
                if id == p.get("requestId"):
                    del state["requests"][request]
                    on(dict(kind="request_done", id=request))
        elif thread != root:
            return  # A sub-agent's own progress is not the agent's.
        elif method == "turn/started":
            state["turn"] = p["turn"]["id"]
        elif method in ("item/started", "item/completed"):
            self.item(p["item"], method == "item/completed", state, root)
        elif method == "turn/plan/updated":
            on(dict(kind="plan", steps=[[s["step"], STEPS.get(s["status"], "todo")] for s in p["plan"]]))
        elif method == "thread/tokenUsage/updated":
            on(dict(kind="tokens", total=p["tokenUsage"]["total"]["totalTokens"]))
        elif method == "turn/completed":
            turn = p["turn"]
            state["ended"].add(turn["id"])
            state["turn"] = None
            state["requests"].clear()
            status, text = turn.get("status"), state["last"]
            if status == "failed":
                error = turn.get("error") or {}
                text = f"{error.get('codexErrorInfo') or ''} {error.get('message') or 'Codex failed'}".strip()
            kind = {"failed": "failed", "interrupted": "stopped"}.get(status, "done")
            on(dict(kind="state", state=kind, text=text))

    def item(self, item, done, state, root):
        on, kind = state["on"], item.get("type")
        activity = None
        if kind == "agentMessage" and done:
            state["last"] = item["text"]
            on(dict(kind="message", text=item["text"]))
        elif kind == "commandExecution":
            if done and item.get("status") == "declined":
                activity = f"Blocked: {item['command']}"
            elif not done:
                activity = f"Running {item['command']}"
        elif kind == "fileChange" and not done:
            activity = "Editing " + ", ".join(Path(c["path"]).name for c in item["changes"])
        elif kind == "webSearch" and not done:
            activity = "Searching the web"
        elif kind == "mcpToolCall" and not done:
            activity = f"Using {item.get('tool')}"
        elif kind == "collabAgentToolCall":
            for child in item.get("receiverThreadIds") or ():
                self.children[child] = root
            running = state.setdefault("running", set())
            for child, s in (item.get("agentsStates") or {}).items():
                (running.add if s.get("status") in ("pendingInit", "running") else running.discard)(child)
            on(dict(kind="threads", count=1 + len(running)))
            if not done:
                activity = "Working with a helper agent"
        if activity:
            on(dict(kind="activity", text=shorten(activity)))

    def ask(self, id, method, p, state):
        options = None
        if state and method == "item/tool/requestUserInput":
            kind = "question"
            text = " ".join(q["question"] for q in p["questions"])
            options = [o["label"] for o in p["questions"][0].get("options") or ()] or None
        elif state and method == "item/commandExecution/requestApproval":
            kind, text = "approval", f"Run {shorten(p.get('command') or p.get('reason') or 'a command', 200)}?"
        elif state and method == "item/fileChange/requestApproval":
            kind, text = "approval", shorten(p.get("reason") or "Change files outside the project folder?", 200)
        elif state and method == "item/permissions/requestApproval":
            kind, text = "approval", shorten(p.get("reason") or "Give the agent more access?", 200)
        else:  # Never leave the server waiting.
            self.server.write(dict(id=id, error=dict(code=-32601, message="Not supported")))
            return
        request = f"r{id}"
        state["requests"][request] = id, method, p
        event = dict(kind="request", id=request, type=kind, text=text)
        if options:
            event["options"] = options
        state["on"](event)


def doing(name, data):
    path = Path(str(data.get("file_path") or data.get("notebook_path") or "")).name
    if name == "Bash":
        return f"Running {data.get('command', '')}"
    if name in ("Edit", "Write", "NotebookEdit"):
        return f"Editing {path}"
    if name == "Read":
        return f"Reading {path}"
    if name in ("Grep", "Glob"):
        return "Searching the files"
    if name in ("WebSearch", "WebFetch"):
        return "Searching the web"
    if name in ("Agent", "Task"):
        return f"Helper agent: {data.get('description', 'working')}"
    return f"Using {name}"


class Session(Lines):
    """One Claude agent's process and what its current turn has shown."""

    def __init__(self):
        self.busy = self.interrupted = False
        self.requests, self.queued, self.tasks = {}, set(), set()
        self.tokens, self.todos = {}, {}
        self.last = ""
        self.reader = self.idle = self.settle = None

    def control(self, subtype):
        self.write(dict(type="control_request", request_id=f"{subtype}-{uuid.uuid4().hex[:8]}",
                        request=dict(subtype=subtype)))

    def user(self, text):
        id = str(uuid.uuid4())
        self.queued.add(id)  # Until the CLI echoes it back, its turn has not begun.
        self.write(dict(type="user", uuid=id, message=dict(role="user", content=text), parent_tool_use_id=None))

    def answer(self, id, **response):
        self.write(dict(type="control_response", response=dict(subtype="success", request_id=id, response=response)))

    async def close(self):
        for task in (self.idle, self.settle, self.reader):
            if task and task is not asyncio.current_task():
                task.cancel()
        await super().close()


class ClaudeCode(Driver):
    def __init__(self):
        self.sessions = {}  # agent id -> Session
        self.closing = set()

    async def open(self, agent, on, resume):
        from usage import MODELS

        s = Session()
        await s.spawn(
            claude_exe(), "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
            "--replay-user-messages", "--permission-mode", "auto", "--permission-prompt-tool", "stdio",
            "--model", MODELS[agent["model"]][0], "--effort", agent["effort"],
            "--resume" if resume else "--session-id", agent["native"]["session"], cwd=agent["dir"])
        s.on = on
        s.control("initialize")
        s.reader = asyncio.create_task(self.follow(agent["id"], s))
        self.sessions[agent["id"]] = s
        return s

    async def start(self, agent, prompt, on):
        agent["native"] = dict(session=str(uuid.uuid4()))
        s = await self.open(agent, on, False)
        s.busy = True
        s.user(prompt)

    async def send(self, agent, text, on):
        s = self.sessions.get(agent["id"])
        if not s or not s.alive():
            s = await self.open(agent, on, True)
        s.on = on
        if s.idle:
            s.idle.cancel()
        if not s.busy:
            s.busy, s.interrupted, s.last = True, False, ""
        s.user(text)

    async def stop(self, agent):
        s = self.sessions.get(agent["id"])
        if s and s.alive() and s.busy:
            s.interrupted = True
            s.queued.clear()
            s.control("interrupt")
            if s.settle:  # Held after its result: nothing more will come.
                s.settle.cancel()
                self.finish(agent["id"], s, "stopped", s.last)

    async def reply(self, agent, request, yes=None, text=None):
        s = self.sessions.get(agent["id"])
        if not s or request not in s.requests:
            raise RuntimeError("That request is no longer open")
        tool, data = s.requests.pop(request)
        if tool == "AskUserQuestion" and (text or yes):
            answers = {q["question"]: text or "yes" for q in data["questions"]}
            s.answer(request, behavior="allow", updatedInput=dict(questions=data["questions"], answers=answers))
        elif yes:
            s.answer(request, behavior="allow", updatedInput=data)
        else:
            s.answer(request, behavior="deny", message=text or "The user said no.")
        s.on(dict(kind="request_done", id=request))

    async def close(self):
        sessions, self.sessions = list(self.sessions.values()), {}
        await asyncio.gather(*(s.close() for s in sessions), *self.closing)

    async def follow(self, id, s):
        while (ev := await s.read()) is not None:
            try:
                self.event(id, s, ev)
            except Exception as exc:
                print(f"claude {ev.get('type')}: {exc!r}", file=sys.stderr)
        if s.busy:
            why = s.errors.decode(errors="replace").strip().splitlines()
            self.finish(id, s, "failed", "Claude Code stopped unexpectedly. " + (why[-1][:200] if why else ""))

    def finish(self, id, s, state, text):
        s.busy = False
        s.requests.clear()
        s.queued.clear()

        def expire():
            if self.sessions.get(id) is s and not s.busy:
                del self.sessions[id]
                task = asyncio.create_task(s.close())
                self.closing.add(task)
                task.add_done_callback(self.closing.discard)

        if s.idle:
            s.idle.cancel()
        s.idle = asyncio.get_running_loop().call_later(IDLE, expire)
        s.on(dict(kind="state", state=state, text=text))

    def event(self, id, s, ev):
        kind, sub = ev.get("type"), ev.get("subtype")
        if kind == "control_request":
            return self.ask(s, ev["request_id"], ev["request"])
        if kind == "control_cancel_request":
            if s.requests.pop(ev.get("request_id"), None):
                s.on(dict(kind="request_done", id=ev["request_id"]))
            return
        if kind == "user" and ev.get("uuid") in s.queued:
            s.queued.discard(ev["uuid"])
            if not s.busy:
                s.busy = True
        elif kind == "system" and sub == "permission_denied":
            what = (ev.get("tool_input") or {}).get("command") or ev.get("tool_name") or "an action"
            s.on(dict(kind="activity", text=shorten(f"Blocked: {what}")))
        elif kind == "system" and sub in ("task_started", "task_notification"):
            # Only helper agents count. A dev server left running must not keep the agent busy.
            if sub == "task_started" and "agent" in str(ev.get("task_type")):
                s.tasks.add(ev["task_id"])
            elif sub == "task_notification":
                s.tasks.discard(ev["task_id"])
            s.on(dict(kind="threads", count=1 + len(s.tasks)))
        elif kind == "assistant" and not ev.get("parent_tool_use_id"):
            if s.settle:  # It went on by itself.
                s.settle.cancel()
                s.settle = None
            s.busy = True
            self.assistant(s, ev["message"])
        elif kind == "result":
            text = ev.get("result") or "; ".join(map(str, ev.get("errors") or ())) or s.last
            if s.interrupted:
                state = "stopped"
            else:
                state = "failed" if ev.get("is_error") else "done"
            if state == "done" and (s.queued or s.tasks):
                # Another turn follows: a steer that came too late, or a helper still running.
                s.settle = asyncio.get_running_loop().call_later(
                    600 if s.tasks else 30, self.finish, id, s, state, text)
                return
            if s.settle:
                s.settle.cancel()
                s.settle = None
            if s.busy:
                self.finish(id, s, state, text)

    def assistant(self, s, message):
        use = message.get("usage") or {}
        s.tokens[message.get("id")] = sum(
            use.get(k) or 0 for k in
            ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
        s.on(dict(kind="tokens", total=sum(s.tokens.values())))
        for block in message.get("content") or ():
            if block.get("type") == "text" and block["text"].strip():
                s.last = block["text"]
                s.on(dict(kind="message", text=block["text"]))
            elif block.get("type") == "tool_use":
                name, data = block["name"], block.get("input") or {}
                if name == "TodoWrite":
                    steps = [[t["content"], STEPS.get(t["status"], "todo")] for t in data.get("todos", ())]
                    s.on(dict(kind="plan", steps=steps))
                elif name in ("TaskCreate", "TaskUpdate"):
                    if name == "TaskCreate":
                        s.todos[str(len(s.todos) + 1)] = [data.get("subject", ""), "todo"]
                    elif (step := s.todos.get(str(data.get("taskId")))) and data.get("status"):
                        step[1] = STEPS.get(data["status"], "todo")
                    s.on(dict(kind="plan", steps=list(s.todos.values())))
                else:
                    s.on(dict(kind="activity", text=shorten(doing(name, data))))

    def ask(self, s, id, request):
        if request.get("subtype") != "can_use_tool":
            s.write(dict(type="control_response", response=dict(subtype="error", request_id=id, error="Not supported")))
            return
        tool, data = request["tool_name"], request.get("input") or {}
        s.requests[id] = tool, data
        if tool == "AskUserQuestion":
            options = [o["label"] for o in data["questions"][0].get("options") or ()]
            event = dict(type="question", text=" ".join(q["question"] for q in data["questions"]))
            if options:
                event["options"] = options
        else:
            what = data.get("command") or data.get("file_path") or data.get("url") or ""
            event = dict(type="approval", text=shorten(f"Allow {tool} {what}".strip(), 200) + "?")
        s.on(dict(kind="request", id=id, **event))
