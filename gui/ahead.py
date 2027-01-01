"""Rules for speech in Drive: what to start early, and what may interrupt a task.

A step is ready once the speaker has moved on to another one: "open Firefox and
go..." closes "open Firefox". The step still being spoken always waits.
"""

import re

from name import CALL

SAFE = (
    r"open|launch|start|go|switch|bring|show|scroll|zoom|click|press|select|"
    r"search|find|look|play|pause|focus|minimi[sz]e|maximi[sz]e"
)
VERB = SAFE + (
    r"|type|write|enter|send|submit|reply|close|quit|delete|remove|copy|paste|"
    r"drag|move|save|download|create|make|add|turn|set|draw|tell|read|check|change"
)
# Hard to undo, or easy to get wrong before the sentence is complete.
WAITS = re.compile(
    r"\b(send|submit|reply|post|publish|share|tweet|delete|remove|erase|discard|trash|"
    r"buy|order|pay|purchase|checkout|book|transfer|confirm|accept|agree|approve|"
    r"install|uninstall|log ?out|sign|shut|restart|reboot|enter|return|save|"
    r"close|quit|call|merge|push|run|agents?)\b"
)
# The speaker is correcting, stopping or adding a condition. Hear them out.
HOLD = re.compile(
    r"\b(stop|wait|cancel|never ?mind|no|nope|actually|instead|sorry|scratch|"
    r"don'?t|do not|not|if|unless|before|after|until|when|once|without)\b"
)
_POLITE = re.compile(
    rf"^(?:(?:hey |ok |okay )?{CALL} |please |(?:can|could|would|will) you |"
    r"(?:ok|okay|so|um|uh|now|first|just|and|then) )+"
)
_NEXT = re.compile(
    rf"\s+(?:and then|and|then|after that)\s+(?=(?:please |also |just )*(?:{VERB})\b)"
    rf"|\s*\|\s*(?=(?:{VERB})\b)"
)


def steps(text):
    """The sentence as normalized steps. The last one may be unfinished."""
    text = text.lower().replace("’", "'").replace("after that", "then")
    text = re.sub(r"[.,;!?]+(?=\s|$)", " | ", text).strip(" |")
    # A pause mark matters only when a new step follows it.
    text = re.sub(r"\s*\|\s*(and|then)\b", r" \1", text)
    parts = [re.sub(r"[\s|]+", " ", p).strip() for p in _NEXT.split(text)]
    return [_POLITE.sub("", p + " ").strip() for p in parts if p]


def ready(text):
    """Steps safe to run now, in order. None means stop acting until the end."""
    if HOLD.search(text.lower().replace("’", "'")):
        return None
    out = []
    for step in steps(text)[:-1]:
        words = step.split()
        if (
            len(words) < 2
            or not re.fullmatch(SAFE, words[0])
            or re.fullmatch(VERB, words[-1])  # "search how to open and close files"
            or WAITS.search(step)
        ):
            break  # Later steps depend on this one.
        out.append(step)
    return out


def remaining(text, done):
    """What is left of the final sentence, or None if it no longer matches."""
    parts = steps(text)
    if parts[: len(done)] != done:
        return None
    # Cut the original so names and typed text keep their case and punctuation.
    left = parts[len(done) :]
    if not left:
        return ""
    head = left[0].split()[:3]
    pattern = r"\W+".join(map(re.escape, head))
    skip = sum(len(step) for step in done)
    m = re.compile(pattern, re.I).search(text.replace("’", "'"), skip)
    return text[m.start() :] if m else None


def informational(text):
    """Keep questions, explanations and visual guidance inside upstream Guide."""
    text = re.sub(
        rf"^(?:(?:please|(?:can|will|would|could) you|hey {CALL})[, ]+)*",
        "",
        text.lower().strip(),
    )
    return bool(
        re.match(
            r"^(?:what|which|where|why|when|who|whose|how|is|are|does|do i|did|should|"
            r"explain|describe|summari[sz]e|read|recap|identify|translate|tell me|walk me through|"
            r"point (?:at|to|out)|highlight|annotate|"
            r"(?:give|show|write) me (?:a |an |the )?(?:summary|overview|explanation|description|recap|breakdown)|"
            r"(?:draw|sketch|doodle).*? (?:screen|overlay|display))\b",
            text,
        )
    )


_LEAD = re.compile(
    rf"^(?:(?:hey |ok |okay )?{CALL}|please|(?:can|could|would|will) you|"
    r"i (?:want|need) you to|i'd like you to|let's|you should|go ahead and|"
    r"ok|okay|alright|yeah|yes|so|um|uh|now|just|hey|great|cool|nice|thanks|perfect)\b[ ,]*"
)
_STOP = re.compile(
    rf"(?:(?:no|ok|okay|wait|hey|please|just|{CALL}|stop)[ ,]+)*"
    r"(?:stop|cancel|abort|halt|quit it|never ?mind|hold on|hang on|wait|no|pause)"
    rf"(?:[ ,]+(?:stop|wait|no|it|that|this|now|please|everything|{CALL}|working|"
    r"doing (?:that|this|it)|what you're doing|the task|for a (?:second|minute|moment)|a (?:second|minute|moment)))*"
)
_NEXT_UP = re.compile(r"^(?:and then|and|then|also|after that|next|when you're done|once you're done)\b[ ,]*")
_KEEP = re.compile(
    r"^(?:keep (?:going|working|at it|it up)|go (?:on|ahead|for it)$|continue$|look at (?:that|this|it)|"
    r"no (?:problem|worries|rush|idea|way)|not (?:bad|yet|sure)|check (?:this|that|it) out|"
    r"actually,? (?:that|this|it)(?:'s| is| looks| works)|"
    r"(?:that|this|it)(?:'s| is| looks| works| sounds) (?:very |really |all )?(?:good|great|fine|right|perfect|nice|cool|better|ok|okay|awesome)$)"
)
_HUM = re.compile(r"(?:(?:mm|hm+|uh|um|mhm|huh|oh|ah|wow|right|sure|good|yep|yup|nope|no|i see|got it)[ ,-]*(?:hmm?)?)+")
_FIX = re.compile(
    r"^(?:no|nope|not|wrong|actually|instead|wait|stop)\b|\b(?:instead|i meant|i said|wrong (?:one|button|tab|window|app|page))\b"
)
_ACTION = re.compile(
    rf"(?:{VERB}|use|put|pick|choose|fill|try|refresh|reload|mute|unmute|skip|undo|redo|"
    r"move|rename|highlight|hover|navigate|visit|hit|tap|run|install|scratch)\b"
)


def stops(text):
    return bool(_STOP.fullmatch(text.lower().replace("’", "'").strip(" .!?,")))


_COMPOSE = re.compile(
    r"(?:(?:i(?:'d like| want| need| have) to|help me|quickly)[ ,]+)?"
    r"(?:prompt|message|text|write|reply|respond|dictate|draft|e-?mail|(?:tell|ask)(?! (?:me|us)\b)|"
    r"send(?: \S+){0,3}? (?:message|text|e-?mail|mail|reply))\b"
)


def composes(text):
    """Whether a request begins like the writing of a message: what follows belongs to it."""
    text = text.lower().replace("\u2019", "'").strip()
    while text != (text := _LEAD.sub("", text)):
        pass
    return bool(_COMPOSE.match(text))


_BEFORE = r"(?:^|[.,;:!?\x22“]\s*|\b(?:and|then|to|please|just|also|now|you|said|ahead|yes|ok|okay) )"
_SENDS = re.compile(
    rf"{_BEFORE}(?:send|submit|post|text|message|e-?mail|reply|respond|prompt|(?:tell|ask)(?! (?:me|us|you)\b)|let(?= .{{1,40}} know))\b"
    r"|\b(?:send|submit|post) (?:it|that|this|them|now)\b|\b(?:press|hit) (?:enter|return)\b"
)
_UNSENT = re.compile(r"\b(?:don't|do not|never|without|not|before)(?: \w+){0,3}? (?:send|sent|sending|submit|submitting|post|posting)\b")


def sends(text):
    """Whether the user said that a message goes out: "text Maya that...", "send it". The last word on it counts."""
    text = " ".join(text.lower().replace("\u2019", "'").split())
    said, unsaid = [m.start() for m in _SENDS.finditer(text)], [m.end() for m in _UNSENT.finditer(text)]
    return bool(said) and said[-1] >= max(unsaid, default=0)


_DICTATE = re.compile(
    r"\bdictat(?:e|ion|ing)\b|\b(?:write|type|take|put|get)\b.{0,24}?\b(?:what|everything|whatever|as|while) i(?:'m| am|'ll| will)? (?:say|talk|speak)"
)


def dictates(text):
    """Whether the user asked in so many words to have written down what they say. "Tell it this" is a message."""
    return bool(_DICTATE.search(text.lower().replace("\u2019", "'")))


# Words no sentence ends in. Not on, in, off, up, down or out: "log in", "turn it on".
_OPEN_END = re.compile(
    r"\b(?:to|and|and then|the|a|an|of|with|because|that|or|but|my|your|his|her|their|our|for|from|at|into|about|than|if)$"
)


def unfinished(text):
    """Whether the speaker cannot have finished. The recogniser's period at a pause says nothing."""
    text = text.lower().strip()
    return not text.endswith(("?", "!")) and bool(_OPEN_END.search(text.rstrip(" .,\u2026-")))


_YES = re.compile(
    r"(?:(?:yes|yeah|yep|yup|sure|ok|okay|please|absolutely|definitely|of course|correct|confirm(?:ed)?|approved?|"
    r"allow(?: it)?|go (?:ahead|for it)|do (?:it|that)|that's (?:fine|right|ok|okay)|sounds good)[ ,.!]*)+"
)
_NO = re.compile(
    r"(?:(?:no|nope|nah|no way|don't(?: do (?:it|that))?|do not|not (?:now|yet|that)|deny|denied|reject|please|"
    r"thanks|thank you)[ ,.!]*)+"
)


def reply(text):
    """The answer to a permission question: True, False, or None for anything else.

    Only a whole yes counts. "Yes but change the address first" is not one.
    """
    text = text.lower().replace("\u2019", "'").strip(" .!?,")
    if stops(text) or _NO.fullmatch(text):
        return False
    return True if _YES.fullmatch(text) else None


_ERRAND = re.compile(r"\b(?:lights?|lamps?|bulbs?|bright\w*|dim\w*|dark\w*|volume|sound|loud\w*|quiet\w*|(?:un)?mute|music|songs?|track|play|pause|resume)\b")


def errand(text):
    """The words of one small order that may have nothing to do with the running task, like "turn off the lamp". Else ""."""
    text = text.lower().replace("\u2019", "'").strip(" .!?,")
    if re.search(r"\b(?:then|next|done|finished)\b", text.replace("next song", "").replace("next track", "")):
        return ""  # It has its place among the steps of the task.
    while text != (text := re.sub(r"^(?:and|also|oh)\b[ ,]*", "", _LEAD.sub("", text))):
        pass
    return text if _ERRAND.search(text) and not HOLD.search(text) and len(steps(text)) == 1 else ""


_RESUMES = re.compile(
    rf"(?:(?:yes|yeah|yep|sure|ok|okay|alright|please|now|and|so|just|{CALL}|(?:can|could) you|you can)[ ,.]+)*"
    r"(?:(?:continue|resume|proceed|go on|go ahead|carry on|keep going|try(?: (?:it|that))? again|retry(?: (?:it|that))?|pick up)"
    r"(?: (?:with )?(?:it|that|this|what you were doing|(?:the|that|your) (?:last |previous |same )?task|(?:from )?where you (?:left off|stopped|were)))?"
    r"|finish (?:it|that|what you (?:started|were doing)|(?:the|that|your) (?:last |previous )?task))(?:[ ,]+(?:now|please|again|then))*"
)


def resumes(text):
    """Whether the words only ask to go on with what was not finished."""
    return bool(_RESUMES.fullmatch(text.lower().replace("\u2019", "'").strip(" .!?,")))


def while_working(text):
    """What speech means while a task runs. Only "stop" ends the task.

    "now" and "later" both go to the running task, which decides whether the
    words correct it, add to it or replace it. "now" interrupts the current
    step. "ask" is answered alongside it, and "keep" is talk that needs nothing.
    """
    text = text.lower().replace("\u2019", "'").strip()
    if stops(text):
        return "stop"
    follow = bool(_NEXT_UP.match(text))
    asked = said = False
    for part in re.split(r"[.!?;]+\s*", text):
        part = _NEXT_UP.sub("", part)
        while part != (part := _LEAD.sub("", part)):
            pass
        part = _NEXT_UP.sub("", part).strip(" ,")
        if not part or _KEEP.match(part) or _HUM.fullmatch(part):
            continue
        if _FIX.search(part):
            return "now"
        if informational(part):
            asked = True
        elif _ACTION.match(part):
            return "later" if follow else "now"
        else:
            said = True
    return "ask" if asked else "later" if said else "keep"
