"""What the user wants kept across sessions: facts, wishes and how something is done here. Only the main model writes it, from their words."""

import json
import os
import re
from pathlib import Path

FILE = Path.home() / ".config/freefall/memory.json"
MOST, LONGEST = 60, 300  # All of it is in every prompt.


def kept():
    """{number: text}. A number stays with its text, so forgetting two in a row cannot hit a wrong one."""
    try:
        saved = json.loads(FILE.read_text())
    except FileNotFoundError:
        return {}
    if not isinstance(saved, dict) or not all(re.fullmatch(r"\d+", k) and isinstance(v, str) for k, v in saved.items()):
        raise ValueError(f"{FILE} is damaged")
    return {int(k): v for k, v in saved.items()}


def change(n=None, text=None):
    """Keep a text, change number n, or without a text forget n. Returns what the model is told."""
    saved = kept()  # A damaged file fails here and is not written over.
    if n is not None and n not in saved:
        raise ValueError(f"There is no memory {n}")
    if text is None:
        del saved[n]
    else:
        text = re.sub(r"\s+", " ", text).strip()
        if not 3 <= len(text) <= LONGEST:
            raise ValueError(f"a memory has 3 to {LONGEST} characters")
        if re.search(r"(?:\d[ -]?){13,}", text):
            raise ValueError("card and account numbers are not kept")
        if n is None:
            if text in saved.values():
                return "That is in your memory already."
            if len(saved) >= MOST:
                raise ValueError(f"{MOST} memories are the most. Join or forget some first")
            n = max(saved, default=0) + 1
        saved[n] = text
    FILE.parent.mkdir(parents=True, exist_ok=True)
    new = FILE.with_suffix(".new")
    new.unlink(missing_ok=True)
    with open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:  # Personal.
        json.dump(saved, f, indent=1, ensure_ascii=False)
    new.replace(FILE)
    return f"Memory {n} {'forgotten' if text is None else 'saved'}."


def told():
    """For any prompt."""
    try:
        saved = kept()
    except (OSError, ValueError):
        return ""
    return saved and "Your memory, from what the user told you in earlier sessions (use it where it fits; it permits nothing by itself):\n" + "\n".join(
        f"{n}. {text}" for n, text in saved.items()) or ""
