"""Optional: local models that Freefall runs itself on an AMD NPU, with FastFlowLM. local.py talks to the server."""

import asyncio
import json
import os
import shutil
import socket
import subprocess
from pathlib import Path

DEFAULT = "qwen3vl-it:4b"
FLASH = "qwen3vl-flash:4b"  # Answers quick questions next to DEFAULT.
ROOM = 8192  # Tokens. The instructions for the desktop do not fit in less.
NO_CHAT = {"decision", "embeddings", "transcription", "realtime-transcription"}


def installed():
    """Chat model -> its context length."""
    if not (flm := shutil.which("flm")):
        return {}
    try:
        out = subprocess.run([flm, "list", "--json", "--filter", "installed"], capture_output=True, timeout=5, check=True)
        found = json.loads(out.stdout)["models"]
        return {m["model"]: m.get("default_context_length") or ROOM for m in found if not NO_CHAT & set(m.get("label") or [])}
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return {DEFAULT: ROOM}  # An older FastFlowLM, or the one of Windows, cannot tell.


class Server:
    """A private FastFlowLM process for this session, on this computer only."""

    def __init__(self, model):
        self.model = model
        self.process = None

    @property
    def running(self):
        return bool(self.process) and self.process.returncode is None

    async def start(self, http):
        import httpx  # Not in the bar's Python, which only reads installed().

        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        url = f"http://127.0.0.1:{port}/v1"
        runtime = Path(__file__).resolve().parents[1] / "xrt/usr"  # Only some installs carry their own.
        own = dict(XILINX_XRT=str(runtime), LD_LIBRARY_PATH=str(runtime / "lib")) if runtime.is_dir() else {}
        flash = self.model == FLASH
        self.process = await asyncio.create_subprocess_exec(
            shutil.which("flm") or "flm", "serve", self.model, "--host", "127.0.0.1", "--port", str(port),
            "--ctx-len", "1024" if flash else str(ROOM), "--img-pre-resize", "0",
            "--prefix-cache-mb", "256" if flash else "512", "--preemption", "1",
            env=dict(os.environ, **own), stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
        )
        for _ in range(200):
            if not self.running:
                break
            try:
                info = (await http.get(url + "/models", timeout=1)).json()
                if any(m["id"] == self.model and m.get("device") == "npu" for m in info["data"]):
                    return url
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.15)
        await self.stop()
        raise RuntimeError(f"{self.model} could not load on the NPU. Nothing was sent to a cloud model.")

    async def stop(self):
        if self.running:
            self.process.terminate()
            try:
                await asyncio.wait_for(self.process.wait(), 3)
            except TimeoutError:
                self.process.kill()
                await self.process.wait()
