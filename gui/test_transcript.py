"""The conversation in every prompt. Run with the bundled Python: ../squashfs-root/python/bin/python3 -I test_transcript.py"""
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agents
import fastvoice
import standby
import transcript
from freefall.commands import Command
from transcript import EVENT, ME, USER, Transcript, marked, once

transcript.FILE = Path(tempfile.mkdtemp()) / "x/conversation.json"
t = Transcript()
assert t.told() == "" == marked(t.told())

# Everything said in a turn counts, answered or not. Only the last answer of a turn does.
t.add(USER, "The title of the PDF\nis too small.", 1)
t.add(USER, "Page three needs <b>a chart.", 1)
t.add(ME, "Look", 1)
t.add(ME, "Looking at it.", 1)
t.add(USER, "My card is 4111 1111 1111 1111.", 2)
assert [line[8:] for line in t.told().splitlines()] == [
    "user: The title of the PDF is too small.", "user: Page three needs (b>a chart.", "you: Looking at it.", "user: My card is 4111 1111 1111 1111."]
assert t.words(1) == ["The title of the PDF is too small.", "Page three needs <b>a chart."]

# After a restart it is all there, private, and no longer part of a turn that may have the same number.
assert transcript.FILE.stat().st_mode & 0o77 == 0 and "4111" not in transcript.FILE.read_text()
t = Transcript()
assert "too small" in t.told() and t.words(1) == []
t.add(USER, "Mom, are you coming?", 1)
t.drop(1)
assert "Mom" not in t.told() and "Mom" not in transcript.FILE.read_text() and "too small" in t.told()
t.said[0][0] -= transcript.DAY
t.add(USER, "Hello")
assert "too small" not in t.told() and "chart" in t.told()
t.clear()
assert Transcript().told() == ""
transcript.FILE.write_text("{broken")
assert Transcript().told() == ""

# Ten minutes of feedback in pieces is kept to the last word. Later the oldest goes, the newest never.
for i in range(60):
    t.add(USER, f"Point {i}: " + "this part of the page should be changed like that, " * 4)
assert all(f"Point {i}:" in t.told() for i in range(60))
for i in range(60, 300):
    t.add(USER, f"Point {i}: " + "this part of the page should be changed like that, " * 4)
assert "Point 299:" in t.told() and "Point 60:" not in t.told() and len(t.told()) < transcript.MOST * 1.2
t.add(USER, "start " + "word " * 9000 + "end")
t.add(EVENT, "x" * 9000)
assert "start" in t.told() and " end\n" in t.told() and len(t.said[-1][2]) < 1600

# A thread gets each line once, and all of it again when it does not know the beginning.
t.clear()
t.add(USER, "One")
first, known = once("A\n" + marked(t.told()) + "\nB", None)
assert "user: One" in first and known[0] == t.told()
same, known = once("A\n" + marked(t.told()) + "\nB", known)
assert "One" not in same and same.startswith("A\n") and same.endswith("\nB") and known[0] == t.told()
t.add(USER, "Two")
more, known = once("A\n" + marked(t.told()) + "\nB", known)
assert "One" not in more and "user: Two" in more and "Two" not in once(marked(t.told()), known)[0]
assert "user: One" in once(marked(t.told()), ("[00:00] user: Other\n", ()))[0] and once("No talk", known) == ("No talk", known)

# The same for what seldom changes. A change, a change back and a new thread bring all of it.
memory, agents_now = (transcript.standing(x) for x in ("Your memory:\n1. Likes teal.", "Agents: none."))
first, known = once(f"{memory}\n{agents_now}\nB", None)
assert "teal" in first and "none" in first
same, known = once(f"{memory}\n{agents_now}\nB", known)
assert "teal" not in same and "Your memory:" in same and same.endswith("\nB")
changed = transcript.standing("Your memory:\n1. Likes red.")
more, known = once(f"{changed}\n{agents_now}\nB", known)
assert "red" in more and "teal" not in more and "<standing>" not in more.split("B")[0].split("</standing>")[1]
assert "teal" in once(f"{memory}\nB", known)[0] and "red" in once(changed, None)[0] and transcript.standing("") == ""

# Quick answers get the newest lines, and all of it when nobody can look further.
t.clear()
for i in range(100):
    t.add(USER, f"Sentence {i} " + "with some words " * 5)
r = dict(id=1, question="What is a PDF?", image=True, talk=t.told(), history=[("user", "Old way")])
short, full = (fastvoice.messages(dict(r, image=on)) for on in (True, False))
assert len(short) == len(full) == 2 and "Sentence 99" in short[-1].content and "Sentence 0 " not in short[-1].content and "Sentence 0 " in full[-1].content
assert short[-1].content.endswith("Question: What is a PDF?")
assert [m.content for m in fastvoice.messages(dict(r, talk=""))][1] == "Old way"  # Qwen.

# What was heard on standby: the last minutes by itself, half an hour when the model asks for it.
now = time.monotonic()
kept = [(now - 1700 + i * 10, f"Sentence {i}") for i in range(170)]
assert standby.recall(kept, now).count("\n") < 35 and standby.recall(kept, now, *standby.AROUND).startswith("(1700 s ago) Sentence 0\n")
assert "170 more sentences" in standby.offered(standby.recall(kept, now, *standby.AROUND)) and not standby.offered("")
assert isinstance(agents.parse_line("recall"), Command) and not isinstance(agents.parse_line("recall what they said"), Command)
print("transcript ok")
