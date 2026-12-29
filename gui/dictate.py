"""Write a dictated message into a field while the user talks. Sent only when they say so.

Words go in raw at once. A model then says how they change the message, one call at a time.
"""

import asyncio
import json
import re
from contextlib import aclosing

from agents import _TOKEN, commands
from freefall.types import Message
from name import CALL, fit

TIMEOUT = 9  # Seconds. After that the raw words stay.
PROMPT = fit("""You are Freefall, a voice assistant, writing a message for the user while they talk. It goes to a person or an AI agent, but only when the user says so. You never answer or carry out the message: you write it.

You get:
Request: how the user began.
Style: compose or exact.
Said before: earlier lines, each with who it was for.
Draft: the message as it stands in the field now.
New: one or more lines a speech recogniser just heard. It puts capitals and periods at every pause, also in the middle of a sentence, and mishears words.

First decide for each new line who it is for: the reader of the message, or you.
- For the reader: what they should know or do. Also requests and questions that make sense to them, however much they sound like commands ("open the settings page", "stop the server", "what is the status?").
- For you: anything about the message or the writing itself ("make it friendlier", "that's not what I meant", "you're just copying my words", "take out the part about Monday"), anything about you ("are you listening?", "I'm talking to you now"), anything addressed to Freefall by name, a wish to stop, and commands for this computer that the reader could not mean. The user often changes from one to the other without saying so. Ask yourself whether the reader would be puzzled to read it: then it is for you.
Words for you are never written into the message. Do what they ask.

Style compose: the user's words are notes about what they want to say, not the text. Write the message they would have written with time: clear, natural, in their voice and in the first person, as long as the content needs. Keep every fact, wish, name, number and condition, and add none of your own. Leave out hesitation, repetition, thinking aloud and how they told you to write. A change of mind replaces what it corrects. Work new notes in where they belong, not just at the end.
Style exact: keep their words and order. Only remove um, uh and stumbled repeats, fix punctuation and capitals, and apply their corrections ("five, no, six" is six).

Reply with one or more of these lines and nothing else, applied in order. Quote every argument; write \\" for a quote inside and \\n for a line break.
message "whole text"     the complete message as it should read now. In style compose use this unless the change is tiny
add "words"              a new sentence at the end
join "words"             words that continue the draft's last sentence; its final . ? ! is removed first
change "old" "new"       a small edit. old is copied exactly from the draft; new may be "" to delete
keep                     nothing changes, as after filler
style exact              when they want their words written just as they say them. style compose is the way back, also when they complain that you only copy what they say; then also write the message anew from everything said
command "words"          something Freefall should do or answer that is not about writing this message
send                     they say that the message is finished and should go now. Words about sending something, or that are part of the message, are not that. When in doubt do not send
end                      they want to stop writing, are done without sending, or want you to stop""")

_PRE = r"(?:(?:okay|ok|alright|all right|now|please|yes|yeah|so|um|uh|and|great|good|perfect|cool)[ ,.!]+)*"
_POST = r"(?:[ ,]+(?:now|please|okay|ok|thanks))*"
SEND = re.compile(
    _PRE + r"(?:that'?s (?:it|all)[ ,.]+)?(?:go ahead and )?(?:send(?: it| that| this| the message)?|i'?m ready(?: to send(?: it)?)?)" + _POST
)
END = re.compile(
    _PRE + rf"(?:(?:hey )?{CALL}[ ,.!]+)?(?:(?:stop|cancel|quit|abort)(?:[ ,.!]+(?:stop|it|now|{CALL}))*|"
    r"stop (?:dictating|writing|typing|the dictation)|cancel (?:the |this )?(?:message|dictation))" + _POST
)
# Probably about the message and not part of it: not typed before the model has seen it.
HELD = re.compile(
    r"^\W*(?:(?:um|uh|okay|ok|so|oh|and|please|now|hey|alright|yeah|yes|well|can you|could you)\W+)*"
    r"(?:no|nope|actually|scratch|change|replace|delete|remove|erase|make (?:it|that|this)|send|wait|sorry|i meant|"
    r"stop|cancel|undo|never ?mind|i'?m ready|that'?s (?:it|all)|go ahead|add|rewrite|shorten|new (?:line|paragraph))\b"
    rf"|\b(?:instead|{CALL})\b",
    re.I,
)
# A second lock on the model's "send": the last sentence must at least sound like it.
_SENDISH = re.compile(r"\b(send|sent|ready|submit|ship|fire|post|go|done|off|that'?s (it|all))\b", re.I)
_HUMS = re.compile(r"\b(?:um+|uh+)\b[,.]? *", re.I)
_BREAKS = re.compile(r"\b(new ?line|next line|line break|paragraph|bullet|list)", re.I)


def _plain(text):
    return text.lower().replace("’", "'").strip(" .!,")


def _join(*parts):
    out = ""
    for part in filter(None, parts):
        out += (" " if out and not out[-1].isspace() and not part[0].isspace() else "") + part
    return out


def _find(draft, old):
    """Where the last occurrence of old is: exactly, else ignoring case and punctuation."""
    if found := list(re.finditer((r"(?<!\w)" if old[:1].isalnum() else "") + re.escape(old) + (r"(?!\w)" if old[-1:].isalnum() else ""), draft)):
        return found[-1].span()
    words = re.findall(r"\w+", old)
    if not words:
        return None
    found = list(re.finditer(r"(?<!\w)" + r"\W+".join(map(re.escape, words)) + r"(?!\w)", draft, re.I))
    if not found:
        return None
    a, b = found[-1].span()
    if old[-1] in ".?!," and draft[b : b + 1] == old[-1]:
        b += 1
    return a, b


def _change(draft, old, new):
    span = old and _find(draft, old)
    if not span:
        raise ValueError("old words are not in the draft")
    left, right = draft[: span[0]], draft[span[1] :]
    if not new:
        left, right = left.rstrip(" "), right.lstrip(" ")
        if right[:1] in tuple(".?!,;:"):
            return left + (right[1:] if not left or left[-1] in ".?!,;:" else right)
        return _join(left, right)
    if new[-1] in ".?!," and right[:1] in tuple(".?!,"):
        right = right[1:]
    return left + new + right


def apply(draft, reply, heard):
    """The new draft and what else the reply asks for. Raises on anything unexpected."""
    out, spoken, outcome, style = draft, [], "", ""
    lines = [line.strip() for line in reply.strip().splitlines() if line.strip()]
    if not lines:
        raise ValueError("empty reply")
    for line in lines:
        verb, _, rest = line.partition(" ")
        rest = rest.strip()
        if verb in ("send", "end") and not rest:
            outcome = verb
            continue
        if line == "keep":
            continue
        if verb == "style" and rest in ("exact", "compose"):
            style = rest
            continue
        if not (len(rest) > 1 and rest[0] == rest[-1] == '"'):
            raise ValueError("not a command line")
        if verb == "change":
            args, at = [], 0
            while at < len(rest):
                token = _TOKEN.match(rest, at)
                if not token or token[1] or token[2][0] != '"':
                    raise ValueError("change takes two quoted texts")
                args.append(commands._unquote(token[2]))
                at = token.end()
            old, new = args
        else:
            new = commands._unquote(rest)
        # In a one-line field a new line could send it, so only when asked for.
        if not _BREAKS.search(" ".join(heard)) and not (verb == "message" and "\n" in draft):
            new = re.sub(r"\s*\n\s*", " ", new)
        if _HUMS.search(new):  # The small model sometimes copies them.
            capital = _HUMS.match(new)
            new = _HUMS.sub("", new)
            new = new[:1].upper() + new[1:] if capital else new
        if verb == "change":
            out = _change(out, old, new)
        elif verb == "add":
            out = _join(out, new.strip(" "))
        elif verb == "join":
            if new := new.strip(" "):
                left = re.sub(r"[.?!]+\s*$", "", out)
                out = left.rstrip(" ,;:") + new if new[0] in ",;:.?!" else _join(left, new)
        elif verb == "message":
            out = new
        elif verb == "command":
            spoken.append(new)
        else:
            raise ValueError("unknown command")
    if spoken:
        return out, ("command", " ".join(spoken)), style
    if outcome == "send" and not _SENDISH.search(heard[-1]):
        outcome = ""
    return out, outcome, style


class Dictation:
    def __init__(self, write, model=None, request="", exact=True):
        self.write, self.model, self.request, self.exact = write, model, request, exact
        self.said = []  # Earlier lines, with who they were for.
        self.shown = self._draft = ""
        self._queue = []  # (words, typed, future) not yet looked at by the model.
        self._prev, self._live = [], []  # Words of the sentence still being spoken.
        self._job = None
        self._heard = 0
        self._field = asyncio.Lock()

    @property
    def text(self):
        return _join(self._draft, *(words for words, typed, _ in self._queue if typed), " ".join(self._live))

    async def _sync(self):
        async with self._field:
            new = self.text
            if new != self.shown:
                try:
                    await self.write(self.shown, new)
                except Exception:
                    return  # The next sync tries again from what is shown.
                self.shown = new

    async def start(self, text):
        self._draft = text
        await self._sync()

    async def partial(self, text):
        words = text.split()
        norm = lambda seq: [re.sub(r"\W", "", w).lower() for w in seq]
        now, prev = norm(words), norm(self._prev)
        agreed = 0
        while agreed < min(len(now), len(prev)) and now[agreed] == prev[agreed]:
            agreed += 1
        live = norm(self._live)
        if now[: len(live)] == live:
            agreed = max(agreed, len(live))  # Shown words stay while they still hold.
        if HELD.search(text) or not self.exact:
            self._live = []
        elif now != live[: len(now)]:  # A partial that only lags behind takes nothing away.
            self._live = words[: max(0, min(agreed, len(words) - 1))]
        self._prev = words
        await self._sync()

    async def final(self, text):
        words = " ".join(text.split())
        self._prev, self._live = [], []
        if not words:
            await self._sync()
            return ""
        self._heard += 1
        phrase = "send" if SEND.fullmatch(_plain(words)) else "end" if END.fullmatch(_plain(words)) else ""
        if phrase:
            heard = self._heard
            await self._sync()
            while self._job and not self._job.done():
                await asyncio.wait([self._job])
            await self._sync()
            return self._settled(phrase) if heard == self._heard else ""
        if not self.model:
            self._draft = _join(self._draft, words)
            await self._sync()
            return ""
        done = asyncio.get_running_loop().create_future()
        self._queue.append((words, self.exact and not HELD.search(words), done))
        if not self._job or self._job.done():
            self._job = asyncio.create_task(self._edit())
        await self._sync()
        return await done

    def _settled(self, outcome):
        # They went on talking, or the field is not what they would be sending.
        if outcome in ("send", "end") and (self._queue or self._prev):
            return ""
        return "" if outcome == "send" and self.shown != self.text else outcome

    async def _ask(self, heard):
        user = f"Request: {json.dumps(self.request, ensure_ascii=False)}\nStyle: {'exact' if self.exact else 'compose'}\n"
        user += "Said before:" + ("".join(f"\n- {who}: {words}" for words, who in self.said[-40:]) or " nothing")
        user += "\nDraft: " + json.dumps(self._draft, ensure_ascii=False)
        user += "".join("\nNew: " + json.dumps(words, ensure_ascii=False) for words in heard)
        reply = ""
        async with asyncio.timeout(TIMEOUT):
            async with aclosing(self.model([Message("system", PROMPT), Message("user", user)])) as stream:
                async for token in stream:
                    reply += token
        return apply(self._draft, reply, heard)

    async def _edit(self):
        batch = []
        try:
            while self._queue:
                batch = list(self._queue)
                heard = [words for words, _, _ in batch]
                try:
                    draft, outcome, style = await self._ask(heard)
                    if style:
                        self.exact = style == "exact"
                    who = "for the message" if draft != self._draft and not (style or outcome) else "maybe for you"
                except Exception:  # Nothing said is lost, except what was said to Freefall by name.
                    kept = [w for w in heard if not re.match(rf"\W*(?:hey )?{CALL}\b", w, re.I)]
                    draft, outcome, who = _join(self._draft, *kept), "", "for the message"
                self.said += [(words, who) for words in heard]
                self._draft = draft
                del self._queue[: len(batch)]
                await self._sync()
                for _, _, done in batch:
                    if not done.done():
                        done.set_result(self._settled(outcome) if done is batch[-1][2] else "")
        finally:
            for _, _, done in batch + self._queue:
                if not done.done():
                    done.set_result("")

    async def close(self):
        if self._job:
            self._job.cancel()
            await asyncio.wait([self._job])
