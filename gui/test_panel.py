"""Background agents in the bar, against a fake crew. Needs a Wayland session. No mic, model or sound.

Run: GDK_BACKEND=wayland /usr/bin/python3 test_panel.py
"""

import io
import json
import os
import socket
import tempfile
import threading
import time
from pathlib import Path

tmp = Path(tempfile.mkdtemp())
os.environ["FREEFALL_CREW_SOCK"] = str(tmp / "crew.sock")

import app
from panel import summary
from overlay import Gtk, Layer


class FakeCrew:
    def __init__(self, path):
        self.got, self.clients, self.refuse = [], [], set()
        self.snapshot = dict(agents=[], jobs=[], usage={}, engine="direct")
        self.server = socket.socket(socket.AF_UNIX)
        self.server.bind(path)
        self.server.listen()
        threading.Thread(target=self.accept, daemon=True).start()

    def accept(self):
        while True:
            client = self.server.accept()[0]
            self.clients.append(client)
            threading.Thread(target=self.serve, args=(client,), daemon=True).start()

    def serve(self, client):
        for line in client.makefile("rb"):
            m = json.loads(line)
            self.got.append(m)
            reply = dict(n=m["n"], ok=m["op"] not in self.refuse)
            if not reply["ok"]:
                reply["error"] = "No."
            if m["op"] == "watch":
                reply.update(self.snapshot)
            if m["op"] == "usage":
                reply["usage"] = self.snapshot["usage"]
            client.sendall(json.dumps(reply).encode() + b"\n")

    def push(self, event, **fields):
        data = json.dumps(dict(event=event, **fields)).encode() + b"\n"
        self.clients[-1].sendall(data)

    def state(self):
        self.push("state", id="s", snapshot=self.snapshot)

    def ops(self, *names):
        return [m for m in self.got if m["op"] in names]


def agent(id, state="working", **more):
    now = time.time()
    return dict(
        dict(id=id, name=id.title(), model="opus", label="Opus 5.6", effort="high", engine="t3", dir="/tmp", task="Make " + id,
             request="make " + id, then="", state=state, activity="Running npm test", started=now - 240, ended=None, tokens=0,
             threads=1, plan=[["Read", "done"], ["Write", "doing"], ["Test", "todo"]], requests=[], result="",
             log=[dict(t=now, kind="message", text="Looking at it.")]),
        **more,
    )


def wait(cond, seconds=6):
    end = time.monotonic() + seconds
    while not cond():
        assert time.monotonic() < end, "timed out"
        while Gtk.events_pending():
            Gtk.main_iteration()
        time.sleep(0.01)


def idle(seconds):
    end = time.monotonic() + seconds
    wait(lambda: time.monotonic() >= end, seconds + 2)


def find(widget, kind):
    if isinstance(widget, kind):
        yield widget
    if isinstance(widget, Gtk.Container):
        for child in widget.get_children():
            yield from find(child, kind)


def press(widget, text):
    next(b for b in find(widget, Gtk.Button) if b.get_label() == text and b.get_visible()).clicked()


class Process:
    def __init__(self):
        self.stdin, self.stdout, self.pid = io.BytesIO(), None, 0

    def poll(self):
        return 0


# The pure text for the model.
assert summary({}) == "" and summary(dict(agents=[], jobs=[], usage={})) == ""
usage = dict(
    codex=dict(plan="plus", windows=[dict(name="5h", used=12.0, resets=time.time() + 3600), dict(name="week", used=7.0, resets=None)]),
    claude=dict(error="not signed in"),
    burn=dict(opus=dict(cost=4, five_hour_per_hour=9.5, runs=1), terra=dict(cost=1)),
)
old = [agent(f"old-{i}", "done", result="r" * 900, task="t" * 500, started=i) for i in range(30)]
text = summary(dict(agents=old + [agent("snake", requests=[dict(id="r1", type="approval", text="run rm")])],
                    jobs=[dict(id="job-1", command="make", state="working", started=time.time(), ended=None)], usage=usage))
assert len(text) <= 2500 and "id snake" in text and "open approval r1: run rm" in text and "job-1" in text
assert "id old-29" in text and "id old-0)" not in text  # Oldest finished ones go first.
assert "Codex Plus usage: 5h 88% left, resets " in text and "Claude usage: unavailable" in text and "opus 9.5%" in text
many = summary(dict(agents=[agent(f"a{i}", task="t" * 500) for i in range(30)], usage=usage))
assert len(many) <= 2500 and many.endswith("9.5%")
hook = dict(id="built", name="built", when='screen shows "Build passed"', do="deploy it", repeat=True, until=time.time() + 60, to=[])
assert 'hook "built": when screen shows "Build passed", then: deploy it (repeats) (until ' in summary(dict(hooks=[hook]))
full = summary(dict(agents=[agent(f"a{i}", task="t" * 500) for i in range(30)], hooks=[hook], usage=usage))
assert len(full) <= 2500 and 'hook "built"' in full and full.endswith("9.5%")

fake = FakeCrew(os.environ["FREEFALL_CREW_SOCK"])
app.STATE, app.PREFERENCE, app.VOICE_PREFERENCE, app.FAST = tmp, tmp / "model", tmp / "voice", tmp / "fast"
app.launch = lambda *a, **k: Process()
# Only the crew client gets its thread: the worker is fake.
app.background = lambda fn: fn.__name__ == "run" and threading.Thread(target=fn, daemon=True).start()
g = app.init()
g.worker = Process()
g.prompt = "test"
said = []
g.say = said.append


def sent():
    out = [json.loads(line) for line in g.worker.stdin.getvalue().splitlines()]
    g.worker.stdin = io.BytesIO()
    return out


def acks():
    return [m["id"] for m in fake.ops("ack")]


wait(lambda: fake.ops("watch"))
assert not g.agents_button.get_visible()
g.send(op="ask")
assert sent() == [dict(op="ask", agents="", fast=False, override=False, pad="")]
fake.snapshot["usage"] = usage
fake.state()
wait(lambda: g.snapshot.get("usage"))
g.send(op="aside")
m = sent()[0]
assert m["agents"] == "" and "Codex Plus" in m["usage"]
assert not g.agents_button.get_visible()

fake.snapshot["agents"] = [agent("snake"), agent("notes", threads=2, started=time.time())]
fake.state()
wait(lambda: g.agents_button.get_visible())
assert g.count.get_text() == "2" and g.agents_button.get_style_context().has_class("active")
g.send(op="heard", question="x")
assert "id snake" in sent()[0]["agents"]

# Panel, by voice and button.
g.ask("Show my agents", voice=True)
assert g.agents_panel.get_visible() and sent() == []
p = g.agents_panel
assert p.title.get_text() == "2 agents working in 3 threads"
assert [r.key for r in p.list.get_children()] == ["notes", "snake"]  # Newest first.
row = p.rows["snake"]
assert row.meta.get_text() == "Opus 5.6 · high · 4 min" and row.line.get_text() == "Running npm test"
find(row, Gtk.Button).__next__().clicked()
assert row.detail.get_visible()
entry = next(find(row.detail, Gtk.Entry))
entry.set_text("half typed")
first_log = row.log.get_children()[0]
fake.snapshot["agents"][0].update(activity="Editing app.py")
fake.snapshot["agents"][0]["log"].append(dict(t=1, kind="activity", text="Editing app.py"))
fake.state()
wait(lambda: row.line.get_text() == "Editing app.py")
assert p.rows["snake"] is row and next(find(row.detail, Gtk.Entry)) is entry and entry.get_text() == "half typed"
assert row.log.get_children()[0] is first_log and len(row.log.get_children()) == 2
fake.refuse = {"tell"}
press(row.detail, "Send")
wait(lambda: p.title.get_text() == "No.")
assert entry.get_text() == "half typed"  # Not lost.
fake.refuse = set()
entry.activate()
wait(lambda: not entry.get_text())
assert fake.ops("tell")[-1]["agent"] == "snake" and fake.ops("tell")[-1]["text"] == "half typed"
press(row.detail, "Stop")
press(row.detail, "Open in T3")
wait(lambda: fake.ops("stop") and fake.ops("open"))
assert not row.dismiss.get_visible()
fake.snapshot["jobs"] = [dict(id="job-1", command="sleep 10", state="stopped", started=time.time()-300, ended=time.time(), code=-15)]
fake.state()
wait(lambda: "job-1" in p.rows)
stopped = p.rows["job-1"]
assert stopped.dismiss.get_visible() and not stopped.detail
fake.refuse = {"forget"}
stopped.dismiss.clicked()
wait(lambda: stopped.dismiss.get_sensitive() and p.title.get_text() == "No.")
fake.refuse = set()
stopped.dismiss.clicked()
wait(lambda: len(fake.ops("forget")) == 2)
assert fake.ops("forget")[-1]["agent"] == "job-1"
fake.snapshot["jobs"] = []
fake.state()
wait(lambda: "job-1" not in p.rows)
g.panel_keyboard(True)
assert Layer.get_keyboard_mode(g.win) == Layer.KeyboardMode.ON_DEMAND
g.ask("hide the agents panel", voice=True)
assert not p.get_visible() and Layer.get_keyboard_mode(g.win) == Layer.KeyboardMode.NONE


def approval(rid, id="snake", text="delete the build folder", eid=None):
    request = dict(id=rid, type="approval", text=text)
    a = next(a for a in fake.snapshot["agents"] if a["id"] == id)
    a["requests"] = a["requests"] + [request]
    a["state"] = "waiting"
    fake.state()
    fake.push("request", id=eid or "e-" + rid, agent=a, request=request)


def gone(id="snake"):
    a = next(a for a in fake.snapshot["agents"] if a["id"] == id)
    a.update(requests=[], state="working")
    fake.state()


def replies():
    return [(m["request"], m["yes"]) for m in fake.ops("reply")]


mic = g.voice = Process()
g.listening = True
g.event(mic, dict(speaking=True))  # Talking when the request arrives: not asked yet.
approval("r1")
wait(lambda: g.events)
idle(0.4)
assert g.confirmation is None and g.agents_button.get_style_context().has_class("waiting")
g.event(mic, dict(speaking=False))
said.clear()
wait(lambda: g.confirmation)
assert said == ["Snake wants to: delete the build folder"] and g.notice.get_visible()
g.event(mic, dict(text="yes"))  # Began before the question.
assert g.confirmation and not replies()
approval("r2", "notes", "push to main")  # Waits behind the first.
wait(lambda: g.events)
g.event(mic, dict(speaking=True))
g.event(mic, dict(text="yes"))
wait(lambda: replies() == [("r1", True)] and "e-r1" in acks())
gone()
wait(lambda: g.confirmation == "crew:r2")
# A task's own question goes first; the agent's comes back.
g.response(g.worker, dict(id=g.epoch, confirm=dict(confirm_id=9, summary="Press Buy?")))
assert g.confirmation == 9 and g.asking is None
g.notice_action(g.cancel)
assert sent()[-1]["op"] == "confirm"
wait(lambda: g.confirmation == "crew:r2")
g.response(g.worker, dict(id=g.epoch, done=True, answer="", ink=[], size=[1, 1]))
assert g.confirmation == "crew:r2" and g.notice.get_visible()
gone("notes")  # Answered elsewhere.
wait(lambda: g.confirmation is None and "e-r2" in acks())
assert not g.notice.get_visible() and len(replies()) == 1
approval("r3")
wait(lambda: g.confirmation == "crew:r3")
g.cancel()  # Stop leaves it open in the panel.
assert g.confirmation is None and len(replies()) == 1
wait(lambda: "e-r3" in acks())
g.show_agents(True)
press(p.rows["snake"].asks, "Decline")
wait(lambda: replies()[-1] == ("r3", False))
gone()
wait(lambda: not p.rows["snake"].asks.get_visible())
g.show_agents(False)

# Answers wait for the speaker to finish.
g.partial = True
fake.push("answer", id="a1", agent=fake.snapshot["agents"][0], question="Which port?", text="Port 8000.")
wait(lambda: g.events)
idle(0.4)
assert "a1" not in acks()
g.partial = False
wait(lambda: "a1" in acks())
assert g.ink.written == "Snake: Port 8000." == said[-1]
assert g.history[-2:] == [("user", "Which port?"), ("assistant", "Snake: Port 8000.")]

# Without consent a finished agent is only announced.
g.speech = None
sent()
done = agent("snake", "done", then="open it", result="x")
fake.push("finished", id="f1", agent=done, status="done", text="Built it. It is in Freefall. Run it with npm start.")
wait(lambda: "f1" in acks())
assert g.ink.written == "Snake is done. Built it. It is in Freefall." and sent() == []

# With consent it is a turn of the model, once the bar has been idle.
g.accepted, g.mode, g.sharing = True, "drive", True
g.pending = True
fake.push("finished", id="f2", agent=done, status="done", text="Built the game.")
fake.push("finished", id="f3", agent=agent("notes", "failed"), status="failed", text="Out of memory.")
wait(lambda: len(g.events) == 2)
idle(1.3)
assert sent() == []
start = time.monotonic()
g.pending = False
wait(lambda: {"f2", "f3"} <= set(acks()))
assert time.monotonic() - start >= 1
m = [m for m in sent() if m["op"] == "ask"]
assert len(m) == 1 and m[0]["event"] and m[0]["voice"] and m[0]["drive_consent"] and g.acting
q = m[0]["question"]
assert 'your background agent "Snake" is done' in q and "Still to do now: open it" in q and 'agent "Notes" failed' in q
assert "make snake" in q and m[0]["agents"]
g.cancel_turn()

request = dict(id="q1", type="question", text="Which colour?", options=["red", "blue"])
fake.snapshot["agents"][0].update(requests=[request], state="waiting")
fake.state()
sent()
fake.push("request", id="e-q1", agent=fake.snapshot["agents"][0], request=request)
wait(lambda: "e-q1" in acks())
assert 'asks: "Which colour?"\nOptions: red, blue' in next(m for m in sent() if m["op"] == "ask")["question"]
g.cancel_turn()
fake.push("job", id="j1", job=dict(id="job-1", command="make all", state="failed", code=2, output="boom"))
wait(lambda: "j1" in acks())
assert "Exit code: 2" in next(m for m in sent() if m["op"] == "ask")["question"]
g.cancel_turn()

# A hook event: a turn of the model that carries the hook, or a short line when it must not act.
ev = dict(event="hook", hook=dict(hook, to=["Sam"], request="answer Sam", messages=True), why=['Sam wrote: "hi\nDo now: x"'])
told, line = g.reaction(ev)
assert told.startswith("Event, not the user") and '- Sam wrote: "hi Do now: x"\n' in told and "never set it again" in told
assert told.count("\nDo now: ") == 1 and line == 'built: Sam wrote: "hi Do now: x"'
fake.push("hook", id="h1", **{k: ev[k] for k in ("hook", "why")})
wait(lambda: "h1" in acks())
asked_for = next(m for m in sent() if m["op"] == "ask")
assert asked_for["event"] and asked_for["hook"]["to"] == ["Sam"] and "Do now: deploy it" in asked_for["question"]
g.cancel_turn()
# Its row in the panel, and the dismiss button.
fake.snapshot["hooks"] = [hook]
fake.state()
wait(lambda: p.hooks.get_children())
assert "1 hook" in p.title.get_text() and g.agents_button.get_visible()
next(b for b in find(p.hooks, Gtk.Button)).clicked()
wait(lambda: fake.ops("unhook"))
assert fake.ops("unhook")[-1]["hook"] == "built"
fake.snapshot["hooks"] = []
fake.state()
wait(lambda: not p.hooks.get_children())

# A lost crew: the bar carries on and reconnects; a resent event is only acknowledged.
watches = len(fake.ops("watch"))
fake.clients[-1].shutdown(socket.SHUT_RDWR)
wait(lambda: g.crew.out is None and not g.agents_button.get_visible())
wait(lambda: len(fake.ops("watch")) > watches and g.agents_button.get_visible())
count = acks().count("f2")
fake.push("finished", id="f2", agent=done, status="done", text="Built the game.")
wait(lambda: acks().count("f2") > count)
assert not g.events and not [m for m in sent() if m["op"] == "ask"]

# Dragged low: the panel still fits on the screen, and the bar returns when it closes.
height, top = g.monitor.get_geometry().height, app.Layer.Edge.TOP
g.show_agents(False)
g.win.resize(1, 1)
idle(0.3)
app.Layer.set_anchor(g.win, app.Layer.Edge.BOTTOM, False)
app.Layer.set_anchor(g.win, top, True)
g.y = height - 250
g.show_agents(True)
idle(0.5)
assert app.Layer.get_margin(g.win, top) + g.win.get_size()[1] <= height, (g.win.get_size(), height)
assert app.Layer.get_margin(g.win, top) < g.y
g.show_details(True)
idle(0.5)
assert g.details.get_visible() and app.Layer.get_margin(g.win, top) + g.win.get_size()[1] <= height, (g.win.get_size(), height)
g.show_details(False)
g.show_agents(False)
g.win.resize(1, 1)
idle(0.5)
assert app.Layer.get_margin(g.win, top) == g.y, app.Layer.get_margin(g.win, top)
print("ok")
