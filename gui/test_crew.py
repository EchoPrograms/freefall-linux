"""Crew, screening, shell jobs and the model pick. Fake drivers, no model.

Run: ../squashfs-root/python/bin/python3 -I test_crew.py
"""

import asyncio
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import crew as C
import shell
import usage
import workers

SAFE = [
    "mkdir -p ~/Documents/projects && touch ~/Documents/projects/a.txt", "gio trash ~/Documents/old.txt",
    "ls -la", "cat a.txt | grep -i foo | wc -l", "git status && git log --oneline -3", "find . -name '*.py'", "find ~ -iname '*packing*' -not -path '*/.*' 2>/dev/null | head -20",
    "du -sh . 2>/dev/null", "echo 'rm -rf /; $(x)'", "pacman -Qi bash", "systemctl --user status foo",
    "hyprctl -j clients", "swaymsg -t get_tree", "swaymsg -r -t get_outputs", "nmcli -t -f NAME connection show", "ps aux; df -h\nfree -m", "echo \"a;b\" ; pwd",
    "echo x | uniq -c", "uniq a", "rg x ~/Documents", "journalctl -u foo -n 20 2>&1 | tail", "git branch -a", "ls # nothing" .split(" #")[0],
]
JUDGE = [
    "ls; rm x", "ls && rm x", "ls || rm x", "ls\nrm x", "ls & rm x", "ls | sh", "cat a > b", "cat a >> b",
    "echo hi >/dev/nullx", "cat a >/dev/null/../x", "echo $(rm x)", "echo `rm x`", "echo \"$(rm x)\"",
    "cat <(rm x)", "(rm x)", "{ rm x; }", "ls \\; rm x", "ls #'\nrm x\n'", "echo 'a' \"b", "FOO=1 ls", "/tmp/ls",
    "find . -delete", "find . -exec rm {} +", "find . -fprint out", "sort -o a b", "sort --out=a b", "sort -uo a a",
    "uniq a b", "git diff --output=x", "git -c core.pager=x log", "git branch -D x", "git branch new",
    "git push", "rg --pre sh foo", "date -s 2020", "jq -n env", "ps e", "ps auxe", "systemctl stop x",
    "pacman -Syu", "nmcli -t connection delete x", "nmcli -s -t connection show x", "hyprctl dispatch exec x",
    "swaymsg exec x", "swaymsg -t command exit", "swaymsg -t get_tree -t run_command exit", "swaymsg -t subscribe -m '[\"window\"]'",
    "gio trash ~", "gio trash /", "gio trash ~/*", "gio trash .", "cd ~ && gio trash Documents", "gio trash --empty",
    "cd ~/.config && grep -r foo .", "gio open x", "journalctl --vacuum-size=1M", "if true; then rm x; fi", "python3 x.py", "tee f", "",
    "echo x | uniq - b", "uniq -c - b", "hyprctl version --batch '; dispatch exec x'", "hyprctl --batch 'version'",
]
PRIVATE = [
    "cat ~/.ssh/id_rsa", "cat ~/.ss''h/config", "cat .env", "head ~/.codex/auth.json", "cat api_token.txt",
    "ls ~/.gnupg", "cat ~/.s*/x", "cat .*", "grep -r foo ~", "grep -rn -e foo /", "rg --hidden foo /home",
    "cat /proc/1/environ", "cat ~/.zsh_history",
    "cat ~/.histfile", "cat ~/.config/freefall/alexa/login.json", "cat ~/.local/state/freefall/conversation.json", "cat ~/.claude.json",
    "cat /proc/self/envi*", "rg x ~/.config", "cat ~/.mozilla/firefox/a/key4.db",
]


def test_screening():
    cwd = Path.home() / "Freefall/x"
    for c in SAFE:
        assert shell.looks(c, cwd) == "safe", c
    for c in JUDGE:
        assert shell.looks(c, cwd) == "judge", c
    for c in PRIVATE:
        assert shell.looks(c, cwd) == "private", c
    assert shell.looks("cat config", Path.home() / ".ssh") == "private"
    assert shell.verdict("RUN\n") is None
    assert shell.verdict("ASK: it deletes files") == "it deletes files"
    for reply in ("", "RUN it", "run", "Sure.\nRUN", "ASK:"):
        assert shell.verdict(reply) == shell.UNCHECKED, reply


async def test_judge():
    async def broken(text):
        raise RuntimeError("down")

    async def slow(text):
        await asyncio.sleep(9)

    old = shell.haiku, shell.terra, shell.JUDGE_TIMEOUT
    shell.haiku, shell.terra, shell.JUDGE_TIMEOUT = broken, slow, 0.2
    assert await shell.screen("make install", "/tmp") == shell.UNCHECKED
    assert await shell.screen("rm -rf x", "/tmp") == "It deletes, publishes or shuts down something"
    shell.haiku, shell.terra, shell.JUDGE_TIMEOUT = old


async def test_jobs():
    ended = []
    jobs = shell.Jobs(ended.append)
    done = await jobs.run("echo out; echo err >&2; echo $PAGER; read x || echo closed; exit 3", "/tmp", approved=True)
    assert done == dict(status="done", code=3, output="out\nerr\ncat\nclosed\n"), done
    big = await jobs.run("head -c 200000 /dev/zero | tr '\\0' a", "/tmp", approved=True)
    assert len(big["output"]) == shell.TAIL
    left = await jobs.run("sleep 20 & echo started", "/tmp", wait=5, approved=True)
    assert left["status"] == "done", left
    short = await jobs.run("echo a; sleep 0.4", "/tmp", wait=0.1, approved=True)
    assert short["status"] == "running" and short["output"] == "a\n", short
    await asyncio.sleep(1.2)
    assert ended[0]["state"] == "done" and ended[0]["code"] == 0
    long = await jobs.run("trap '' TERM; sleep 30 & wait", "/tmp", wait=0.2, approved=True)
    assert jobs.working()
    await asyncio.wait_for(jobs.stop(long["job"]), 6)
    assert jobs.jobs[long["job"]]["state"] == "stopped" and not jobs.working()
    await jobs.close()


def test_pick():
    now = 1_000_000

    def side(five, week, days=3):
        return dict(windows=[dict(name="5h", used=five, resets=now + 3600 * 4),
                             dict(name="week", used=week, resets=now + 86400 * days)])

    def pick(claude, codex, effort="medium"):
        return usage.pick(dict(claude=claude, codex=codex), effort, now)[0]

    # 90% left with a day to go beats 70% left with six days to go.
    assert pick(side(0, 10, 1), side(0, 30, 6)) == "opus"
    assert pick(side(0, 70, 6), side(0, 20)) == "astra"
    assert pick(side(0, 80, 6), side(0, 85, 6)) == "sol"
    assert pick(side(99, 0), side(50, 50)) == "astra"
    assert pick(dict(error="signed out"), side(0, 10)) == "astra"
    assert pick(side(0, 10), dict(error="x")) == "opus"
    assert pick(side(90, 0), side(99, 0)) == "opus"
    assert pick(side(0, 10), side(0, 30, 6), "low") == "sol"
    assert pick(side(0, 10), side(99, 50), "low") == "opus"
    burn = dict(opus=dict(five_hour_per_hour=150), astra=dict(five_hour_per_hour=30))
    assert usage.pick(dict(claude=side(0, 10), codex=side(0, 10), burn=burn), "medium", now)[0] == "astra"
    assert usage.full(dict(claude=side(98, 0)), "opus", now)
    assert not usage.full(dict(claude=side(97, 0)), "opus", now)
    scoped = dict(claude=dict(windows=[dict(name="week", used=99, resets=None, model="opus")]))
    assert usage.full(scoped, "opus", now) and not usage.full(scoped, "haiku", now)
    assert usage.model_key("opus 5.6") == "opus" and usage.model_key("claude-haiku-5-5") == "haiku"
    exact = usage.corrected(
        [dict(name="5h", used=45, resets=1), dict(name="week", used=5, resets=2, model="opus")],
        dict(unifiedWindows=dict(five_hour=dict(utilization=0.69, resetsAt=9), seven_day=dict(utilization=None))))
    assert exact == [dict(name="week", used=5, resets=2, model="opus"), dict(name="5h", used=69.0, resets=9)], exact
    burnt = usage.burn([dict(model="terra", alone=True, minutes=30, five_hour=5)])
    assert burnt["terra"] == dict(cost=1, five_hour_per_hour=10.0, runs=1) and burnt["opus"] == dict(cost=4)


class Fake(workers.Driver):
    def __init__(self):
        self.sent, self.on, self.stopped, self.fail = [], {}, [], None

    async def start(self, agent, prompt, on):
        if self.fail:
            raise RuntimeError(self.fail)
        agent["native"] = dict(n=1)
        self.on[agent["id"]] = on
        self.sent.append(prompt)

    async def send(self, agent, text, on):
        self.on[agent["id"]] = on
        self.sent.append(text)

    async def stop(self, agent):
        self.stopped.append(agent["id"])

    async def reply(self, agent, request, yes=None, text=None):
        self.sent.append(("reply", request, yes, text))
        self.on[agent["id"]](dict(kind="request_done", id=request))


async def reading(used=10):
    w = [dict(name="5h", used=used, resets=None)]
    return dict(codex=dict(windows=w), claude=dict(windows=w), at=__import__("time").time())


class Client:
    async def open(self, sock):
        self.r, self.w = await asyncio.open_unix_connection(sock, limit=1 << 22)
        self.n, self.events, self.replies = 0, [], {}
        return self

    async def read(self):
        m = json.loads(await asyncio.wait_for(self.r.readline(), 3))
        if "event" in m:
            self.events.append(m)
        else:
            self.replies[m["n"]] = m

    async def call(self, op, **fields):
        self.n += 1
        self.w.write(json.dumps(dict(n=self.n, op=op, **fields)).encode() + b"\n")
        while self.n not in self.replies:
            await self.read()
        return self.replies.pop(self.n)

    async def event(self, name):
        while True:
            for e in self.events:
                if e["event"] == name:
                    self.events.remove(e)
                    return e
            await self.read()


async def test_crew(tmp):
    os.environ["FREEFALL_ENGINE"] = "direct"
    fake = Fake()
    sock = tmp / "crew.sock"

    async def boot():
        crew = C.Crew(tmp / "state", drivers=dict(codex=fake, claude=fake), meter=usage.Meter(tmp, reading))
        done = asyncio.Event()
        task = asyncio.create_task(C.serve(crew, sock, done))
        while not sock.exists():
            await asyncio.sleep(0.01)
        return crew, done, task

    crew, done, task = await boot()
    c = await Client().open(sock)
    assert (await c.call("watch"))["agents"] == []
    work = str(tmp / "work")
    Path(work).mkdir()
    r = await c.call("start", task="make a snake game", name="Snake Game", model="Terra 6.1", dir=work, request="snake pls")
    a = r["agent"]
    assert r["ok"] and a["id"] == "snake-game" and a["state"] == "working" and "snake pls" in fake.sent[-1], r
    assert not (await c.call("start", task="x", model="gpt-9"))["ok"]
    r = await c.call("start", task="second", name="Snake two", model="haiku", effort="ultra", dir=work)
    assert r["agent"]["effort"] == "max" and "note" in r
    assert "Several" in (await c.call("tell", agent="snake", text="x"))["error"]
    assert "snake-game" in (await c.call("tell", agent="pong", text="x"))["error"]
    assert (await c.call("forget", agent="TWO"))["ok"]

    on = fake.on["snake-game"]
    assert (await c.call("tell", agent="game", text="use green"))["ok"] and fake.sent[-1] == "[Freefall] use green"

    # Throttling: a burst gives at most one state event per quarter second.
    await asyncio.sleep(0.3)
    c.events.clear()
    for i in range(100):
        on(dict(kind="tokens", total=i))
        await asyncio.sleep(0.006)
    await asyncio.sleep(0.3)
    await c.call("list")
    states = [e for e in c.events if e["event"] == "state"]
    assert 2 <= len(states) <= 5 and states[-1]["snapshot"]["agents"][0]["tokens"] == 99, len(states)
    c.events.clear()

    assert (await c.call("ask", agent="snake-game", question="how far?"))["ok"]
    assert 'The user asks: "how far?"' in fake.sent[-1]
    on(dict(kind="message", text="To the user: Half way there."))
    e = await c.event("answer")
    assert e["text"] == "Half way there." and e["question"] == "how far?"
    await c.call("ack", id=e["id"])

    on(dict(kind="request", id="q1", type="question", text="Which colour?"))
    req = await c.event("request")
    assert req["agent"]["state"] == "waiting"
    await c.call("tell", agent="snake-game", text="blue")
    assert fake.sent[-1] == ("reply", "q1", None, "blue") and crew.agents["snake-game"]["state"] == "working"
    assert req["id"] not in crew.events

    on(dict(kind="state", state="done", text="All done."))
    fin = await c.event("finished")
    assert fin["status"] == "done" and fin["agent"]["result"] == "All done."

    # An idle agent answers in a new turn: no finished event, same result.
    await c.call("ask", agent="snake", question="where is it?")
    assert crew.agents["snake-game"]["state"] == "working"
    on(dict(kind="message", text="To the user: In the work folder."))
    on(dict(kind="state", state="done", text="To the user: In the work folder."))
    assert (await c.event("answer"))["text"] == "In the work folder."
    agent = crew.agents["snake-game"]
    assert agent["state"] == "done" and agent["result"] == "All done."
    assert sum(e["event"] == "finished" for e in crew.events.values()) == 1

    # No answer in time.
    C.ANSWER_AFTER = 0.1
    await c.call("ask", agent="snake", question="still there?")
    assert "has not answered" in (await c.event("answer"))["text"]
    on(dict(kind="state", state="done", text="x"))
    C.ANSWER_AFTER = 90

    await c.call("tell", agent="snake", text="add sound")
    assert agent["state"] == "working"
    on(dict(kind="state", state="failed", text="You've hit your usage limit"))
    e = await c.event("finished")
    while e["status"] != "failed":
        e = await c.event("finished")
    assert e["text"].startswith("Codex's 5-hour limit is reached"), e["text"]

    # Unacked events and a working agent survive a restart.
    await c.call("tell", agent="snake", text="again")
    assert (await c.call("run", command="ls", dir=work))["status"] == "done"
    assert (await c.call("run", command="rm -r x", dir=work))["status"] == "ask"
    job = (await c.call("run", command="sleep 10", dir=work, wait=0.02, approved=True))["job"]
    assert not (await c.call("forget", agent=job))["ok"]
    assert (await c.call("stop", agent=job))["ok"]
    assert (await c.call("forget", agent=job, completed_only=True))["ok"]
    assert job not in crew.jobs.procs and not (await c.call("list"))["jobs"]
    assert not any(e.get("job", {}).get("id") == job for e in crew.events.values())
    assert (await c.call("forget", agent=job))["ok"]
    assert not (await c.call("forget", agent="snake-game", completed_only=True))["ok"]
    kept = {i for i, e in crew.events.items() if e["event"] == "finished"}
    done.set()
    await task
    assert (tmp / "state/agents.json").stat().st_mode & 0o777 == 0o600
    crew, done, task = await boot()
    c = await Client().open(sock)
    r = await c.call("watch")
    assert r["agents"][0]["state"] == "stopped" and "Interrupted" in r["agents"][0]["activity"]
    again = {(await c.event("finished"))["id"] for _ in kept}
    assert again == kept
    for i in kept:
        await c.call("ack", id=i)
    assert not [e for e in crew.events.values() if e["event"] == "finished"]
    await c.call("tell", agent="snake", text="go on")
    assert crew.agents["snake-game"]["state"] == "working"
    await c.call("stop", agent="snake")
    assert crew.agents["snake-game"]["state"] == "stopped" and fake.stopped[-1] == "snake-game"

    # Hooks: set over the socket, and an agent that fails fires one, kept until it is acknowledged.
    await c.call("tell", agent="snake", text="once more")
    r = await c.call("hook", name="Snake fails", when="agent snake-game failed", do="tell them", request="tell me")
    assert r["ok"] and r["hook"]["id"] == "snake-fails" and crew.snapshot()["hooks"] == [r["hook"]], r
    assert (await c.call("hook", name="later", when="in 1h", do="x"))["ok"]
    assert "no hook" in (await c.call("unhook", hook="nothing"))["error"]
    assert (await c.call("unhook", hook="later"))["names"] == ["later"]
    assert not (await c.call("hook", name="bad", when="sometimes", do="x"))["ok"]
    fake.on["snake-game"](dict(kind="state", state="failed", text="It broke."))
    e = await c.event("hook")
    assert e["hook"]["do"] == "tell them" and e["hook"]["request"] == "tell me" and e["hook"]["messages"] is False
    assert "It broke." in e["why"][0] and e["id"] in crew.events and not crew.snapshot()["hooks"]
    await c.call("hook", name="kept", when="in 1h", do="x")
    done.set()
    await task
    assert crew.watching.cancelled()
    crew, done, task = await boot()
    c = await Client().open(sock)
    await c.call("watch")
    assert (await c.event("hook"))["id"] == e["id"] and crew.snapshot()["hooks"][0]["id"] == "kept"
    await c.call("ack", id=e["id"])
    assert e["id"] not in crew.events
    await c.call("unhook", hook="all")

    # Limits.
    async def full():
        return await reading(99)

    crew.meter.reader, crew.meter.data["at"] = full, 0
    r = await c.call("start", task="t", model="opus", dir=work)
    assert not r["ok"] and "limit is reached" in r["error"], r
    crew.meter.reader, crew.meter.data["at"] = reading, 0
    fake.fail = "boom"
    assert (await c.call("start", task="broken one", model="terra", dir=work))["error"] == "boom"
    assert "broken-one" not in crew.agents
    fake.fail = None
    for i in range(6):
        assert (await c.call("start", task=f"job number {i}", dir=work))["ok"]
    assert "already working" in (await c.call("start", task="one more", dir=work))["error"]

    # The planner has the last word on the model, except over the user, and its warning goes along.
    for a in list(crew.agents.values()):
        await c.call("forget", agent=a["id"])

    async def low(claude=5, codex=10):
        def side(used):
            return dict(windows=[dict(name="5h", used=used, resets=C.time.time() + 9000)])
        return dict(claude=side(claude), codex=side(codex), at=C.time.time())

    def readings(reader):
        crew.meter.reader, crew.meter.data["at"] = reader, 0

    if shutil.which("bwrap"):
        crew.meter.samples = [dict(model="opus", effort="medium", minutes=9, five_hour=n, week=1, alone=True) for n in (5, 20, 30)]
        readings(lambda: low(50, 0))
        r = await c.call("start", task="plain", dir=work)
        assert r["agent"]["model"] == "opus" and "warning" not in r, r  # Codex has more left.
        readings(lambda: low(85, 0))
        r = await c.call("start", task="tight", model="opus", dir=work)
        assert r["agent"]["model"] == "opus" and "15% is left" in r["warning"], r
        readings(lambda: low(95, 0))
        r = await c.call("start", task="low", dir=work)
        assert r["agent"]["model"] == "astra" and "really low" in r["note"], r
        while "5% left" not in (e := await c.event("plugin"))["text"]:
            pass  # Of the readings before.
        assert e["plugin"] == "Task planner" and "5% left" in e["text"], e
        r = await c.call("plugin", plugin="task-planner", command="forecast")
        assert r["ok"] and "Claude's 5-hour allowance: 5% left" in r["text"], r
        assert not (await c.call("plugin", plugin="task-planner", command="nothing"))["ok"]
        assert not (await c.call("plugin", plugin="nobody", command="forecast"))["ok"]
    # Without its sandbox a task still starts, with Freefall's own pick.
    was, C.plugins.shutil.which = C.plugins.shutil.which, lambda _: None
    readings(lambda: low(50, 0))
    r = await c.call("start", task="no sandbox", dir=work)
    assert r["ok"] and r["agent"]["model"] == "astra", r
    C.plugins.shutil.which = was

    # One instance only.
    env = dict(os.environ, FREEFALL_CREW_SOCK=str(sock), FREEFALL_STATE=str(tmp / "other"))
    second = await asyncio.create_subprocess_exec(sys.executable, "-I", C.__file__, env=env)
    lock = open(f"{sock}.lock", "w")
    C.fcntl.flock(lock, C.fcntl.LOCK_EX)
    second.kill()
    await second.wait()
    lock.close()
    done.set()
    await task


FAKE_CLAUDE = r"""#!/usr/bin/env python3
import json, sys
def out(**d): print(json.dumps(d), flush=True)
def say(text): out(type="assistant", message=dict(id=text, content=[dict(type="text", text=text)]))
turns = 0
for line in sys.stdin:
    m = json.loads(line)
    if m["type"] == "user":
        out(type="user", uuid=m["uuid"])
        turns += 1
        if turns == 1:
            out(type="control_request", request_id="p1", request=dict(subtype="can_use_tool", tool_name="AskUserQuestion",
                input=dict(questions=[dict(question="Red?", options=[dict(label="yes")])])))
        else:
            say("again"); out(type="result", subtype="success", result="again")
    elif m["type"] == "control_response":
        got = m["response"]["response"]["updatedInput"]["answers"]["Red?"]
        say(got); out(type="result", subtype="success", result=got)
"""


async def test_claude_driver(tmp):
    exe = tmp / "claude"
    exe.write_text(FAKE_CLAUDE)
    exe.chmod(0o700)
    workers.claude_exe = lambda: str(exe)
    driver, events = workers.ClaudeCode(), []
    agent = dict(id="a", model="haiku", effort="low", dir=str(tmp), native={})

    async def state():
        while not any(e["kind"] == "state" for e in events):
            await asyncio.sleep(0.01)
        return next(e for e in events if e["kind"] == "state")

    await driver.start(agent, "hi", events.append)
    while not any(e["kind"] == "request" for e in events):
        await asyncio.sleep(0.01)
    await driver.reply(agent, "p1", text="blue")
    assert (await asyncio.wait_for(state(), 3)) == dict(kind="state", state="done", text="blue")
    events.clear()
    await driver.send(agent, "more", events.append)
    assert (await asyncio.wait_for(state(), 3))["text"] == "again"
    await driver.close()


async def main():
    test_screening()
    test_pick()
    await test_judge()
    await test_jobs()
    with tempfile.TemporaryDirectory() as tmp:
        await test_crew(Path(tmp))
        await test_claude_driver(Path(tmp))
    print("ok")


asyncio.run(main())
