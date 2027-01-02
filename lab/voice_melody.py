"""How the cutting of a streamed answer changes Kokoro's melody, and what each piece costs. Plays no sound.

~/.local/opt/freefall/.venv/bin/python voice_melody.py
"""
import json, re, sys, time, wave
from pathlib import Path
import numpy as np

ROOT = Path.home() / ".local/opt/freefall"
OUT = Path(__file__).resolve().parent / "results"
OUT.mkdir(exist_ok=True)
sys.path.insert(0, str(ROOT / "gui"))
from speak import MODEL, RATE, SpeechStream, spoken, pieces
import onnxruntime as ort
from kokoro_onnx import Kokoro

ANSWERS = [
    "The capital of Denmark is Copenhagen, which is also its largest city.",
    "Your next meeting starts at half past three in the main office.",
    "The build failed because the test folder is missing a configuration file.",
    "You have about four gigabytes of free space left on this drive.",
    "The agent finished the website and opened it in your browser.",
    "I found three flights that leave before noon and cost less than two hundred dollars.",
    "Blue and yellow paint make green when you mix them together.",
    "The song you are hearing was written by a band from Manchester.",
]
SPEED, VOICE = 1.3, "am_michael"


def live(text):
    s = SpeechStream()
    for i in range(1, len(text) + 1):
        if i == len(text) or text[i] == " ":
            s.feed(text[: i + 1])
    s.feed(text, final=True)
    return list(s)


def pitch(x):
    """Semitone contour by autocorrelation, 40 ms frames every 10 ms. NaN where unvoiced."""
    n, hop, out = 960, 240, []
    lo, hi = RATE // 260, RATE // 65
    for i in range(0, len(x) - n - hi, hop):
        a = x[i : i + n]
        if np.sqrt((a**2).mean()) < 0.02:
            out.append(np.nan); continue
        b = np.array([np.dot(a, x[i + k : i + k + n]) / (np.linalg.norm(a) * np.linalg.norm(x[i + k : i + k + n]) + 1e-9) for k in range(lo, hi)])
        k = int(b.argmax())
        out.append(12 * np.log2(RATE / (k + lo) / 100) if b[k] > 0.6 else np.nan)
    return np.array(out)


def ending(x):
    """Semitones from the median of a stretch to its last 150 ms of voice: strongly negative is a final fall."""
    p = pitch(x)
    p = p[~np.isnan(p)]
    return float(np.median(p[-15:]) - np.median(p)) if len(p) > 30 else float("nan")


def upto(part, whole):
    """Where in the whole sentence the words of the first piece end: best match of their spectra (subsequence DTW)."""
    def spec(x):
        f = np.lib.stride_tricks.sliding_window_view(np.pad(x, 480), 960)[::240] * np.hanning(960)
        m = np.abs(np.fft.rfft(f))[:, 2:162].reshape(len(f), 32, 5).mean(2)
        m = np.log(m + 1e-2); m -= m.mean(1, keepdims=True)
        return m / (np.linalg.norm(m, axis=1, keepdims=True) + 1e-9)
    c = 1 - spec(part) @ spec(whole).T
    d = np.cumsum(c, 0)[:, :1] + 0  # It starts where the sentence starts.
    D = np.full(c.shape, np.inf); D[0] = np.cumsum(c[0]); D[:, 0] = d[:, 0]
    for i in range(1, len(c)):
        for j in range(1, c.shape[1]):
            D[i, j] = c[i, j] + min(D[i - 1, j - 1], D[i - 1, j], D[i, j - 1])
    steps = np.arange(c.shape[1]) + len(c)
    return int((D[-1] / steps).argmin()) * 240


def save(name, x):
    with wave.open(str(OUT / name), "wb") as w:
        w.setparams((1, 2, RATE, 0, "NONE", "")); w.writeframes((x.clip(-1, 1) * 32767).astype("<i2").tobytes())


def main():
    o = ort.SessionOptions(); o.intra_op_num_threads = 4
    k = Kokoro.from_session(ort.InferenceSession(MODEL / "kokoro-v1.0.onnx", o, providers=["CPUExecutionProvider"]), str(MODEL / "voices-v1.0.bin"))
    k.create("Ready.", voice=VOICE)

    def make(t):
        s = time.perf_counter(); x, _ = k.create(spoken(t), voice=VOICE, speed=SPEED, lang="en-us")
        return x, time.perf_counter() - s

    rows = []
    for n, text in enumerate(ANSWERS):
        cut = live(text)
        parts = [make(p) for p in cut]
        whole, t = min((make(text) for _ in range(3)), key=lambda r: r[1])
        first = min(make(cut[0])[1] for _ in range(3))
        inside = whole[: upto(parts[0][0], whole)]
        row = dict(text=text, pieces=cut, first_piece_ms=first * 1000, whole_ms=t * 1000, audio_s=len(whole) / RATE,
                   cut_audio_s=sum(len(p[0]) for p in parts) / RATE, end_cut=ending(parts[0][0]), end_whole=ending(inside),
                   piece_s=len(parts[0][0]) / RATE, same_words_inside_s=len(inside) / RATE)
        rows.append(row)
        print({a: (round(b, 2) if isinstance(b, float) else b) for a, b in row.items() if a != "text"}, flush=True)
        if n < 3:
            gap = np.zeros(int(RATE / SPEED * 0.015))
            save(f"{n+1}-now.wav", np.concatenate([y for p in parts for y in (p[0], gap)])); save(f"{n+1}-whole-sentence.wav", whole)
    (OUT / "tts.json").write_text(json.dumps(rows, indent=1))
    m = lambda key: float(np.nanmedian([r[key] for r in rows]))
    print({key: round(m(key), 2) for key in rows[0] if key not in ("text", "pieces")})
    print("stretched by", round(100 * (sum(r["cut_audio_s"] for r in rows) / sum(r["audio_s"] for r in rows) - 1)), "%")


main()
