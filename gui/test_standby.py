"""Run with the bundled Python. No model, screen or audio required."""
import asyncio
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from standby import called, dozes, judge, request

for words in ("Hey, can you stop listening?", "Stop listening", "Mute for a second", "Leave me alone", "go on standby"):
    assert dozes(words)
for words in ("Freefall", "Hey free fall", "Freefall do this", "Start listening again", "I'm working on this Freefall thing"):
    assert called(words)
for words in ("open Firefox", "yes", "the weather is nice", "do this"):
    assert not called(words)
assert request("Hey Freefall, do this") == "do this"
assert request("Free fall open Firefox") == "open Firefox"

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

asyncio.run(test())
print("ok")
