"""The assistant under another name. Run with the bundled Python. No model, screen or audio required."""
import os
import sys
import tempfile
from pathlib import Path

os.environ["HOME"] = tempfile.mkdtemp()  # Before the imports: the name is read once.
file = Path.home() / ".config/freefall/guide-name"
file.parent.mkdir(parents=True)
file.write_text("Jarvis")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import abilities
import ahead
import dictate
import native
import standby
from standby import called, dozes, named, request

for words in ("Jarvis", "Hey Jarvis", "Jarvis do this", "Jervis, do this", "Start listening again", "start listening again"):
    assert called(words), words
assert named("Jervis, do this") and not named("Freefall, do this") and not named("Free form")
assert not called("Freefall, do this") and not called("open Firefox")
assert request("Hey Jarvis, do this") == "do this"
assert dozes("Jarvis, stop listening")
assert ahead.stops("jarvis stop")
assert ahead.steps("jarvis open firefox") == ["open firefox"]
assert abilities.called("Jarvis, close this tab") == "close this tab"
assert dictate.END.fullmatch("jarvis stop")
assert dictate.PROMPT.startswith("You are Jarvis,")
assert "Jarvis" in standby.WAKE and "Freefall" not in standby.WAKE
assert native.prompt._PROMPTS["linux"].startswith("You are Jarvis,")
print("ok")
