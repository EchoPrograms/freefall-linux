"""What the assistant is called: the word that wakes it, and who the models say they are.

Read once at the start. The bar starts itself anew when the name changes, so nothing goes on with the old one.
"""

import re
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

DEFAULT = "Freefall"
FILE = Path.home() / ".config/freefall/guide-name"
# The recogniser writes these short.
_TITLES = {"mister": r"(?:mister|mr\.?)", "mr": r"(?:mister|mr\.?)", "doctor": r"(?:doctor|dr\.?)", "dr": r"(?:doctor|dr\.?)"}
_GREETING = re.compile(r"^(?:(?:hey|hi|ok|okay|alright|so|yo)\b[ ,.!]*)+")


def _bare(text):
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def _shape(text):
    text = " ".join(unicodedata.normalize("NFC", text).replace("’", "'").split())
    if not text or text.lower() == DEFAULT.lower():
        return DEFAULT
    if len(text) > 30 or len(re.findall(r"[A-Za-z]", _bare(text))) < 2 or not re.fullmatch(r"[A-Za-z][A-Za-z .'-]*", _bare(text)):
        raise ValueError("Use 2 to 30 letters. The speech recognition only writes English letters.")
    return text


def clean(text):
    """The name to save. ValueError with a sentence for the user if it cannot be one."""
    from ahead import reply, stops
    from standby import dozes

    name = _shape(text)
    if stops(name) or reply(name) is not None or dozes(name):
        raise ValueError(f"“{name}” already means something else when you say it.")
    return name


def current():
    try:
        return _shape(FILE.read_text())
    except (OSError, ValueError):
        return DEFAULT


def save(name):
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(name)


def pattern(name):
    """Source of a regular expression for the name in lower case, however it is spaced. It has no alternatives at the top."""
    if name == DEFAULT:
        return r"free[ -]?fall"
    words = re.split(r"[ -]+", re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name).lower())
    letter = lambda c: "['’]?" if c == "'" else r"\.?" if c == "." else c if c == _bare(c) else f"[{c}{_bare(c)}]"
    return "[ -]?".join(_TITLES.get(w.strip("."), "".join(map(letter, w))) for w in words)


NAME = current()
CALL = pattern(NAME)


def fit(prompt):
    """A prompt written for Freefall, for the name the user chose."""
    if NAME == DEFAULT:
        return prompt
    return re.sub(r"(?<![\[/~\w])(?:Freefall(?: Guide)?|[Ff]ree fall)\b", lambda _: NAME, prompt)


def near(text, name=None):
    """Whether a sentence begins with something like the name. A rare one is often misspelt by the recogniser: "Eiko" for Aiko."""
    parts = re.findall(r"[a-z]+", _bare(name or NAME).lower())
    words = re.findall(r"[a-z]+", _GREETING.sub("", _bare(text).lower()))[: len(parts)]
    name = "".join(parts)
    return len(name) > 3 and SequenceMatcher(None, "".join(words), name).ratio() >= 0.7
