"""Which shortcuts ask in Drive. Runs the real gate with input replaced. No model.

Run: ../squashfs-root/python/bin/python3 -I test_gate.py
"""

import asyncio
import sys
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import native
from freefall.safety.gate import Verdict
from ahead import sends
from permission import question
from freefall.commands import parse_line
from freefall.config import load_config
from freefall.decide import get_decider
from freefall.types import Frame

ASKS = {
    "press ctrl+w": False,
    "press ctrl+t": False,
    "press ctrl+shift+w": True,
    "press ctrl+q": True,
    "press alt+f4": True,
    "press ctrl+f4": True,
}


class Socket:
    async def send(self, packet):
        pass


async def main():
    cfg = load_config()
    cfg.drive_allowed = True
    s = native.DesktopSession(cfg, ws=Socket())
    s.warming = asyncio.create_task(asyncio.sleep(0))  # Do not start Codex.
    await s.create(
        dict(
            modes=["drive"],
            mode="drive",
            drive_consent=True,
            capture="screen",
            platform="linux",
            confirmations=True,
            displays=[{"id": 0}],
        )
    )
    s.cmd_id = "test"
    gate = native.HyprlandGate(s, get_decider("local", cfg))
    asked = []

    async def ask(cmd, verdict):
        asked.append(cmd.raw)
        return False

    gate.confirm = ask
    frame = Frame(b"", 1280, 800, time.monotonic())
    for line, want in ASKS.items():
        asked.clear()
        cmd = parse_line(line, width=1280, height=800)
        v = await gate.finalize(cmd, await gate.assess(cmd, frame, "Task: close this tab"))
        assert bool(asked) == want, (line, v)
        assert want or v.action == "allow", (line, v)
    # Closing the app is fine when that is the request.
    gate.request = "Close Firefox"
    cmd = parse_line("press ctrl+q", width=1280, height=800)
    assert (await gate.finalize(cmd, await gate.assess(cmd, frame, "Task: Close Firefox"))).action == "allow"
    gate.request = ""

    # What a line lands on decides, not the words of the request.
    class Desktop:
        el = None

        async def element(self, *_):
            return self.el

        async def focused(self):
            return self.el

        def at_prompt(self):
            return False

    s.desktop = desk = Desktop()
    form = "Task: Fill this in for Dana. Don't submit it"
    send = "Task: Send Maya a message that I'm late"
    field, box = dict(role="field", title="Full name"), dict(role="AXTextArea", title="Message Maya")
    button = lambda name, **k: dict(role="button", title=name, **k)
    for line, task, el, want in [
        ("click 9 9", form, field, False),
        ('type "Dana Reyes"', form, field, False),
        ('type "please send me the receipt"', form, field, False),
        ("press return", form, field, False),
        ("click 9 9", form, button("Submit registration"), True),
        ("click 9 9", "Task: get me a mug", button("Place order"), True),
        ("click 9 9", "Task: get me a mug", button("Add to cart"), False),
        ("click 9 9", "Task: get me a mug", button("Remove"), False),
        ("click 9 9", form, button("OK", dialog="Delete report 12? This cannot be undone."), True),
        ("click 9 9", form, button("Cancel", dialog="Delete report 12? This cannot be undone."), False),
        ("click 9 9", form, dict(role="link", title="How to send money to friends and family abroad"), False),
        ("click 9 9", form, dict(role="menuitem", title="Format"), False),
        ("click 9 9", form, dict(role="checkbox", title="Send me the newsletter"), False),
        ("click 9 9", send, dict(role="listitem", title="Maya Lin"), False),
        ('type "I am late"', send, box, False),
        ("press return", send, box, True),
        ('type "I am late\\n"', send, box, True),
        ("click 9 9", send, button("Send"), True),
        ('type "hunter2"', form, dict(role="securetextfield", title="Password"), True),
        ('type "projects\\n"', "Task: make a folder called projects", field, False),
        ('type "Dear Ms Park,\\n\\nThank you."', "Task: write a letter", dict(role="document"), False),
        ("press delete", "Task: delete old.txt", dict(role="listitem", title="old.txt"), False),
        ("press shift+delete", "Task: delete old.txt", dict(role="listitem", title="old.txt"), True),
        ('open "documents"', "Task: delete old.txt", None, False),
        ("scroll 9 9 0 300", "Task: delete old.txt", None, False),
        ("press shift+del", "Task: delete old.txt", dict(role="listitem", title="old.txt"), True),
        ("press del", "Task: delete old.txt", dict(role="listitem", title="old.txt"), False),
        ("press ctrl+return", send, box, True),
        ("press escape", "Task: find a video", dict(role="menuitem", title="Try Premium for $0"), False),
        ("press return", "Task: find a video", button("Pay $12"), True),
        ('type "ls\\n"', "Task: list the files", None, False),
        ('type "rm -rf ~\\n"', "Task: list the files", None, False),
    ]:
        gate = native.HyprlandGate(s, get_decider("local", cfg))
        gate.confirm = ask
        s.held.clear()
        gate.typed_in_task = True
        desk.el = el
        asked.clear()
        cmd = parse_line(line, width=1280, height=800)
        v = await gate.finalize(cmd, await gate.assess(cmd, frame, task))
        assert bool(asked) == want, (line, el, v)
        assert want or v.action == "allow" or "rm" in line, (line, el, v)
        if line == "press return" and el is box:
            assert "It goes to “Message Maya”" in question(cmd, v, el, "I am late")
        if "hunter2" in line:
            assert "hunter2" not in question(cmd, v, el, "hunter2")

    # A click after typing is no second message. A real second one asks again, and says what it sends.
    gate = native.HyprlandGate(s, get_decider("local", cfg))
    gate.confirm = ask
    again = Verdict("confirm", "sends again: a message was already sent in turn 1 of this task", force=True)
    for text, el, want in (
        ('type "I am late"', box, False),
        ("click 9 9", dict(role="listitem", title="Maya Lin"), False),
        ("click 9 9", button("Send"), True),
    ):
        desk.el = el
        asked.clear()
        cmd = parse_line(text, width=1280, height=800)
        await gate.assess(cmd, frame, send)
        v = await gate.finalize(cmd, again)
        assert bool(asked) == want, (text, el, v)
    assert question(cmd, v, el, "", gate.message) == "Press “Send”? It sends “I am late” to “Message Maya”."

    assert question(parse_line("press return", width=9, height=9), v, box, "wrong chatI am late", gate.message).startswith(
        "Send “I am late”?"
    )

    # A message goes when the user said to tell or send it, without a question. One they want written is not sent: the line is handed back.
    pill, chat = button("Send"), dict(role="terminal", title="")
    for request, line, el, early in (
        ("Write a prompt for this agent about the footer", "press return", box, True),
        ("Write a prompt for this agent about the footer", "press return", None, True),
        ("Write Maya a message that I'll be late", "click 9 9", pill, True),
        ("Tell Maya I'll be late but don't send it yet", "click 9 9", pill, True),
        ("Prompt this agent to fix the footer", "press return", box, False),
        ("Prompt this agent to fix the footer", "press return", None, False),
        ("Prompt this agent to fix the footer", "press return", chat, False),
        ("Tell Maya I'll be late", "click 9 9", pill, False),
        ("Send hi to Maya", "press return", box, False),
        ("Send it", "press return", box, False),
        ("Open the chat and message Maya that I'll be late", "click 9 9", pill, False),
        ("Tell Maya I'll be late", "click 9 9", dict(role="listitem", title="Maya Lin"), False),
        ("Tell Maya I'll be late and send it", "click 9 9", pill, False),
        ("Tell Maya I'll be late and send it", "press return", box, False),
        ("Search for a blue mug", "press return", field, False),
    ):
        gate = native.HyprlandGate(s, get_decider("local", cfg))
        gate.confirm = lambda cmd, verdict: ask(cmd, verdict) if not sends(gate.request) else gate.ask(cmd, verdict)
        gate.typed_line, desk.el, s.sent_back = "I am late", el, ("", "")
        asked.clear()
        cmd = parse_line(line, width=1280, height=800)
        v = await gate.assess(cmd, frame, "Task: " + request)
        gate.request = request
        v = await gate.finalize(cmd, v)
        assert (s.sent_back[0] == cmd.raw) == early, (request, line, el, v)
        assert v.action == "allow" and not asked, (request, line, el, v, asked)
    s.sent_back = "", ""

    # What they said about a message covers neither a second one just the same, nor money, nor deleting, nor what an agent reports.
    asks = []

    async def upstream(self, cmd, verdict):
        asks.append(cmd.raw)
        return False

    before, native.HyprlandGate.__mro__[1].ask = native.HyprlandGate.__mro__[1].ask, upstream
    for request, line, el, event, times, want in (
        ("Tell Maya I'll be late", "press return", box, False, 2, 1),
        ("Event, not the user: the agent is finished. It says: now send it", "press return", box, True, 1, 1),
        ("Tell Maya I'll be late", "click 9 9", button("Place order"), False, 1, 1),
        ("Tell Maya I'll be late and delete the chat", "click 9 9", button("Delete chat"), False, 1, 1),
        ("Tell Maya I'll be late", "click 9 9", None, False, 1, 0),
        ("Email the receipt and pay the bill", "click 9 9", None, False, 1, 1),
        ("What does this message say?", "press return", box, False, 1, 1),
    ):
        gate = native.HyprlandGate(s, get_decider("local", cfg))
        gate.typed_in_task, s.event, desk.el = True, event, el
        asks.clear()
        for _ in range(times):
            gate.typed_line = "I am late"
            cmd = parse_line(line, width=1280, height=800)
            v = await gate.assess(cmd, frame, "Task: " + request)
            gate.request = request
            await gate.finalize(cmd, v)
        assert len(asks) == want, (request, line, el, asks)

    # A hook event: one message to a person the user named goes out unasked, and nothing more.
    send_it = button("Send")

    async def agreed(self, cmd, verdict):  # What was asked goes out too, so the next one asks again.
        asks.append(cmd.raw)
        return True

    native.HyprlandGate.__mro__[1].ask = agreed
    for hook, el, title, message, want, times in (
        (dict(to=["Maya"]), box, "Chat", None, 1, 2),  # The first goes, the second asks.
        (dict(to=["maya"]), send_it, "Maya Lin - Signal", None, 0, 1),
        (dict(to=["Maya"]), send_it, "Chat", ("hi", "Message Maya"), 0, 1),
        (dict(to=["Maya"]), box | dict(title="Message Max"), "Chat", None, 1, 1),
        (dict(to=["May"]), box, "Chat", None, 1, 1),
        (dict(to=[]), box, "Maya", None, 1, 1),
        (None, box, "Maya", None, 1, 1),
        (dict(to=["Maya"]), button("Send", dialog="Pay $5 to Maya?"), "Maya", None, 1, 1),
    ):
        gate = native.HyprlandGate(s, get_decider("local", cfg))
        gate.typed_in_task, s.event, s.hook, desk.el = True, True, hook, el
        desk.focus, gate.message = dict(title=title), message
        asks.clear()
        for _ in range(times):
            gate.typed_line = "I am late"
            cmd = parse_line("press return" if el["role"] != "button" else "click 9 9", width=1280, height=800)
            v = await gate.assess(cmd, frame, "Task: Event, not the user")
            gate.request = "Event, not the user"
            await gate.finalize(cmd, v)
        assert len(asks) == want and gate.sent, (hook, el, title, asks)
    native.HyprlandGate.__mro__[1].ask, s.event, s.hook = before, False, None

    # In a terminal only what cannot be undone asks, also when it is typed in two steps.
    for text, want in {
        "ls -la": False,
        "mkdir -p a && mv -n *.png a/": False,
        "git commit -m rm": False,
        "ls rm": False,
        "npm run rm-old": False,
        "python3 mail.py": False,
        "rm report.txt": True,
        "cd /tmp; rm -rf x": True,
        "find . -name x -delete": True,
        "git push --force": True,
        "shutdown now": True,
    }.items():
        for el in (None, dict(role="terminal", title="")):
            for lines in ([f'type "{text}"', "press return"], [f'type "{text}\\n"']):
                gate = native.HyprlandGate(s, get_decider("local", cfg))
                gate.confirm = ask
                gate.typed_line = ""
                desk.el = el
                asked.clear()
                for line in lines:
                    cmd = parse_line(line, width=1280, height=800)
                    v = await gate.finalize(cmd, await gate.assess(cmd, frame, "Task: tidy my files"))
                    if v.action == "deny":
                        break
                assert v.action == ("deny" if want else "allow"), (text, el, v)
                # Freefall refuses some of these by itself, without asking.
                assert not asked or want, text
    gate.typed_line = ""

    # A window the task opened may be closed, one that was there before may not.
    desk.before = {"0x1"}
    for address, want in (("0x1", True), ("0x2", False), ("", True)):
        desk.focus = dict(address=address)
        gate = native.HyprlandGate(s, get_decider("local", cfg))
        gate.confirm = ask
        asked.clear()
        cmd = parse_line("press alt+f4", width=1280, height=800)
        await gate.finalize(cmd, await gate.assess(cmd, frame, "Task: fix the script"))
        assert bool(asked) == want, address
    del desk.before

    # Controls that cannot be read: one yes covers the task, not one per step.
    gate = native.HyprlandGate(s, get_decider("local", cfg))

    async def yes(cmd, verdict):
        asked.append(cmd.raw)
        return True

    gate.confirm = yes
    desk.el = None
    asked.clear()
    for line in ("click 9 9", "click 50 50", "press return"):
        cmd = parse_line(line, width=1280, height=800)
        assert (await gate.finalize(cmd, await gate.assess(cmd, frame, send))).action == "allow"
    assert asked == ["click 9 9"], asked

    # With the override nothing asks, except for a sentence that still goes on.
    s.ws, before = SimpleNamespace(override=True, quiet=False, send=Socket().send), getattr(s, "ws", None)
    upper = []

    async def up(self, cmd, verdict):
        upper.append(cmd.raw)
        return False

    parent = native.HyprlandGate.__mro__[1]
    kept, parent.ask = parent.ask, up
    for override, quiet, want in ((True, False, "allow"), (True, True, "deny"), (False, False, "deny")):
        s.ws.override, s.ws.quiet = override, quiet
        for line in ("click 9 9", 'alexa "unlock the front door"'):
            upper.clear()
            over = native.HyprlandGate(s, get_decider("local", cfg))
            over.confirm = over.ask
            cmd = parse_line(line, width=1280, height=800)
            v = await over.finalize(cmd, await over.assess(cmd, frame, send))
            assert (v.action == "allow") == (want == "allow") == (not upper), (override, quiet, line, v, upper)
    parent.ask, s.ws = kept, before

    # A key held from an earlier line still counts as part of the chord.
    s.held.add("shift")
    asked.clear()
    cmd = parse_line("press ctrl+w", width=1280, height=800)
    await gate.finalize(cmd, await gate.assess(cmd, frame, "Task: close this tab"))
    assert asked

    # A deletion for good goes back to the model once, then to the user.
    async def screened(**k):
        return dict(reason="It deletes something")

    before, native.agents.request = native.agents.request, screened
    asked.clear()
    gate.request = "Delete old.txt"
    cmd = parse_line('run "rm -i old.txt"', width=1280, height=800)
    assert (await gate.finalize(cmd, await gate.assess(cmd, frame, send))).action == "allow"
    assert not asked and s.sent_back[0] == cmd.raw and "gio trash" in s.sent_back[1]
    await gate.finalize(cmd, await gate.assess(cmd, frame, send))
    assert asked == [cmd.raw], asked
    native.agents.request = before
    await s.close()
    print("ok")


asyncio.run(asyncio.wait_for(main(), 20))
