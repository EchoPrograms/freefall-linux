"""Do cleared drawings stay visible to a screenshot? grim starts as soon as clear() reports done."""
import io, random, subprocess as sp, sys, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gui"))
sp.run(["hyprctl", "eval", "hl.config({ animations = { enabled = true } })"])
import overlay
from overlay import Gtk, Gdk
from gi.repository import GLib
from PIL import Image

ROUNDS = 20
ink = overlay.Ink(Gdk.Display.get_default().get_monitor(0))
box = ["box", [300, 300, 600, 400], "", {"width": 60}]


def red():
    d = sp.run(["grim", "-t", "ppm", "-"], capture_output=True).stdout
    im = Image.open(io.BytesIO(d)).convert("RGB").resize((192, 120), Image.NEAREST)
    rgb = im.tobytes()
    return sum(1 for r, g in zip(rgb[::3], rgb[1::3]) if r > g + 25)


def later(ms, fn):
    GLib.timeout_add(int(ms), lambda: fn() and False)


def shot(then):
    """A screenshot that does not block the main loop."""
    threading.Thread(target=lambda: GLib.idle_add(lambda n: then(n) and False, red())).start()


took, left, seen = [], [], []


def go(n=0):
    if n == ROUNDS:
        return again()
    wait = 0 if n == 0 else random.choice((5, 20, 60, 150, 300, random.uniform(0, 500), 1200))
    ink.show(dict(id=n, size=[1920, 1200], ink=[box]))

    def clear():
        t0 = time.monotonic()

        def done():
            took.append(round((time.monotonic() - t0) * 1000, 1))
            shot(after)

        def after(px):
            left.append(px)
            later(random.uniform(0, 300), lambda: go(n + 1))

        ink.clear(done)

    def look():  # The long rounds also prove that the marks were on screen.
        shot(lambda px: (seen.append(px), clear()))

    later(wait, look if wait == 1200 else clear)


def again():
    """A show() between a clear and its done() wins."""
    ink.show(dict(id=100, size=[1920, 1200], ink=[box]))

    def swap():
        ink.clear(lambda: called.append(1))
        ink.show(dict(id=101, size=[1920, 1200], ink=[box]))
        later(1000, lambda: shot(end))

    def end(px):
        print("show after clear: red", px, "done called", len(called), "mapped", ink.win.get_mapped())
        Gtk.main_quit()

    called = []
    later(500, swap)


go()
Gtk.main()
print("red left after done, per round:", left)
print("red seen before clear (long rounds):", seen)
print("done ms:", took, "max", max(took), "median", sorted(took)[len(took) // 2])
