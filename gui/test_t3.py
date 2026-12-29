"""Offline: the T3 driver against a fake websocket server (event mapping, steering, reconnect)."""

import asyncio
import json
import os
import sys
import tempfile
from http import HTTPStatus
from pathlib import Path

from websockets.asyncio.server import serve

sys.path.insert(0, str(Path(__file__).parent))
import t3


def run(rid="r1", status="running", ordinal=1, **more):
    return {"id": rid, "status": status, "ordinal": ordinal, **more}


def item(iid, kind, **more):
    return {"id": iid, "type": kind, "ordinal": 1, "status": "running", **more}


def said(mid, text, run_id="r1"):
    return {"id": mid, "role": "assistant", "text": text, "streaming": False, "runId": run_id, "createdAt": mid}


class Fake:
    def __init__(self):
        self.projection = {"runs": [run()]}
        self.commands, self.socket, self.subscription = [], None, None

    async def handle(self, ws):
        self.socket = ws
        async for raw in ws:
            m = json.loads(raw)
            if m["_tag"] != "Request":
                continue
            tag, payload = m["tag"], m["payload"]
            if tag == "orchestration.subscribeThread":
                self.subscription = m["id"]
                await self.chunk({"kind": "snapshot", "snapshotSequence": 1, "projection": self.projection})
                continue
            self.commands.append(payload)
            await ws.send(json.dumps({"_tag": "Exit", "requestId": m["id"], "exit": {"_tag": "Success", "value": {}}}))
            if payload.get("dispatchMode", {}).get("type") == "start_immediately":
                await self.event("run.created", run("r2", ordinal=2, userMessageId=payload["messageId"]))

    async def chunk(self, *values):
        await self.socket.send(json.dumps({"_tag": "Chunk", "requestId": self.subscription, "values": values}))

    async def event(self, kind, payload):
        await self.chunk({"kind": "event", "sequence": 2, "event": {"type": kind, "payload": payload}})


async def until(predicate):
    async with asyncio.timeout(8):
        while not predicate():
            await asyncio.sleep(0.02)


async def main():
    tmp = Path(tempfile.mkdtemp())
    cli = tmp / "t3"
    cli.write_text(f"""#!/bin/sh
echo "$@" >> {tmp}/cli.log
[ "$3" = issue ] && echo '{{"sessionId": "s1", "token": "tok", "expiresAt": "2999-01-01T00:00:00.000Z"}}'
exit 0
""")
    cli.chmod(0o755)
    fake = Fake()

    def descriptor(connection, request):
        if request.path.startswith("/.well-known"):
            return connection.respond(HTTPStatus.OK, '{"orchestrationProtocolVersion": 2, "environmentId": "env"}')

    server = await serve(fake.handle, "127.0.0.1", 0, process_request=descriptor)
    port = server.sockets[0].getsockname()[1]
    (tmp / "runtime.json").write_text(json.dumps({"pid": os.getpid(), "origin": f"http://127.0.0.1:{port}"}))
    t3.RUNTIME, t3.CLI, t3.PROJECT_DIR, t3.GONE_AFTER = tmp / "runtime.json", [str(cli)], tmp / "Freefall", 1.0
    assert await t3.available()

    driver = t3.T3()
    projects = [{"id": "p-src", "title": "src", "workspaceRoot": str(tmp / "src")}]

    async def http(method, path, body=None):
        await driver._token()
        if path == "/api/auth/websocket-ticket":
            return {"ticket": "a+b"}
        if method == "POST":
            projects.append({"id": body["projectId"], **body})
            return {"id": body["projectId"]}
        return {"projects": projects}

    driver._http = http
    # Adoption uses only the catalog and a subscription, including across a crew restart.
    from crew import Crew
    import agents
    cmd = agents.parse_line('agent adopt "Working thread"')
    assert cmd.args == dict(op="adopt", agent="Working thread")
    thread = dict(id="import:codex:abc", projectId="p-src", title="Working thread",
                  modelSelection=dict(instanceId="codex", model="gpt-6.3-astra",
                                      options=[dict(id="reasoningEffort", value="high")]))
    async def catalog(method, path, body=None):
        if path == "/api/orchestration/shell":
            assert method == "GET"
            return dict(threads=[thread, dict(thread, id="other", title="Other working thread")])
        assert path in ("/api/projects", "/api/auth/websocket-ticket")
        return await http(method, path, body)

    fake.projection = dict(runs=[run(status="completed")], messages=[said("m1", "old")])
    for restart in (False, True):
        watcher = t3.T3()
        watcher._http = catalog
        crew = Crew(tmp / "db", drivers={"t3": watcher})
        if not restart:
            for name in ("working", "missing", ""):
                try:
                    await crew.op_adopt(dict(thread=name))
                except ValueError:
                    pass
                else:
                    raise AssertionError(name)
            assert not crew.agents
            async def request(**fields):
                return await crew.op_adopt(fields)
            from unittest.mock import patch
            with patch.object(agents, "request", request):
                await agents.execute(cmd.args, "", "")
            a = (await crew.op_adopt(dict(thread=thread["id"])))["agent"]
            assert len(crew.agents) == 1 and a["effort"] == "high" and a["result"] == "old"
        else:
            await crew.resume()
        assert not fake.commands and not crew.events and not crew.working()
        if not restart:
            await crew.close()

    a = crew.find("Working thread")
    await fake.event("run.created", run("external", ordinal=2))
    await fake.event("message.updated", said("m2", "progress", "external"))
    await until(lambda: a["log"] and a["state"] == "working")
    assert "progress" in (await crew.op_read(dict(agent=a["id"])))["text"]
    await crew.op_ask(dict(agent=a["id"], question="How far?"))
    assert fake.commands[-1]["type"] == "message.dispatch" and fake.commands[-1]["threadId"] == thread["id"]
    await fake.event("message.updated", said("m3", "To the user: Almost.", "external"))
    await fake.event("message.updated", said("m4", "Ready", "external"))
    await fake.event("run.updated", run("external", "completed", 2))
    await until(lambda: a["state"] == "done")
    assert [(e["event"], e["text"]) for e in crew.events.values()] == [("answer", "Almost."), ("finished", "Ready")]
    await fake.event("run.created", run("more", ordinal=3))
    await until(lambda: a["state"] == "working")
    await crew.op_forget(dict(agent=a["id"]))
    assert len(fake.commands) == 1 and not watcher.follows and not crew.agents
    await crew.close()
    fake.projection = {"runs": [run()]}
    fake.commands.clear()

    # projects: below Freefall -> Freefall (created once); elsewhere -> nearest parent project
    ours = await driver._project(str(t3.PROJECT_DIR / "snake"))
    assert ours == await driver._project(None) and len(projects) == 2 and projects[1]["title"] == "Freefall"
    assert await driver._project(str(tmp / "src" / "deep")) == "p-src"

    events = []
    on = events.append
    states = lambda: [(e["state"], e["text"]) for e in events if e["kind"] == "state"]
    agent = {"name": "x", "model": "terra", "effort": "low"}
    await driver.start(agent, "hello", on)
    launch = fake.commands[-1]
    assert launch["runtimeMode"] == "auto" and launch["projectId"] == ours
    assert launch["modelSelection"]["options"] == [{"id": "reasoningEffort", "value": "low"}]
    assert states() == [("working", "")]

    # mapping; unknown types and fields are ignored
    await fake.chunk({"kind": "shiny-new-thing"}, 7)
    await fake.event("thread.exploded", {"id": "z"})
    await fake.event("turn-item.updated", item("i0", "hologram", extra=1))
    await fake.event("turn-item.updated", item("i1", "command_execution", input="npm   test"))
    await fake.event("turn-item.updated", item("i2", "file_change", fileName="/a/b/app.py"))
    await fake.event("plan.updated", {"id": "p", "kind": "todo_list", "steps": [{"text": "one", "status": "running"}]})
    await fake.event("subagent.updated", {"id": "n", "status": "running"})
    await fake.event("provider-turn.updated", {"id": "t", "turnTokenUsage": {"inputTokens": 5, "outputTokens": 2}})
    await fake.event("runtime-request.updated", {"id": "q", "status": "pending", "responseCapability": {"type": "live"}})
    await fake.event("turn-item.updated", item("i3", "approval_request", requestId="q", prompt="rm -rf build?"))
    await until(lambda: states()[-1][0] == "waiting")
    assert [e["text"] for e in events if e["kind"] == "activity"] == ["Running npm test", "Editing app.py"]
    assert {"kind": "plan", "steps": [["one", "doing"]]} in events
    assert {"kind": "tokens", "total": 7} in events and {"kind": "threads", "count": 2} in events
    assert {"kind": "request", "id": "q", "type": "approval", "text": "rm -rf build?"} in events

    await driver.reply(agent, "q", yes=False)
    assert fake.commands[-1]["type"] == "runtime-request.respond" and fake.commands[-1]["decision"] == "decline"
    await fake.event("runtime-request.updated", {"id": "q", "status": "resolved"})
    await fake.event("runtime-request.updated", {"id": "w", "status": "pending", "responseCapability": {"type": "live"}})
    await fake.event("turn-item.updated", item("i4", "user_input_request", requestId="w", questions=[
        {"id": "c", "question": "Colour?", "options": [{"label": "Blue", "value": "b"}]}]))
    await until(lambda: any(e.get("id") == "w" for e in events))
    assert {"kind": "request_done", "id": "q"} in events
    await driver.reply(agent, "w", text="blue")
    assert fake.commands[-1]["answers"] == {"c": "b"}
    await fake.event("runtime-request.updated", {"id": "w", "status": "resolved"})
    await until(lambda: states()[-1][0] == "working")

    # steering while running, a new turn when idle, stop
    await driver.send(agent, "also this", on)
    assert fake.commands[-1]["dispatchMode"] == {"type": "steer_active", "targetRunId": "r1"}
    assert fake.commands[-1]["deliveryIntent"] == "steer"
    sent = len(fake.commands)
    claude = dict(agent, model="haiku")  # T3 would cut off Claude's command: wait for its end.
    await fake.event("turn-item.updated", item("i5", "command_execution", input="make", runId="r1"))
    await until(lambda: any(e.get("text") == "Running make" for e in events))
    await driver.send(claude, "after make", on)
    await asyncio.sleep(0.1)
    assert len(fake.commands) == sent
    await fake.event("turn-item.updated", dict(item("i5", "command_execution", input="make", runId="r1"), status="completed"))
    await until(lambda: len(fake.commands) > sent)
    assert fake.commands[-1]["text"] == "after make" and fake.commands[-1]["deliveryIntent"] == "steer"
    await fake.event("message.updated", said("m1", "all done"))
    await fake.event("run.updated", run(status="completed"))
    await until(lambda: states()[-1] == ("done", "all done"))
    await driver.send(agent, "once more", on)
    assert fake.commands[-1]["dispatchMode"] == {"type": "start_immediately"}
    assert states()[-1][0] == "working"
    await driver.stop(agent)
    assert (fake.commands[-1]["type"], fake.commands[-1]["runId"]) == ("run.interrupt", "r2")

    # reconnect: the new snapshot reports only what is new
    fake.projection = {"runs": [run(status="completed"), run("r2", "completed", 2)],
                       "messages": [said("m1", "all done"), said("m2", "second", "r2")]}
    await fake.socket.close()
    await until(lambda: states()[-1] == ("done", "second"))
    assert [e["text"] for e in events if e["kind"] == "message"] == ["all done", "second"]

    # attach from a second instance: current state at once, no old messages
    other, seen = t3.T3(), []
    other._http = http
    first = fake.socket, fake.subscription
    driver_http, driver = driver, other
    await other.attach(dict(agent), seen.append)
    driver = driver_http
    assert seen == [{"kind": "state", "state": "done", "text": "second"}], seen
    await other.close()
    fake.socket, fake.subscription = first

    # T3 goes away while a run is active
    await fake.event("run.created", run("r3", ordinal=3))
    await until(lambda: states()[-1][0] == "working")
    server.close()
    await server.wait_closed()
    await until(lambda: states()[-1] == ("failed", t3.CLOSED))
    assert not await t3.available()
    try:
        await driver.start(dict(agent), "hi", on)
    except RuntimeError as error:
        assert "T3 Code" in str(error)
    else:
        raise AssertionError("start without T3 must raise")
    await driver.close()
    assert "auth session revoke s1" in (tmp / "cli.log").read_text()
    assert t3.open_command("env", "th")[0] == "t3code://threads/env/th" and t3.open_command()[0] is None
    print("ok")


asyncio.run(asyncio.wait_for(main(), 50))
