"""The model's own command lines, with a pretend crew. No model.

Run: ../squashfs-root/python/bin/python3 -I test_agents.py
"""

import asyncio
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agents
import fastvoice
import guide
import native
from freefall.commands import ELEMENT_VERBS, MUTATING, Rejected, parse_line

GOOD = {
    'agent start "Snake" "write \\"snake\\" now" model=opus effort=high then="open it"': dict(
        op="start", name="Snake", task='write "snake" now', model="opus", effort="high", then="open it"),
    'agent tell Snake game "make it blue"': dict(op="tell", agent="Snake game", text="make it blue"),
    'agent ask Snake "which file?"': dict(op="ask", agent="Snake", text="which file?"),
    "agent open all": dict(op="open", agent="all"),
    "plugin homelab alerts": dict(id="homelab", op="alerts", text=""),
    'plugin cyber-range start "project 100 for 3 hours"': dict(id="cyber-range", op="start", text="project 100 for 3 hours"),
    'run "ls | wc -l" dir="~/a b"': dict(command="ls | wc -l", dir="~/a b"),
    'sketch "a cat" 1 2 30 40': dict(subject="a cat", box=[1, 2, 30, 40]),
    'hook "answer Sam" when="message from \\"Sam\\"" do="answer" repeat for=2h to="Sam"': dict(
        op="add", name="answer Sam", when='message from "Sam"', do="answer", repeat=True, until="2h", to="Sam", area=None),
    """hook "built" when='screen shows "Build passed"' do="deploy" area=0,0,500,250""": dict(
        op="add", name="built", when='screen shows "Build passed"', do="deploy", repeat=False, until=None, to="",
        area=[0, 0, 500, 250]),
    'hook stop "answer Sam"': dict(op="stop", name="answer Sam"),
    "hook stop all": dict(op="stop", name="all"),
}
BAD = ["run ls", "plugin homelab find web01; rm", 'plugin homelab find "a" "b"', "agent start is confirmed already, so I'm done here.", "agent dance x", 'run "ls" now=1', 'sketch "a cat" 1 2', 'agent tell x "open', 'run "' + "x" * 2000 + '"',
       'hook "x" when="whenever" do="y"', 'hook "x" when="in 5m"', 'hook "x" when="in 5m" do="y" for=soon',
       'hook "x" when="in 5m" do="y" area=1,2', 'hook "x" when="in 5m" do="y" now', 'hook stop "a" for=1h']
DRAWS = {
    "Draw a tree.": "a tree",
    "can you draw me a red car please": "a red car",
    "draw a cat on my screen": "a cat",
    "draw an arrow to the save button on the screen": None,
    "draw a tree in Paint": None,
    "draw it bigger": None,
    "open Firefox": None,
}


async def main():
    for line, args in GOOD.items():
        assert parse_line(line, width=1000, height=1000).args == args, line
    for line in BAD:
        assert isinstance(parse_line(line, width=1000, height=1000), Rejected), line
    assert agents.parse("hook it up to the printer") is None
    assert parse_line("override off", width=9, height=9).verb == "override"
    for line in ("override on", "override", "override off now"):  # Only the user's button does that.
        assert isinstance(parse_line(line, width=9, height=9), Rejected), line
    for text, subject in DRAWS.items():
        assert guide.drawing(text) == subject, text
    assert guide.drawing("draw a box around it on the screen", local=True)

    # What the program can do but the prompt leaves out, the model does not know it has.
    drive = native.prompt._PROMPTS[native.PLATFORM]
    lines = MUTATING - ELEMENT_VERBS | native.ERRANDS - {"alexa", "house", "plugin"} | {  # Those: alexa.told and plugins.told.
        "inspect", "run", "sketch", "place", "mark", "dictate", "standby", "recall", "hide", "forget"}
    assert not (missing := {v for v in lines if not re.search(rf"(?m)^{v}\b|\| {v}\b|write {v} ", drive)}), missing
    voices = re.findall(r'(?m)^    "(\w+)": \("\w\w_', Path(native.__file__).with_name("speak.py").read_text())
    assert voices and all(v in agents.ABOUT for v in voices), voices
    about = native.fit(agents.ABOUT)
    assert about in drive and about in native.prompt.GUIDE_PROMPT
    blind = fastvoice.messages(dict(question="What can you do?"))[0].content
    assert about in blind and fastvoice.LOOK not in blind  # Without the screen nothing else knows it.

    asked = []

    async def crew(reader, writer):
        r = json.loads(await reader.readline())
        asked.append(r)
        code = 1 if "bad" in r.get("command", "") else 0
        reply = dict(ok=False, error="no such agent") if r.get("agent") == "ghost" else dict(
            ok=True, hook=dict(name=r.get("name")), names=[r.get("hook")], status="done", output="hi", code=code, agent=dict(name="Snake", label="Opus 5.6", effort="low", dir="/x"))
        writer.write(json.dumps(dict(reply, n=r["n"])).encode() + b"\n")
        writer.close()

    with tempfile.TemporaryDirectory() as tmp:
        os.environ["FREEFALL_CREW_SOCK"] = tmp + "/crew.sock"
        server = await asyncio.start_unix_server(crew, tmp + "/crew.sock")
        said = []
        c = native.Connection(SimpleNamespace(local=False), None, lambda **e: said.append(e))
        c.key, c.words, c.heard, c.sketches, c.ink, c.notes, c.steered = 1, "words", "words", [], [], [], []
        c.answer = c.written = ""
        c.size, c.over = [1, 1], False
        b = SimpleNamespace(feedback=[])
        c.session = SimpleNamespace(planning=b)
        frame = SimpleNamespace(width=1000, height=500)

        async def do(line):
            b.feedback.clear()
            await c.extra(parse_line(line, width=1000, height=500), frame)
            return b.failed, b.feedback[0]

        failed, told = await do('run "good"')
        assert not failed and "hi" in told and asked[-1]["approved"]
        failed, told = await do('run "bad"')
        assert failed and "exit code 1" in told
        failed, told = await do('agent stop "ghost"')
        assert failed and "no such agent" in told
        await do('agent ask Snake "why?"')
        assert said[-1]["aside"] == "Hold on, let me ask Snake."
        prefs = native.agents.model_preferences
        prefs.AGENT = Path(tmp) / "agent-model"
        await do('agent start "Snake" "make snake" model=opus')
        assert "model" not in asked[-1]  # Nobody asked for Opus.
        for chosen, model in (("sol", "sol"), ("auto", None), ("gone", None), ("sol", "sol")):
            prefs.write(prefs.AGENT, chosen)
            await do('agent start "Snake" "make snake" model=opus')
            assert asked[-1].get("model") == model
        c.heard = "make snake with opus"
        await do('agent start "Snake" "make snake" model=opus')
        assert asked[-1]["model"] == "opus"
        prefs.write(prefs.AGENT, "auto")
        assert c.notes[-1] == "Snake is under way with Opus 5.6, low effort."
        # Hooks: whom a message may reach unasked, and where to look.
        c.event, c.words, c.heard = False, "answer sam and tell Dana Lee", "answer sam and tell dana lee"
        c.desktop = SimpleNamespace(output="DP-1")
        failed, told = await do("""hook "h" when='message from "Max" or screen changes' do="x" to="max, Dana Lee, Eve" area=500,0,900,250""")
        sent = asked[-1]
        assert not failed and "Eve" in told and sent["op"] == "hook" and sent["to"] == ["max", "Dana Lee"], sent
        assert sent["screen"] == dict(output="DP-1", area=[0.5, 0, 0.9, 0.5]) and sent["request"] == c.words
        assert c.notes[-1] == "I'll watch for that." and not sent["repeat"] and sent["until"] is None
        await do('hook "t" when="in 5m" do="x"')
        assert asked[-1]["screen"] is None
        assert c.doing(parse_line('hook "t" when="in 5m" do="x"', width=9, height=9)) == ("Watching for", "t")
        c.event, before = True, len(asked)
        failed, told = await do('hook "t" when="in 5m" do="x"')
        assert failed and "only the user can set a hook" in told and len(asked) == before
        failed, told = await do('hook stop "t"')  # Stopping is allowed.
        assert not failed and asked[-1] == dict(op="unhook", hook="t", n=1) and c.notes[-1] == "I stopped watching for t."
        c.event = False
        # Closing again in a later turn is refused once.
        posted = []

        async def execute(cmd, *_):
            posted.append(cmd.raw)

        c.closed, c.last = None, ""
        c.desktop = SimpleNamespace(title="x", focus={}, execute=execute, acted=0)
        c.session = SimpleNamespace(planning=b, stopping=False, mode="drive", cmd_id=1, consent=True,
                                    ring=SimpleNamespace(newest=lambda: frame))
        for b._turn_no, n in ((1, 1), (1, 2), (2, 2), (2, 3)):
            try:
                await c.dispatch(dict(line="press ctrl+w", mode="drive", cmd_id=1))
            except ValueError as exc:
                assert str(exc) == native.CLOSED and native.recoverable(native.CLOSED, "drive")
            assert len(posted) == n
        c.quiet = True  # Half a sentence must start nothing.
        try:
            await do('run "good"')
            raise AssertionError("ran ahead")
        except ValueError:
            pass
        server.close()
    print("ok")


asyncio.run(main())
