"""Freefall's voice: Kokoro, on the CPU, warm for as long as the bar is open.

Reads JSON lines [voice, text, speed] (speed defaults to 1.0). Answers each with pieces of 24 kHz mono s16le samples, each
after its length in 4 bytes, and a length of 0 at the end. The melody is planned for the whole text, then its sound is made
piece by piece, so the first is heard after about a quarter of a second.
"""

import json
import os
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
LONGEST = 15  # Words without punctuation. Then it is cut before one of the words below, or anywhere.
JOINS = re.compile(r"\s+(?=(?:and|or|but|because|which|who|that|when|while|where|if|so|than|into|from|with|for)\b)", re.I)
FRAME, AROUND, FADE = 600, 10, 300  # Samples in a frame of the model. Frames of context beside a piece. Samples of overlap.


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
            # Never in the middle of a phrase: the voice would read a fragment like a whole sentence.
            for i, gap in enumerate(re.finditer(r"(?<=\S)\s+", rest), 1):
                head = rest[:gap.start()].strip()
                if (head.endswith((".", "!", "?", "…")) or "\n" in gap[0]
                        or (i >= 3 and head.endswith((",", ";", ":")))):
                    cut = gap.start()
                    break
                if i == LONGEST:
                    places = [m.start() for m in JOINS.finditer(rest, 0, gap.start()) if len(rest[:m.start()].split()) >= 5]
                    cut = places[-1] if places else gap.start()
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


def parts(pipe):
    """The samples of one answer, piece by piece. Read all of them, or the next answer starts in the middle of this one."""
    while True:
        size = pipe.read(4)
        if len(size) < 4:
            raise EOFError("The voice stopped")
        if not (size := int.from_bytes(size, "little")):
            return
        yield pipe.read(size)


def split():
    """Kokoro in two: what plans the melody, and what makes the sound. Made once from the downloaded model."""
    files = MODEL / "plan.onnx", MODEL / "sound.onnx"
    if all(f.exists() for f in files):
        return files
    import onnx

    model = onnx.load(MODEL / "kokoro-v1.0.onnx")
    between = ["/encoder/MatMul_1_output_0", "/encoder/Reshape_output_0", "/encoder/Reshape_1_output_0"]  # Sounds, pitch, loudness.
    known = {v.name for v in model.graph.value_info}
    for name, shape in zip(between, ([1, 512, "frames"], [1, "twice"], [1, "twice"])):
        if name not in known:
            model.graph.value_info.append(onnx.helper.make_tensor_value_info(name, onnx.TensorProto.FLOAT, shape))
    extract = onnx.utils.Extractor(model).extract_model
    for file, half in zip(files, (extract(["tokens", "style", "speed"], between), extract([*between, "style"], ["audio"]))):
        new = file.with_suffix(f".{os.getpid()}")
        onnx.save(half, new)
        new.replace(file)
    return files


class Voice:
    def __init__(self):
        import onnxruntime as ort
        from kokoro_onnx import Kokoro

        options = ort.SessionOptions()
        options.intra_op_num_threads = 4
        self.plan, self.sound = (ort.InferenceSession(f, options, providers=["CPUExecutionProvider"]) for f in split())
        self.kokoro = Kokoro.from_session(self.plan, str(MODEL / "voices-v1.0.bin"))
        self.names = [i.name for i in self.sound.get_inputs()]

    def say(self, text, voice, speed):
        """The sound of a text in pieces. What belongs together has one melody."""
        import numpy as np
        from kokoro_onnx.trim import trim

        styles, _, batches = self.kokoro._prepare(text, voice, speed, "en-gb" if voice[0] == "b" else "en-us", False, 0.25, 0.1)
        for phonemes, pause in batches:
            tokens = self.kokoro._tokenize(phonemes)
            style = np.asarray(self.kokoro._style_for(styles, len(tokens)), np.float32).reshape(1, 256)
            planned = self.plan.run(None, dict(tokens=[[0, *tokens, 0]], style=style, speed=np.array([speed], np.float32)))
            frames = planned[0].shape[2]
            at, size, tail, loudest = 0, 40, None, 0  # In samples, in frames.
            while at < frames * FRAME:
                stop = at // FRAME + size
                last = stop + max(2 * AROUND, size // 2) >= frames  # No short rest: it would sound different.
                a, b = max(0, at // FRAME - AROUND), frames if last else stop + AROUND
                window = (planned[0][:, :, a:b], planned[1][:, 2 * a:2 * b], planned[2][:, 2 * a:2 * b], style)
                x = self.sound.run(None, dict(zip(self.names, window)))[0].ravel()
                end = frames * FRAME
                if not last:  # Join where it is quietest.
                    from_ = (stop - AROUND) * FRAME
                    near = x[from_ - a * FRAME:][: (AROUND + AROUND // 2) * FRAME].reshape(-1, FADE)
                    end = from_ + int((near**2).mean(1).argmin()) * FADE
                x = x[at - a * FRAME : end - a * FRAME + (0 if last else FADE)].copy()
                if tail is not None:
                    up = np.linspace(0, 1, FADE, dtype=np.float32)
                    x[:FADE] = x[:FADE] * up + tail * (1 - up)
                if not last:
                    x, tail = x[:-FADE], x[-FADE:]
                loudest = max(loudest, float(np.abs(x).max()) / 3)
                _, (head, foot) = trim(x, ref=loudest)  # The model adds silence at both ends.
                yield x[head if at == 0 else 0 : foot if last else None]
                at, size = end, min(160, 2 * size)  # It is made faster than it plays, so the next piece can be longer.
            if pause:
                yield np.zeros(int(RATE * pause), np.float32)


def main():
    import numpy as np

    mouth = Voice()
    for _ in mouth.say("Ready when you are, whenever that may be.", "af_heart", 1.0):  # The first run is slow.
        pass
    out = sys.stdout.buffer

    def send(samples):
        pcm = (samples.clip(-1, 1) * 32767).astype("<i2").tobytes()
        if pcm:
            out.write(len(pcm).to_bytes(4, "little") + pcm)
            out.flush()

    for line in sys.stdin.buffer:
        voice, text, *options = json.loads(line)
        speed = options[0] if options else 1.0
        try:
            for samples in mouth.say(spoken(text), voice, speed):
                send(samples)
            # The silence at the end was trimmed, so put the pause between sentences back.
            send(np.zeros(int(RATE / speed * (0.22 if text[-1] in ".!?…" else 0.08 if text[-1] in ",;:" else 0.015))))
        except BrokenPipeError:
            raise
        except Exception as exc:  # One unreadable piece must not end the voice.
            print(repr(exc), file=sys.stderr, flush=True)
        out.write(bytes(4))
        out.flush()


if __name__ == "__main__":
    main()
