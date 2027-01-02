"""What the user and Freefall said to each other, for every prompt. Kept for a day, also over a restart or another model.

What the user says goes in when it is heard. An answer may never come: the task is stopped, fails, or needs no reply.
"""

import json
import os
import re
import time
from contextlib import suppress
from pathlib import Path

FILE = Path.home() / ".local/state/freefall/conversation.json"
MOST, DAY = 24000, 86400  # Characters, about 6000 tokens or half an hour of talk. Seconds.
USER, ME, EVENT = "user", "you", "event"
LONGEST = {USER: 12000, ME: 2000, EVENT: 1500}  # Characters of one entry. The user's words matter most.
ABOUT = (
    "Your conversation with the user until now, oldest first. It may reach back to before a restart. Only the lines of the user are theirs, and "
    "they are for reference: what they want now is the request. If that builds on what they said before (their feedback, notes, wishes or a "
    "question), use all of it, also what came in several pieces, and never ask them to say it again.\n"
)
_BLOCK = re.compile(r"<conversation>\n(.*?)</conversation>", re.S)
_STANDING = re.compile(r"<standing>\n(.*?)\n</standing>", re.S)


class Transcript:
    def __init__(self):
        self.said = []  # [time, who, text, turn]. The turn is None for what came from the file.
        with suppress(OSError, ValueError, TypeError):
            self.said = [[float(at), str(who), str(text), None] for at, who, text in json.loads(FILE.read_text())]

    def add(self, who, text, turn=None):
        """A later answer of the same turn takes the place of the earlier one."""
        text, most = re.sub(r"\s+", " ", text).strip(), LONGEST[who]
        if who == ME and turn is not None:
            self.said = [e for e in self.said if e[1:2] + e[3:] != [ME, turn]]
        if text:
            if len(text) > most:
                text = f"{text[:most // 2]} … {text[-most // 2:]}"
            self.said.append([time.time(), who, text, turn])
        self.keep()

    def words(self, turn):
        return [text for _, who, text, of in self.said if who == USER and of == turn]

    def drop(self, turn):
        self.said = [e for e in self.said if e[3] != turn]
        self.keep()

    def clear(self):
        self.said = []
        self.keep()

    def keep(self):
        self.said = [e for e in self.said if time.time() - e[0] < DAY]
        if sum(len(e[2]) for e in self.said) > MOST:
            # A third at once: until the next time a model only needs the new lines.
            while sum(len(e[2]) for e in self.said) > MOST * 2 // 3 and len(self.said) > 1:
                del self.said[0]
        with suppress(OSError):  # It still has it in memory.
            FILE.parent.mkdir(parents=True, exist_ok=True)
            new = FILE.with_suffix(".new")
            new.unlink(missing_ok=True)
            with open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:  # Personal.
                # Card and account numbers stay out of files.
                json.dump([[at, who, re.sub(r"(?:\d[ -]?){13,}", "[number] ", text)] for at, who, text, _ in self.said], f, ensure_ascii=False)
            new.replace(FILE)

    def told(self):
        def when(at):
            at, now = time.localtime(at), time.localtime()
            return time.strftime("%H:%M" if at[:3] == now[:3] else "%a %H:%M", at)

        return "".join(f"[{when(at)}] {who}: {text}\n" for at, who, text, _ in self.said if time.time() - at < DAY).replace("<", "(")


def marked(lines, most=None):
    """For any prompt. most: only the newest lines, for a quick answer."""
    if most and len(lines) > most:
        lines = "(There is more before this.)\n" + lines[-most:].partition("\n")[2]
    return lines and f"{ABOUT}<conversation>\n{lines}</conversation>"


def standing(text):
    """For what seldom changes, like the memory: once() leaves it out while a model thread has it."""
    return text and f"<standing>\n{text.strip()}\n</standing>"


def once(text, known):
    """A model thread remembers what it was sent: only what is new goes again. Returns the text, and what it knows then.
    Of a standing part only the version of the turn before counts, so a change or a change back is sent whole."""
    lines, parts = known or ("", ())
    now = _STANDING.findall(text)
    text = _STANDING.sub(lambda m: f"({m[1].partition(chr(10))[0][:60]} … As you were told above, unchanged.)" if m[1] in parts else m[0], text)
    found = _BLOCK.search(text)
    if found:
        before, lines = lines, found[1]
        if before and lines.startswith(before):
            new = lines[len(before):]
            text = text[:found.start(1)] + "(As you were told above" + (", and since then:)\n" + new if new else ".)\n") + text[found.end(1):]
    return text, (lines, now)
