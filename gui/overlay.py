"""GTK layer-shell equivalents of the Freefall nonactivating guide and DrawLayer."""

import bisect
import math
import os
import re
import subprocess as sp
import threading
import time
from contextlib import suppress
from dataclasses import dataclass, replace
from os.path import commonprefix

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("PangoCairo", "1.0")
gi.require_version("Gdk", "3.0")
WINDOWS = os.environ.get("FREEFALL_WINDOWS") == "1"
if not WINDOWS:
    gi.require_version("GtkLayerShell", "0.1")
from gi.repository import Gdk, GLib, Gtk, Pango, PangoCairo
if WINDOWS:
    import winlayer as Layer
else:
    from gi.repository import GtkLayerShell as Layer

__all__ = ["Gdk", "Gtk", "Ink", "Layer", "Pango", "drop", "surface"]


def surface(name, monitor):
    win = Gtk.Window()
    win.set_name(name)
    win.set_visual(win.get_screen().get_rgba_visual())
    win.set_app_paintable(True)
    if WINDOWS:
        Layer.setup(win, monitor)
        return win
    Layer.init_for_window(win)
    Layer.set_namespace(win, name)
    Layer.set_monitor(win, monitor)
    Layer.set_layer(win, Layer.Layer.OVERLAY)
    Layer.set_exclusive_zone(win, -1)
    Layer.set_keyboard_mode(win, Layer.KeyboardMode.NONE)
    return win


def rounded(c, x, y, w, h, r):
    c.new_sub_path()
    for i, (cx, cy) in enumerate(
        ((x + w - r, y + r), (x + w - r, y + h - r), (x + r, y + h - r), (x + r, y + r))
    ):
        c.arc(cx, cy, r, (i - 1) * math.pi / 2, i * math.pi / 2)
    c.close_path()


def drop(widget, c):
    # DropShape and canopy colors from FreefallClient/UI/BuddyViews.swift and Theme.swift.
    c.move_to(3, 3)
    c.line_to(18.43, 7.34)
    c.arc(16, 16, 9, -1.297, 2.87)
    c.close_path()
    c.set_source_rgb(1, 0.43, 0.24)
    c.fill()
    c.set_source_rgb(1, 1, 1)
    c.arc(16, 16, 3, 0, math.tau)
    c.fill()


ACCENT = (1, 0.44, 0.21, 1)
# Art without its own placement: a centred square, 70% of the screen height.
AT = [0, 15, 100, 70]
LAG = 0.5  # The pen is never further than this behind the model.
CARD, BESIDE = 880, 460  # The widest line of written text, at the bottom and where it was given a place.
CELL, EDGE = 10, 7  # To find free space: pixels to a cell, and the step in brightness (of 255) that is more than a plain surface.
PACE, WRITING = 80, 2.5  # Characters per second, and the longest that a text may take to appear.
MARKER = (1, 0.82, 0.1, 1)  # Highlights, when no colour is asked for.


def rgba(name, default=ACCENT):
    color = Gdk.RGBA()
    if not name or not color.parse(name[:7] if name.startswith("#") else name):
        return default
    alpha = int(name[7:], 16) / 255 if len(name) == 9 else 1
    return color.red, color.green, color.blue, alpha


def smooth(pts, closed=False, step=4):
    """Centripetal Catmull-Rom through the points: no loops, sharp turns stay sharp."""
    n = len(pts)
    if n < 3:
        return list(pts)

    def at(i):
        if closed:
            return pts[i % n]
        if i < 0 or i >= n:  # Mirror the neighbour so open ends keep curving.
            a, b = (pts[0], pts[1]) if i < 0 else (pts[-1], pts[-2])
            return 2 * a[0] - b[0], 2 * a[1] - b[1]
        return pts[i]

    def sharp(a, b, c):
        u, v = (b[0] - a[0], b[1] - a[1]), (c[0] - b[0], c[1] - b[1])
        size = math.hypot(*u) * math.hypot(*v)
        return size > 0 and (u[0] * v[0] + u[1] * v[1]) / size < -0.34  # > 110 deg

    def handle(outer, near, far):
        d1, d2 = math.dist(outer, near), math.dist(near, far)
        if not d1 or not d2 or sharp(outer, near, far):
            return near
        r1, r2 = math.sqrt(d1), math.sqrt(d2)
        return tuple(
            (d1 * f - d2 * o + (2 * d1 + 3 * r1 * r2 + d2) * m) / (3 * r1 * (r1 + r2))
            for o, m, f in zip(outer, near, far)
        )

    out = [pts[0]]
    for i in range(n if closed else n - 1):
        p0, p1, p2, p3 = at(i - 1), at(i), at(i + 1), at(i + 2)
        b1, b2 = handle(p0, p1, p2), handle(p3, p2, p1)
        steps = min(48, int(math.dist(p1, p2) / step) + 1)
        for k in range(1, steps + 1):
            t = k / steps
            u = 1 - t
            out.append(
                tuple(
                    u**3 * p1[j]
                    + 3 * u * u * t * b1[j]
                    + 3 * u * t * t * b2[j]
                    + t**3 * p2[j]
                    for j in (0, 1)
                )
            )
    return out


def measure(pts):
    total = [0]
    for a, b in zip(pts, pts[1:]):
        total.append(total[-1] + math.dist(a, b))
    return total


def cut(pts, cum, length):
    """The part of a polyline the pen has covered."""
    i = bisect.bisect_right(cum, length)
    if i >= len(pts):
        return pts
    a, b = pts[i - 1], pts[i]
    f = (length - cum[i - 1]) / (cum[i] - cum[i - 1])
    return pts[:i] + [(a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f)]


def path(c, pts, closed=False):
    c.move_to(*pts[0])
    for p in pts[1:]:
        c.line_to(*p)
    if closed:
        c.close_path()


def tapered(c, pts, width):
    """Outline of a freehand stroke that thins toward both ends."""
    cum = measure(pts)
    total = cum[-1]
    reach = max(1, min(width * 4, total / 3))
    half = [
        width / 2 * (0.4 + 0.6 * min(1, min(s, total - s) / reach)) for s in cum
    ]
    sides = [], []
    for i, (x, y) in enumerate(pts):
        a, b = pts[max(0, i - 1)], pts[min(len(pts) - 1, i + 1)]
        dx, dy = b[0] - a[0], b[1] - a[1]
        n = math.hypot(dx, dy) or 1
        ox, oy = dy / n * half[i], -dx / n * half[i]
        sides[0].append((x + ox, y + oy))
        sides[1].append((x - ox, y - oy))
    path(c, sides[0] + sides[1][::-1], True)
    for p, r in ((pts[0], half[0]), (pts[-1], half[-1])):
        c.new_sub_path()
        c.arc(*p, r, 0, math.tau)


def length(mark):
    """Pen travel in the mark's own units."""
    op, coords = mark[:2]
    if op == "circle":
        return math.tau * coords[2]
    if op in ("box", "ellipse"):
        return 2 * (coords[2] + coords[3])
    pts = list(zip(coords[::2], coords[1::2]))
    if op == "shape":
        pts.append(pts[0])
    return measure(pts)[-1] if pts else 0


def duration(mark):
    op, _, _, *options = mark
    if op in ("label", "text", "point", "step", "image"):
        return 0.15
    if options and options[0].get("how") in ("highlight", "underline", "cross"):
        return 0.18
    speed = (options[0] if options else {}).get("speed")
    if speed:
        return max(0.24, min(2.5, length(mark) / max(1, speed)))
    return max(0.12, min(0.66, length(mark) / 1150))


def reading(marks):
    """Text marks line by line, left to right."""
    rows = []
    for m in sorted(marks, key=lambda m: m[3]["on"][1] + m[3]["on"][3] / 2):
        _, y, _, h = m[3]["on"]
        if rows and y + h / 2 - rows[-1][0] < h * 0.6:
            rows[-1][1].append(m)
        else:
            rows.append((y + h / 2, [m]))
    return [m for _, row in rows for m in sorted(row, key=lambda m: m[3]["on"][0])]


def outline(x, y, w, h, r):
    """A rounded rectangle as a polyline, so that the pen can trace it."""
    pts = []
    for i, (cx, cy) in enumerate(
        ((x + w - r, y + r), (x + w - r, y + h - r), (x + r, y + h - r), (x + r, y + r))
    ):
        for k in range(7):
            a = (i - 1 + k / 6) * math.pi / 2
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts + pts[:1]


def ring(x, y, w, h):
    """A circle around a word. Fuller than an ellipse, so it clears the corners
    of the letters without reaching far past a long phrase."""
    n = 2.6
    ry = h / 2 + 5
    rx = (w / 2 + 2) / (1 - (h / 2 / ry) ** n) ** (1 / n)
    pts = []
    for i in range(97):
        u, v = math.cos(i / 96 * math.tau), math.sin(i / 96 * math.tau)
        pts.append(
            (
                x + w / 2 + math.copysign(rx * abs(u) ** (2 / n), u),
                y + h / 2 + math.copysign(ry * abs(v) ** (2 / n), v),
            )
        )
    return pts


def union(a, b):
    return min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])


@dataclass(eq=False)
class Stroke:
    mark: list
    size: tuple
    square: bool
    start: float
    end: float
    geo: tuple = None
    ref: str = ""
    picture: cairo.ImageSurface = None

    @property
    def opts(self):
        return self.mark[3] if len(self.mark) > 3 else {}

    @property
    def name(self):
        return self.opts.get("id")

    def progress(self, now):
        if now >= self.end:
            return 1
        return max(0, (now - self.start) / (self.end - self.start))

    def grows_into(self, mark):
        op, coords = self.mark[:2]
        return (
            mark[0] == op
            and mark[3:] == self.mark[3:]
            and len(mark[1]) > len(coords)
            and mark[1][: len(coords)] == coords
        )

    def transform(self, w, h):
        at = self.opts.get("at")
        if at:  # Art: a 1000x1000 canvas fitted into a percent box of the screen.
            x, y, bw, bh = (v / 100 * n for v, n in zip(at, (w, h, w, h)))
            s = min(bw, bh) / 1000
            return s, s, x + (bw - 1000 * s) / 2, y + (bh - 1000 * s) / 2
        iw, ih = self.size
        sx, sy = w / iw, h / ih
        if self.square:
            sx = sy = min(sx, sy)
        return sx, sy, (w - iw * sx) / 2, (h - ih * sy) / 2

    def geometry(self, w, h):
        """Screen-space path, style and damage box. Built once per size."""
        if self.geo and self.geo[0] == (w, h):
            return self.geo[1]
        op, coords = self.mark[:2]
        opt = self.opts
        sx, sy, tx, ty = self.transform(w, h)
        if op == "image":
            x, y = tx + coords[0] * sx, ty + coords[1] * sy
            bw, bh = max(1, coords[2] * sx), coords[3] * sy
            iw, ih = self.picture.get_width(), self.picture.get_height()
            k = min(bw / iw, bh / ih) if bh > 0 else bw / iw
            dw, dh = iw * k, ih * k
            x += (bw - dw) / 2
            y += (bh - dh) / 2 if bh > 0 else 0
            rect = (x, y, x + dw, y + dh)
            geo = dict(op=op, spot=None, target=rect, marked=rect,
                       box=(x - 2, y - 2, x + dw + 2, y + dh + 2))
            self.geo = (w, h), geo
            return geo
        art = "at" in opt
        zoom = sx if art else 1
        x, y = tx + coords[0] * sx, ty + coords[1] * sy
        closed = False
        fill = None
        width = opt.get("width", 18 if op == "marker" else 4.5) * zoom
        on = opt.get("on")
        how = opt.get("how") if on else None
        color = rgba(opt.get("color"), MARKER if how == "highlight" else ACCENT)
        thin = 1  # Scale of the contrast rim.
        band = None
        if on:
            X, Y, Wd, Ht = tx + on[0] * sx, ty + on[1] * sy, on[2] * sx, on[3] * sy
            on = (X, Y, X + Wd, Y + Ht)
        if how in ("highlight", "box", "circle", "underline", "cross"):
            thin = 0.4
            width = opt.get("width") or (
                2.5 if op == "line" else max(2.2, min(4.5, Ht * 0.07))
            )
            closed = how in ("box", "circle")
            if how == "highlight":
                band = (X - 3, Y - 2, Wd + 6, Ht + 4)
                pts = outline(*band, 4)
            elif how == "box":
                pts = outline(X - 4, Y - 3, Wd + 8, Ht + 6, 5)
            elif how == "circle":
                pts = ring(X, Y, Wd, Ht)
            else:
                line = Y + Ht + 2 if how == "underline" else Y + Ht / 2
                pts = [(X - 3, line), (X + Wd + 3, line)]
        elif op in ("ellipse", "circle", "point"):
            if op == "ellipse":
                rx, ry = coords[2] * sx / 2, coords[3] * sy / 2
                x, y = x + rx, y + ry
            elif op == "circle":
                rx, ry = coords[2] * sx, coords[2] * sy
            else:
                rx = ry = 13
            n = max(24, min(120, int((rx + ry) / 4)))
            pts = [
                (x + rx * math.cos(i / n * math.tau), y + ry * math.sin(i / n * math.tau))
                for i in range(n + 1)
            ]
            closed = True
        elif op == "box":
            bw, bh = coords[2] * sx, coords[3] * sy
            pts = outline(x, y, bw, bh, min(12, bw / 4, bh / 4))
            closed = True
        else:
            pts = [
                (tx + u * sx, ty + v * sy) for u, v in zip(coords[::2], coords[1::2])
            ]
            closed = len(pts) > 2 and pts[0] == pts[-1]
            if op == "shape":
                closed = True
                if opt.get("sharp"):
                    pts.append(pts[0])
                else:
                    pts = smooth(pts[:-1] if pts[0] == pts[-1] else pts, True)
            elif op in ("stroke", "pen", "marker") or (op == "arrow" and len(pts) > 2):
                pts = smooth(pts[:-1], True) if closed else smooth(pts)
        if "fill" in opt:
            fill = rgba(opt["fill"])
            color = rgba(opt["color"]) if opt.get("color") else None
            width = 4 * zoom
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        box = [min(xs), min(ys), max(xs), max(ys)]
        plain = not (on or art or fill or opt.get("width"))
        if plain and op in ("box", "circle", "ellipse"):
            # A small target must not disappear under its own ring.
            k = min(1, min(box[2] - box[0], box[3] - box[1]) / 80)
            width, thin = max(2, width * k), max(0.4, k)
        elif on and op == "arrow" and not opt.get("width"):
            width = max(2.5, min(4.5, Ht * 0.2))
            thin = width / 4.5
        if op == "text":
            size = opt.get("size", 36) * zoom
            tw = size * 0.75 * len(self.mark[2])
            box = [x - tw / 2, y - size, x + tw / 2, y + size]
        if on and op != "arrow":
            box = union(box, on)
        # What a label or the answer card should not cover.
        if on:
            marked = on if op == "arrow" else tuple(box)
        elif op == "arrow":
            u, v = pts[-1]
            marked = (u - 12, v - 12, u + 12, v + 12)
        elif op == "step":
            marked = (box[0] - 16, box[1] - 16, box[2] + 16, box[3] + 16)
        else:
            marked = tuple(box)
        pad = width * 3 + 24
        geo = dict(
            op=op,
            pts=pts,
            cum=measure(pts),
            closed=closed,
            width=width,
            color=color,
            fill=fill,
            art=art,
            zoom=zoom,
            how=how,
            band=band,
            thin=thin,
            marked=marked,
            spot=(tx + opt["spot"][0] * sx, ty + opt["spot"][1] * sy)
            if opt.get("spot")
            else None,
            target=tuple(box),
            box=(box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad),
        )
        self.geo = (w, h), geo
        return geo

    def intersects(self, rect, w, h):
        x0, y0, x1, y1 = self.geometry(w, h)["target"]
        l, t, r, b = rect
        return x1 >= l and x0 <= r and y1 >= t and y0 <= b


def text_layout(c, text, size, font="Sans Bold"):
    layout = PangoCairo.create_layout(c)
    description = Pango.FontDescription(font)
    description.set_absolute_size(size * Pango.SCALE)
    layout.set_font_description(description)
    layout.set_text(text, -1)
    return layout


def paint_picture(c, picture, rect, p):
    x, y, u, v = rect
    iw, ih = picture.get_width(), picture.get_height()
    c.save()
    c.translate(x, y)
    c.scale((u - x) / iw, (v - y) / ih)
    c.set_source_surface(picture, 0, 0)
    c.get_source().set_filter(cairo.FILTER_GOOD)
    c.get_source().set_extend(cairo.EXTEND_PAD)  # Or the edges blend into nothing.
    c.rectangle(0, 0, iw, ih)
    c.clip()
    c.paint_with_alpha(p)
    c.restore()
    if picture.get_format() == cairo.FORMAT_RGB24:  # A screenshot piece looks like the screen.
        c.save()
        c.rectangle(x - 0.5, y - 0.5, u - x + 1, v - y + 1)
        c.set_source_rgba(0.5, 0.5, 0.5, 0.7 * p)
        c.set_line_width(1)
        c.stroke()
        c.restore()


def paint(c, stroke, geo, p):
    """One mark, drawn as far as progress p. Its contrast rim goes underneath."""
    if geo["op"] == "image":
        paint_picture(c, stroke.picture, geo["target"], p)
        return
    op, pts, width, color = geo["op"], geo["pts"], geo["width"], geo["color"]
    c.save()
    c.set_line_join(cairo.LINE_JOIN_ROUND)
    c.set_line_cap(cairo.LINE_CAP_ROUND)

    def rim(extra=0):
        c.set_operator(cairo.OPERATOR_DEST_OVER)
        if geo["art"]:
            c.set_source_rgba(1, 1, 1, 0.45)
            c.set_line_width(extra + 7 * geo["zoom"])
            c.stroke_preserve()
        else:
            c.set_source_rgba(0.04, 0.04, 0.08, 0.36)
            c.set_line_width(extra + 3 * geo["thin"])
            c.stroke_preserve()
            c.set_source_rgba(1, 1, 1, 0.55)
            c.set_line_width(extra + 6 * geo["thin"])
            c.stroke_preserve()
        c.set_operator(cairo.OPERATOR_OVER)

    if geo["how"] == "highlight":
        x, y, w, h = geo["band"]
        rounded(c, x, y, max(8, w * p), h, 4)
        c.set_source_rgba(*color[:3], color[3] * 0.34)
        c.fill()
    elif op == "text":
        layout = text_layout(c, stroke.mark[2], stroke.opts.get("size", 36) * geo["zoom"])
        tw, th = layout.get_pixel_size()
        x, y = pts[0]
        c.move_to(x - tw / 2, y - th / 2)
        PangoCairo.layout_path(c, layout)
        light = 0.3 * color[0] + 0.6 * color[1] + 0.1 * color[2] > 0.6
        c.set_source_rgba(*((0.08, 0.08, 0.12) if light else (1, 1, 1)), 0.9 * p)
        c.set_line_width(max(3, 7 * geo["zoom"]))
        c.stroke_preserve()
        c.set_source_rgba(*color[:3], p)
        c.fill()
    elif op in ("point", "step"):
        x, y = stroke_centre(geo)
        if op == "point":
            path(c, pts)
            rim(3.5)
            c.set_source_rgba(*color[:3], p)
            c.set_line_width(3.5)
            c.stroke()
            c.arc(x, y, 4.5, 0, math.tau)
        else:
            c.arc(x, y, 15, 0, math.tau)
        rim()
        c.set_source_rgba(*color[:3], p)
        c.fill()
        number = stroke.mark[2].split(" ")[0]
        if op == "step" and number.isdigit():
            layout = text_layout(c, number, 17)
            tw, th = layout.get_pixel_size()
            c.move_to(x - tw / 2, y - th / 2)
            c.set_source_rgba(1, 1, 1, p)
            PangoCairo.show_layout(c, layout)
    else:
        shown = cut(pts, geo["cum"], p * geo["cum"][-1]) if p < 1 else pts
        if len(shown) < 2:
            shown = shown * 2
        if geo["fill"]:
            # The outline is traced first; the colour floods in behind it.
            path(c, pts, True)
            c.set_source_rgba(*geo["fill"][:3], geo["fill"][3] * min(1, p * p * 1.5))
            c.fill_preserve()
            if geo["art"]:
                rim()
            c.new_path()
            if color or p < 1:
                path(c, shown)
                c.set_source_rgba(*(color or geo["fill"]))
                c.set_line_width(width)
                c.stroke()
        elif op == "marker":
            path(c, shown)
            c.set_source_rgba(*color[:3], color[3] * 0.46)
            c.set_line_width(width)
            c.stroke()
        elif op in ("stroke", "pen") and not geo["closed"]:
            tapered(c, shown, width)
            rim()
            c.set_source_rgba(*color)
            c.fill()
        elif op == "arrow":
            u, v = shown[-1]
            size = width * 2.6 + 7
            back = cut(pts, geo["cum"], max(0, p * geo["cum"][-1] - size))[-1]
            angle = math.atan2(v - back[1], u - back[0])
            shaft = cut(pts, geo["cum"], max(0, p * geo["cum"][-1] - size * 0.7))
            if len(shaft) > 1:
                path(c, shaft)
                rim(width)
                c.set_source_rgba(*color)
                c.set_line_width(width)
                c.stroke()
            c.new_path()
            c.move_to(u, v)
            for d in (-0.48, 0.48):
                c.line_to(u - size * math.cos(angle + d), v - size * math.sin(angle + d))
            c.close_path()
            rim()
            c.set_source_rgba(*color)
            c.fill()
        else:
            path(c, shown, geo["closed"] and p >= 1)
            rim(width)
            c.set_source_rgba(*color)
            c.set_line_width(width)
            c.stroke()
    c.restore()


def stroke_centre(geo):
    x0, y0, x1, y1 = geo["target"]
    return (x0 + x1) / 2, (y0 + y1) / 2


def place(W, H, tw, th, target, taken):
    """A spot for a label that is on screen and off its target and other labels."""
    x0, y0, x1, y1 = target
    mx, my = (x0 + x1) / 2, (y0 + y1) / 2
    spots = [
        (mx - tw / 2, y0 - th - 12),
        (mx - tw / 2, y1 + 12),
        (x1 + 12, my - th / 2),
        (x0 - tw - 12, my - th / 2),
    ]
    boxes = []
    for x, y in spots:
        a = max(6, min(W - tw - 6, x))
        b = max(6, min(H - th - 6, y))
        boxes.append((a, b, a + tw, b + th))

    def overlap(box):
        return sum(
            max(0, min(box[2], o[2]) - max(box[0], o[0]))
            * max(0, min(box[3], o[3]) - max(box[1], o[1]))
            for o in [target, *taken]
        )

    return min(boxes, key=overlap)


def sums(flags, columns):
    """The sum of every rectangle that starts at the top left, so that of any other takes four of them."""
    out = [[0] * (columns + 1)]
    for at in range(0, len(flags), columns):
        row, total = [0], 0
        for n, above in zip(flags[at : at + columns], out[-1][1:]):
            total += n
            row.append(total + above)
        out.append(row)
    return out


def busy(ppm, old=None, hidden=None):
    """Which cells of a small picture of the screen show something, as sums. A plain surface is free.
    hidden: the cells under the last card, which are taken from the old sums."""
    head = re.match(rb"P6\s+(\d+)\s+(\d+)\s+255\s", ppm)
    W, H = int(head[1]), int(head[2])
    green = ppm[head.end() + 1 :: 3]
    flags = []
    for y in range(H):
        row = green[y * W : (y + 1) * W]
        below = green[(y + 1) * W : (y + 2) * W] or row
        flags += [abs(a - b) > EDGE or abs(a - c) > EDGE for a, b, c in zip(row, row[1:] + row[-1:], below)]
    if hidden:
        x0, y0, x1, y1 = hidden
        for y in range(max(0, y0), min(H, y1)):
            for x in range(max(0, x0), min(W, x1)):
                flags[y * W + x] = bool(old and y + 1 < len(old) and x + 1 < len(old[0]) and old[y + 1][x + 1] - old[y][x + 1] - old[y + 1][x] + old[y][x])
    return sums(flags, W)


class Ink:
    def __init__(self, monitor):
        self.win = surface("freefall-ink", monitor)
        for edge in (
            Layer.Edge.TOP,
            Layer.Edge.BOTTOM,
            Layer.Edge.LEFT,
            Layer.Edge.RIGHT,
        ):
            Layer.set_anchor(self.win, edge, True)
        self.win.connect(
            "realize", lambda w: w.input_shape_combine_region(cairo.Region())
        )
        self.win.connect("map", lambda w: w.input_shape_combine_region(cairo.Region()))
        self.win.connect("draw", self.draw)
        self.away = False  # The user is on the phone and sees it there: here it would only cover the screen. See remote.py.
        self.reset()

    def reset(self):
        self.strokes = []
        self.history = []
        self.serial = 0
        self.batch = None
        self.written = ""
        self.keep = False
        self.at = None  # None: at the bottom. Else a middle (x, y) or what it stands beside (x, y, w, h), in parts of the window.
        self.bar = None  # Gives the place of the bar, which would cover it.
        self.output = None  # Gives the name of the display, if it may be looked at.
        self.full = None  # Where the screen is full, see survey().
        self.looking = False  # Until that is known, no card.
        self.corner = None  # Of the card, and what that was chosen for.
        self.usual = True  # It is where it always is.
        self.chosen = None
        self.area = None  # The place of its card, when all of it is written.
        self.since = None  # When the written text appeared.
        self.told = 0  # How many of its characters are on the screen.
        self.stepped = 0  # When that last grew.
        self.box = None  # The size of its card, without the edge.
        self.waiting = []  # [done, frame that painted it] until presented.
        self.turn = None
        self.snapshot = []
        self.ticking = False
        self.cache = None  # (size, surface) holding the first `cached` strokes.
        self.cached = 0

    @property
    def visible(self):
        return bool(self.strokes or self.written)

    def save_edit(self, kind):
        key = (self.turn, kind)
        if self.batch == key and kind == "add":
            return
        self.batch = key
        self.history.append([replace(s, geo=None) for s in self.strokes])
        self.history = self.history[-20:]

    def remove_highlights(self, done=None):
        remaining = [s for s in self.strokes if s.opts.get("how") != "highlight" and s.mark[0] != "marker"]
        if len(remaining) != len(self.strokes):
            self.save_edit("remove")
            self.strokes = remaining
            self.cache = None
        self.present(done)

    def undo(self, done=None):
        if not self.history:
            return
        self.strokes = self.history.pop()
        self.batch = self.cache = None
        for s in self.strokes:
            s.start = s.end = 0
        if self.visible:
            self.win.show_all()
        self.present(done)

    def inventory(self):
        w, h = self.win.get_allocated_width(), self.win.get_allocated_height()
        if not self.strokes or min(w, h) <= 1:
            return []
        items = {}
        for s in self.strokes:
            rect = s.geometry(w, h)["marked"]
            kind = "sketch" if "at" in s.opts else s.opts.get("how", s.mark[0])
            label = s.opts.get("subject") or s.mark[2]
            if s.ref in items:
                kind, label, old = items[s.ref]
                rect = union(old, rect)
            items[s.ref] = kind, label, rect
        return [["@" + ref, kind, label[:64], [round(100*x/n, 1) for x,n in zip(rect,(w,h,w,h))]]
                for ref,(kind,label,rect) in list(items.items())[-60:]]

    def wipe(self):
        if self.strokes:
            self.save_edit("remove")
        self.strokes.clear()
        self.snapshot = []
        self.written, self.keep, self.since = "", False, None
        self.cache = None

    def clear(self, done=None):
        self.wipe()
        self.present(done)

    def hide_text(self, done=None):
        self.written, self.keep, self.since = "", False, None
        self.present(done)

    def present(self, done=None):
        """Repaint, and call done() once the compositor has shown the result.
        An empty window is unmapped only after that: unmapped with a picture on
        it, Hyprland fades that picture out."""
        if not self.win.get_mapped():
            if done:
                done()
            return
        self.win.queue_draw()
        if done or not self.visible:
            entry = [done, None]
            self.waiting.append(entry)
            self.win.add_tick_callback(self.presented, entry)
            GLib.timeout_add(150, self.settle, entry)  # No frames: screen off.

    def presented(self, w, clock, entry):
        if entry not in self.waiting:
            return False
        if entry[1] is None:
            return True
        timings = clock.get_timings(entry[1])
        if timings and not timings.get_complete():
            return True
        return self.settle(entry)

    def settle(self, entry):
        if entry in self.waiting:
            self.waiting.remove(entry)
            if not self.visible and not self.waiting:
                self.win.hide()
            if entry[0]:
                entry[0]()
        return False

    def shown(self):
        """How much of the text is on the screen: whole words, from the first one on."""
        if self.ticking and self.told < len(self.written):
            if word := re.compile(r"\s*\S+").match(self.written, int(self.told)):
                return word.end()
        return len(self.written)

    def grow(self, now):
        """Write on. Never far behind the model, and ahead of any reader."""
        if not self.written:
            return False
        if self.told < len(self.written):
            self.told += min(now - self.stepped, 0.05) * max(PACE, len(self.written) / WRITING)
            if self.told >= len(self.written):
                self.since = now  # The time to read it starts here.
        self.stepped = now
        return self.told < len(self.written)

    def tick(self, w, clock):
        now = time.monotonic()
        before = self.shown()
        writing = self.grow(now)
        self.ticking = bool(self.strokes and now < self.strokes[-1].end) or writing
        W, H = w.get_allocated_width(), w.get_allocated_height()
        if writing and not self.area:
            w.queue_draw()
        elif writing and self.shown() != before:
            w.queue_draw_area(*self.area)
        live = [s for s in self.strokes[self.cached :] if s.start <= now]
        if not self.ticking or any(s.mark[2] for s in live):
            w.queue_draw()
        elif live:
            boxes = [s.geometry(W, H)["box"] for s in live]
            x, y = (int(min(b[i] for b in boxes)) for i in (0, 1))
            u, v = (math.ceil(max(b[i] for b in boxes)) for i in (2, 3))
            w.queue_draw_area(x, y, u - x, v - y)
        return self.ticking

    def add(self, mark, size, square, now):
        """Queue one mark, or lengthen the stroke that is still arriving."""
        item = Stroke(mark, size, square, now, now + duration(mark))
        if mark[0] == "image":
            file = item.opts.get("path", "")
            try:
                item.picture = cairo.ImageSurface.create_from_png(file)
            except (OSError, MemoryError, cairo.Error):
                return
            if os.path.basename(os.path.dirname(file)) == "pictures":  # Only the hand-over copy.
                with suppress(OSError):
                    os.unlink(file)
        self.serial += 1
        item.ref = f"ff{self.serial}"
        if "at" in item.opts:
            picture = item.opts.get("picture", self.turn)
            item.ref = next((s.ref for s in reversed(self.strokes) if "at" in s.opts and
                             s.opts.get("picture", self.turn) == picture), item.ref)
        if item.name:
            for i, old in enumerate(self.strokes):
                if old.name != item.name:
                    continue
                if old.grows_into(mark):
                    done = old.progress(now) * length(old.mark) / max(1, length(mark))
                    old.mark = mark
                    old.geo = None
                    old.start = now - done * duration(mark)
                    old.end = old.start + duration(mark)
                    if i < self.cached:
                        self.cache = None
                    return
                del self.strokes[i]
                self.cache = None
                break
        if self.strokes:
            last = self.strokes[-1]
            if last.end > now:  # Overlap: start before the previous one is done.
                item.start = max(now, last.start + min(0.12, (last.end - last.start) * 0.4))
                item.end = item.start + duration(mark)
        self.strokes.append(item)

    def schedule(self, now):
        """Strokes finish in drawing order, and never more than LAG from now."""
        end = 0
        for s in self.strokes:
            end = s.end = max(s.end, end)
        if end - now > LAG and not any(
            s.end > now and "speed" in s.opts for s in self.strokes
        ):
            k = LAG / (end - now)  # Scaling around now keeps each one's progress.
            for s in self.strokes:
                if s.end > now:
                    s.start = now + (s.start - now) * k
                    s.end = now + (s.end - now) * k

    def show(self, data, done=None):
        if data is None:
            self.clear(done)
            return
        # The worker streams cumulative snapshots per request. Add only
        # new marks. Ordinary text and empty snapshots never remove old art.
        turn = data.get("id")
        if self.turn != turn:
            self.turn = turn
            self.snapshot = []
        size = tuple(max(1, n) for n in data.get("size", [1, 1]))
        square = bool(data.get("square"))
        marks = data.get("ink", [])
        edit = data.get("edit")
        repaint = False
        if edit:
            a = edit["args"]
            if edit["verb"] in ("clear", "clear_all"):
                self.wipe()
            elif edit["verb"] == "move":
                hits = [s for s in self.strokes if s.picture and a.get("id") in (s.ref, s.name)]
                if hits:
                    self.save_edit("move")
                    self.strokes = [
                        # A new mark: the undo history shares the old one.
                        replace(s, mark=[s.mark[0], a["box"], *s.mark[2:]], size=size,
                                square=square, geo=None, start=0, end=0)
                        if s in hits else s
                        for s in self.strokes
                    ]
            elif a.get("id"):
                remaining = [m for m in self.strokes if a["id"] not in (m.ref, m.name)]
                if len(remaining) != len(self.strokes):
                    self.save_edit("remove")
                    self.strokes = remaining
            elif "w" in a:
                w, h = self.win.get_allocated_width(), self.win.get_allocated_height()
                sx, sy = w / size[0], h / size[1]
                box = (
                    a["x"] * sx,
                    a["y"] * sy,
                    (a["x"] + a["w"]) * sx,
                    (a["y"] + a["h"]) * sy,
                )
                remaining = [m for m in self.strokes if not m.intersects(box, w, h)]
                if len(remaining) != len(self.strokes):
                    self.save_edit("remove")
                    self.strokes = remaining
            self.snapshot = marks
            self.cache = None
            repaint = True
        now = time.monotonic()
        if data.get("written"):
            self.keep = bool(data.get("keep"))
            at = [n / s for n, s in zip(data["at"], size * 2)] if data.get("at") else None
            if at != self.at:
                self.at, repaint = at, True
            if data["written"] != self.written:
                same = len(commonprefix([self.written, data["written"]]))
                if not self.written or same < len(self.written) / 2:  # Another text.
                    self.survey()
                self.told = min(self.told, same)
                self.written, self.since = data["written"], now
                repaint = True
        pending = list(self.snapshot)
        new = []
        for mark in marks:
            if mark in pending:
                pending.remove(mark)
            else:
                new.append(mark)
        if all(len(m) > 3 and "on" in m[3] for m in new):
            new = reading(new)
        if new:
            self.save_edit("add")
        for mark in new:
            self.add(mark, size, square, now)
        self.schedule(now)
        self.snapshot = marks
        repaint = repaint or self.cache is None
        if self.visible:
            if not self.win.get_visible():
                self.win.show_all()
                repaint = True
            if repaint or done:
                self.present(done)
            if (self.strokes or self.told < len(self.written)) and not self.ticking:
                self.ticking = True
                self.win.add_tick_callback(self.tick)
        else:
            self.present(done)

    def draw(self, w, c):
        if self.waiting:
            frame = w.get_frame_clock().get_frame_counter()
            for entry in self.waiting:
                if entry[1] is None:
                    entry[1] = frame
        if self.away:
            c.set_operator(cairo.OPERATOR_CLEAR)
            c.paint()
            return True
        self.render(c, w.get_allocated_width(), w.get_allocated_height(), time.monotonic())
        return True

    def layer(self, scale, now):
        """The marks alone, for the phone: a surface as large as the window times scale."""
        W, H = self.win.get_allocated_width(), self.win.get_allocated_height()
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, round(W * scale), round(H * scale))
        c = cairo.Context(surface)
        c.scale(scale, scale)
        for s in self.strokes:
            if p := s.progress(now):
                paint(c, s, s.geometry(W, H), p)
        self.labels(c, W, H, now)
        return surface

    def render(self, c, W, H, now):
        if not self.visible:
            c.set_operator(cairo.OPERATOR_CLEAR)
            c.paint()
            c.set_operator(cairo.OPERATOR_OVER)
            return
        key = (W, H, c.get_target().get_device_scale())
        if not self.cache or self.cache[0] != key:
            self.cache = key, c.get_target().create_similar(cairo.CONTENT_COLOR_ALPHA, W, H)
            self.cached = 0
        cache = self.cache[1]
        # The newest stroke may still be growing, so it waits before it is cached.
        while self.cached < len(self.strokes):
            s = self.strokes[self.cached]
            settled = 1 if self.cached == len(self.strokes) - 1 else 0
            if now < s.end + settled:
                break
            paint(cairo.Context(cache), s, s.geometry(W, H), 1)
            self.cached += 1
        c.set_operator(cairo.OPERATOR_SOURCE)
        c.set_source_surface(cache, 0, 0)
        c.paint()
        c.set_operator(cairo.OPERATOR_OVER)
        for s in self.strokes[self.cached :]:
            p = s.progress(now)
            if p > 0:
                paint(c, s, s.geometry(W, H), p)
        self.labels(c, W, H, now)
        self.card(c, W, H)

    def labels(self, c, W, H, now):
        taken = []
        marked = [s.geometry(W, H)["marked"] for s in self.strokes]
        # Labels with a given spot first, so that the others keep clear of them.
        for i, s in sorted(enumerate(self.strokes), key=lambda e: "spot" not in e[1].opts):
            op, label = s.mark[0], s.mark[2]
            if op == "step":
                first, _, rest = label.partition(" ")
                label = rest if first.isdigit() else label
            if not label or op == "text" or s.progress(now) < 1:
                continue
            geo = s.geometry(W, H)
            layout = text_layout(c, label, 13)
            tw, th = layout.get_pixel_size()
            x0, y0, x1, y1 = geo["target"]
            if op == "arrow":  # Name the tail; the tip is what it points at.
                x, y = geo["pts"][0]
                x0, y0, x1, y1 = x, y, x, y
            elif op == "step":
                x0, y0, x1, y1 = x0 - 16, y0 - 16, x1 + 16, y1 + 16
            bw, bh = tw + 16, th + 6
            if geo["spot"]:
                a = max(0, min(W - bw, geo["spot"][0]))
                b = max(0, min(H - bh, geo["spot"][1]))
                u, v = a + bw, b + bh
            else:
                others = marked[:i] + marked[i + 1 :]
                a, b, u, v = place(W, H, bw, bh, (x0, y0, x1, y1), taken + others)
            taken.append((a, b, u, v))
            rounded(c, a, b + 2, u - a, v - b, 7)
            c.set_source_rgba(0, 0, 0, 0.22)
            c.fill()
            rounded(c, a, b, u - a, v - b, 7)
            c.set_source_rgba(0.08, 0.09, 0.12, 0.94)
            c.fill_preserve()
            c.set_source_rgba(*(geo["color"] or geo["fill"])[:3], 0.9)
            c.set_line_width(1.5)
            c.stroke()
            c.move_to(a + 8, b + 3)
            c.set_source_rgb(1, 1, 1)
            PangoCairo.show_layout(c, layout)

    def card(self, c, W, H):
        if not self.written or self.looking:
            return
        layout = PangoCairo.create_layout(c)
        layout.set_font_description(Pango.FontDescription("Sans Semi-Bold 16"))
        layout.set_width(min(int(W * 0.74), BESIDE if self.at else CARD) * Pango.SCALE)
        layout.set_wrap(Pango.WrapMode.WORD_CHAR)
        layout.set_text(self.written[:1600], -1)
        room = [n + more for n, more in zip(layout.get_pixel_size(), (38, 24))]  # Its place has room for all of it, so no word moves while it is written.
        layout.set_text(self.written[: min(1600, self.shown())], -1)
        self.box = layout.get_pixel_size()
        w, h = self.box[0] + 38, self.box[1] + 24
        x, y = self.spot(W, H, *room)
        self.area = int(x) - 2, int(y) - 2, math.ceil(room[0]) + 4, math.ceil(room[1]) + 4
        rounded(c, x, y, w, h, 15)
        c.set_source_rgba(0.04, 0.05, 0.08, 0.89)
        c.fill()
        c.save()
        rounded(c, x, y, w, h, 15)
        c.clip()
        c.move_to(x + 19, y + 12)
        c.set_source_rgb(1, 1, 1)
        PangoCairo.show_layout(c, layout)
        c.restore()

    def survey(self):
        """Look where the screen is free. The picture is small and stays in this process."""
        output = self.output and not self.away and self.output()
        self.chosen = None
        if not output:
            self.full = None
            return
        x, y, w, h = self.area or (0, 0, 0, 0)
        hidden = self.written and self.area and (x // CELL, y // CELL, (x + w) // CELL + 1, (y + h) // CELL + 1)
        look, old = object(), self.full
        self.looking = look

        def grab():
            full = None
            with suppress(OSError, sp.SubprocessError, TypeError, ValueError):
                cmd = ["grim", "-o", output, "-s", str(1 / CELL), "-t", "ppm", "-"]
                full = busy(sp.run(cmd, capture_output=True, timeout=0.5, check=True).stdout, old, hidden)
            GLib.idle_add(self.surveyed, look, full)

        threading.Thread(target=grab, daemon=True).start()

    def surveyed(self, look, full):
        if self.looking is look:
            self.looking, self.full, self.chosen = False, full, None
            self.win.queue_draw()

    def spot(self, W, H, w, h):
        """The top left corner for the card: where it hides least, near its usual place or what it is about."""
        at = self.at and [n * s for n, s in zip(self.at, (W, H, W, H))]
        if at and len(at) == 2:  # Somebody wants it right there.
            return max(6, min(W - w - 6, at[0] - w / 2)), max(6, min(H - h - 6, at[1] - h / 2))
        keep = [s.geometry(W, H)["marked"] for s in self.strokes]
        if self.bar:
            keep.append(self.bar())
        x0, y0, x1, y1 = near = (at[0], at[1], at[0] + at[2], at[1] + at[3]) if at else (0, 0, 0, 0)
        if at:
            keep.append(near)
        key = W, H, w, h, near, keep
        if self.chosen == key:
            return self.corner
        home = (W - w) / 2, H - h - max(64, H * 0.09) + 12
        full = self.full
        rows, columns = (len(full) - 1, len(full[0]) - 1) if full else (0, 0)

        def cost(x, y):
            hit = sum(max(0, min(x + w, u + 12) - max(x, a - 12)) * max(0, min(y + h, v + 12) - max(y, b - 12)) for a, b, u, v in keep)
            hides = 0
            if full:
                a, b = int(x * columns / W), int(y * rows / H)
                u, v = min(columns, math.ceil((x + w) * columns / W)), min(rows, math.ceil((y + h) * rows / H))
                hides = (full[v][u] - full[b][u] - full[v][a] + full[b][a]) / max(1, (u - a) * (v - b))
            if at:
                far = math.hypot(max(x0 - x - w, x - x1, 0), max(y0 - y - h, y - y1, 0))
            else:
                far = math.hypot(x - home[0], y - home[1]) / 2
            return 3 * bool(hit) + 9 * hit / (w * h) + 2 * hides + far / math.hypot(W, H)

        right, low = max(6, W - w - 6), max(6, H - h - 6)
        step = 2 * CELL
        spots = [(x, y) for x in [*range(6, int(right), step), right] for y in [*range(6, int(low), step), low]]
        usual = max(6, min(right, home[0])), max(6, min(low, home[1]))
        best = min([usual, *spots], key=lambda s: cost(*s))
        if self.chosen and self.chosen[4] == near:  # The text has grown: it only moves for a good reason.
            now = usual if self.usual else (max(6, min(right, self.corner[0])), max(6, min(low, self.corner[1])))
            if cost(*now) < cost(*best) + 0.3:
                best = now
        self.corner, self.chosen, self.usual = best, key, best == usual
        return best
