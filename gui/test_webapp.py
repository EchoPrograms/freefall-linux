"""The bar's menu entry for the web app, against a pretend phone service. Needs a display: run it with ../lab/enter.sh."""

import json
import socket
import tempfile
import threading
import time
from pathlib import Path

from webapp import GLib, Gtk, WebApp, ask, told

path = Path(tempfile.mkdtemp()) / "ctl.sock"
state = dict(on=False, running=False, port=47616, url="", browsers=0, error="")
orders, errors = [], []


def serve(server):
    while True:
        link, _ = server.accept()
        with link, link.makefile("rb") as pipe:
            order = json.loads(pipe.readline().removeprefix(b"web "))
            if order:
                orders.append(order)
            reply = dict(state)
            if order.get("port") == 5000:
                reply["error"] = "Port 5000 is in use by another program."
            else:
                state.update(order)
                state["running"] = state["on"]
                state["url"] = f"https://laptop:{state['port']}" if state["on"] else ""
                reply = dict(state)
            link.sendall(json.dumps(reply).encode() + b"\n")


def until(condition):
    end = time.monotonic() + 5
    while not condition():
        assert time.monotonic() < end, "timed out"
        GLib.MainContext.default().iteration(False)
        time.sleep(0.005)


assert ask(path)["down"] and "not running" in ask(path)["error"]
server = socket.socket(socket.AF_UNIX)
server.bind(str(path))
server.listen()
threading.Thread(target=serve, args=(server,), daemon=True).start()
app = WebApp(path, errors.append)


menus = []  # Kept, or their entries lose their labels.


def opened():
    menu = Gtk.Menu()
    menus.append(menu)
    top = app.item()
    menu.append(top)
    labels = lambda: [i.get_label() for i in top.get_submenu().get_children()]
    until(lambda: "Looking…" not in labels())
    return top, {i.get_label(): i for i in top.get_submenu().get_children()}


top, entries = opened()
assert top.get_label() == "Web app · stopped" and list(entries) == ["Stopped", "Start", "Change the port…"]
entries["Start"].activate()
until(lambda: state["running"])
top, entries = opened()
assert top.get_label() == "Web app · running" and "Open here" in entries and "Running on port 47616" in entries
assert told(state | dict(browsers=2)) == "Running on port 47616 · 2 browsers"

dialog = app.choose(47616)
number = next(w for w in dialog.get_content_area().get_children() if isinstance(w, Gtk.SpinButton))
wrong = [w for w in dialog.get_content_area().get_children() if isinstance(w, Gtk.Label)][-1]
number.set_value(5000)
dialog.response(Gtk.ResponseType.OK)
until(lambda: "in use" in wrong.get_text())
gone = []
dialog.connect("destroy", gone.append)
number.set_value(47700)
dialog.response(Gtk.ResponseType.OK)
until(lambda: gone)
assert state["port"] == 47700 and orders == [dict(on=True), dict(port=5000), dict(port=47700)] and not errors
opened()[1]["Stop"].activate()
until(lambda: not state["running"])
print("ok")
