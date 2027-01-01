"""The place of an answer, from the line of the model to the overlay: ../squashfs-root/python/bin/python3 -I test_answer_place.py"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agents
import native
from captions import Captions
from freefall.commands import LineParser

for line, want in {
    'answer "Hi."': {},
    'answer X Y W H "Hi."': {},
    'answer 10 20 "Hi."': dict(x=10, y=20),
    'answer 10 20 300 40 "It is 5, or 6." keep': dict(x=10, y=20, w=300, h=40, keep=True),
    'answer 10, 20, 300, 40 "Hi."': dict(x=10, y=20, w=300, h=40),
}.items():
    (cmd,) = LineParser(1280, 800).feed(line + "\n")
    again = agents.parse_line(cmd.raw, width=1280, height=800)  # It is sent as text and read again.
    for c in (cmd, again):
        got = {k: v for k, v in c.args.items() if k != "text"}
        assert got == want, (line, got)
(cmd,) = LineParser(1280, 800).feed('answer 1300 20 30 40 "Hi."\n')
assert not isinstance(cmd, native.Command)  # Not on the screen.


class Provider:
    async def stream(self):
        for part in ("answer 10 2", "0 300 40 ", '"It i', 's 5."', '\nanswer "No', 'w."'):
            yield part


async def main():
    seen = []
    async for _ in Captions(Provider(), lambda text, at: seen.append((text, at))).stream():
        pass
    return seen


seen = asyncio.run(main())
assert seen == [("It i", [10, 20, 300, 40]), ("It is 5.", [10, 20, 300, 40]), ("No", None), ("Now.", None)], seen
assert native.PLACES in native.prompt.GUIDE_PROMPT and native.PLACES in native.prompt._PROMPTS["linux"]
print("ok")
