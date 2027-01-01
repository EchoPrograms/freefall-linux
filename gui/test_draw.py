"""Offline drawing checks, on system Python: python3 test_draw.py"""

import asyncio
import math
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.append(
    str(HERE.parent / "squashfs-root/python/lib/python3.12/site-packages")
)

import cairo
import overlay
import sketch


class Window:
    def get_allocated_width(self):
        return 1920

    def get_allocated_height(self):
        return 1200

    def __getattr__(self, key):
        return lambda *args: False


def ink():
    out = overlay.Ink.__new__(overlay.Ink)
    out.away = False
    out.win = Window()
    out.reset()
    return out


class Parser(unittest.TestCase):
    def test_lines(self):
        marks = sketch.parse_art(
            "# plan\n```\nfill #f00/#300 0 0 100 0 50 90\nline #333 6 1 2 30 40\n"
            "oval #fc0 500 500 40\ntext #000 30 10 20 Sun rays\n"
            "click 10 20\nfill red 0 0 1 1 2 2\nline #333 6 1 2 x 4\n"
            "line #333 6 1 2 9999 4\n"
        )
        self.assertEqual([m[0] for m in marks], ["shape", "stroke", "ellipse", "text"])
        self.assertEqual(marks[0][3]["color"], "#300")
        self.assertEqual(marks[2][1], [460, 460, 80, 80])
        self.assertEqual(marks[3][2], "Sun rays")
        self.assertEqual(marks[0][3]["at"], sketch.AT)

    def test_no_secret_prompts(self):
        self.assertEqual(sketch.parse_art("text #000 30 1 2 Enter your password"), [])

    def test_partial_and_cut_off(self):
        raw = "line #333 6 100 100 200 200 300 30"
        self.assertEqual(sketch.parse_art(raw, partial=True)[0][1], [100, 100, 200, 200])
        self.assertEqual(sketch.parse_art(raw)[0][1], [100, 100, 200, 200, 300, 30])
        self.assertEqual(sketch.parse_art("fill #333 1 1 90 1 50 90", partial=True), [])

    def test_limits_and_place(self):
        many = sketch.parse_art("line #333 6 1 2 30 40\n" * 150)
        self.assertEqual(len(many), sketch.MAX_STROKES)
        long = sketch.parse_art("edge #333 6 " + "1 2 " * 90)
        self.assertEqual(len(long[0][1]), 2 * sketch.MAX_POINTS)
        placed = sketch.parse_art("at 90 0 30 30\noval #fc0 500 500 40\n")
        self.assertEqual(placed[0][3]["at"], [70, 0, 30, 30])


class Geometry(unittest.TestCase):
    def test_smooth_does_not_overshoot(self):
        square = [(0, 0), (100, 0), (100, 100), (0, 100)]
        out = overlay.smooth(square, closed=True)
        self.assertTrue(all(-25 < v < 125 for p in out for v in p))
        uneven = overlay.smooth([(0, 0), (2, 0), (100, 0), (101, 0)])
        self.assertTrue(all(abs(y) < 1e-6 for x, y in uneven))
        self.assertTrue(all(a[0] <= b[0] + 1e-6 for a, b in zip(uneven, uneven[1:])))
        vee = overlay.smooth([(0, 0), (50, 100), (60, 0)])
        self.assertLessEqual(max(y for x, y in vee), 100.001)

    def test_cut(self):
        pts = [(0, 0), (10, 0), (10, 10)]
        self.assertEqual(overlay.cut(pts, overlay.measure(pts), 15)[-1], (10, 5))


class Queue(unittest.TestCase):
    def test_overlap_and_lag(self):
        screen = ink()
        now = time.monotonic()
        screen.show(dict(id=1, ink=sketch.parse_art("line #333 6 0 0 900 900\n" * 60)))
        s = screen.strokes
        self.assertLessEqual(s[-1].end - now, overlay.LAG + 0.05)
        self.assertTrue(all(a.end <= b.end for a, b in zip(s, s[1:])))
        self.assertTrue(s[1].start < s[0].end)

    def test_compression_keeps_progress(self):
        screen = ink()
        screen.add(["stroke", [0, 0, 900, 0], "", {}], (1, 1), False, 0)
        screen.add(["stroke", [0, 0, 900, 0], "", {}], (1, 1), False, 0)
        before = screen.strokes[0].progress(0.3)
        screen.schedule(0.3)
        self.assertAlmostEqual(screen.strokes[0].progress(0.3), before)
        self.assertLessEqual(screen.strokes[-1].end, 0.3 + overlay.LAG + 1e-9)

    def test_growing_stroke(self):
        screen = ink()
        first = sketch.parse_art("line #333 6 0 0 300 0 ", partial=True)
        longer = sketch.parse_art("line #333 6 0 0 300 0 600 0 ", partial=True)
        screen.show(dict(id=1, ink=first))
        stroke = screen.strokes[0]
        stroke.start, stroke.end = time.monotonic() - 1, time.monotonic() - 0.5
        screen.show(dict(id=1, ink=longer))
        self.assertEqual(screen.strokes, [stroke])
        self.assertAlmostEqual(stroke.progress(time.monotonic()), 0.5, delta=0.05)

    def test_snapshots_and_erase(self):
        screen = ink()
        box = ["box", [10, 10, 50, 50], "", {"id": "a"}]
        ring = ["circle", [900, 900, 20], "", {}]
        for marks in ([box], [box, ring], [box, ring]):
            screen.show(dict(id=1, size=[1920, 1200], ink=marks))
        self.assertEqual(len(screen.strokes), 2)
        screen.show(dict(id=2, ink=[]))
        self.assertEqual(len(screen.strokes), 2)
        edit = dict(verb="erase", args=dict(x=0, y=0, w=100, h=100))
        screen.show(dict(id=2, size=[1920, 1200], ink=[ring], edit=edit))
        self.assertEqual([s.mark[0] for s in screen.strokes], ["circle"])
        screen.show(None)
        self.assertFalse(screen.visible)


class Render(unittest.TestCase):
    def test_every_kind_and_cache(self):
        screen = ink()
        marks = sketch.parse_art(
            sketch.PROMPT.split('balloon":\n')[1]
            + "\narrow #000 8 1 1 50 90 200 100\ntext #000 40 9 9 hi\n"
        )
        marks += [
            [op, coords, "3 tag", {}]
            for op, coords in (
                ("box", [1, 1, 90, 90]),
                ("circle", [50, 50, 20]),
                ("ellipse", [1, 1, 90, 40]),
                ("arrow", [1, 1, 90, 90]),
                ("line", [1, 1, 90, 90]),
                ("marker", [1, 1, 90, 9]),
                ("pen", [5, 5]),
                ("point", [9, 9]),
                ("step", [99, 99]),
                ("label", [1919, 1199]),
            )
        ]
        screen.show(dict(id=1, size=[1920, 1200], ink=marks))
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 1920, 1200)
        now = time.monotonic()
        for later in (0.05, 0.2, 0.4, 5):
            screen.render(cairo.Context(surface), 1920, 1200, now + later)
        self.assertEqual(screen.cached, len(marks))


def mark(how, on, **opts):
    op = {"highlight": "box", "box": "box", "circle": "ellipse", "arrow": "arrow"}.get(how, "line")
    x, y, w, h = on
    coords = [x - 60, y + 45, x - 3, y + h] if how == "arrow" else list(on)
    return [op, coords, opts.pop("label", ""), dict(on=list(on), how=how, **opts)]


def geometry(m):
    return overlay.Stroke(m, (1920, 1200), False, 0, 1).geometry(1920, 1200)


class TextMarks(unittest.TestCase):
    ON = [500, 400, 80, 13]

    def test_each_how(self):
        g = {
            how: geometry(mark(how, self.ON))
            for how in ("highlight", "box", "circle", "underline", "cross", "arrow")
        }
        self.assertEqual(g["highlight"]["band"], (497, 398, 86, 17))
        self.assertEqual(g["highlight"]["color"], overlay.MARKER)
        self.assertEqual(g["highlight"]["target"], (497, 398, 583, 415))
        red = geometry(mark("highlight", self.ON, color="#ff0000"))
        self.assertEqual(red["color"][:3], (1, 0, 0))
        self.assertEqual(g["box"]["target"], (496, 397, 584, 416))
        x0, y0, x1, y1 = g["circle"]["target"]
        self.assertTrue(y0 == 395 and y1 == 418 and 484 < x0 < 496)
        # Every corner of the letters is inside the circle.
        for u, v in ((40, 6.5), (-40, -6.5)):
            self.assertLess(
                abs(u / ((x1 - x0) / 2)) ** 2.6 + abs(v / ((y1 - y0) / 2)) ** 2.6, 1
            )
        self.assertEqual(g["underline"]["pts"], [(497, 415), (583, 415)])
        self.assertEqual(g["cross"]["pts"], [(497, 406.5), (583, 406.5)])
        self.assertEqual(g["underline"]["marked"], (497, 400, 583, 415))
        self.assertEqual(g["arrow"]["marked"], (500, 400, 580, 413))
        self.assertTrue(all(2 <= v["width"] <= 2.6 for k, v in g.items() if k != "highlight"))
        self.assertGreater(geometry(mark("box", [0, 0, 400, 60]))["width"], 4)

    def test_small_rings_are_thin_and_large_ones_unchanged(self):
        small = geometry(["box", [10, 10, 28, 28], "", {}])
        large = geometry(["box", [10, 10, 300, 200], "", {}])
        self.assertEqual((small["width"], small["thin"]), (2, 0.4))
        self.assertEqual((large["width"], large["thin"]), (4.5, 1))
        art = geometry(["ellipse", [10, 10, 28, 28], "", {"at": [0, 0, 100, 100]}])
        self.assertEqual(art["thin"], 1)

    def test_eighty_marks_in_reading_order(self):
        screen = ink()
        marks = [
            mark("highlight", [100 + 90 * (i % 8), 100 + 20 * (i // 8), 60, 13])
            for i in range(80)
        ]
        now = time.monotonic()
        screen.show(dict(id=1, size=[1920, 1200], ink=marks[::-1]))
        s = screen.strokes
        self.assertEqual([k.mark for k in s], marks)
        self.assertLessEqual(s[-1].end - now, overlay.LAG + 0.05)
        self.assertTrue(all(a.start <= b.start and a.end <= b.end for a, b in zip(s, s[1:])))

    def boxes(self, marks):
        """Where the labels were drawn."""
        screen = ink()
        screen.show(dict(id=1, size=[1920, 1200], ink=marks))
        out, real = [], overlay.rounded
        overlay.rounded = lambda c, x, y, w, h, r: out.append((x, y, x + w, y + h))
        try:
            surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 1920, 1200)
            screen.labels(cairo.Context(surface), 1920, 1200, time.monotonic() + 5)
        finally:
            overlay.rounded = real
        return out[1::2]  # Each label: its shadow, then itself.

    def test_spot_and_avoidance(self):
        noted = mark("box", self.ON, label="note", spot=[700, 50])
        self.assertEqual(self.boxes([noted])[0][:2], (700, 50))
        far = self.boxes([mark("box", self.ON, label="note", spot=[5000, -9])])[0]
        self.assertEqual((far[2], far[1]), (1920, 0))
        above = [500, 370, 80, 13]  # Where the label would go by itself.
        a, b, u, v = self.boxes([mark("box", self.ON, label="note"), mark("highlight", above)])[0]
        x0, y0, x1, y1 = geometry(mark("highlight", above))["marked"]
        self.assertFalse(a < x1 and u > x0 and b < y1 and v > y0)

    def test_card_moves_off_marks(self):
        for on, moved in (([900, 1040, 80, 13], True), ([900, 300, 80, 13], False)):
            screen = ink()
            screen.show(dict(id=1, ink=[mark("highlight", on)], size=[1920, 1200], written="hi"))
            x, y = screen.spot(1920, 1200, 200, 50)
            self.assertEqual((x, y) != (860, 1200 - 50 - 96), moved)
            self.assertGreater(y, 800)  # No further than it must.
            a, b, u, v = geometry(mark("highlight", on))["marked"]
            self.assertFalse(a < x + 200 and u > x and b < y + 50 and v > y)

    def test_card_fits_what_is_written(self):
        screen, c, now = ink(), cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1920, 1200)), 100.0
        painted, corners, real, clock = [], [], overlay.rounded, overlay.time.monotonic
        show = overlay.PangoCairo.show_layout
        overlay.rounded = lambda c, x, y, w, h, r: (painted.append((w - 38, h - 24)), corners.append((x, y)), real(c, x, y, w, h, r))
        overlay.PangoCairo.show_layout = lambda c, l: sizes.append(l.get_pixel_size())
        overlay.time.monotonic, sizes = lambda: now, []
        try:
            screen.show(dict(id=1, written="Some words that go on for a while. " * 12))
            going = True
            while going:
                screen.card(c, 1920, 1200)
                now += 1 / 60
                going = screen.tick(screen.win, None)
            screen.card(c, 1920, 1200)
        finally:
            overlay.rounded, overlay.PangoCairo.show_layout, overlay.time.monotonic = real, show, clock
        boxes = painted[::2]
        self.assertLess(boxes[0][0], 80)  # One word.
        self.assertEqual(boxes[-1], sizes[-1])
        self.assertGreater(len({h for _, h in boxes}), 4)  # Line by line.
        self.assertEqual(boxes, sizes)  # Never any empty space.
        self.assertEqual(len(set(corners)), 1)  # No word moves.

    def test_card_finds_free_space(self):
        def screenshot(*full):
            """Text, as it looks in a small picture, in these cells: left, top, right, bottom."""
            light = lambda x, y: 90 if (x + y) % 2 and any(a <= x < u and b <= y < v for a, b, u, v in full) else 30
            return b"P6\n192 120\n255\n" + bytes(light(x, y) for y in range(120) for x in range(192) for _ in range(3))

        def spot(size, *full, at=None, screen=None):
            screen = screen or ink()
            screen.at, screen.full = at and [n / s for n, s in zip(at, (1920, 1200) * 2)], overlay.busy(screenshot(*full))
            x, y = screen.spot(1920, 1200, *size)
            hides = sum(a * 10 < x + size[0] and u * 10 > x and b * 10 < y + size[1] and v * 10 > y for a, b, u, v in full)
            return x, y, hides

        self.assertEqual(spot((800, 100)), (560, 1004, 0))  # Nothing in the way: where it always is.
        self.assertEqual(spot((800, 100), (0, 0, 192, 90)), (560, 1004, 0))
        x, y, hides = spot((800, 100), (0, 80, 192, 120))
        self.assertTrue(y > 600 and not hides, (x, y))
        self.assertEqual(spot((400, 300), (0, 0, 140, 120))[2], 0)  # A free strip at the side.
        button = [1000, 600, 100, 30]
        x, y, hides = spot((400, 100), (0, 0, 192, 59), (0, 76, 192, 120), at=button)
        self.assertTrue(not hides and (x >= 1100 or x + 400 <= 1000), (x, y))  # Beside it, in the free band.
        # It keeps its place while the text grows.
        screen = ink()
        first = spot((300, 50), (0, 80, 192, 120), screen=screen)
        self.assertEqual(spot((300, 110), (0, 80, 192, 120), screen=screen)[0], first[0])
        # Under the last card is what was there before it, not the card.
        before = overlay.busy(screenshot())
        self.assertEqual(overlay.busy(screenshot((50, 50, 60, 60)), before, (49, 49, 61, 61))[-1][-1], 0)
        self.assertGreater(overlay.busy(screenshot((50, 50, 60, 60)))[-1][-1], 90)

    def test_text_is_written_word_by_word(self):
        screen, surface = ink(), cairo.ImageSurface(cairo.FORMAT_ARGB32, 1920, 1200)
        seen, layout, whole = [], overlay.PangoCairo.show_layout, "Paris is the capital of France, and its largest city."
        overlay.PangoCairo.show_layout = lambda c, l: seen.append((l.get_text(), screen.box[0]))
        now, clock = 100.0, overlay.time.monotonic
        overlay.time.monotonic = lambda: now
        try:
            for text in (whole[:14], whole):  # The model is still writing, then it is done.
                screen.show(dict(id=1, written=text))
                screen.card(cairo.Context(surface), 1920, 1200)
                for _ in range(12 if text != whole else 200):
                    now += 1 / 60
                    going = screen.tick(screen.win, None)
                    screen.card(cairo.Context(surface), 1920, 1200)
                    if not going:
                        break
        finally:
            overlay.PangoCairo.show_layout, overlay.time.monotonic = layout, clock
        self.assertFalse(going)
        self.assertEqual((seen[0][0], seen[-1][0]), ("Paris", whole))
        self.assertGreater(len({t for t, _ in seen}), 8)
        self.assertLess(now, 101.5)
        for (a, w), (b, v) in zip(seen, seen[1:]):
            self.assertTrue(b.startswith(a) and v >= w, (a, b))  # It only grows.
            self.assertTrue(whole.startswith(b) and (b + " ").count(" ") - (a + " ").count(" ") <= 1, (a, b))
        self.assertGreater(screen.since, 100.4)  # The time to read it counts from the last word.

    def test_card_goes_where_it_was_sent(self):
        def spot(at, bar=None):
            screen = ink()
            screen.show(dict(id=1, size=[960, 600], written="hi", at=at))
            screen.bar = bar and (lambda: bar)
            x, y = screen.spot(1920, 1200, 400, 100)
            return x, y, x + 400, y + 100

        self.assertEqual(spot([480, 300]), (760, 550, 1160, 650))
        self.assertEqual(spot([959, 0]), (1514, 6, 1914, 106))  # All of it stays on the screen.
        for x, y, w, h in ((450, 300, 60, 20), (0, 0, 100, 20), (900, 560, 60, 40), (100, 0, 50, 600)):
            a, b, u, v = spot([x, y, w, h])
            self.assertFalse(a < 2 * (x + w) and u > 2 * x and b < 2 * (y + h) and v > 2 * y, (x, y))
            self.assertTrue(a >= 6 and b >= 6 and u <= 1914 and v <= 1194)
        top = spot([450, 0, 60, 15], (660, 34, 1260, 81))
        self.assertFalse(top[0] < 1260 and top[2] > 660 and top[1] < 81)  # Not under the bar.
        screen = ink()
        screen.show(dict(id=1, size=[960, 600], written="hi", at=[1, 1]))
        screen.show(dict(id=2, written="Next."))
        self.assertIsNone(screen.at)


class Shown(Window):
    """A mapped window with a frame clock that the test turns by hand."""

    def __init__(self):
        self.mapped, self.frame, self.complete, self.ticks = True, 0, set(), []

    def get_mapped(self):
        return self.mapped

    get_visible = get_mapped

    def show_all(self):
        self.mapped = True

    def hide(self):
        self.mapped = False

    def add_tick_callback(self, fn, *args):
        self.ticks.append((fn, args))

    def get_frame_clock(self):
        return self

    def get_frame_counter(self):
        return self.frame

    def get_timings(self, n):
        done = n in self.complete
        return type("T", (), {"get_complete": lambda t: done})()

    def turn(self, screen, presented=True):
        self.frame += 1
        self.ticks = [(f, a) for f, a in self.ticks if f(self, self, *a)]
        screen.draw(self, cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1920, 1200)))
        if presented:
            self.complete.add(self.frame)


class Clear(unittest.TestCase):
    def setUp(self):
        self.limits, self.real = [], overlay.GLib.timeout_add
        overlay.GLib.timeout_add = lambda ms, fn, *a: self.limits.append((ms, fn, a))
        self.screen = ink()
        self.screen.win = self.win = Shown()
        self.screen.show(dict(id=1, ink=[["box", [10, 10, 50, 50], "", {}]], written="hi", keep=True))
        self.calls = []

    def tearDown(self):
        overlay.GLib.timeout_add = self.real

    def done(self):
        self.calls.append(self.win.mapped)

    def test_done_after_the_empty_frame_is_presented(self):
        self.screen.clear(self.done)
        self.win.turn(self.screen, presented=False)
        self.win.turn(self.screen, presented=False)
        self.assertEqual((self.calls, self.win.mapped), ([], True))
        self.win.complete.add(self.screen.waiting[0][1])
        self.win.turn(self.screen)
        self.assertEqual((self.calls, self.win.mapped), ([False], False))
        self.screen.clear(self.done)  # Nothing on screen: at once.
        self.assertEqual(len(self.calls), 2)

    def test_time_limit(self):
        self.screen.clear(self.done)
        for ms, fn, args in self.limits:
            self.assertEqual(ms, 150)
            fn(*args)
            fn(*args)
        self.assertEqual(self.calls, [False])

    def test_show_in_between_wins(self):
        self.screen.clear(self.done)
        self.screen.show(dict(id=2, ink=[["box", [90, 90, 50, 50], "", {}]]))
        for _ in range(3):
            self.win.turn(self.screen)
        self.assertEqual((self.calls, self.win.mapped, len(self.screen.strokes)), ([True], True, 1))

    def test_hide_text_and_edits(self):
        screen = self.screen
        self.assertTrue(screen.keep and screen.since)
        since = screen.since
        screen.show(dict(id=1, ink=screen.snapshot, written="hi"))
        self.assertEqual((screen.keep, screen.since), (False, since))
        screen.hide_text(self.done)
        self.assertEqual((screen.written, screen.since, len(screen.strokes)), ("", None, 1))
        for _ in range(3):
            self.win.turn(screen)
        self.assertEqual(self.calls, [True])
        screen.show(dict(id=1, ink=[], edit=dict(verb="clear", args={})), self.done)
        for _ in range(3):
            self.win.turn(screen)
        self.assertEqual(self.calls, [True, False])


class Pictures(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name) / "pictures"
        self.dir.mkdir()
        self.screen = ink()

    def image(self, box, size=(200, 100), alpha=False, name="a"):
        png = self.dir / f"{name}.png"
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32 if alpha else cairo.FORMAT_RGB24, *size)
        c = cairo.Context(surface)
        c.set_source_rgba(1, 0, 0, 0.5 if alpha else 1)
        c.paint()
        surface.write_to_png(str(png))
        return ["image", box, "", dict(path=str(png), subject="cat.png")]

    def show(self, marks, **more):
        self.screen.show(dict(id=1, size=[1920, 1200], ink=marks, **more))

    def target(self):
        (stroke,) = self.screen.strokes
        return stroke.geometry(1920, 1200)["target"]

    def pixel(self, x, y):
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 1920, 1200)
        self.screen.render(cairo.Context(surface), 1920, 1200, time.monotonic() + 5)
        surface.flush()
        at = y * surface.get_stride() + x * 4
        b, g, r, a = bytes(surface.get_data()[at : at + 4])
        return r, g, b, a

    def test_fit(self):
        self.show([self.image([100, 100, 400, 0])])
        self.assertEqual(self.target(), (100, 100, 500, 300))
        self.screen.reset()
        self.show([self.image([100, 100, 400, 400])])
        self.assertEqual(self.target(), (100, 200, 500, 400))
        self.screen.reset()
        self.show([self.image([-50, 1100, 400, 100])])
        self.assertEqual(self.target(), (50, 1100, 250, 1200))

    def test_pixels_and_border(self):
        self.show([self.image([100, 100, 400, 0])])
        for x, y in ((100, 100), (300, 200), (499, 299)):
            self.assertEqual(self.pixel(x, y), (255, 0, 0, 255))
        self.assertGreater(self.pixel(99, 200)[3], 0)  # The border of an opaque picture.
        for x, y in ((97, 200), (502, 200), (300, 97), (300, 302)):
            self.assertEqual(self.pixel(x, y), (0, 0, 0, 0))
        self.screen.reset()
        self.show([self.image([100, 100, 400, 0], alpha=True)])
        self.assertIn(self.pixel(300, 200)[3], (127, 128))
        self.assertEqual(self.pixel(99, 200), (0, 0, 0, 0))

    def test_once_move_undo_erase(self):
        first = self.image([100, 100, 400, 0])
        for _ in range(3):
            self.show([first])
        self.assertFalse(Path(first[3]["path"]).exists())
        self.assertEqual(len(self.screen.strokes), 1)
        ref = self.screen.strokes[0].ref
        self.assertEqual(self.screen.inventory()[0][:3], ["@" + ref, "image", "cat.png"])
        move = lambda ref: dict(verb="move", args=dict(id=ref, box=[600, 500, 100, 0]))
        self.show([first], edit=move("ff99"))
        self.assertEqual((self.target(), len(self.screen.history)), ((100, 100, 500, 300), 1))
        self.show([first], edit=move(ref))
        self.show([first])
        self.assertEqual(self.target(), (600, 500, 700, 550))
        self.assertEqual(self.screen.strokes[0].ref, ref)
        self.assertEqual(self.pixel(300, 200), (0, 0, 0, 0))
        self.assertEqual(self.pixel(650, 525), (255, 0, 0, 255))
        self.screen.undo()
        self.assertEqual(self.target(), (100, 100, 500, 300))
        self.assertEqual(self.pixel(300, 200), (255, 0, 0, 255))
        self.screen.undo()
        self.assertEqual(self.screen.strokes, [])
        self.show([first, self.image([0, 0, 50, 0], name="b")])
        ref = self.screen.strokes[0].ref
        self.show([], edit=dict(verb="erase", args=dict(id=ref)))
        self.assertEqual(self.screen.strokes, [])

    def test_missing_file(self):
        self.show([["image", [0, 0, 100, 0], "", dict(path=str(self.dir / "none.png"), subject="x")]])
        self.assertEqual((self.screen.strokes, self.screen.inventory()), ([], []))


class Stream(unittest.TestCase):
    def test_cumulative_emits(self):
        class Model:
            name = "fake"

            async def stream(self, messages, images=()):
                for delta in ("line #333 6 0 0 ", "50 50 ", "90 9\noval #f00 1", " 1 5"):
                    yield delta
                    await asyncio.sleep(0.07)

        calls = []
        out = asyncio.run(
            sketch.draw(Model(), "x", lambda ink, done: calls.append((len(ink), done)))
        )
        self.assertEqual(calls[-1], (2, True))
        self.assertIn((1, False), calls)
        self.assertEqual(len(out), 2)


if __name__ == "__main__":
    unittest.main()
