"""The web app in the bar's menu: whether it runs, start, stop, and its port. phone.py does the work."""

import json
import socket
import subprocess as sp
import threading
from contextlib import suppress

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk

SERVICE = "freefall-phone.service"
DEFAULT = 47616


def ask(path, **order):
    """The state after the order. path: the service's socket."""
    try:
        with socket.socket(socket.AF_UNIX) as link:
            link.settimeout(70)  # A first certificate from Tailscale takes a while.
            link.connect(str(path))
            link.sendall(b"web " + json.dumps(order).encode() + b"\n")
            reply = json.loads(link.makefile("rb").read())
        if not isinstance(reply, dict) or "running" not in reply:
            raise ValueError
        return reply
    except OSError:
        error = "The phone service is not running."
    except ValueError:
        error = "The phone service is from an older Freefall. Restart it."
    return dict(on=False, running=False, port=DEFAULT, url="", browsers=0, error=error, down=True)


def told(status):
    """One line for the menu."""
    if status["running"]:
        count = status["browsers"]
        return f"Running on port {status['port']}" + (f" · {count} browser{'s' * (count != 1)}" if count else "")
    return "Not running" if status["on"] else "Stopped"


class WebApp:
    def __init__(self, path, report):
        self.path, self.report = path, report

    def order(self, done, **order):
        """Off the main loop; done gets the state on it."""
        def work():
            status = ask(self.path, **order)
            if status.get("down") and order.get("on"):  # Starting it means the service as well.
                with suppress(OSError, sp.SubprocessError):
                    sp.run(["systemctl", "--user", "start", SERVICE], timeout=10, capture_output=True)
                    for _ in range(20):
                        if not (status := ask(self.path, **order)).get("down"):
                            break
                        threading.Event().wait(0.25)
            GLib.idle_add(lambda: done(status) and False)

        threading.Thread(target=work, daemon=True).start()

    def change(self, **order):
        self.order(lambda status: status["error"] and self.report(status["error"]), **order)

    def item(self):
        """The entry with its submenu, which fills in when the service answers."""
        top, menu = Gtk.MenuItem(label="Web app"), Gtk.Menu()
        top.set_submenu(menu)
        line = Gtk.MenuItem(label="Looking…", sensitive=False)
        menu.append(line)

        def fill(status):
            if not menu.get_attach_widget():  # Closed and thrown away meanwhile.
                return
            top.set_label(f"Web app · {'running' if status['running'] else 'not running' if status['on'] else 'stopped'}")
            line.set_label(told(status))
            entries = [(status["error"], None)] if status["error"] else []
            if status["running"]:
                entries += [("Open here", lambda: Gtk.show_uri_on_window(None, status["url"], Gdk.CURRENT_TIME)),
                            ("Copy the address", lambda: self.copy(status["url"]))]
            on = status["on"]
            entries += [("Stop" if on else "Start", lambda: self.change(on=not on)),
                        ("Change the port…", lambda: self.choose(status["port"]))]
            for label, action in entries:
                entry = Gtk.MenuItem(label=label, sensitive=action is not None)
                if action:
                    entry.connect("activate", lambda _, action=action: action())
                menu.append(entry)
            menu.show_all()
            menu.reposition()

        self.order(fill)
        return top

    @staticmethod
    def copy(text):
        board = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        board.set_text(text, -1)
        board.store()

    def choose(self, port):
        dialog = Gtk.Dialog(title="Freefall web app", resizable=False)
        dialog.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Change port", Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.OK)
        number = Gtk.SpinButton.new_with_range(1024, 65535, 1)
        number.set_value(port)
        number.set_activates_default(True)
        label = Gtk.Label(label="_Port, from 1024 to 65535", use_underline=True, mnemonic_widget=number, xalign=0)
        wrong = Gtk.Label(xalign=0, wrap=True, max_width_chars=40)
        box = dialog.get_content_area()
        box.set_spacing(8)
        box.set_border_width(12)
        for w in (label, number, wrong):
            box.add(w)

        def done(status):
            if status["error"]:
                wrong.set_text(status["error"])
                dialog.set_response_sensitive(Gtk.ResponseType.OK, True)
            else:
                dialog.destroy()

        def respond(_, response):
            if response != Gtk.ResponseType.OK:
                dialog.destroy()
                return
            number.update()
            dialog.set_response_sensitive(Gtk.ResponseType.OK, False)
            self.order(done, port=number.get_value_as_int())

        dialog.connect("response", respond)
        dialog.show_all()
        return dialog
