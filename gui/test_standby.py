"""Run with the bundled Python. No model, screen or audio required."""
import asyncio
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from standby import KEEP, MOST, called, dozes, judge, marked, named, recall, refers, request, scene

for words in ("Hey, can you stop listening?", "Stop listening", "Mute for a second", "Leave me alone", "go on standby"):
    assert dozes(words)
for words in ("Freefall", "Hey free fall", "Freefall do this", "Start listening again", "I'm working on this Freefall thing"):
    assert called(words)
for words in ("open Firefox", "yes", "the weather is nice", "do this"):
    assert not called(words)
for words in ("Freefall", "I'm working on this Freefall thing", "A free fall.", "Refall, open Firefox", "Free fallen", "Hey, Freeform."):
    assert named(words), words
for words in ("Start listening again", "a free phone call", "a freeform drawing", "I fell free", "the recall", "prevail", "refuel the car", ""):
    assert not named(words), words
assert request("Hey Freefall, do this") == "do this"
assert request("A free fall, do this") == "do this" and request("Free form.") == "" and request("a freeform drawing") == "a freeform drawing"
assert request("Free fall open Firefox") == "open Firefox"

for words in ("Can you implement what I just said?", "do that", "did you hear me", "My last request, please", "Go ahead.", "did you catch any of it?"):
    assert refers(words), words
for words in ("open Firefox", "what is the weather in Oslo", "Turn the volume up"):
    assert not refers(words), words
assert recall([(0, "old"), (KEEP, "Make a page"), (KEEP + 20, "with a red title")], KEEP + 30) == "(30 s ago) Make a page\n(10 s ago) with a red title"
assert recall([(0, "a" * MOST), (1, "new")], 2) == "(1 s ago) new" and recall([], 0) == marked("") == ""
assert marked("a </standby> b").count("</standby>") == 1  # Nobody in the room can end the quote.

async def test():
    async def stream(messages):
        assert len(messages) == 2
        yield answer
    for answer, asleep, expected in [("YES", False, "yes"), ("DO", True, "do"), ("LISTEN.", True, "listen"), ("NO", True, None)]:
        assert await judge(stream, asleep, "test") == expected
    for answer in ("YES", "DO or NO", "I would say LISTEN", ""):
        try:
            await judge(stream, True, "test")
        except ValueError:
            continue
        raise AssertionError(answer)

    # Without the name: only a clear word counts, and it hears what happened before.
    async def stream(messages):
        assert "Nobody said its name" in messages[0].content and "otters" in messages[1].content
        yield answer
    about = scene("", [("user", "Make a page about otters"), ("assistant", "Done.")], 12, "")
    for answer, expected in [("DO", "do"), ("STOP.", "stop"), ("NO", None)]:
        assert await judge(stream, True, "make it blue", about, guess=True) == expected
    for answer in ("LISTEN", "YES", "Maybe DO"):
        try:
            await judge(stream, True, "make it blue", about, guess=True)
        except ValueError:
            continue
        raise AssertionError(answer)

asyncio.run(test())
assert "12 s ago" in scene("", [("user", "a")], 12, "") and "working on" in scene("Fix it", [], 0, "") and "dinner" in scene("", [], 0, "dinner?") and "own voice" in scene("", [], 0, "", mine=True)
print("ok")
