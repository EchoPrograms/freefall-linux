"""Only listen to me: where the recording of the user's voice and the switch are kept.

A recording belongs to one microphone, "laptop" or "phone": the same voice sounds different through another one.
"""

import os
from pathlib import Path

DIR = Path.home() / ".config/freefall"
SWITCH = DIR / "guide-only-me"


def recording(mic):
    return DIR / f"my-voice-{mic}.wav"


def enabled():
    """On unless switched off. Without a recording it does nothing."""
    try:
        return SWITCH.read_text().strip() != "off"
    except OSError:
        return True


def enable(on):
    DIR.mkdir(parents=True, exist_ok=True)
    SWITCH.write_text("on" if on else "off")


def forget(mic):
    recording(mic).unlink(missing_ok=True)


def keep(mic, pcm):
    """Save 16 kHz mono samples, readable only by the user. An older recording stays until the new one is complete."""
    import wave

    DIR.mkdir(parents=True, exist_ok=True)
    new = recording(mic).with_suffix(".new")
    new.unlink(missing_ok=True)
    with os.fdopen(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as raw, wave.open(raw, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(16000)
        f.writeframes(pcm)
    new.replace(recording(mic))
