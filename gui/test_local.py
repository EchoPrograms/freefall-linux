"""Local models against pretend servers that differ the way real ones do. No model, NPU or network."""

import asyncio
import json
import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import local_models
import npu
from freefall.config import load_config
from freefall.types import Message
from local import Local

tmp = Path(tempfile.mkdtemp())
local_models.ADDRESS = tmp / "endpoint"
os.environ["PATH"] = str(tmp)  # No flm yet.
state = dict(models=["tiny:1b", "nomic-embed-text", "org/Seer-7B.gguf"], sees=True, strict=False, text=["Hel", "lo"], status=200)
bodies = []


class Server(BaseHTTPRequestHandler):
    def reply(self, status, body):
        self.send_response(status)
        self.end_headers()
        self.wfile.write(body if isinstance(body, bytes) else json.dumps(body).encode())

    def do_GET(self):
        ok = self.path == "/v1/models"
        self.reply(state["status"] if ok else 404, dict(data=[m if isinstance(m, dict) else dict(id=m) for m in state["models"]]))

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        bodies.append(body)
        if "image_url" in json.dumps(body["messages"]) and not state["sees"]:
            self.reply(500, dict(error=dict(message="image input is not supported")))
        elif "chat_template_kwargs" in body and state["strict"]:
            self.reply(400, dict(error="unknown field"))
        elif not body["stream"]:
            self.reply(200, dict(choices=[]))
        else:
            self.reply(200, "".join(f"data: {json.dumps(dict(choices=[dict(delta=dict(content=t))]))}\n\n" for t in state["text"]).encode() + b"data: [DONE]\n\n")

    def log_message(self, *_):
        pass


def wrong(fn, *args):
    try:
        fn(*args)
    except ValueError as exc:
        return str(exc)
    raise AssertionError(args)


# What people type.
for text, url in {
    "localhost:11434": "http://localhost:11434/v1", " http://127.0.0.1:1234/v1/ ": "http://127.0.0.1:1234/v1",
    "http://192.168.1.5:8000/v1/chat/completions": "http://192.168.1.5:8000/v1", "http://[::1]:8080": "http://[::1]:8080/v1",
    "https://models.example.com/api/v1/models": "https://models.example.com/api/v1", "http://desk.tail1234.ts.net:8080": "http://desk.tail1234.ts.net:8080/v1",
    "http://100.101.102.103:8080": "http://100.101.102.103:8080/v1",
}.items():
    assert local_models.address(text) == url, text
for text in ("", "ftp://x", "http://a b", "http://me:pw@localhost", "http://localhost:99999", "http://8.8.8.8/v1", "http://models.example.com"):
    wrong(local_models.address, text)

server = ThreadingHTTPServer(("127.0.0.1", 0), Server)
threading.Thread(target=server.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{server.server_port}/v1"
assert local_models.served(url) == ["tiny:1b", "org/Seer-7B.gguf"]
state["status"] = 401
assert "key" in wrong(local_models.served, url)
state.update(status=200, models=[])
assert "no chat model" in wrong(local_models.served, url)
state["models"] = ["tiny:1b", "org/Seer-7B.gguf"]
assert "not an OpenAI" in wrong(local_models.served, url.replace("/v1", "/v2"))
assert "Nothing answers" in wrong(local_models.served, "http://127.0.0.1:9/v1")

assert local_models.find() == [] and local_models.chosen() == "" and not local_models.usable("local:tiny:1b")
local_models.save(url)
assert local_models.find() == ["local:tiny:1b", "local:org/Seer-7B.gguf"] and local_models.chosen() == "local:tiny:1b"
assert local_models.usable("local:gone") and not local_models.usable("flm:x") and not local_models.is_local("codex")
assert local_models.label("local:org/Seer-7B.gguf") == "Seer-7B" and local_models.label("flm:a:4b") == "a:4b · NPU"


async def ask(model, pictures=0):
    try:
        await model.warm()
        frame = SimpleNamespace(data_url=lambda: "data:x")
        return "".join([t async for t in model.stream([Message("system", "S"), Message("user", "Hi")], [frame] * pictures, custom=True)])
    finally:
        await model.close()


async def main():
    bodies.clear()
    model = Local("local:tiny:1b")
    assert await ask(model, 1) == "Hello" and not model.blind and model.quick() is model
    assert len(bodies) == 2 and bodies[1]["messages"][0]["content"] == "S" and bodies[1]["messages"][1]["content"][0]["type"] == "image_url"
    # It takes no pictures, and no field it does not know.
    state.update(sees=False, strict=True)
    model = Local("local:tiny:1b")
    assert await ask(model, 1) == "Hello" and model.blind and "chat_template_kwargs" not in bodies[-1]
    assert [c["type"] for c in bodies[-1]["messages"][1]["content"]] == ["text"]
    state.update(sees=True, strict=False)
    for text, heard in ((["<thi", "nk>a <b", "</th", "ink>\n\n", "Yes", " <b>"], "Yes <b>"), ([" ", "<", "3 you"], "<3 you"), (["<"], "<"), (["<think>lost"], "")):
        state["text"] = text
        assert await ask(Local("local:tiny:1b")) == heard, text
    # Desktop tasks go to the same server, with the same care.
    state["text"] = ["<think>click 1 1</think>", 'say "Hi"']
    model = Local("local:org/Seer-7B.gguf")
    await model.warm()
    cfg = load_config()
    cfg.base_urls["openai-compatible"], cfg.key_envs["openai-compatible"] = model.url, []
    assert "".join([t async for t in model.planner(cfg).stream([Message("user", "Hi")])]) == 'say "Hi"'
    assert bodies[-1]["model"] == "org/Seer-7B.gguf" and bodies[-1]["chat_template_kwargs"] == {"enable_thinking": False}
    await model.close()
    assert Local("local:Qwen2.5-VL-7B").space == "pixels" and Local("flm:qwen3vl-it:4b").space == "norm1000"
    for key, saved, words in (("local:gone", url, "no longer"), ("local:x", "http://127.0.0.1:9/v1", "does not answer"), ("local:x", "", "No local model server")):
        local_models.save(saved)
        try:
            raise AssertionError(await ask(Local(key)))
        except RuntimeError as exc:
            assert words in str(exc), exc


asyncio.run(asyncio.wait_for(main(), 30))

# FastFlowLM: what it has for chat on the desktop. One that cannot tell has the model from before.
flm = tmp / "flm"
have = [dict(model="d3:lite", label=["decision"], default_context_length=32768), dict(model="a:1b", default_context_length=16384),
        dict(model=npu.FLASH, label=["vision"], default_context_length=1024), dict(model=npu.DEFAULT, label=["vision"], default_context_length=32768)]
flm.write_text(f"#!/bin/sh\necho '{json.dumps(dict(models=have))}'\n")
flm.chmod(0o755)
assert local_models.find() == ["flm:" + npu.DEFAULT, "flm:a:1b"] and npu.FLASH in npu.installed()
flm.write_text("#!/bin/sh\nexit 1\n")
assert npu.installed() == {npu.DEFAULT: npu.ROOM}
os.environ["FREEFALL_LOCAL_MODEL"] = "a:1b"
assert local_models.chosen() == "flm:a:1b"
print("ok")
