"""Screen-only art. Parse its own stroke lines into ink, never into desktop input."""

import asyncio
import io
import itertools
import re
import time

from PIL import Image
from freefall.draw import asks_for_secret

PROMPT = """You are an illustrator. Draw what is asked as colourful vector art, one stroke per line, on a 1000 x 1000 canvas (x right, y down). Output only stroke lines: no prose, no markdown, no tools.

fill COLOR x y x y ...        closed shape with smooth curves, filled
poly COLOR x y x y ...        closed shape with straight sides and sharp corners, filled
oval COLOR cx cy rx ry        filled ellipse (circle: rx = ry)
line COLOR W x y x y ...      smooth pen stroke of width W through the points
edge COLOR W x y x y ...      straight segments with sharp corners
ring COLOR W cx cy rx ry      ellipse outline
wash COLOR W x y x y ...      soft see-through broad brush, W 30-90, only for sky, water or glow
arrow COLOR W x y x y ...     smooth stroke with a head at the last point
text COLOR SIZE x y words     label centred at x y

COLOR is #rgb. For fill, poly and oval, #f80/#520 also draws a dark outline: prefer this to drawing the outline again.
Points are on the curve itself, in order around the shape. A smooth shape needs only 4 to 10; write no more points than it needs. To close a line, repeat its first point.

Method:
1. Picture the whole composition first. Make the subject big and centred (use about 100 to 900) with true proportions.
2. Parts must connect: place each part by the coordinates of the part it touches. A leg starts inside the body, a wheel's centre is where the frame ends, a mast meets the hull, everything stands on the same ground.
3. Paint back to front, because later strokes cover earlier ones: big filled shapes, then shading and lighter patches, then dark linework, then highlights and small details.
4. Give it the features that make it unmistakable. Use several related shades, not one flat colour.
5. The drawing floats over the user's screen: never fill the whole canvas and add no background box. Scenery only where the request is a scene, else at most a little ground or a shadow.
6. 20 to 45 lines; fewer for a simple thing. No title or caption: text only for diagrams or when asked, with labels clear of shapes and of each other.

If the request names a place or size on the screen, first write: at X Y W H (percent of the screen, for example "at 2 4 30 35" is top left and small). Otherwise do not write it.

Example, "a hot air balloon":
wash #9cf 90 60 180 400 140 700 200 950 150
wash #9cf 80 80 340 300 310
oval #fff 190 250 85 32
oval #fff 240 230 60 40
fill #7b4 0 860 220 780 450 850 700 760 1000 840 1000 1000 0 1000
fill #594 0 930 300 870 600 940 1000 890 1000 1000 0 1000
fill #e43/#822 500 80 690 140 760 310 700 470 570 620 430 620 300 470 240 310 310 140
fill #fb3 500 80 600 150 630 320 590 480 540 620 460 620 410 480 370 320 400 150
fill #fe8 500 80 545 180 555 340 530 500 510 620 490 620 470 500 445 340 455 180
line #822 4 310 140 280 320 340 480 430 620
line #fff 9 320 210 290 290 295 360
poly #c73/#631 450 700 550 700 535 775 465 775
edge #642 4 430 620 455 700
edge #642 4 570 620 545 700
edge #642 3 490 622 490 700
line #852 6 455 722 500 728 545 722
line #852 6 462 750 500 756 538 750
oval #fa2 500 655 13 22
oval #fe6 500 661 6 11
line #333 4 140 420 165 405 185 425 205 405 230 420
line #333 3 760 210 778 198 790 214 802 198 820 210
fill #385 130 850 165 760 200 850
fill #274 190 870 220 800 250 870
edge #642 6 165 850 165 885
oval #fd4 860 130 55 55
ring #fb3 6 860 130 72 72"""

# A small fast model places parts far better after saying where they go.
PLAN = """
Do not deliberate before answering. At once write one short line starting with # that lists the parts with their positions, then draw exactly that. Never use wash."""

UNDER = """

The picture shows what is on the screen exactly under your canvas: its left edge is x 0, its right edge x 1000, its top y 0, its bottom y 1000. If the drawing belongs to something there, make it fit that in place, size and tilt. Never draw again what is there already. Use colours that stand out from it."""

AT = [0, 15, 100, 70]  # A centred square, 70% of the screen height.
MAX_STROKES = 120
MAX_POINTS = 64
_COLOR = r"#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})"
_PAINT = re.compile(rf"({_COLOR})(?:/({_COLOR}))?")
_NUMBER = re.compile(r"-?\d{1,4}(?:\.\d+)?")
# Verb to overlay mark; these may be shown while their points still arrive.
_LINES = {"line": "stroke", "edge": "line", "wash": "marker", "arrow": "arrow"}
_AREAS = {"fill", "poly", "oval", "ring"}
_seq = itertools.count()


def mark(cmd):
    """A Freefall draw command, as the overlay's annotation mark."""
    a, v = cmd.args, cmd.verb
    label = a.get("label", a.get("text", ""))
    if v in ("pen", "marker", "stroke"):
        coords = [n for pt in a.get("pts", []) for n in pt]
        if not coords:
            coords = [a["x"], a["y"]]
            for dx, dy in a["moves"]:
                coords.extend([coords[-2] + dx, coords[-1] + dy])
    elif v in ("line", "arrow"):
        coords = [a[k] for k in ("x1", "y1", "x2", "y2")]
    elif v in ("highlight", "box", "ellipse", "inspect"):
        coords = [a[k] for k in ("x", "y", "w", "h")]
        if v != "ellipse":
            v = "box"
    elif v == "circle":
        coords = [a["x"], a["y"], a["r"]]
    else:
        coords = [a["x"], a["y"]]
        if v == "step":
            label = f"{a.get('n', a.get('k', ''))} {label}".strip()
        v = v if v == "step" else "point" if v == "point_at" else "label"
    return [
        v,
        coords,
        label,
        {k: a[k] for k in ("color", "width", "id", "speed") if k in a},
    ]


def _numbers(tokens):
    if not all(_NUMBER.fullmatch(t) for t in tokens):
        return None
    out = [round(float(t)) for t in tokens]
    return out if all(-200 <= n <= 1200 for n in out) else None


def _stroke(line, cut):
    """One art line as a mark, or None. `cut`: the line is still being written."""
    tokens = line.split()
    if len(tokens) < 4:
        return None
    verb, paint = tokens[0], _PAINT.fullmatch(tokens[1])
    if not paint or (cut and verb not in _LINES):
        return None
    color, edge = paint.groups()
    if verb == "text":
        nums = _numbers(tokens[2:5])
        words = " ".join(tokens[5:]).strip('"')
        if (
            not nums
            or len(nums) != 3
            or not 0 < len(words) <= 40
            or not words.isprintable()
            or asks_for_secret(words)
        ):
            return None
        size = min(120, max(16, nums[0]))
        return ["text", nums[1:], words, {"color": color, "size": size}]
    if cut and not line[-1].isspace():
        tokens = tokens[:-1]  # The last number may still be missing digits.
    nums = _numbers(tokens[2:])
    if nums is None or edge and verb not in ("fill", "poly", "oval"):
        return None
    if verb in _LINES or verb == "ring":
        if not nums or not 1 <= nums[0] <= 120:
            return None
        width, nums = nums[0], nums[1:]
    opts = {}
    if verb in ("oval", "ring"):
        if len(nums) not in (3, 4) or nums[2] <= 0 or nums[-1] <= 0:
            return None
        x, y, rx, ry = nums[0], nums[1], nums[2], nums[-1]
        op, coords = "ellipse", [x - rx, y - ry, 2 * rx, 2 * ry]
    else:
        coords = nums[: min(len(nums) // 2, MAX_POINTS) * 2]
        if len(coords) < (4 if verb in _LINES else 6):
            return None
        op = _LINES.get(verb, "shape")
        if verb == "poly":
            opts["sharp"] = True
    if verb in _LINES or verb == "ring":
        opts.update(color=color, width=width)
    else:
        opts["fill"] = color
        if edge:
            opts["color"] = edge
    return [op, coords, "", opts]


def parse_art(raw, partial=False):
    """Stroke lines to overlay marks. Anything else is skipped.

    With partial=True the unterminated last line is drawn as far as it goes.
    """
    lines = raw.split("\n")
    ink = []
    at = AT
    for i, line in enumerate(lines):
        cut = partial and i == len(lines) - 1
        tokens = line.split()
        if tokens[:1] == ["at"]:
            box = _numbers(tokens[1:])
            if not cut and not ink and box and len(box) == 4:
                x, y, w, h = box
                w, h = min(100, max(5, w)), min(100, max(5, h))
                at = [min(100 - w, max(0, x)), min(100 - h, max(0, y)), w, h]
            continue
        item = _stroke(line.lstrip(), cut)
        if item:
            item[3].update(at=at, id=f"~{i}")
            ink.append(item)
            if len(ink) == MAX_STROKES:
                break
    return ink


def beneath(raw, at):
    """The part of the screen that the canvas covers, or None."""
    if not raw or not at:
        return None
    from freefall.capture.gate import encode_jpeg
    from freefall.types import Frame

    img = Image.open(io.BytesIO(raw)).convert("RGB")
    x, y, w, h = (v / 100 * n for v, n in zip(at, (img.width, img.height) * 2))
    side = min(w, h)
    x, y = x + (w - side) / 2, y + (h - side) / 2
    img = img.crop((round(x), round(y), round(x + side), round(y + side))).resize((512, 512), Image.LANCZOS)
    return Frame(encode_jpeg(img, 80), 512, 512, 0.0)


async def draw(provider, subject, emit, under=None):
    """Stream one drawing. emit(ink=[...], done=bool) gets all marks so far. under: what the canvas lies on."""
    from freefall.providers.base import Message

    if hasattr(provider, "_thread_params"):
        # ChatGPT's command tool delivers all lines at once; plain text streams.
        from conversation import Conversation

        provider = Conversation(provider)
    plan = PLAN if getattr(provider, "name", "").startswith("claude") else ""
    loop = asyncio.get_running_loop()
    seq = next(_seq)
    raw, ink, sent, last, timer = "", [], [], 0, None

    def flush(done=False):
        nonlocal ink, sent, last, timer
        if timer:
            timer.cancel()
            timer = None
        ink = parse_art(raw, partial=not done)
        for item in ink:
            item[3].update(picture=seq, subject=subject[:64])
            item[3]["id"] += f".{seq}"  # A later drawing must not replace this one.
        if done or ink != sent:
            sent, last = ink, time.monotonic()
            emit(ink=ink, done=done)

    try:
        messages = [Message("system", PROMPT + plan), Message("user", subject + (UNDER if under else ""))]
        async for delta in provider.stream(messages, images=[under] if under else []):
            raw += delta
            if not timer:
                timer = loop.call_later(max(0, last + 0.05 - time.monotonic()), flush)
    except Exception:
        flush(done=True)  # Keep what arrived; the caller reports the failure.
        raise
    finally:
        if timer:
            timer.cancel()
    flush(done=True)
    return ink
