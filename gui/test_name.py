"""Run with the bundled Python. No model, screen or audio required."""
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import name

for given, wanted in (("", "Freefall"), ("freefall", "Freefall"), ("  Mister   Fox ", "Mister Fox"), ("Zoë", "Zoë"), ("Jarvis", "Jarvis"), ("O’Brien", "O'Brien")):
    assert name.clean(given) == wanted, given
for bad in ("x", "R2D2", "a" * 31, "Alice (evil)", "Ann\\b", "Ann|Bob", "Мария", "Stop", "yes", "No", "Mute", "Standby", ".*", "Ann\nBob;"):
    try:
        name.clean(bad)
    except ValueError:
        continue
    raise AssertionError(bad)

for called, heard in (("Freefall", "free fall"), ("Freefall", "freefall"), ("Freefall", "free-fall"), ("Mister Fox", "mr. fox"), ("Mr. Fox", "mister fox"), ("Zoë", "zoe"),
                      ("NightHawk", "night hawk"), ("Night Hawk", "nighthawk"), ("O'Brien", "obrien"), ("Jarvis", "jarvis")):
    assert re.fullmatch(name.pattern(called), heard), (called, heard)
assert not re.fullmatch(name.pattern("Jarvis"), "freefall")
for called, heard in (("Aiko", "Hey Eiko, close this tab."), ("Orion", "Hey Orions."), ("Cortana", "Hey Cortanath."), ("Freefall", "Hey Freefaller.")):
    assert name.near(heard, called), (called, heard)
for called in ("Freefall", "Jarvis", "Nova", "Athena", "Friday", "Computer"):
    for heard in ("The weather is nice", "I told her about it", "Can you pass me the salt", "What time is it", "Now we go", "Feel free to come over", "How are you"):
        assert not name.near(heard, called), (called, heard)

told = 'You are Freefall Guide on Linux. Freefall ("Hey free fall") uses freefall_commands. "[Freefall]" stays, and ~/Freefall.'
assert name.fit(told) == told or name.NAME != name.DEFAULT
name.FILE = Path(tempfile.mkdtemp()) / "a/guide-name"
assert name.current() == "Freefall"
name.save("Jarvis")
assert name.current() == "Jarvis"
name.FILE.write_text("broken (name)")
assert name.current() == "Freefall"
name.NAME = "Jarvis"
assert name.fit(told) == 'You are Jarvis on Linux. Jarvis ("Hey Jarvis") uses freefall_commands. "[Freefall]" stays, and ~/Freefall.', name.fit(told)
print("ok")
