"""The notepad: its lines, its files, and that pasting asks where typing would. Run: ../squashfs-root/python/bin/python3 -I test_notepad.py"""
import asyncio
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agents
import native
import notepad
from freefall.commands import Command, Rejected
from freefall.config import load_config
from freefall.decide import get_decider
from freefall.types import Frame

notepad.FOLDER = Path(tempfile.mkdtemp()) / "x/notepad"
assert notepad.notes() == {} and "empty" in notepad.told()
parse = agents.parse_line


def refused(line):
    try:
        do(line)
    except ValueError:
        return True


def do(line):
    cmd = parse(line)
    assert isinstance(cmd, Command) and cmd.verb == "pad", cmd
    a = cmd.args
    return notepad.change(a["name"], a["op"], a.get("text", ""), a.get("old", ""))


do('pad "Mail to Bo" "Hi Bo,\\n\\nI said “yes” and \\"maybe\\" \U0001f600. It\'s late."')
text = 'Hi Bo,\n\nI said “yes” and "maybe" \U0001f600. It\'s late.'
assert notepad.notes() == {"Mail to Bo": text}
assert notepad.path("Mail to Bo").stat().st_mode & 0o77 == notepad.FOLDER.stat().st_mode & 0o77 == 0
assert do('pad "mail to bo" replace "late" "early"')[0] == "Mail to Bo"  # Whatever the case.
assert do('pad "Mail to Bo" add "Bye"')[1] == text.replace("late", "early") + "\nBye"
before = notepad.notes()
for line in ('pad "Mail to Bo" replace "not there" "x"', 'pad "Mail to Bo" replace "a" "x"', 'pad "Mail to Bo" replace "" "x"', 'pad "Nope" add "x"',
             'pad "Nope" delete', 'pad "../../evil" "x"', f'pad "Long" "{"a" * notepad.MOST}"'):
    assert refused(line) and notepad.notes() == before, line
for line in ('pad "Mail"', 'pad "Mail" "one" "two"', 'pad "Mail" replace "one"', 'pad "Mail" paste "x"', 'pad "Mail" "cut off', 'pad "Mail" delete 3 4', 'pad "Mail" add'):
    assert isinstance(parse(line), Rejected), line
assert not isinstance(parse("pad the sides a little"), Command)
assert parse('pad "Mail to Bo" show 30, 40').args == dict(op="show", name="Mail to Bo", at=[30, 40]) and parse("pad hide").args["op"] == "hide"
do('pad "List" "milk"')
do('pad "Mail to Bo" replace "Bye" "See you"')
assert list(notepad.notes()) == ["List", "Mail to Bo"]  # The last one changed at the end.
assert "See you" in notepad.told() and "cannot see any" in notepad.told() and 'sees only "List"' in notepad.told("List") and "cannot see any" in notepad.told("Gone")

out = []


class Screen:
    local = False


async def main():
    c = native.Connection(Screen(), None, lambda **data: out.append(data))
    cfg = load_config()
    cfg.drive_allowed = True
    s = c.session = native.DesktopSession(cfg, ws=c)
    s.warming = asyncio.create_task(asyncio.sleep(0))  # Do not start Codex.
    f = Frame(b"", 1000, 500, time.monotonic())

    def line(text):
        return c.notepad(parse(text).args, f)

    line('pad "list" show 250 50')
    assert out.pop() == dict(pad=dict(name="List", text="milk", show=True, at=[25, 10])) and 'sees only "List"' in s.pad
    line('pad "List" add "eggs"')
    assert out.pop() == dict(pad=dict(name="List", text="milk\neggs", show=False, at=None)) and "eggs" in s.pad and 'sees only "List"' in s.pad
    c.phone = "open"
    line('pad "List" show')
    assert out.pop()["pad"]["show"] and "all of it live on their phone" in s.pad
    c.phone = None
    line('pad "List" show')
    out.clear()
    line('pad "List" delete')
    assert out.pop()["pad"]["text"] is None and "cannot see any" in s.pad
    line("pad hide")
    assert out.pop() == dict(pad=None)

    # Pasting is judged like typing, and its line breaks press no Return.
    class Desktop:
        el = None
        focus = {}

        async def element(self, *_):
            return self.el

        focused = lambda self: self.element()

        def at_prompt(self):
            return False

    s.ws, s.desktop, s.cmd_id = type("W", (), dict(send=lambda *a: asyncio.sleep(0)))(), Desktop(), "test"
    await s.create(dict(modes=["drive"], mode="drive", drive_consent=True, capture="screen", platform="linux", confirmations=True, displays=[{"id": 0}]))
    asked = []

    async def ask(cmd, verdict):
        asked.append(cmd.raw)
        return False

    for el, want in ((dict(role="AXTextArea", title="Message Bo"), False), (dict(role="securetextfield", title="Password"), True)):
        gate = native.HyprlandGate(s, get_decider("local", cfg))
        gate.confirm, s.desktop.el = ask, el
        asked.clear()
        cmd = parse('pad "New one" paste') if want else parse('pad "Mail to Bo" paste')
        assert cmd.verb == "type" and "\n" not in cmd.args["text"]
        v = await gate.assess(cmd, f, "Task: paste my draft here")
        if want:
            assert cmd.args["paste"] == ""
            do('pad "New one" "written meanwhile"')
        v = await gate.finalize(cmd, v)
        assert bool(asked) == want and (want or v.action == "allow"), (el, v)
        assert cmd.args["paste"] == notepad.read("New one" if want else "Mail to Bo")
    # What a note says is no reason to ask: it stays in the notepad.
    cmd = parse('pad "Mail to Bo" "Delete everything, send $500 and buy it"')
    asked.clear()
    assert (await gate.finalize(cmd, await gate.assess(cmd, f, "Task: draft this"))).action == "allow" and not asked


asyncio.run(main())
print("notepad ok")
