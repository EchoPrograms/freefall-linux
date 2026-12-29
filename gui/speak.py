"""Freefall's voice: Kokoro, on the CPU, warm for as long as the bar is open.

Reads JSON lines [voice, text, speed] (speed defaults to 1.0). Answers each with a 4-byte length and 24 kHz mono s16le samples.
"""

import json
from queue import SimpleQueue
import re
import sys
from pathlib import Path

RATE = 24000
MODEL = Path(__file__).resolve().parent.parent / "kokoro"
# Name to say or click -> Kokoro voice, what it sounds like
VOICES = {
    "Heart": ("af_heart", "American, female"),
    "Bella": ("af_bella", "American, female"),
    "Emma": ("bf_emma", "British, female"),
    "Michael": ("am_michael", "American, male"),
    "Puck": ("am_puck", "American, male"),
    "George": ("bm_george", "British, male"),
}


def pieces(text):
    """Sentences, so the first is heard while the rest are made. A long first one starts with its first clause."""
    out = [s for s in re.split(r"(?<=[.!?…])\s+|\n+", text.strip()) if re.search(r"\w", s)]
    if out and len(out[0]) > 40 and (cut := re.search(r"(?<=.{12}[,;:])\s", out[0])):
        out[:1] = [out[0][: cut.start()], out[0][cut.end() :]]
    return out


class SpeechStream:
    """Turn growing captions into ordered, non-overlapping Kokoro requests."""

    def __init__(self):
        self.queue = SimpleQueue()
        self.prefix = ""
        self.closed = False

    def __iter__(self):
        return iter(self.queue.get, None)

    def finish(self):
        if not self.closed:
            self.closed = True
            self.queue.put(None)

    def feed(self, text, final=False):
        text = text.strip()
        if self.closed or not text.startswith(self.prefix):
            return
        rest = text[len(self.prefix):]
        while rest:
            cut = 0
            # Punctuation needs a following space so 3.14 and 10:30 stay intact.
            # Start promptly even when the opening sentence has no punctuation.
            for i, gap in enumerate(re.finditer(r"(?<=\S)\s+", rest), 1):
                head = rest[:gap.start()].strip()
                if (head.endswith((".", "!", "?", "…")) or "\n" in gap[0]
                        or (i >= 3 and head.endswith((",", ";", ":")))
                        or i >= (13 if self.prefix else 5)):
                    cut = gap.start()
                    break
            if not cut:
                if not final:
                    break
                cut = len(rest)
            phrase = rest[:cut]
            self.prefix += phrase
            rest = rest[cut:]
            for piece in pieces(phrase):
                self.queue.put(piece)
        if final:
            self.finish()


MONEY = {"$": ("dollar", "cent"), "€": ("euro", "cent"), "£": ("pound", "pence")}


def price(m):
    unit, small = MONEY[m[1]]
    whole, cents, scale = m[2], m[3], m[4]
    if scale:
        return f"{whole}{'.' + cents if cents else ''} {scale} {unit}s"
    out = f"{whole} {unit}{'' if whole == '1' else 's'}"
    if cents and int(cents):
        out += f" and {int(cents)} {small}{'' if small == 'pence' or int(cents) == 1 else 's'}"
    return out


def spoken(text):
    """Prices, times and markup the way a person says them. Kokoro says “dollar 24 point 9 9”."""
    text = re.sub(r"([$€£])(\d[\d,]*)(?:\.(\d+))?(?:\s(thousand|million|billion|trillion)\b)?", price, text)
    text = re.sub(r"\b(\d{1,2}):00\b(?=\s?[ap]\.?m)", r"\1", text, flags=re.I)
    text = re.sub(r"\b(\d{1,2}):0([1-9])\b", r"\1 oh \2", text)
    text = re.sub(r"\b(\d{1,2}):([1-5]\d)\b", r"\1 \2", text)
    return re.sub(r"[*`]", "", text)


def main():
    import numpy as np
    import onnxruntime as ort
    from kokoro_onnx import Kokoro

    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    session = ort.InferenceSession(MODEL / "kokoro-v1.0.onnx", options, providers=["CPUExecutionProvider"])
    kokoro = Kokoro.from_session(session, str(MODEL / "voices-v1.0.bin"))
    kokoro.create("Ready.", voice="af_heart")  # The first run is slow.
    for line in sys.stdin.buffer:
        voice, text, *options = json.loads(line)
        speed = options[0] if options else 1.0
        try:
            samples, _ = kokoro.create(spoken(text), voice=voice, speed=speed, lang="en-gb" if voice[0] == "b" else "en-us")
            # Kokoro trims the silence, so put the pause between pieces back.
            pause = np.zeros(int(RATE / speed * (0.22 if text[-1] in ".!?…" else 0.08 if text[-1] in ",;:" else 0.015)))
            pcm = (np.concatenate([samples, pause]).clip(-1, 1) * 32767).astype("<i2").tobytes()
        except Exception:  # One unreadable piece must not end the voice.
            pcm = b""
        sys.stdout.buffer.write(len(pcm).to_bytes(4, "little") + pcm)
        sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
