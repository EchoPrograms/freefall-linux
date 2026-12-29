"""Where "open X" and "go to X" lead. Nothing is launched.

Run: ../squashfs-root/python/bin/python3 -I test_open.py
"""

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from freefall.audio.utterance import clean_transcript
from freefall.instant import match
from desktop import HERE, call, running
from shortcuts import Shortcuts

CASES = {
    "go to downloads": "open downloads",
    "Open Firefox": "open firefox",
    # Not an app or folder: the model works it out.
    "Go to YouTube.": None,
    "Open Gmail": None,
    "Go to the billing page": None,
    "Open Zorblax": None,
    "Open my Zorblax!": None,
}


async def main():
    for said, want in CASES.items():
        text, reply = await Shortcuts().translate(said)
        assert reply is None, (said, reply)
        if want:
            assert text == want, (said, text)
        else:
            for heard in (text, clean_transcript(text)):  # Speech loses what is in brackets.
                assert match(heard, platform="linux") is None, (said, heard)
    text, _ = await Shortcuts().translate("Go to the next tab")
    assert match(text, platform="linux").kind == "press", text
    # A failed open says what could be opened instead.
    out = await call("/usr/bin/python3", HERE / "launch_app.py", data=b"Zorblax", timeout=10)
    found = json.loads(out)
    assert found["open"] is None and not found["fit"] and len(found["apps"]) > 1, found
    # A shell at its prompt is free, one that runs something is not.
    prompt = await asyncio.create_subprocess_exec("sh", "-c", "sleep 5 & read x; wait", stdin=asyncio.subprocess.PIPE)
    await asyncio.sleep(0.2)
    assert not running(prompt.pid), "nothing runs below its children"
    busy = await asyncio.create_subprocess_exec("sh", "-c", "sh -c 'sleep 5; true'; true")
    await asyncio.sleep(0.2)
    assert running(busy.pid)
    prompt.kill(), busy.kill()
    await asyncio.gather(prompt.wait(), busy.wait())
    print("ok")


asyncio.run(main())
