"""The voice: one answer in pieces is the same speech as in one go. Needs the voice model, makes no sound.

Run: ../.venv/bin/python test_voice.py
"""

import io
import time

import numpy as np

import speak

texts = ["Yes.", "The capital of Denmark is Copenhagen, which is also its largest city.",
         "I found three flights that leave before noon and cost less than two hundred dollars, and the first one of them goes from the small airport."]
mouth = speak.Voice()
list(mouth.say(texts[1], "am_michael", 1.3))
loud = lambda x, n=240: np.sqrt((x[: len(x) // n * n].reshape(-1, n) ** 2).mean(1))
for text in texts:
    for voice in ("am_michael", "bf_emma"):
        start, parts, came = time.monotonic(), [], []
        for part in mouth.say(text, voice, 1.3):
            parts.append(part)
            came.append(time.monotonic() - start)
        played = np.cumsum([len(p) for p in parts]) / speak.RATE
        size, speak.AROUND = speak.AROUND, 10**6  # In one go.
        (whole,) = mouth.say(text, voice, 1.3)
        speak.AROUND = size
        cut = np.concatenate(parts)
        assert np.abs(cut).max() <= 1.5 and np.isfinite(cut).all()
        assert abs(len(cut) - len(whole)) <= 3000, (len(cut), len(whole))  # Only the trimmed silence may differ.
        a, b = loud(cut), loud(whole)
        n = min(len(a), len(b)) - 24
        like = max(np.corrcoef(a[i : i + n], b[j : j + n])[0, 1] for i, j in [*((i, 0) for i in range(24)), *((0, j) for j in range(24))])  # Trimmed differently.
        step = max([0, *(float(np.abs(np.diff(cut[i - 300 : i + 300])).max()) for i in np.cumsum([len(p) for p in parts])[:-1])])
        # Each piece is ready before the one in front of it has been played.
        late = [round(c - came[0] - p, 2) for c, p in zip(came[1:], played) if c - came[0] > p]
        print(f"{voice} {len(text):3} letters, {len(parts)} pieces, first after {came[0] * 1000:.0f} ms, all {came[-1] * 1000:.0f} ms for "
              f"{played[-1]:.1f} s, loudness alike {like:.2f}, step at a join {step:.2f} (elsewhere {np.abs(np.diff(whole)).max():.2f})", "late" if late else "", late or "")
        assert like > 0.9 and step <= np.abs(np.diff(whole)).max() * 1.2

pipe = io.BytesIO(b"\3\0\0\0abc\1\0\0\0d\0\0\0\0\1\0\0\0e\0\0\0\0")
assert list(speak.parts(pipe)) == [b"abc", b"d"] and list(speak.parts(pipe)) == [b"e"]


def cuts(text):
    """The pieces of an answer that arrives word by word."""
    s = speak.SpeechStream()
    for i in [i for i, c in enumerate(text) if c == " "]:
        s.feed(text[: i + 1])
    s.feed(text, final=True)
    return list(s)


assert cuts("The sky looks blue because air scatters light. So it is.") == ["The sky looks blue because air scatters light.", "So it is."]
assert cuts("It costs $3.50 at 10:30, as far as I know.") == ["It costs $3.50 at 10:30,", "as far as I know."]
long = "A compiler translates code written in a programming language into another form that a computer can run without any help"
assert cuts(long) == ["A compiler translates code written in a programming language into another form", "that a computer can run without any help"]
assert [len(c.split()) for c in cuts(" ".join(["word"] * 40))] == [15, 15, 10]
print("ok")
