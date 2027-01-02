"""Local models in the bar: the address, the menu and the worker, against a pretend server. Needs a display: run it with ../lab/enter.sh."""

import io
import json
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import app
from app import GLib, Gtk

tmp = Path(tempfile.mkdtemp())
started, names = [], ["tiny:1b", "org/Seer-7B.gguf"]


class Process:
    def __init__(self, cmd):
        self.cmd, self.stdin, self.stdout, self.pid = cmd, io.BytesIO(), [], 0

    def poll(self):
        return None

    def wait(self):
        threading.Event().wait()


def launch(cmd, log=None, **how):
    if str(cmd[2:3]).find("guide.py") > 0:
        started.append((cmd[3:], how["env"].get("FREEFALL_LOCAL_MODEL")))
    return Process(cmd)


class Server(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(dict(data=[dict(id=n) for n in names])).encode())

    def log_message(self, *_):
        pass


server = HTTPServer(("127.0.0.1", 0), Server)
threading.Thread(target=server.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{server.server_port}"
app.STATE, app.PREFERENCE, app.VOICE_PREFERENCE, app.FAST, app.TUCKED = tmp, tmp / "model", tmp / "voice", tmp / "fast", tmp / "tucked"
app.local_models.ADDRESS = tmp / "endpoint"
app.launch, app.stop = launch, lambda p: None
app.installed = lambda: []
app.npu.installed = lambda: {}


def until(condition):
    end = time.monotonic() + 8
    while not condition():
        assert time.monotonic() < end, "timed out"
        GLib.MainContext.default().iteration(False)
        time.sleep(0.005)


g = app.init()
said = []
g.say = g.announce = said.append
assert g.model.get_label() == "No model" and not started
# A wrong address says why and stays open. The right one starts the first model.
d = g.ask_address()
entry = next(w for w in d.get_content_area().get_children() if isinstance(w, Gtk.Entry))
wrong = [w for w in d.get_content_area().get_children() if isinstance(w, Gtk.Label)][-1]
entry.set_text("http://127.0.0.1:9")
d.response(Gtk.ResponseType.OK)
until(lambda: "Nothing answers" in wrong.get_text())
assert not app.local_models.ADDRESS.exists()
gone = []
d.connect("destroy", gone.append)
entry.set_text(url)
d.response(Gtk.ResponseType.OK)
until(lambda: gone)
assert app.local_models.endpoint() == url + "/v1" and "Found 2 local models" in said[-1]
assert g.brain == "local:tiny:1b" and g.model.get_label() == "tiny:1b ▾" and started == [(["--local"], "local:tiny:1b")]
# The menu offers them, and a choice starts a new worker with it.
menu = Gtk.Menu()
g.fill_models(menu, "guide")
entries = {i.get_label(): i for i in menu.get_children()}
assert [k for k in entries if k] == ["tiny:1b", "Seer-7B", "Local model address…"] and entries["tiny:1b"].get_active()
entries["Seer-7B"].activate()
until(lambda: g.brain == "local:org/Seer-7B.gguf")
g.ensure_worker()
assert app.PREFERENCE.read_text().strip() == g.brain == started[-1][1]
assert [m["label"] for m in g.model_options()["guide"]] == ["tiny:1b", "Seer-7B"]
# With its server down or the model gone, the chosen one stays: nothing goes to another model by itself.
app.installed = lambda: ["codex"]
names[:] = ["other"]
g.find_models()
until(lambda: "local:other" in g.brains)
assert g.brains == ["local:other", "local:org/Seer-7B.gguf"] and g.next_model == "local:org/Seer-7B.gguf"
server.shutdown()
server.server_close()
fresh = app.init()
assert fresh.brain == "local:org/Seer-7B.gguf" and "codex" in fresh.brains and started[-1][1] == fresh.brain
# Without an address there is nothing left of it.
d = fresh.ask_address()
next(w for w in d.get_content_area().get_children() if isinstance(w, Gtk.Entry)).set_text("")
d.response(Gtk.ResponseType.OK)
until(lambda: fresh.next_model == "codex")
assert fresh.brains == ["codex"] and not app.local_models.endpoint()
print("ok")
