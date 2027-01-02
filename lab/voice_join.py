"""What is heard at the cut: pause, pitch step and the next words' start, against the same place in a whole sentence.
Run: ~/.local/opt/freefall/.venv/bin/python voice_join.py"""
from pathlib import Path
src = (Path(__file__).parent / "voice_melody.py").read_text().replace("Path(__file__)", "Path(%r)" % str(Path(__file__).resolve()))
exec(src[: src.rindex("\nmain()")])
k = Kokoro.from_session(ort.InferenceSession(MODEL / "kokoro-v1.0.onnx", providers=["CPUExecutionProvider"]), str(MODEL / "voices-v1.0.bin"))


def join(x, at):
    """(longest quiet stretch in ms, pitch step in semitones) within 0.35 s around the join."""
    a, b = x[max(0, at - 8400): at], x[at : at + 8400]
    near = np.concatenate([a[-4800:], b[:4800]]); e = np.sqrt((near[: len(near) // 240 * 240].reshape(-1, 240) ** 2).mean(1))
    best = n = 0
    for q in e < 0.01: n = n + 1 if q else 0; best = max(best, n)
    p, r = pitch(x[max(0, at - 9600): at + 1200]), pitch(x[at : at + 10800])
    p, r = p[~np.isnan(p)][-10:], r[~np.isnan(r)][:10]
    return best * 10, float(np.median(r) - np.median(p)) if len(p) > 4 and len(r) > 4 else float("nan")


rows = []
for voice in ("am_michael", "af_heart"):
    for text in ANSWERS:
        make = lambda t: k.create(spoken(t), voice=voice, speed=SPEED, lang="en-us")[0]
        parts, whole = [make(p) for p in live(text)], make(text)
        cut = np.concatenate([parts[0], np.zeros(int(RATE / SPEED * 0.015)), *parts[1:]])
        rows.append((*join(cut, len(parts[0])), *join(whole, upto(parts[0], whole)), len(parts[0]) / upto(parts[0], whole)))
r = np.array(rows)
print("sentences x voices", len(r))
for i, n in enumerate(["quiet ms, cut", "pitch step up, cut", "quiet ms, whole", "pitch step up, whole", "length of first words, cut / whole"]): print(f"{n:36} median {np.nanmedian(r[:, i]):.2f}")
print("longer before the cut in", int((r[:, 4] > 1.03).sum()), "| bigger pause in", int((r[:, 0] > r[:, 2] + 20).sum()), "| bigger pitch step up in", int((r[:, 1] > r[:, 3] + 1).sum()), "of", len(r))
