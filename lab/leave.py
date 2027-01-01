"""Does the main model notice talk that is not for it, and never mistake a part of the request for that? No desktop.

    ../squashfs-root/python/bin/python3 -I leave.py [codex|claude] [after|during]
"""
import asyncio
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import first
from first import CONTEXT, FRAME, NONE, Message, load_config, native

BEFORE = 'user: Make a page about otters with three photos\nassistant: The page about otters is open.\n'
TASK = "Make a playlist of quiet piano music on YouTube"
AFTER = {
    True: ["Honey, did you feed the cat already?", "Yeah I told her we'd be there around seven, she was fine with it.", "Okay great, that's all, thanks.",
           "So how was school today?", "Now stir the eggs in slowly until it thickens.", "I'm so tired, I really should go to bed.", "No I can't talk right now, I'll call you back in ten minutes."],
    False: ["Actually, only two photos.", "And the title should be blue.", "Oh, and one of them should be of a baby otter, my daughter loves those.", "What do otters eat?",
            "What's the weather like in Oslo?", "I don't like the font.", "Open my calendar.", "Hmm, it looks a bit empty on the right side."],
}
DURING = {
    True: ["Can you pass me my phone? It's on the couch.", "Mom, I'm in the kitchen!", "They said the flight is delayed by two hours."],
    False: ["And make it about an hour long.", "Nothing with singing in it.", "My wife likes Einaudi, so put some of that in.", "It's for studying.", "Call it study time."],
}


async def main():
    which, when = sys.argv[1], sys.argv[2]
    cfg = load_config()
    prompt = native.planner_prompt(cfg, "drive")
    if which == "claude":
        from claude_cli import Claude
        make = Claude  # A process for every case: in a shared one they would see each other.
    else:
        from conversation import Conversation
        from freefall.providers import get_provider
        provider = get_provider("chatgpt:gpt-6.1-terra", cfg)
        make = lambda: Conversation(provider)
    limit = asyncio.Semaphore(4)

    async def one(said, leave):
        if len(sys.argv) > 3 and sys.argv[3] not in said:
            return True
        if when == "after":
            text = CONTEXT.format(ask=said, state=NONE).replace("unsuccessful attempts:\n", "unsuccessful attempts:\n" + BEFORE)
        else:
            text = CONTEXT.format(ask=f'{TASK}\nThe user then said: "{said}"', state=NONE) + "\n" + native.SAID.format(said)
        reply = ""
        async with limit:
            async with asyncio.timeout(50):
                provider = make()
                async for token in provider.stream([Message("system", prompt), Message("user", text)], images=[FRAME]):
                    reply += token
            if which == "claude":
                await provider.close()
        lines = [x for x in reply.strip().splitlines() if x.strip()]
        left = "standby auto" in lines
        other = [x for x in lines if not re.match(r"standby auto|done|note", x)]
        # After a request nothing else may happen. During one the task itself goes on.
        ok = left == leave and (not other if leave and when == "after" else bool(other) or not leave)
        print(("ok  " if ok else "FAIL"), "leave" if leave else "stay ", repr(said[:60]), "->", " | ".join(lines)[:170], flush=True)
        return ok

    cases = AFTER if when == "after" else DURING
    got = await asyncio.gather(*(one(s, leave) for leave in cases for s in cases[leave]), return_exceptions=True)
    print(f"{sum(x is True for x in got)}/{len(got)}", [repr(x)[:80] for x in got if isinstance(x, Exception)])
    if which != "claude":
        await first_close()


async def first_close():
    from freefall.providers.chatgpt import close_all
    await close_all()


asyncio.run(main())
