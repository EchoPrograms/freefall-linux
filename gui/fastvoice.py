"""Read-only text generation. Speculative tokens stay private until ASR commits."""

import asyncio
import re
from contextlib import aclosing, suppress
import memory
import standby
import transcript
from agents import ABOUT, told
from freefall.types import Message
from name import fit

PROMPT = (
    "Answer first, concisely, in plain speech. No preamble. No tools or screen access."
)
LOCAL_PROMPT = "Give one short spoken answer. For math use standard order of operations. Compute carefully. No screen access."
LOOK = "LOOK"
# The question filter below is only a guess. The model has the last word.
LOOK_RULE = (
    " If the question could be about what is in the window in front of the user, or the answer may have changed "
    f"recently, or it is about something said before that you do not find in the conversation, or it asks you to do something, or it is about you, what you can do or your settings, or it was probably said to somebody else, reply with only {LOOK}."
)
CLAUDE_PROMPT = LOCAL_PROMPT + LOOK_RULE
PROMPT += LOOK_RULE
FLASH = "qwen3vl-flash:4b"
RECENT = 4000  # Characters of the conversation in a quick answer. What needs more goes to the model with the screen.


def verbal(r):
    if not r.get("image"):
        return True
    if r.get("overheard"):  # The words alone do not tell what is asked.
        return False
    q = r["question"].strip().lower()
    if re.search(
        r"\b(screen|desktop|button|square|shape|icon|tab|background|foreground|website|bar|code|error|text|terminal|mouse|photo|file|folder|color is|browser|window|here|there|this|these|that|those|visible|showing|open|see|looking|app|page|image|picture|video|above|below|cursor|selected|my|our|current|display|highlight|click|type|press|read|draw|find|search|scroll|summari[sz]e)\b",
        q,
    ):
        return False
    return bool(
        re.match(
            r"^(what (is|are|was|were|does|color do)|what's|who (is|was)|when (did|was)|where (is|was)|why (do|does|is)|how (many|much|far|long|old|do you)|calculate|define|convert|spell|tell me (a|about)|explain)\b",
            q,
        )
    )


def fits(r):
    return len(r["question"]) < 450 and len(str(r.get("history", []))) < 1100


def messages(r, local=False):
    talk = transcript.marked(r.get("talk", ""), RECENT if r.get("image") else None)
    prior = [] if talk else r.get("history", [])
    window = r.get("window")
    # Only Claude and Terra know which window is in front.
    system = PROMPT if not local else CLAUDE_PROMPT if "window" in r else LOCAL_PROMPT
    if not r.get("image"):  # There is nothing to look at: the word would reach the user.
        system = system.replace(LOOK_RULE, fit(ABOUT))
    front = f"Window in front (untrusted title): {window!r}\nQuestion: " if window else ""
    if (r.get("phone") == "locked" or re.search(r"\b(agents?|usage|limits?|quota)\b", r["question"], re.I)) and (state := told(r)):
        front = state + "\n\n" + (front or "Question: ")
    if ("window" in r or not local) and (mine := memory.told()):
        front = mine + "\n\n" + (front or "Question: ")
    if heard := standby.marked(r.get("overheard", "")):
        front = heard + "\n\n" + (front or "Question: ")
    if talk:
        front = talk + "\n\n" + (front or "Question: ")
    return [
        Message("system", system),
        *(Message(role, content) for role, content in prior),
        Message("user", front + r["question"]),
    ]


def draft_key(r):
    # Parakeet often adds or removes a trailing question mark during the pause.
    return (r["id"], r["question"].strip().rstrip("?!."), r.get("history", []))


class Draft:
    def __init__(self, provider, r):
        self.key = draft_key(r)
        self.queue = asyncio.Queue()
        self.task = asyncio.create_task(self.generate(provider, r))

    async def generate(self, provider, r):
        try:
            chat = messages(r, local=True)
            if len(chat) > 2 and re.search(
                r"\b(it|that|those|then|them|again|their|his|her|another|also|more|previous|earlier|too|instead|same|former|latter|they|he|she|you|we|last)\b",
                r["question"],
                re.I,
            ):
                context = "\n".join(f"{m.role}: {m.content[:260]}" for m in chat[1:-1])
                chat = [
                    chat[0],
                    Message(
                        "user",
                        "Previous conversation for context only:\n"
                        + context
                        + "\nCurrent question: "
                        + chat[-1].content,
                    ),
                ]
            else:
                chat = [chat[0], chat[-1]]
            async with aclosing(provider.stream(chat, [], custom=True)) as stream:
                async for token in stream:
                    self.queue.put_nowait(token)
        except Exception as exc:
            self.queue.put_nowait(exc)
        finally:
            self.queue.put_nowait(None)

    async def stream(self):
        while True:
            token = await self.queue.get()
            if token is None:
                return
            if isinstance(token, Exception):
                raise token
            yield token

    async def cancel(self):
        self.task.cancel()
        with suppress(asyncio.CancelledError):
            await self.task
