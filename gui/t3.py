"""Runs Freefall agents as real threads in the running T3 Code app (Effect RPC as JSON over /ws)."""

import asyncio
import json
import os
import shutil
import time
import uuid
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, urlsplit

import winpaths

import httpx
from websockets.asyncio.client import connect

RUNTIME = Path.home() / ".t3/userdata/server-runtime.json"
CLI = [str(Path.home() / ".t3/bin/t3")]
PROJECT_DIR = winpaths.projects()
if winpaths.native_t3():
    RUNTIME = PROJECT_DIR.parent / ".t3/userdata/server-runtime.json"
    CLI = [os.environ["FREEFALL_T3_WINDOWS_CLI"]]
CLOSED = "T3 Code was closed"
GONE_AFTER = 20.0
# T3 lets Codex and Claude screen risky actions themselves in this mode
RUNTIME_MODE = "auto"
MODELS = {  # key -> (T3 provider instance, model id)
    "astra": ("codex", "gpt-6.3-astra"),
    "sol": ("codex", "gpt-6.2-sol"),
    "terra": ("codex", "gpt-6.1-terra"),
    "opus": ("claudeAgent", "claude-opus-5-6"),
    "sonnet": ("claudeAgent", "claude-sonnet-5-6"),
    "haiku": ("claudeAgent", "claude-haiku-5-5"),
}
EFFORT_OPTION = {"codex": "reasoningEffort", "claudeAgent": "effort"}
ACTIVE = ("preparing", "starting", "running", "waiting")
# wire "type" of an event -> projection list it updates
EVENTS = {
    "run.created": "runs",
    "run.updated": "runs",
    "message.updated": "messages",
    "turn-item.updated": "turnItems",
    "runtime-request.updated": "runtimeRequests",
    "plan.updated": "plans",
    "provider-turn.updated": "providerTurns",
    "subagent.updated": "subagents",
}
STEPS = {"pending": "todo", "running": "doing", "completed": "done"}


def _runtime():
    info = json.loads(RUNTIME.read_text())
    if winpaths.native_t3():
        # A native PID has no meaning in the guest. The descriptor call checks liveness.
        origin = urlsplit(info["origin"])
        if origin.scheme != "http" or origin.hostname not in ("127.0.0.1", "localhost", "::1") or origin.username:
            raise ValueError("Expected a local T3 server")
    else:
        os.kill(info["pid"], 0)
    return info


async def _descriptor():
    async with httpx.AsyncClient(timeout=1, trust_env=False) as http:
        response = await http.get(_runtime()["origin"] + "/.well-known/t3/environment")
        response.raise_for_status()
        return response.json()


async def available() -> bool:
    try:
        async with asyncio.timeout(1):
            found = await _descriptor()
        return found.get("orchestrationProtocolVersion") == 2 and os.access(CLI[0], os.X_OK)
    except Exception:
        return False


def open_command(environment_id=None, thread_id=None):
    """The link and command that show a thread; without one, just raise the app."""
    if environment_id and thread_id:
        url = f"t3code://threads/{environment_id}/{thread_id}"
        return url, ["xdg-open", url]
    return None, [shutil.which("t3code") or "t3code"]


async def open_app(agent=None):
    native = (agent or {}).get("native") or {}
    thread_id = native.get("threadId")
    environment_id = native.get("environmentId")
    if not thread_id:
        # The app has no link to a project, so show the newest thread of the Freefall project.
        t3 = T3()
        try:
            environment_id = (await _descriptor())["environmentId"]
            thread_id = await t3.newest_thread()
        except Exception:
            pass  # T3 is not running yet: just start the app
        finally:
            await t3.close()
    url, argv = open_command(environment_id, thread_id)
    if winpaths.native_t3():
        from winbridge import request
        await asyncio.to_thread(request, "t3", url=url)
        return
    process = await asyncio.create_subprocess_exec(
        *argv, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL, start_new_session=True,
        # Set in a terminal inside T3 Code, where it makes the app start as plain Node.
        env={k: v for k, v in os.environ.items() if k != "ELECTRON_RUN_AS_NODE"})
    if argv[0] == "xdg-open":
        try:
            async with asyncio.timeout(3):
                if await process.wait():
                    raise RuntimeError("Could not open T3 Code")
        except TimeoutError:
            pass  # it had to start the app, and stays for as long as that runs


def _line(text, limit=90):
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _activity(item):
    kind = item.get("type")
    if kind == "command_execution":
        if item.get("input") == "Preparing workspace":  # T3's own setup row, not a command
            return "Preparing workspace"
        return "Running " + str(item.get("input") or "a command")
    if kind == "file_change":
        return "Editing " + Path(item.get("fileName") or "a file").name
    if kind == "web_search":
        return "Searching the web " + ", ".join(item.get("patterns") or [])
    if kind == "file_search":
        return "Searching files " + str(item.get("pattern") or "")
    if kind == "subagent":
        return "Running a sub-agent: " + str(item.get("title") or item.get("prompt") or "")
    if kind == "reasoning":
        return "Thinking"
    if kind == "dynamic_tool":
        return item.get("title") or "Using " + str(item.get("toolName") or "a tool")
    return None


class Follow:
    """One thread's projection, and what has already been told to `on`."""

    def __init__(self, thread_id, on, prime):
        self.thread_id, self.on, self.prime = thread_id, on, prime
        self.data = {name: {} for name in EVENTS.values()}
        self.messages, self.activities, self.requests = set(), set(), set()
        self.plan = self.tokens = self.state = None
        self.threads = 1
        self.loaded = self.quiet = False
        self.error = None
        self.changed = asyncio.Event()

    def item(self, entry):
        if not isinstance(entry, dict):
            return
        if entry.get("kind") == "snapshot":
            projection = entry["projection"]
            for name, rows in self.data.items():
                rows.clear()
                rows.update({row["id"]: row for row in projection.get(name) or [] if "id" in row})
            if self.prime:  # history from before we followed is not news
                self.messages.update(m["id"] for m in self.data["messages"].values() if not m.get("streaming"))
                self.activities.update((i["id"], _activity(i)) for i in self.data["turnItems"].values())
                self.prime = False
            self.loaded, self.error = True, None
        elif entry.get("kind") == "event":
            event = entry.get("event") or {}
            name, payload = EVENTS.get(event.get("type")), event.get("payload")
            if event.get("type") == "thread.deleted":
                self.fail("The thread was deleted in T3 Code")
                return
            if not name or not isinstance(payload, dict) or "id" not in payload:
                return
            self.data[name][payload["id"]] = payload
        else:
            return
        self.tell()
        self.changed.set()

    def fail(self, text):
        self.error = text
        if self.state is None or self.state[0] in ("working", "waiting"):
            self.state = ("failed", None)
            self.on({"kind": "state", "state": "failed", "text": text})
        self.changed.set()

    def in_tool(self, run_id):
        return any(i.get("status") == "running" and i.get("runId") == run_id
                   and i.get("type") in ("command_execution", "file_change", "web_search", "file_search", "dynamic_tool")
                   for i in self.data["turnItems"].values())

    def runs(self):
        return sorted(self.data["runs"].values(), key=lambda run: run.get("ordinal", 0))

    def active_run(self):
        return next((run for run in reversed(self.runs()) if run.get("status") in ACTIVE), None)

    def final_text(self, run):
        said = [m for m in self.data["messages"].values()
                if m.get("runId") == run["id"] and m.get("role") == "assistant" and m.get("text")]
        return max(said, key=lambda m: m.get("createdAt", ""))["text"] if said else ""

    def failure(self, run):
        for item in self.data["turnItems"].values():
            if item.get("type") == "error" and item.get("runId") == run["id"]:
                return (item.get("failure") or {}).get("message") or "The agent run failed in T3 Code"
        return "The agent run failed in T3 Code"

    def tell(self):
        for message in sorted(self.data["messages"].values(), key=lambda m: m.get("createdAt", "")):
            if (message.get("role") == "assistant" and not message.get("streaming")
                    and message.get("text") and message["id"] not in self.messages):
                self.messages.add(message["id"])
                self.on({"kind": "message", "text": message["text"]})
        for item in sorted(self.data["turnItems"].values(), key=lambda i: i.get("ordinal", 0)):
            text = _activity(item)
            if text and (item["id"], text) not in self.activities:
                self.activities.add((item["id"], text))
                self.on({"kind": "activity", "text": _line(text)})
        plans = [p for p in self.data["plans"].values() if p.get("kind") == "todo_list"]
        if plans:
            steps = [[s.get("text", ""), STEPS.get(s.get("status"), "todo")] for s in plans[-1].get("steps") or []]
            if steps != self.plan:
                self.plan = steps
                self.on({"kind": "plan", "steps": steps})
        self.tell_tokens()
        threads = 1 + sum(s.get("status") in ("pending", "running", "waiting") for s in self.data["subagents"].values())
        if threads != self.threads:
            self.threads = threads
            self.on({"kind": "threads", "count": threads})
        self.tell_requests()
        self.tell_state()

    def tell_tokens(self):
        total, largest = 0, 0
        for turn in self.data["providerTurns"].values():
            context = turn.get("tokenUsage") or {}
            usage = turn.get("turnTokenUsage") or context
            total += (usage.get("inputTokens") or 0) + (usage.get("outputTokens") or 0)
            largest = max(largest, context.get("usedTokens") or 0)
        total = total or largest
        if total and total != self.tokens:
            self.tokens = total
            self.on({"kind": "tokens", "total": total})

    def request_item(self, request_id):
        return next((i for i in self.data["turnItems"].values() if i.get("requestId") == request_id
                     and i.get("type") in ("approval_request", "user_input_request")), None)

    def tell_requests(self):
        pending = {
            r["id"] for r in self.data["runtimeRequests"].values()
            if r.get("status") == "pending" and (r.get("responseCapability") or {}).get("type") != "not_resumable"}
        for request_id in sorted(self.requests - pending):
            self.requests.discard(request_id)
            self.on({"kind": "request_done", "id": request_id})
        for request_id in sorted(pending - self.requests):
            item = self.request_item(request_id)
            if not item:  # its text arrives in a later event
                continue
            event = {"kind": "request", "id": request_id}
            if item["type"] == "approval_request":
                event["type"] = "approval"
                event["text"] = item.get("prompt") or item.get("reason") or item.get("title") or item.get("requestKind") or "Approve?"
            else:
                questions = item.get("questions") or []
                event["type"] = "question"
                event["text"] = "\n".join(q.get("question", "") for q in questions)
                if questions and questions[0].get("options"):
                    event["options"] = [o.get("label", "") for o in questions[0]["options"]]
            self.requests.add(request_id)
            self.on(event)

    def tell_state(self):
        runs = [r for r in self.runs() if r.get("status") not in ("queued", "rolled_back")]
        if not runs:
            return
        run = runs[-1]
        status, text = run.get("status"), ""
        if status in ACTIVE:
            state = "waiting" if self.requests else "working"
        elif status == "completed":
            state, text = "done", self.final_text(run)
        elif status == "failed":
            state, text = "failed", self.failure(run)
        elif status in ("interrupted", "cancelled"):
            state = "stopped"
        else:
            return
        if (state, run["id"]) != self.state:
            self.state = (state, run["id"])
            if not (self.quiet and state == "failed"):
                self.on({"kind": "state", "state": state, "text": text})


class T3:
    def __init__(self):
        self.http = httpx.AsyncClient(timeout=10, trust_env=False)
        self.session = None  # {"sessionId", "token", "expiresAt"}, in memory only
        self.ws = None
        self.tasks = set()
        self.follows = {}  # thread id -> Follow
        self.streams = {}  # request id -> Follow
        self.calls = {}  # request id -> Future
        self.serial = 0
        self.closed = False
        self.reconnecting = False
        self.auth_lock, self.ws_lock, self.project_lock = asyncio.Lock(), asyncio.Lock(), asyncio.Lock()

    # -- auth and transport

    async def _cli(self, *args):
        process = await asyncio.create_subprocess_exec(
            *CLI, "auth", "session", *args, stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        try:
            async with asyncio.timeout(30):
                out, _ = await process.communicate()
        finally:
            if process.returncode is None:
                process.kill()
        if process.returncode:
            raise RuntimeError("The T3 Code command line could not manage a session")
        return out.decode()

    async def _token(self):
        async with self.auth_lock:
            if self.session and datetime.fromisoformat(self.session["expiresAt"]).timestamp() < time.time() + 60:
                self.session = None
            if not self.session:
                out = await self._cli(
                    "issue", "--scope", "orchestration:read", "--scope", "orchestration:operate",
                    "--ttl", "12h", "--label", "Freefall", "--json")
                try:
                    self.session = json.loads(out[out.index("{"):])
                except ValueError:
                    raise RuntimeError("T3 Code did not give Freefall a session") from None
            return self.session["token"]

    async def _http(self, method, path, body=None):
        for attempt in range(2):
            token = await self._token()
            response = await self.http.request(
                method, _runtime()["origin"] + path, json=body, headers={"Authorization": f"Bearer {token}", "x-t3-orchestration-protocol": "2"})
            if response.status_code != 401 or attempt:
                break
            self.session = None
        if response.is_error:
            raise RuntimeError(f"T3 Code refused the request ({response.status_code})")
        return response.json()

    async def _connect(self):
        async with self.ws_lock:
            if self.closed:
                raise RuntimeError("The T3 driver is closed")
            if self.ws:
                return self.ws
            ticket = (await self._http("POST", "/api/auth/websocket-ticket"))["ticket"]
            origin = _runtime()["origin"].replace("http", "ws", 1)
            ws = await connect(
                f"{origin}/ws?orchestrationProtocol=2&wsTicket={quote(ticket, safe='')}",
                max_size=None, open_timeout=10, close_timeout=2, proxy=None)
            self.ws = ws
            self._spawn(self._read(ws))
            return ws

    def _spawn(self, coroutine):
        task = asyncio.create_task(coroutine)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def _request(self, ws, tag, payload, register):
        self.serial += 1
        rid = str(self.serial)
        register(rid)
        await ws.send(json.dumps({"_tag": "Request", "id": rid, "tag": tag, "payload": payload, "headers": []}))
        return rid

    async def _rpc(self, tag, payload, timeout=30):
        future = asyncio.get_running_loop().create_future()
        try:
            async with asyncio.timeout(timeout):
                ws = await self._connect()
                await self._request(ws, tag, payload, lambda rid: self.calls.__setitem__(rid, future))
                return await future
        except TimeoutError:
            raise RuntimeError("T3 Code did not answer in time") from None
        except RuntimeError:
            raise
        except Exception:
            raise RuntimeError("Could not talk to T3 Code") from None

    def _command(self, kind, thread_id, **fields):
        return self._rpc("orchestration.dispatchCommand",
                         {"type": kind, "commandId": str(uuid.uuid4()), "threadId": thread_id, **fields})

    async def _read(self, ws):
        try:
            async for raw in ws:
                messages = json.loads(raw)
                for message in messages if isinstance(messages, list) else [messages]:
                    await self._receive(ws, message)
        except Exception:
            pass
        finally:
            self._dropped(ws)

    async def _receive(self, ws, message):
        tag, rid = message.get("_tag"), str(message.get("requestId"))
        if tag == "Chunk":
            follow = self.streams.get(rid)
            if follow:
                for entry in message.get("values") or []:
                    try:
                        follow.item(entry)
                    except Exception as error:  # T3 updates itself: one odd record must not end the stream
                        print(f"t3: skipped a record ({type(error).__name__})", flush=True)
            await ws.send(json.dumps({"_tag": "Ack", "requestId": rid}))
        elif tag == "Exit":
            exit_ = message.get("exit") or {}
            future, follow = self.calls.pop(rid, None), self.streams.pop(rid, None)
            if exit_.get("_tag") == "Success":
                if future and not future.done():
                    future.set_result(exit_.get("value"))
                return
            causes = exit_.get("cause") or [{}]
            error = causes[0].get("error") or causes[0].get("defect") or {}
            text = _line((error.get("message") if isinstance(error, dict) else error) or "T3 Code reported an error", 300)
            if future and not future.done():
                future.set_exception(RuntimeError(text))
            if follow:
                self.follows.pop(follow.thread_id, None)
                follow.fail(text)
        elif tag in ("Defect", "ClientProtocolError"):
            await ws.close()

    def _dropped(self, ws):
        if self.ws is not ws:
            return
        self.ws = None
        self.streams.clear()
        for future in self.calls.values():
            if not future.done():
                future.set_exception(RuntimeError("Lost the connection to T3 Code"))
        self.calls.clear()
        if self.follows and not self.closed and not self.reconnecting:
            self.reconnecting = True
            self._spawn(self._reconnect())

    async def _reconnect(self):
        delay, gone_since = 0.5, None
        try:
            while self.follows and not self.closed:
                await asyncio.sleep(delay)
                delay = min(delay * 2, 5)
                if await available():
                    gone_since = None
                    try:
                        async with asyncio.timeout(15):
                            ws = await self._connect()
                            for follow in list(self.follows.values()):
                                await self._subscribe(ws, follow)
                        if self.ws is ws:
                            return
                    except Exception:
                        pass
                    continue
                gone_since = gone_since or time.monotonic()
                if time.monotonic() - gone_since >= GONE_AFTER:
                    for follow in list(self.follows.values()):
                        follow.fail(CLOSED)
        finally:
            self.reconnecting = False

    # -- threads

    async def _subscribe(self, ws, follow):
        await self._request(ws, "orchestration.subscribeThread", {"threadId": follow.thread_id},
                            lambda rid: self.streams.__setitem__(rid, follow))

    async def _until(self, follow, ready, timeout):
        async with asyncio.timeout(timeout):
            while not ready():
                if follow.error:
                    raise RuntimeError(follow.error)
                follow.changed.clear()
                await follow.changed.wait()

    async def _follow(self, agent, on=None):
        thread_id = (agent.get("native") or {}).get("threadId")
        if not thread_id:
            raise RuntimeError("This agent has no T3 thread")
        follow = self.follows.get(thread_id)
        if follow and not follow.error:
            follow.on = on or follow.on
            return follow
        follow = Follow(thread_id, on or (lambda event: None), prime=True)
        try:
            ws = await self._connect()
            self.follows[thread_id] = follow
            await self._subscribe(ws, follow)
            await self._until(follow, lambda: follow.loaded, 30)
        except (Exception, asyncio.CancelledError) as error:
            self.detach(agent)
            if isinstance(error, (RuntimeError, asyncio.CancelledError)):
                raise
            raise RuntimeError("Could not follow the thread in T3 Code") from None
        return follow

    # -- projects

    async def _projects(self):
        return [p for p in (await self._http("GET", "/api/projects"))["projects"] if not p.get("deletedAt")]

    async def _project(self, directory):
        directory = Path(directory or PROJECT_DIR).expanduser().resolve()
        home = PROJECT_DIR.resolve()
        ours = directory == home or home in directory.parents
        root = home if ours else directory
        async with self.project_lock:
            projects = await self._projects()
            wanted = [root] if ours else [root, *root.parents]
            for path in wanted:
                for project in projects:
                    if winpaths.same_workspace(project["workspaceRoot"], path):
                        return project["id"]
            root.mkdir(parents=True, exist_ok=True)
            created = await self._http("POST", "/api/projects/mutate", {
                "type": "project.create", "commandId": str(uuid.uuid4()), "projectId": str(uuid.uuid4()),
                "title": "Freefall" if ours else root.name or "root", "workspaceRoot": winpaths.to_windows(root),
                "createWorkspaceRootIfMissing": True})
            return created["id"]

    async def resolve_thread(self, query):
        """Look up an existing thread without creating a project or dispatching a command."""
        shell = await self._http("GET", "/api/orchestration/shell")
        threads = [t for t in shell["threads"] if not t.get("deletedAt") and not t.get("archivedAt")]
        def title(t):
            return " ".join((t.get("title") or "").casefold().split())
        want = " ".join(query.casefold().split())
        matches = ([t for t in threads if t["id"] == query]
                   or [t for t in threads if title(t) == want]
                   or [t for t in threads if want and want in title(t)])
        if not matches:
            raise ValueError("No unarchived T3 thread matches " + query)
        if len(matches) != 1:
            choices = ", ".join(f"{t['title']} ({t['id']})" for t in matches[:5])
            raise ValueError("Several T3 threads match. Choose one by ID: " + choices)
        t = matches[0]
        selection = t.get("modelSelection") or {}
        instance = selection.get("instanceId") or t.get("providerInstanceId")
        key = next((k for k, pair in MODELS.items() if pair == (instance, selection.get("model"))), None)
        if not key:
            raise ValueError("Freefall does not support this thread's model")
        effort = next((o["value"] for o in selection.get("options") or []
                       if o.get("id") == EFFORT_OPTION[instance]), "default")
        roots = {p["id"]: p["workspaceRoot"] for p in await self._projects()}
        native = dict(threadId=t["id"], projectId=t["projectId"], environmentId=(await _descriptor())["environmentId"])
        return dict(native=native, model=key, effort=effort, task=t.get("title") or "T3 thread",
                    dir=winpaths.to_linux(t.get("worktreePath") or roots.get(t["projectId"], "")))

    def detach(self, agent):
        """Drop the local subscription only. Never interrupt the provider run."""
        follow = self.follows.pop(agent["native"]["threadId"], None)
        for rid, stream in list(self.streams.items()):
            if stream is follow:
                del self.streams[rid]

    async def newest_thread(self):
        """Id of the latest thread in the Freefall project, or None."""
        projects = {p["id"] for p in await self._projects()
                    if winpaths.same_workspace(p["workspaceRoot"], PROJECT_DIR.resolve())}
        shell = await self._http("GET", "/api/orchestration/shell")
        threads = [t for t in shell.get("threads") or [] if t.get("projectId") in projects]
        return max(threads, key=lambda t: t.get("updatedAt", ""))["id"] if threads else None

    # -- Driver

    async def start(self, agent: dict, prompt: str, on):
        key = agent.get("model")
        if key not in MODELS:
            raise RuntimeError(f"T3 Code has no model called {key}")
        instance, model = MODELS[key]
        try:
            environment = (await _descriptor())["environmentId"]
            project_id = await self._project(agent.get("dir"))
        except RuntimeError:
            raise
        except Exception:
            raise RuntimeError("Could not reach T3 Code") from None
        if winpaths.native_t3() and agent.get("dir"):
            # Translate only Freefall's generated preamble. Leave the user's words intact.
            directory = agent["dir"]
            prompt = prompt.replace("Work in this folder: " + directory + "\n",
                                    "Work in this folder: " + winpaths.to_windows(directory) + "\n", 1)
        thread_id = str(uuid.uuid4())
        await self._rpc("orchestration.launchThread", {
            "commandId": str(uuid.uuid4()), "threadId": thread_id, "projectId": project_id,
            "title": agent.get("name") or "Freefall agent", "generateTitle": False,
            "modelSelection": {"instanceId": instance, "model": model, "options": [
                {"id": EFFORT_OPTION[instance], "value": agent.get("effort") or "medium"}]},
            "runtimeMode": RUNTIME_MODE, "interactionMode": "default", "workspaceStrategy": {"type": "root"},
            "creationSource": "server",
            "initialMessage": {"messageId": str(uuid.uuid4()), "text": prompt, "attachments": []},
        }, timeout=60)
        agent["native"] = {"threadId": thread_id, "projectId": project_id, "environmentId": environment}
        follow = Follow(thread_id, on, prime=False)
        follow.quiet = True  # a failed start is raised, not also reported as an event
        started = lambda: any(r.get("status") not in ("preparing", "queued", "starting") for r in follow.runs())
        try:
            ws = await self._connect()
            self.follows[thread_id] = follow
            await self._subscribe(ws, follow)
            await self._until(follow, started, 90)
            if follow.runs()[-1]["status"] == "failed":
                raise RuntimeError(follow.failure(follow.runs()[-1]))
        except Exception as error:
            self.follows.pop(thread_id, None)
            # The caller will fall back to another engine, so this run must not go on as well.
            run = follow.active_run()
            if run:
                try:
                    await self._command("run.interrupt", thread_id, runId=run["id"])
                except RuntimeError:
                    pass
            if isinstance(error, RuntimeError):
                raise
            raise RuntimeError("The agent did not start in T3 Code") from None
        follow.quiet = False

    async def attach(self, agent: dict, on):
        await self._follow(agent, on)

    async def send(self, agent: dict, text: str, on, cut=False):
        # Not `_follow(agent, on)`: that would report the previous turn's end a second time.
        follow = await self._follow(agent)
        follow.on = on
        message_id = str(uuid.uuid4())
        fields = {"messageId": message_id, "text": text, "attachments": [],
                  "createdBy": "user", "creationSource": "server"}
        run = follow.active_run()
        if run and not cut and agent.get("model") in ("opus", "sonnet", "haiku") and follow.in_tool(run["id"]):
            self._spawn(self._after_tool(agent, follow, run["id"], text, on))
            return
        if run:
            try:
                if run["status"] in ("preparing", "starting"):
                    await self._until(follow, lambda: follow.data["runs"][run["id"]]["status"]
                                      not in ("preparing", "starting"), 60)
                await self._command("message.dispatch", follow.thread_id, deliveryIntent="steer",
                                    dispatchMode={"type": "steer_active", "targetRunId": run["id"]}, **fields)
                return
            except (RuntimeError, TimeoutError):
                if follow.active_run():
                    raise RuntimeError("T3 Code could not steer the running agent") from None
        await self._command("message.dispatch", follow.thread_id, deliveryIntent="auto",
                            dispatchMode={"type": "start_immediately"}, **fields)
        try:  # so that a stop right after this finds the new run
            await self._until(follow, lambda: any(r.get("userMessageId") == message_id for r in follow.runs()), 15)
        except TimeoutError:
            raise RuntimeError("T3 Code took the message but did not start a new turn") from None

    async def _after_tool(self, agent, follow, run_id, text, on):
        """T3 hands Claude a message at once, which cuts off the command it is running. Wait for its end."""
        with suppress(TimeoutError, RuntimeError):
            await self._until(follow, lambda: not follow.in_tool(run_id), 90)
        if follow.data["runs"].get(run_id, {}).get("status") in ("interrupted", "cancelled", "failed"):
            return  # Stopped meanwhile: the message must not start it again.
        try:
            await self.send(agent, text, on, cut=True)
        except (RuntimeError, OSError, TimeoutError) as error:
            on({"kind": "activity", "text": _line(f"Did not get your message: {error}")})

    async def stop(self, agent: dict):
        follow = await self._follow(agent)
        for run in reversed(follow.runs()):
            if run.get("status") == "queued":
                await self._command("queued-run.cancel", follow.thread_id, runId=run["id"])
            elif run.get("status") in ACTIVE:
                await self._command("run.interrupt", follow.thread_id, runId=run["id"])

    async def reply(self, agent: dict, request: str, yes=None, text=None):
        follow = await self._follow(agent)
        item = follow.request_item(request)
        if not item:
            raise RuntimeError("That request is not open any more")
        if item["type"] == "approval_request":
            if yes is None:
                raise RuntimeError("That request needs a yes or a no")
            fields = {"decision": "accept" if yes else "decline"}
        else:
            if text is None:
                raise RuntimeError("That question needs an answer in words")
            answers = {}
            for question in item.get("questions") or []:
                option = next((o for o in question.get("options") or []
                               if o.get("label", "").casefold() == text.strip().casefold()), None)
                value = (option.get("value") or option["label"]) if option else text
                answers[question["id"]] = [value] if question.get("multiSelect") else value
            fields = {"answers": answers}
        await self._command("runtime-request.respond", follow.thread_id, requestId=request, **fields)

    async def close(self):
        self.closed = True
        for task in list(self.tasks):
            task.cancel()
        ws, self.ws = self.ws, None
        if ws:
            await ws.close()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        if self.session:
            try:
                await self._cli("revoke", self.session["sessionId"])
            except Exception:
                print("t3: could not revoke the session", flush=True)
            self.session = None
        await self.http.aclose()
