"""End of speech to first sound, through the installed listener, worker and voice. No microphone, screen or speaker.
Uses a little Codex quota. Run: ~/.local/opt/freefall/squashfs-root/python/bin/python3 -I voice_e2e.py [--claude]"""
import asyncio, json, re, sys, time
from pathlib import Path
ROOT = Path.home() / ".local/opt/freefall"
sys.path.insert(0, str(ROOT / "gui"))
from voice_bench import speech
from speak import SpeechStream
QUESTIONS = ["Why is the sky blue?", "How many people live in Denmark?", "Explain what a compiler does.",
             "Why do cats purr?", "What is the difference between weather and climate?", "How does a microwave heat food?"]


def cuts(stamps, sentence):
    """When the first piece is complete in the stream: now, or at the end of the first sentence."""
    for at, text, final in stamps:
        if sentence:
            m = re.search(r"[.!?…](?=\s)", text)
            if m or final:
                return at, text[: m.end()] if m else text
        else:
            s = SpeechStream(); s.feed(text, final=final)
            if s.prefix:
                return at, s.prefix


async def main():
    o = dict(stdin=-1, stdout=-1, stderr=-3, cwd=ROOT / "gui")
    py = str(ROOT / ".venv/bin/python")
    mic = await asyncio.create_subprocess_exec(py, "listen.py", **o)
    brain = await asyncio.create_subprocess_exec(str(ROOT / "squashfs-root/python/bin/python3"), "-I", "guide.py", *sys.argv[1:], **o)
    mouth = await asyncio.create_subprocess_exec(py, "speak.py", **o)
    recv = lambda p: asyncio.wait_for(p.stdout.readline(), 40)

    async def say(text):
        t = time.monotonic()
        mouth.stdin.write(json.dumps(["am_michael", text, 1.3]).encode() + b"\n")
        n = int.from_bytes(await mouth.stdout.readexactly(4), "little")
        await mouth.stdout.readexactly(n)
        return (time.monotonic() - t) * 1000

    try:
        while not json.loads(await recv(mic)).get("ready"): pass
        while not json.loads(await recv(brain)).get("ready"): pass
        await say("Ready.")
        rows = []
        for n, q in enumerate(QUESTIONS):
            pcm, offset = speech(q)
            start = time.monotonic()
            now = lambda: (time.monotonic() - start - offset) * 1000

            async def feed():
                for i in range(0, len(pcm), 1024):
                    await asyncio.sleep(max(0, start + (i + 1024) / 32000 - time.monotonic()))
                    mic.stdin.write(pcm[i : i + 1024])
            job = asyncio.create_task(feed())
            while True:
                ev = json.loads(await recv(mic))
                if words := ev.get("text") or ev.get("candidate"):  # Claude may draft in the pause, as in the bar.
                    brain.stdin.write(json.dumps(dict(op="ask" if "text" in ev else "candidate", id=n, mode="guide", image=False,
                                                      question=words, voice=True, history=[])).encode() + b"\n")
                if "text" in ev: break
            heard = now()
            stamps = []
            while True:
                ev = json.loads(await recv(brain))
                if ev.get("error"): raise RuntimeError(ev)
                if ev.get("id") == n and ev.get("written"): stamps.append((now(), ev["written"], bool(ev.get("done"))))
                if ev.get("done"): break
            await job
            a, piece = cuts(stamps, False); b, sentence = cuts(stamps, True)
            x, y = await say(piece), await say(sentence)
            row = dict(heard=heard, first_token=stamps[0][0], piece_ready=a, sentence_ready=b, done=stamps[-1][0], synth_piece=x, synth_sentence=y,
                       sound_now=a + x, sound_sentence=b + y)
            rows.append(row)
            print({k: round(v) for k, v in row.items()}, "|", piece, "|", sentence, flush=True)
        mid = {k: round(sorted(r[k] for r in rows)[len(rows) // 2 - 1] / 2 + sorted(r[k] for r in rows)[len(rows) // 2] / 2) for k in rows[0]}
        print("median", mid)
    finally:
        for p in (mic, brain, mouth): p.stdin.close()
        await asyncio.gather(*(p.wait() for p in (mic, brain, mouth)))

asyncio.run(main())
