"""Plugins in the bar: the menu, consent and settings dialogs, their buttons and their theme. plugins.py does the work.

Everything a plugin says here is untrusted: plain text only, never markup or mnemonics.
"""

import subprocess as sp

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk

import plugins

STYLE = Gtk.CssProvider()


def paint(path):
    """The bar's style sheet, in the colours of the theme when a plugin has one."""
    plain = path.read_text()
    try:
        themed = plugins.themed(plain)
        if themed != plain:
            STYLE.load_from_data(themed.encode())
            return
    except Exception as exc:  # A theme must never keep the bar from its colours.
        print(f"theme: {exc}")
    STYLE.load_from_path(str(path))


def words(text, cls=None):
    w = Gtk.Label(xalign=0, wrap=True, max_width_chars=60)
    w.set_text(text)
    if cls:
        w.get_style_context().add_class(cls)
    return w


def dialog(title, action):
    d = Gtk.Dialog(title=title, resizable=False)
    d.add_buttons("Cancel", Gtk.ResponseType.CANCEL, action, Gtk.ResponseType.OK)
    box = d.get_content_area()
    box.set_spacing(8)
    box.set_border_width(12)
    box.add(words(title))  # Hyprland draws no title bar.
    return d, box


def scrolled(child):
    s = Gtk.ScrolledWindow(propagate_natural_height=True, propagate_natural_width=True, max_content_height=480)
    s.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    s.add(child)
    return s


def missing(p):
    """Whether it cannot work before the user filled something in."""
    m = p.manifest
    used = {f["url"][1:].split("}")[0] for f in m["fetch"].values() if f["url"].startswith("{")}
    return any(not p.settings[k] for k in used) or any(not plugins.has_secret(p.id, k) for k in m["secrets"])


class Plugins:
    def __init__(self, request, announce, report, launch, changed):
        self.request, self.announce, self.report, self.launch, self.changed = request, announce, report, launch, changed

    def item(self):
        top, menu = Gtk.MenuItem(label="Plugins"), Gtk.Menu()
        top.set_submenu(menu)
        found = plugins.all_plugins()
        for p in found.values():
            entry, sub = Gtk.MenuItem(label=p.name), Gtk.Menu()
            entry.set_submenu(sub)
            menu.append(entry)
            about = Gtk.MenuItem(label=p.problem or p.manifest.get("about", ""), sensitive=False)
            about.get_child().set_line_wrap(True)
            about.get_child().set_max_width_chars(45)
            sub.append(about)
            entries = []
            if p.on and not p.problem:
                entries = [(b["label"], lambda p=p, c=b["command"]: self.press(p.id, c)) for b in p.manifest["buttons"]]
            if p.on:
                entries.append(("Turn off", lambda p=p: self.turn_off(p.id)))
            elif p.manifest:
                entries.append(("Turn on…", lambda p=p: self.turn_on(p)))
            if p.manifest.get("settings") or p.manifest.get("secrets"):
                entries.append(("Settings…", lambda p=p: self.settings(p.id)))
            for label, action in entries:
                choice = Gtk.MenuItem(label=label)
                choice.connect("activate", lambda _, action=action: action())
                sub.append(choice)
        if not found:
            menu.append(Gtk.MenuItem(label="No plugins", sensitive=False))
        return top

    def fill(self, box):
        """The buttons of the plugins that are on."""
        for child in box.get_children():
            child.destroy()
        for p in plugins.active():
            for b in p.manifest["buttons"]:
                button = Gtk.Button(label=b["label"])
                button.get_style_context().add_class("voice")  # The look of the other buttons in the panel.
                button.set_tooltip_text(p.name)
                button.set_can_focus(False)
                button.connect("clicked", lambda w, id=p.id, c=b["command"]: self.press(id, c, w))
                box.add(button)
                box.get_children()[-1].set_can_focus(False)
        box.show_all()
        box.set_visible(bool(box.get_children()))

    def press(self, id, command, button=None):
        if button:
            button.set_sensitive(False)

        def done(r):
            if button:
                button.set_sensitive(True)
            if not r.get("ok"):
                self.report(r.get("error") or "That did not work.")
                return
            text, page = str(r.get("text") or "").strip(), r.get("page")
            if page:
                self.launch(["xdg-open", page], stdout=sp.DEVNULL)
                text = text.split("\n")[0]
            if text:
                self.announce(text)

        self.request({"op": "plugin", "plugin": id, "command": command, "text": ""}, done)

    def turn_off(self, id):
        try:
            plugins.set_on(id, False)
        except (OSError, ValueError) as exc:
            self.report(str(exc))
        self.changed()

    def turn_on(self, p):
        """p: as it was shown, so that what is agreed to is what runs."""
        if p.bundled:
            self.agreed(p)
            return None
        d, box = dialog(f"Turn on {p.name}?", "Turn on")
        lines = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        lines.add(words(p.manifest["about"]))
        lines.add(words("You added this plugin. It:"))
        for want in p.wants():
            lines.add(words("• " + plugins.line(want, 2000)))
        lines.add(words("It runs in a sandbox without network or files."))
        box.add(scrolled(lines))
        d.set_default_response(Gtk.ResponseType.CANCEL)
        d.get_widget_for_response(Gtk.ResponseType.CANCEL).grab_focus()

        def respond(_, response):
            d.destroy()
            if response == Gtk.ResponseType.OK:
                self.agreed(p)

        d.connect("response", respond)
        d.show_all()
        return d

    def agreed(self, p):
        try:
            plugins.set_on(p.id, True, p.digest)
        except (OSError, ValueError) as exc:
            self.report(str(exc))
            return
        self.changed()
        now = plugins.find(p.id)
        if not now.problem and missing(now):
            self.settings(p.id)

    def settings(self, id):
        p = plugins.find(id)
        if not p.manifest:
            self.report(p.problem)
            return None
        d, box = dialog(f"{p.name} settings", "Save")
        d.set_default_response(Gtk.ResponseType.OK)
        grid = Gtk.Grid(column_spacing=12, row_spacing=8)
        fields, secrets, row = {}, {}, 0

        def add(title, widget):
            nonlocal row
            label = words(title)
            label.set_max_width_chars(36)
            widget.get_accessible().set_name(title)
            grid.attach(label, 0, row, 1, 1)
            grid.attach(widget, 1, row, 1, 1)
            row += 1

        for key, s in p.manifest["settings"].items():
            value = p.settings[key]
            if type(value) is bool:
                w = Gtk.CheckButton(active=value)
            elif type(value) is int:
                w = Gtk.SpinButton.new_with_range(-2**31, 2**31, 1)
                w.set_value(value)
                w.set_activates_default(True)
            else:
                w = Gtk.Entry(text=value, width_chars=32, activates_default=True)
            fields[key] = w
            add(s["label"], w)
        for name, title in p.manifest["secrets"].items():
            saved = plugins.has_secret(id, name)
            entry = Gtk.Entry(visibility=False, width_chars=32, activates_default=True,
                              input_purpose=Gtk.InputPurpose.PASSWORD, placeholder_text="Saved" if saved else "")
            add(title, entry)
            remove = Gtk.CheckButton(label="Remove the saved one")
            if saved:
                grid.attach(remove, 1, row, 1, 1)
                row += 1
            secrets[name] = entry, remove
        box.add(scrolled(grid))
        wrong = words("")
        box.add(wrong)

        def value(w):
            if isinstance(w, Gtk.SpinButton):
                w.update()
                return w.get_value_as_int()
            return w.get_active() if isinstance(w, Gtk.CheckButton) else w.get_text()

        def respond(_, response):
            if response != Gtk.ResponseType.OK:
                d.destroy()
                return
            try:
                plugins.set_settings(id, {k: value(w) for k, w in fields.items()})
                for name, (entry, remove) in secrets.items():
                    if remove.get_active() or entry.get_text().strip():
                        plugins.set_secret(id, name, "" if remove.get_active() else entry.get_text())
            except (OSError, ValueError) as exc:
                wrong.set_text(str(exc))
                return
            d.destroy()
            self.changed()

        d.connect("response", respond)
        d.show_all()
        return d
