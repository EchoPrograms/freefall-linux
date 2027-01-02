"""Event hooks: the grammar and every kind of trigger. Real pictures and tesseract; no desktop, bus or model.

Run: ~/.local/opt/freefall/squashfs-root/python/bin/python3 -I test_hooks.py
"""

import asyncio
import json
import os
import sys
import tempfile
import time
from contextlib import suppress
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from PIL import Image, ImageDraw, ImageFont

import hooks as H

now = 1_000_000.0
locked = False
screen = []  # Lines that stand on the fake screen.
bar = None  # Text a freefall-guide surface shows at the bottom.
clients = []
shots = 0


def capture(output):
    global shots
    shots += 1
    if output != "DP-1":
        raise OSError("no such output")
    img = Image.new("RGB", (800, 400), "white")
    draw, font = ImageDraw.Draw(img), ImageFont.load_default(32)
    for i, line in enumerate(screen):
        draw.text((40, 30 + 60 * i), line, "black", font)
    if bar:
        draw.text((40, 330), bar, "black", font)
    return img


async def query(which):
    if which == "clients":
        return clients
    if which == "monitors":
        return [dict(name="DP-1", x=100, y=0, scale=2)]
    surfaces = [dict(namespace="freefall-ink", x=100, y=0, w=400, h=200),
                dict(namespace="waybar", x=100, y=0, w=400, h=10)]
    if bar:
        surfaces.append(dict(namespace="freefall-guide", x=100, y=150, w=400, h=50))
    return {"DP-1": {"levels": {"3": surfaces}}}


H.clock = lambda: now
H.capture = capture
H.compositor.query = query
H.lockscreen.locked = lambda: locked
H.MONITOR = [sys.executable, "-c", "import time; time.sleep(60)"]
os.environ.pop("FREEFALL_WINDOWS", None)


class World:
    """Agents and hooks in a fresh folder."""

    def __init__(self, dir=None):
        self.agents, self.fired, self.changes = {}, [], 0
        self.dir = Path(dir or tempfile.mkdtemp())
        self.hooks = self.open()

    def open(self):
        return H.Hooks(self.dir, lambda h, why: self.fired.append((h, why)), self.count, self.find,
                       lambda: [a for a in self.agents.values() if a["state"] == "working"])

    def count(self):
        self.changes += 1

    def find(self, text):  # By part of a name too, like Crew.find.
        if text in self.agents:
            return self.agents[text]
        found = [a for a in self.agents.values() if text.lower() in a["id"]]
        if len(found) != 1:
            raise ValueError(f"There is no agent called {text}")
        return found[0]

    def agent(self, id, state="working", ended=None, result=""):
        self.agents[id] = dict(id=id, name=id.title(), state=state, ended=ended, result=result)
        return self.agents[id]

    def end(self, id, state="done", result="All good"):
        self.agents[id].update(state=state, ended=time.time() + len(self.fired) + self.changes, result=result)

    async def add(self, when, name="h", **more):
        return await self.hooks.add(dict(name=name, when=when, do="say so", **more))

    async def tick(self, seconds=2):
        global now
        now += seconds
        await self.hooks.tick()
        return [why for _, why in self.fired]

    def names(self):
        return [h["name"] for h in self.hooks.public()]


async def fails(coro, part):
    try:
        await coro
    except ValueError as exc:
        assert part in str(exc), exc
    else:
        raise AssertionError(f"no error: {part}")


def test_grammar():
    p = H.parse_when
    assert p('Agent "Research and (dev)" DONE') == [[dict(kind="agent", name="Research and (dev)", state="done")]]
    assert p("agent my little helper failed") == [[dict(kind="agent", name="my little helper", state="failed")]]
    assert p("command job-2 done") == p("agent 'job-2' done")
    assert [t["name"] for t in p('agents "A", "B and C", d e ended')[0]] == ["A", "B and C", "d e"]
    assert p("agents all done") == [[dict(kind="agents", state="done")]]
    got = p('message from "Sam" in "Signal" and screen shows "say \\"hi\\" or (bye)" or in 10m or at 8:05')
    assert [[t["kind"] for t in g] for g in got] == [["message", "screen"], ["in"], ["at"]]
    assert got[0][1]["text"] == 'say "hi" or (bye)' and got[1][0]["seconds"] == 600 and got[2][0]["time"] == "08:05"
    assert p("message in 'Slack'")[0][0] == {"kind": "message", "from": None, "in": "Slack"}
    assert p('window "Firefox" closes')[0][0]["op"] == "closes"
    assert p('file "~/a b/*.zip" changes')[0][0]["path"] == os.path.expanduser("~/a b/*.zip")
    assert p("screen changes")[0][0]["op"] == "changes"
    json.dumps(got)
    for bad in ("", "message", "message from Sam", "(agent a done)", "agent a done and", "or in 1m", "agent done",
                "agent a finished", 'screen shows "..."', "screen shows hi", 'file "x" changes', "at 24:00", "in soon",
                'agent "a done', "agent a, b done", 'window "" opens', "in 1m screen changes"):
        try:
            p(bad)
        except ValueError as exc:
            assert "\n" not in str(exc)
        else:
            raise AssertionError(bad)
    assert [H.duration(t) for t in ("90s", "10m", "2h", "1d")] == [90, 600, 7200, 86400]
    for bad in ("10", "m", "-1m", "0s", "1w"):
        with_error = False
        try:
            H.duration(bad)
        except ValueError:
            with_error = True
        assert with_error, bad
    assert H.says("Build -\nsuccess now", "build success") and not H.says("rebuild succeeded", "build succeed")


async def test_agents():
    w = World()
    w.agent("builder"), w.agent("tester")
    await w.add("agent builder failed", "failed")
    await w.add("agent builder done", "done")
    await w.add("agent builder ended and agent tester ended", "both")
    await w.add("agents all done", "all")
    await w.add("agent tester failed or agent builder done", "or")
    assert await w.tick() == []
    w.end("builder", "done", "x" * 2000)
    await w.tick()
    assert [h["name"] for h, _ in w.fired] == ["done", "or"]
    assert w.fired[0][1] == [f'The agent Builder is done. Its last message: "{"x" * 1500}"']
    assert w.fired[0][0]["request"] == "" and w.fired[0][0]["messages"] is False and w.fired[0][0]["fired"] == 1
    w.end("tester", "failed", "boom")
    await w.tick()
    assert [h["name"] for h, _ in w.fired][2:] == ["both"] and len(w.fired[2][1]) == 2
    assert w.names() == ["failed", "all"]

    # A side question to a finished agent is no new end.
    w = World()
    a = w.agent("builder", "done", 5.0, "made it")
    await w.add("agent builder done", "again", repeat=True)
    await w.add("agent builder failed", "never")
    a.update(state="working", ended=None)
    await w.tick()
    a.update(state="done")
    await w.tick(100)
    assert not w.fired
    await w.add("agent builder done", "already")
    await w.add("agent builder failed or agent builder ended", "ended")
    await w.tick()
    assert [h["name"] for h, _ in w.fired] == ["already", "ended"]

    # The stored id is not fooled by part of a name, and gone counts once as stopped.
    w = World()
    w.agent("build")
    await w.add("agent build ended", "gone", repeat=True)
    await w.add("agent build done", "not done")
    del w.agents["build"]
    w.agent("build-2", "done", 9.0)
    await w.tick()
    await w.tick(100)
    assert [why for _, why in w.fired] == [["The agent Build was stopped"]] and w.names() == ["gone", "not done"]

    # Commands, and one that is gone after a restart.
    w = World()
    w.agents["job-1"] = dict(id="job-1", command="make", state="working", ended=None, output="y" * 900)
    await w.add("command job-1 done", "job")
    w.agents["job-1"].update(state="done", ended=1.0)
    assert await w.tick() == [[f'The command job-1 is done. Its output ends: "{"y" * 500}"']]
    w.agents["job-1"].update(state="working", ended=None)
    await w.add("command job-1 ended", "lost")
    w.agents = {}
    w.hooks = w.open()
    w.agents["job-1"] = dict(id="job-1", command="other", state="done", ended=2.0, output="")
    assert (await w.tick())[-1] == ["The command job-1 was stopped"]
    await fails(w.add("agents all done"), "No agent is working")
    await fails(w.add("agent nobody done"), "no agent")


async def test_time_and_requests():
    w = World()
    await w.add("in 30m", "tea", repeat=True, until="2h", to=["Sam"], request="remind me")
    assert set(w.hooks.public()[0]) == set(H.PUBLIC) and w.hooks.public()[0]["until"] == now + 7200
    await w.tick(1799)
    assert not w.fired
    await w.tick(1)
    await w.tick(1799)
    assert len(w.fired) == 1
    await w.tick(1)
    assert len(w.fired) == 2 and w.fired[1][0]["fired"] == 2 and w.fired[1][0]["request"] == "remind me"
    changes = w.changes
    await w.tick(3600)
    assert not w.names() and w.changes == changes + 1 and len(w.fired) == 2

    await w.add(f"at {time.strftime('%H:%M', time.localtime(now + 120))}", "at", repeat=True)
    await w.tick(125)
    await w.tick(3600)
    assert len(w.fired) == 3
    await w.tick(86400)
    assert len(w.fired) == 4

    for m, part in ((dict(name=""), "name"), (dict(do=" "), "do"), (dict(when=None), "when"),
                    (dict(repeat="no"), "repeat"),
                    (dict(to="Sam"), "to"), (dict(until="soon"), "time"), (dict(name=5), "name")):
        await fails(w.hooks.add(dict(dict(name="n", when="in 1m", do="d"), **m)), part)
    w.hooks.stop("all")
    for i in range(H.LIMIT):
        await w.add("in 1h", f"hook {i}")
    await fails(w.add("in 1h", "one more"), "already")
    await w.add("in 2h", "Hook 3")  # Replaces.
    assert len(w.names()) == H.LIMIT and "Hook 3" in w.names()
    assert w.hooks.stop("hook-19") == ["hook 19"] and w.hooks.stop("Hook 3") == ["Hook 3"]
    for bad in ("hook", "nothing"):
        try:
            w.hooks.stop(bad)
        except ValueError:
            continue
        raise AssertionError(bad)


async def test_messages():
    w = World()
    await w.add('message from "Sam" in "signal"', "sam", repeat=True)
    await w.add('message in "web.whatsapp.com" and in 10s', "web")
    say = w.hooks.notified
    say("Signal", "", "Samantha", "hi")
    say("Slack", "", "Sam", "hi")
    say("Freefall", "", "Sam", "signal")
    say("Signal", "", "Friends", "Ann: Sam is here: look")
    assert await w.tick(0) == []
    assert "Ann" not in (w.dir / "hooks.json").read_text()
    say("Signal", "", "Friends", "Sam: hi all")
    say("Signal", "", "Friends", "Sam: hi all")  # The same again.
    assert await w.tick(0) == [['Friends in Signal wrote: "Sam: hi all"']]
    assert w.fired[0][0]["messages"] is True
    say("Firefox", "firefox", "Bob", H.markup('<a href="x">web.whatsapp.com</a>\n\n<b>yo</b> &amp; bye'))
    say("x", "signal-desktop", "Sam", "during the rest")
    assert len(await w.tick(30)) == 2  # "web" fires; "sam" rests.
    assert w.fired[1][1][0] == 'Bob in Firefox wrote: "web.whatsapp.com\n\nyo & bye"'
    assert (await w.tick(31))[-1] == ['Sam in x wrote: "during the rest"']
    await w.hooks.deafen()


async def test_monitor():
    line = json.dumps(dict(type="method_call", member="Notify", payload=dict(type="susssasa{sv}i", data=[
        "Signal", 0, "", "Sam", "x" * 100_000, [], {"desktop-entry": dict(type="s", data="signal")}, -1])))
    pid = Path(tempfile.mkdtemp()) / "pid"
    H.MONITOR = [sys.executable, "-c", "import os, sys, time; open(sys.argv[1], 'w').write(str(os.getpid()));"
                 "print('junk'); print(sys.argv[2], flush=True); time.sleep(60)", str(pid), line]
    w = World()
    await w.add('message from "Sam"', "sam", repeat=True)
    task = asyncio.create_task(w.hooks.run())
    for _ in range(80):
        await asyncio.sleep(0.05)
        if w.fired:
            break
    assert w.fired and w.fired[0][1][0].startswith('Sam in Signal wrote: "xxx') and len(w.fired[0][1][0]) < 1040
    process = int(pid.read_text())
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task
    assert not Path(f"/proc/{process}").exists() and w.hooks.listener is None

    H.MONITOR = ["no-such-busctl"]
    await fails(w.add('message from "Sam"'), "cannot be watched")
    H.MONITOR = [sys.executable, "-c", "import time; time.sleep(60)"]
    os.environ["FREEFALL_WINDOWS"] = "1"
    await fails(w.add('message from "Sam"'), "cannot be watched")
    del os.environ["FREEFALL_WINDOWS"]


async def test_screen():
    global screen, bar, locked
    w, on = World(), dict(output="DP-1", area=None)
    screen = ["Build running"]
    await fails(w.add('screen shows "build running"', screen=on), "already")
    await fails(w.add('screen loses "build done"', screen=on), "does not show")
    await fails(w.add("screen changes", screen=dict(output="gone")), "cannot be captured")
    await fails(w.add("screen changes"), "which screen")
    await fails(w.add("screen changes", screen=dict(output="DP-1", area=[0, 0, 2, 1])), "fractions")

    bar = "Deploy finished"  # Freefall's own words do not count.
    await w.add('screen shows "deploy finished"', "shows", screen=on, repeat=True)
    await w.add('screen loses "build running"', "loses", screen=on)
    await w.add("screen changes", "changes", screen=on)
    assert await w.tick() == []
    screen = ["Build running", "Deploy, finished!"]
    await w.tick()
    assert [h["name"] for h, _ in w.fired] == ["shows", "changes"]
    assert w.fired[0][1] == ['The screen shows "deploy finished"']

    screen = []
    await w.tick(20)
    assert len(w.fired) == 2  # Gone once is not gone.
    await w.tick(20)
    assert w.fired[2][1] == ['The screen no longer shows "build running"']

    seen = shots
    await w.tick(5)
    assert shots == seen  # Nothing is looked at while the only hook rests.
    screen = ["Deploy finished"]
    await w.tick(20)  # The first look after the rest is a new start.
    await w.tick(20)
    assert shots == seen + 2 and len(w.fired) == 3
    screen = []
    await w.tick(20)
    screen = ["Deploy finished"]
    locked = True
    await w.tick(20)
    assert shots == seen + 3 and len(w.fired) == 3
    locked = False
    await w.tick(20)
    assert len(w.fired) == 4

    screen, bar = ["top line"], None
    await w.add('screen shows "bottom"', "area", screen=dict(output="DP-1", area=[0, 0, 1, 0.5]))
    screen = ["top line", "", "", "", "", "bottom"]
    await w.tick(20)
    assert "area" in w.names()


async def test_windows_and_files():
    global clients
    w = World()
    folder = Path(tempfile.mkdtemp())
    clients = [dict(address="1", title="Notes", **{"class": "editor"})]
    await fails(w.add('window "browser" closes'), "no window")
    await w.add('window "Download" opens', "opens")
    await w.add('window "EDITOR" closes', "closes")
    await w.add(f'file "{folder}/*.zip" changes', "file")
    assert await w.tick() == []
    clients = [dict(clients[0], title="Download done")]  # A new title counts.
    (folder / "a.zip").write_text("1")
    assert await w.tick() == [['A window "Download" opened']]
    (folder / "a.zip").write_text("12")
    assert len(await w.tick()) == 1  # Still growing.
    assert (await w.tick())[-1] == [f"Changed: {folder}/a.zip"]
    clients = []
    assert (await w.tick())[-1] == ['The window "EDITOR" closed']


async def test_saving():
    global screen, clients
    w = World()
    folder = Path(tempfile.mkdtemp())
    screen, clients = [], []
    await w.add(f'file "{folder}/x" changes and screen shows "ready" and window "app" opens', "all",
                screen=dict(output="DP-1", area=None), repeat=True)
    assert (w.dir / "hooks.json").stat().st_mode & 0o777 == 0o600
    (folder / "x").write_text("while away")
    screen, clients = ["ready"], [dict(address="1", title="app")]
    again = World(w.dir)
    assert again.hooks.public() == w.hooks.public()
    await again.tick()
    assert await again.tick() == []  # The screen and the windows start afresh; the file did change.
    screen, clients = [], []
    await again.tick(10)
    screen, clients = ["ready"], [dict(address="2", title="app")]
    assert len(await again.tick(10)) == 1

    (w.dir / "hooks.json").write_text("{nonsense")
    assert World(w.dir).names() == [] and (w.dir / "hooks.broken").exists()


async def main():
    test_grammar()
    for test in (test_agents, test_time_and_requests, test_messages, test_monitor, test_screen,
                 test_windows_and_files, test_saving):
        await asyncio.wait_for(test(), 20)
    print("ok")


asyncio.run(main())
