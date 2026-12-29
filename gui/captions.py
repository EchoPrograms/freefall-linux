"""Preview read-only answer text without dispatching incomplete command lines."""

import json
import re
from contextlib import aclosing

# Only explicit written answers, including positioned cards.
_REPLY = re.compile(r'^\s*(?:ink\s+)?answer(?:\s+\d+\s+\d+)?\s+"((?:[^"\\]|\\.)*)')


class Captions:
    def __init__(self, provider, preview):
        self.provider = provider
        self.preview = preview

    def __getattr__(self, key):
        return getattr(self.provider, key)

    async def stream(self, *args, **kwargs):
        line = ""
        previous = None
        async with aclosing(self.provider.stream(*args, **kwargs)) as source:
            async for delta in source:
                # StreamGuard and the Freefall line parser still receive the
                # original transport data, including offsets on retries.
                line = (line + str(delta)).rsplit("\n", 1)[-1][:1800]
                match = _REPLY.match(line)
                if match:
                    try:
                        text = json.loads('"' + match[1] + '"')
                    except ValueError:
                        text = ""
                    if text.strip() and text != previous:
                        self.preview(text[:900])
                        previous = text
                yield delta
