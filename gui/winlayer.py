"""Anchor GTK windows on WSLg's X11 desktop without Wayland layer-shell."""
from enum import IntEnum
from gi.repository import GLib, Gdk


class Edge(IntEnum):
    LEFT, RIGHT, TOP, BOTTOM = range(4)


class KeyboardMode(IntEnum):
    NONE, ON_DEMAND = range(2)


def setup(win, monitor):
    win.anchors, win.margins = set(), {}
    win.output = monitor
    win.pending = None
    win.set_decorated(False)
    win.set_keep_above(True)
    win.set_skip_taskbar_hint(True)
    win.set_skip_pager_hint(True)
    win.set_focus_on_map(False)
    win.set_type_hint(Gdk.WindowTypeHint.UTILITY)
    win.set_resizable(False)
    set_keyboard_mode(win, KeyboardMode.NONE)
    win.connect("size-allocate", lambda w, size: schedule(w))
    win.connect("map", schedule)


def schedule(win):
    if not win.pending:
        win.pending = GLib.idle_add(place, win)


def place(win):
    win.pending = None
    geo = win.output.get_geometry()
    w, h = win.get_size()
    def axis(first, last, length, size):
        if first in win.anchors:
            return get_margin(win, first)
        if last in win.anchors:
            return length - size - get_margin(win, last)
        return (length - size) // 2
    full = len(win.anchors) == 4
    want = (geo.width, geo.height) if full else (-1, -1)
    if tuple(win.get_size_request()) != want:
        win.set_size_request(*want)
    win.move(geo.x + axis(Edge.LEFT, Edge.RIGHT, geo.width, w),
             geo.y + axis(Edge.TOP, Edge.BOTTOM, geo.height, h))


def set_anchor(win, edge, on):
    (win.anchors.add if on else win.anchors.discard)(edge)
    schedule(win)


def get_anchor(win, edge):
    return edge in win.anchors


def set_margin(win, edge, margin):
    win.margins[edge] = int(margin)
    schedule(win)


def get_margin(win, edge):
    return win.margins.get(edge, 0)


def set_keyboard_mode(win, mode):
    win.set_accept_focus(mode == KeyboardMode.ON_DEMAND)
    if mode == KeyboardMode.ON_DEMAND and win.get_visible():
        win.present()


def get_keyboard_mode(win):
    return KeyboardMode(win.get_accept_focus())


def select_monitor(display, screens, active):
    """WSLg's X11 root can start at the leftmost screen instead of Windows' primary."""
    outputs = [display.get_monitor(i) for i in range(display.get_n_monitors())]
    if len(outputs) == len(screens):
        # Match physical order even if one screen has a different logical pixel scale.
        order = sorted(screens, key=lambda m: (m["x"], m["y"]))
        return sorted(outputs, key=lambda m: (m.get_geometry().x, m.get_geometry().y))[order.index(active)]
    x, y = (active[k] - min(m[k] for m in screens) for k in ("x", "y"))
    return display.get_monitor_at_point(x + 1, y + 1)
