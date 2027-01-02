"""Time one synthetic Guide request. Never opens a microphone or reads the desktop."""

import argparse
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PYTHON = HERE.parent / "squashfs-root/python/bin/python3"


def benchmark(brain):
    with tempfile.TemporaryDirectory() as tmp:
        # Only the synthetic renderer is on the worker's capture path.
        fake = Path(tmp) / "grim"
        fake.write_text(
            '#!/bin/sh\nexec "'
            + str(PYTHON)
            + '" -I "'
            + str(HERE / "synthetic_frame.py")
            + '" --image\n'
        )
        fake.chmod(0o700)
        env = dict(os.environ, PATH=tmp + os.pathsep + os.environ["PATH"])
        env.pop("WAYLAND_DISPLAY", None)
        env["WAYLAND_DISPLAY"] = "synthetic-freefall-only"
        cmd = [PYTHON, "-I", HERE / "guide.py"]
        if brain != "codex":
            cmd.append("--" + brain)
        with subprocess.Popen(
            cmd,
            cwd=HERE,
            env=env,
            text=True,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        ) as proc:

            def send(**fields):
                print(json.dumps(fields), file=proc.stdin, flush=True)

            status = next(ev for ev in map(json.loads, proc.stdout) if "spent" not in ev)
            if not status.get("ready"):
                raise RuntimeError(status)
            send(op="sample", output="fixture")
            time.sleep(0.25)
            t = time.monotonic()
            send(
                op="ask",
                id=1,
                output="fixture",
                question="Point to the square and tell me its color.",
                image=True,
            )
            seen = set()
            for line in proc.stdout:
                ev = json.loads(line)
                if ev.get("error"):
                    raise RuntimeError(ev["error"])
                for key in ["preview", "answer", "ink", "done"]:
                    if ev.get(key) and key not in seen:
                        print(
                            f"{time.monotonic() - t:.2f}s {key} {ev[key]}", flush=True
                        )
                        seen.add(key)
                if ev.get("done"):
                    break
            proc.stdin.close()
            if "answer" not in seen:
                raise RuntimeError("No answer")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    option = parser.add_mutually_exclusive_group(required=True)
    option.add_argument("--local", action="store_true")
    option.add_argument("--codex", action="store_true", help="Consumes Codex quota")
    option.add_argument("--claude", action="store_true", help="Consumes Claude quota")
    args = parser.parse_args()
    benchmark(next(k for k, on in vars(args).items() if on))
