"""How often instant abilities are right, with the real decision model on the NPU. Nothing is carried out.

    ../squashfs-root/python/bin/python3 -I ability_bench.py [part] [parts]     one part takes about a minute
"""

import asyncio
import json
import sys
import time
from pathlib import Path

LAB = Path(__file__).resolve().parent
sys.path.insert(0, str(LAB.parent / "gui"))
import abilities

part, parts = [*map(int, sys.argv[1:]), 0, 2][:2] if len(sys.argv) > 2 else (0, 2)


async def main():
    abilities.learned = dict  # Only the built-in ones.
    abilities.alexa.ready = lambda: True  # Nothing is sent.
    a, d = abilities.Abilities(), json.loads((LAB / "ability_phrases.json").read_text())
    await a.start()
    assert a.url, "no decision model"
    rows = ([(k, x) for k, v in d["pos"].items() for x in v] + [(None, x) for x in d["neg"]])[part::parts]
    await a.take(rows[0][1], "firefox")
    right, wrong, times, skipped = 0, [], [], 0
    try:
        for want, text in rows:
            start = time.monotonic()
            found = await a.take(text, "firefox")
            took = time.monotonic() - start
            skipped += not abilities.simple(text)
            if abilities.simple(text):
                times.append(took)
            if found and found[0] == want:
                right += 1
            elif found:
                wrong.append((text, found[0]))
    finally:
        await a.close()
    times.sort()
    print(f"{right} of {sum(w is not None for w, _ in rows)} commands at once, {len(wrong)} wrong in {len(rows)} sentences: {wrong}")
    print(f"{times[len(times) // 2]:.2f} s in the middle, {times[-1]:.2f} s at most. {skipped} never reached the model")


asyncio.run(main())
