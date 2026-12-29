"""Replay speech in real time into the installed listener and worker, without microphone or screen."""

from pathlib import Path
import asyncio, json, time, subprocess, sys
from array import array

HERE = Path(__file__).resolve().parent


def speech(question):
    wav = subprocess.check_output(
        ["espeak-ng", "-v", "en-us", "-s", "170", "--stdout", question]
    )
    pcm = subprocess.check_output(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-i",
            "-",
            "-ar",
            "16000",
            "-ac",
            "1",
            "-f",
            "s16le",
            "-",
        ],
        input=wav,
    )
    samples = array("h", pcm)
    n = next(i for i in reversed(range(len(samples))) if abs(samples[i]) > 160)
    return bytes(16000) + pcm[: 2 * n] + bytes(38400), 0.5 + n / 16000


async def main(brain):
    options = dict(stdin=-1, stdout=-1, cwd=HERE)
    proc = await asyncio.create_subprocess_exec(
        "../squashfs-root/python/bin/python3",
        "-I",
        "guide.py",
        *([] if brain == "codex" else ["--" + brain]),
        **options,
    )
    mic = await asyncio.create_subprocess_exec(
        "../.venv/bin/python",
        "listen.py",
        stderr=-3,
        **options,
    )

    async def recv(p):
        line = await asyncio.wait_for(p.stdout.readline(), 40)
        if not line:
            raise RuntimeError("worker exited")
        return json.loads(line)

    job = None
    try:
        for p in (mic, proc):
            msg = await recv(p)
            if not msg.get("ready"):
                raise RuntimeError(msg)
        print("ready", flush=True)
        history = []
        for index, q in enumerate(
            [
                "What is the capital of Denmark?",
                "What is seventeen times four?",
                "What color do blue and yellow paint make?",
            ]
        ):
            pcm, offset = speech(q)
            start = time.monotonic()

            def elapsed():
                return round((time.monotonic() - start - offset) * 1000)

            async def feed():
                for i in range(0, len(pcm), 1024):
                    await asyncio.sleep(
                        max(0, start + (i + 1024) / 32000 - time.monotonic())
                    )
                    mic.stdin.write(pcm[i : i + 1024])
                    await mic.stdin.drain()

            job = asyncio.create_task(feed())
            while True:
                ev = await recv(mic)
                if not ("text" in ev or "candidate" in ev and brain != "codex"):
                    continue
                final = "text" in ev
                question = ev["text" if final else "candidate"]
                print(elapsed(), ev, flush=True)
                proc.stdin.write(
                    (
                        json.dumps(
                            dict(
                                op="ask" if final else "candidate",
                                id=index,
                                mode="guide",
                                image=True,
                                question=question,
                                voice=True,
                                history=history,
                            )
                        )
                        + "\n"
                    ).encode()
                )
                await proc.stdin.drain()
                if final:
                    break

            previews = []
            while True:
                ev = await recv(proc)
                if ev.get("preview") or ev.get("answer"):
                    previews.append((elapsed(), ev.get("preview") or ev["answer"]))
                if ev.get("preview") or ev.get("done"):
                    print(elapsed(), ev, flush=True)

                if ev.get("done"):
                    if "error" in ev:
                        raise ValueError(ev)
                    first_word = ev["answer"].strip().split()[0].strip(".,!?:;")
                    stamp = next(
                        (
                            ms
                            for ms, text in previews
                            if text.strip().startswith(first_word)
                        ),
                        None,
                    )
                    print("First complete output word (ms):", stamp, flush=True)
                    history.extend([("user", question), ("assistant", ev["answer"])])
                    break
            await job
    finally:
        if job:
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)
        for p in (mic, proc):
            p.stdin.close()
        await asyncio.gather(mic.wait(), proc.wait())


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1].strip("-") if sys.argv[1:] else "local"))
