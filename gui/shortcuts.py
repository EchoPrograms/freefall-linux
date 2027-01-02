"""Translate desktop names and explicitly taught launcher shortcuts into instant intents."""

import compositor
import json
import re
from pathlib import Path
from freefall.instant import match

FILE = Path.home() / ".config/freefall/launcher-keys.json"


def chord(text):
    value = re.sub(r"\s*(?:\+|\bplus\b|[ -])\s*", "+", text.lower().strip(" .!?"))
    value = value.replace("control", "ctrl").replace("windows", "super")
    if re.fullmatch(r"(?:(?:alt|ctrl|shift|super)\+){1,3}[a-z0-9]", value):
        return value


async def launcher(value):
    from desktop import query

    mods = {"alt": 8, "ctrl": 4, "super": 64, "shift": 1}
    *keys, key = value.split("+")
    mask = sum(mods[k] for k in set(keys))
    return any(
        b["key"].lower() == key
        and b["modmask"] == mask
        and not b.get("submap")
        and b["dispatcher"] in ("exec", "HL.Dispatcher(exec_cmd)")
        for b in await query("binds")
    )


class Shortcuts:
    async def translate(self, text):
        try:
            saved = json.loads(FILE.read_text())
        except (OSError, ValueError):
            saved = {}
        clean = text.lower().strip(" .!?,")
        teaching = re.fullmatch(r"my ([\w -]{1,50}) is (.+)", clean)
        if teaching and chord(teaching[2]) and await launcher(chord(teaching[2])):
            name = teaching[1]
            saved[name] = chord(teaching[2])
            FILE.parent.mkdir(parents=True, exist_ok=True)
            FILE.write_text(json.dumps(saved, indent=2))
            return None, f"I’ll remember {saved[name]} for {name}."
        query = re.sub(r"^(?:go to|switch to|bring up|launch) ", "open ", clean)
        intent = match(query, platform=compositor.platform())
        if (
            intent
            and intent.kind == "open"
            and re.fullmatch(r"[\w +'-]{1,60}", intent.text)
        ):
            name = intent.text.lower()
            if name in saved and chord(saved[name]) and await launcher(saved[name]):
                return "press " + saved[name], None
            from desktop import Desktop

            if await Desktop.can_open(intent.text):
                return "open " + intent.text, None
            if clean.startswith("open "):
                # The extra words keep this off the instant path (speech in
                # brackets would be dropped as a noise tag): the model looks
                # at the screen and picks a website, button or menu instead.
                return f"{text.rstrip(' .!?')}, which is not an installed app", None
        return text, None
