"""Memory across sessions. Run with the bundled Python: ../squashfs-root/python/bin/python3 -I test_memory.py"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agents
import fastvoice
import memory
from freefall.commands import Command, Rejected

memory.FILE = Path(tempfile.mkdtemp()) / "x/memory.json"
assert memory.kept() == {} and memory.told() == ""


def do(line):
    cmd = agents.parse_line(line)
    assert isinstance(cmd, Command) and cmd.verb == "remember", cmd
    return memory.change(**cmd.args)


def refused(call, *args):
    try:
        call(*args)
    except ValueError:
        return True


do('remember "Their sister is called Anna"')
do('remember "Invoices are in \\"Papers\\""')
do('remember "Prefers\n metric units"')
assert "already" in do('remember "Their sister is called Anna"')
do("forget 1")
do("forget 2")  # Still the invoices.
assert memory.kept() == {3: "Prefers metric units"}
do('remember 3 "Prefers imperial units"')
assert memory.kept() == {3: "Prefers imperial units"} and "3. Prefers imperial" in memory.told()
assert memory.FILE.stat().st_mode & 0o77 == 0
assert refused(do, "forget 1") and refused(do, 'remember 9 "Nothing there"') and refused(do, 'remember "' + "a" * 301 + '"')
assert refused(do, 'remember "The card is 4111 1111 1111 1111"')
for line in ('forget "Anna"', "remember 3", 'remember "one" "two"'):
    assert isinstance(agents.parse_line(line), Rejected), line
assert not isinstance(agents.parse_line("remember to look at the page first"), Command)

# Quick answers know it too. Qwen has no room for it.
r = dict(id=1, question="When is the birthday?", window="x")
assert "imperial" in fastvoice.messages(r)[-1].content and "imperial" in fastvoice.messages(r, local=True)[-1].content
del r["window"]
assert "imperial" not in fastvoice.messages(r, local=True)[-1].content
# Without a picture nobody can look, and the word for it must not be said.
for local in (False, True):
    looks = [fastvoice.LOOK in fastvoice.messages(dict(question="hi", window="", image=on), local=local)[0].content for on in (True, False)]
    assert looks == [True, False], looks

for i in range(memory.MOST - 1):
    memory.change(text=f"Fact number {i}")
assert refused(memory.change, None, "One too many")
memory.FILE.write_text("{broken")
assert refused(memory.change, None, "Not written over") and memory.FILE.read_text() == "{broken" and memory.told() == ""
print("memory ok")
