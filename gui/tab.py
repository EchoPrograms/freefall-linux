"""The bar hidden: a small tab at the side of the screen with an arrow, the state, what is left of the usage and the agents."""

import math
import time

from details import ring
from overlay import Gdk, GLib, Gtk

COLORS = {"live": (0.49, 0.89, 0.71), "standby": (0.87, 0.55, 0.62), "busy": (1, 0.61, 0.45), "error": (1, 0.47, 0.6), "off": (0.6, 0.62, 0.68)}


class Tab(Gtk.EventBox):
    def __init__(self, tip):
        super().__init__()
        self.set_visible_window(False)
        self.set_above_child(True)  # Else the drawing, which has a window of its own, takes the clicks.
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK | Gdk.EventMask.BUTTON1_MOTION_MASK)
        self.kind, self.left, self.spin = "off", {}, None
        box = self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.set_name("tab")
        self.arrow = Gtk.Image()
        box.add(self.arrow)
        self.mark = Gtk.DrawingArea()
        self.mark.set_size_request(28, 28)
        self.mark.connect("draw", lambda w, c: (ring(w, c, self.left, self.state), True)[1])
        box.add(self.mark)
        self.share = Gtk.Label()
        box.add(self.share)
        self.agents = Gtk.Box(spacing=2, halign=Gtk.Align.CENTER)
        self.agents.set_name("working")
        icon = Gtk.Image.new_from_icon_name("system-users-symbolic", Gtk.IconSize.MENU)
        icon.set_pixel_size(11)
        self.agents.add(icon)
        self.number = Gtk.Label()
        self.agents.add(self.number)
        box.add(self.agents)
        self.add(box)
        self.set_has_tooltip(True)
        self.connect("query-tooltip", lambda w, x, y, keys, t: (t.set_text(tip()), True)[1])
        self.show_all()
        self.hide()
        self.set_no_show_all(True)

    def side(self, side):
        ctx = self.box.get_style_context()
        for name in ("left", "right"):
            (ctx.add_class if name == side else ctx.remove_class)(name)
        self.arrow.set_from_icon_name(("go-next" if side == "left" else "go-previous") + "-symbolic", Gtk.IconSize.MENU)

    def update(self, kind, state, left, agents, waiting):
        self.kind, self.left = kind, left
        self.share.set_text(f"{min(left.values())}%" if left else "")  # The limit that comes first.
        self.share.set_visible(bool(left))
        self.number.set_text(str(agents) if agents else "!")
        self.agents.set_visible(bool(agents or waiting))
        ctx = self.agents.get_style_context()
        (ctx.add_class if waiting else ctx.remove_class)("waiting")
        self.get_accessible().set_name(f"Show the bar. {state}")
        self.mark.queue_draw()
        if kind == "busy" and not self.spin and self.get_visible():
            self.spin = GLib.timeout_add(50, self.turn)

    def turn(self):
        if self.kind != "busy" or not self.get_visible():
            self.spin = None
            return False
        self.mark.queue_draw()
        return True

    def state(self, c):
        """In the middle of the ring. Each state has a shape of its own, not only a colour."""
        c.set_source_rgb(*COLORS[self.kind])
        c.set_line_width(3)
        if self.kind == "busy":
            at = time.monotonic() * 5
            c.arc(0, 0, 7, at, at + 4.2)
            c.stroke()
        elif self.kind == "error":
            c.move_to(0, -6)
            c.line_to(0, 1)
            c.stroke()
            c.arc(0, 6, 1.9, 0, math.tau)
            c.fill()
        elif self.kind == "off":
            c.arc(0, 0, 5, 0, math.tau)
            c.stroke()
        elif self.kind == "standby":  # Two bars, as in pause.
            for x in (-3.2, 3.2):
                c.move_to(x, -4)
                c.line_to(x, 4)
            c.stroke()
        else:
            c.arc(0, 0, 6.5, 0, math.tau)
            c.fill()
