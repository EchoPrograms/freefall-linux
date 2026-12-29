"""Read the screen from its picture, so that marks and clicks land on the words and not where a model guesses they are."""

import asyncio
import io
import os
from difflib import SequenceMatcher

from PIL import Image, ImageOps, ImageStat

STRIPS = max(1, min(6, (os.cpu_count() or 4) // 2))
EDGE = 48  # Pixels that strips share, so that no line is cut in both.
ZOOM = 1.5  # Interface text is about 10 pixels high. Tesseract wants more.


async def _strip(img, top):
    """Words of one part of the screen: [text, x, y, w, h]."""
    if ImageStat.Stat(img).median[0] < 128:
        img = ImageOps.invert(img)  # Light text on dark is read worse and slower.
    data = io.BytesIO()
    img.resize((round(img.width * ZOOM), round(img.height * ZOOM)), Image.LANCZOS).save(data, "PPM")
    p = await asyncio.create_subprocess_exec(
        "tesseract", "-", "-", "--psm", "11", "--dpi", "150", "tsv",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        env={**os.environ, "OMP_THREAD_LIMIT": "1"},
    )
    try:
        out, _ = await asyncio.wait_for(p.communicate(data.getvalue()), 8)
    finally:
        if p.returncode is None:
            p.kill()
            await p.wait()
    words = []
    for line in out.decode(errors="replace").splitlines()[1:]:
        f = line.split("\t")
        if len(f) == 12 and f[11].strip() and float(f[10]) > 10:
            x, y, w, h = (int(n) / ZOOM for n in f[6:10])
            words.append([f[11].strip(), x, y + top, w, h])
    return words


async def read(img):
    """All words on a screenshot, a PIL image."""
    img = img.convert("L")
    size = img.height / STRIPS
    parts = []
    for i in range(STRIPS):
        top = max(0, round(i * size) - EDGE)
        parts.append((top, img.crop((0, top, img.width, min(img.height, round((i + 1) * size) + EDGE)))))
    found = await asyncio.gather(*(_strip(part, top) for top, part in parts))
    return [w for i, words in enumerate(found) for w in words if i * size <= w[2] + w[4] / 2 < (i + 1) * size]


def lines(words):
    """Words that stand next to each other, left to right."""
    out = []
    for w in sorted(words, key=lambda w: w[1]):
        best = None
        for line in out:
            last = line[-1]
            tall = max(last[4], w[4])
            gap = w[1] - last[1] - last[3]
            # A word like "are" is less high than "big": compare the feet, or the middles.
            level = min(abs(last[2] + last[4] - w[2] - w[4]), abs(last[2] + last[4] / 2 - w[2] - w[4] / 2))
            if level < tall * 0.4 and -tall < gap < tall * 1.6 and (best is None or gap < best[0]):
                best = gap, line
        if best:
            best[1].append(w)
        else:
            out.append([w])
    return sorted(out, key=lambda line: line[0][2])


def box(words):
    x, y = min(w[1] for w in words), min(w[2] for w in words)
    return [x, y, max(w[1] + w[3] for w in words) - x, max(w[2] + w[4] for w in words) - y]


def paragraphs(rows):
    """Lines joined to the one that goes on below them."""
    boxes = [box(r) for r in rows]
    follows, taken = {}, set()
    for i, (x, y, w, h) in enumerate(boxes):
        below = [
            (boxes[j][1] - y, j)
            for j in range(len(boxes))
            if j != i and h * 0.6 < boxes[j][1] - y < h * 3.2 and abs(boxes[j][0] - x) < h * 3.5
            and 0.55 < boxes[j][3] / h < 1.8
        ]
        if below and (j := min(below)[1]) not in taken:
            follows[i] = j
            taken.add(j)
    for i in range(len(rows)):
        if i not in taken:
            chain = [i]
            while chain[-1] in follows:
                chain.append(follows[chain[-1]])
            yield [rows[j] for j in chain]


def plain(text, exact=False):
    for a, b in ("’'", "‘'", '“"', '”"'):
        text = text.replace(a, b)
    return "".join(c for c in text.casefold() if (not c.isspace() if exact else c.isalnum()))


def mark(page, r, how, color=None, note="", k=1):
    """An overlay mark on the rectangle r of a page. k: page to screenshot pixels."""
    x, y, w, h = r
    opts = dict(on=[round(n * k, 1) for n in r], how=how)
    if color:
        opts["color"] = color
    if how in ("underline", "cross"):
        level = y + h + 2 if how == "underline" else y + h / 2
        op, coords = "line", [x, level, x + w, level]
    elif how == "arrow":
        # From where the least text is in the way.
        mx, my = x + w / 2, y + h / 2
        ways = []
        for ux, uy in ((-0.7, -0.7), (0.7, -0.7), (-0.7, 0.7), (0.7, 0.7), (0, -1), (0, 1), (-1, 0), (1, 0)):
            tip = mx + ux * (w / 2 + 5) if abs(ux) == 1 else mx + ux * min(w / 2, 20), my + uy * (h / 2 + 6)
            tail = tip[0] + ux * 120, tip[1] + uy * 120
            if 8 < tail[0] < page.width - 8 and tail[1] > 8:
                ways.append((sum(overlap([min(tip[0], tail[0]) - 8, min(tip[1], tail[1]) - 8, abs(ux) * 120 + 16, abs(uy) * 120 + 16], t[1:])
                                 for t in page.words), len(ways), [*tail, *tip]))
        op, coords = "arrow", min(ways)[2]
    else:
        op, coords = "ellipse" if how == "circle" else "box", r
    if note:
        # Where a label covers the least text.
        tw, th, gap = 8.2 * len(note) + 24, 28, 12
        spots = [(x + w + gap, y + h / 2 - th / 2), (x, y - th - gap), (x, y + h + gap), (x - tw - gap, y + h / 2 - th / 2)]
        spots = [(a, b) for a, b in spots if a > 4 and b > 4 and a + tw < page.width - 4] or spots[2:3]
        best = min(spots, key=lambda s: sum(overlap([*s, tw, th], t[1:]) for t in page.words))
        opts["spot"] = [round(n * k, 1) for n in best]
    return [op, [round(n * k, 1) for n in coords], note, opts]


def overlap(a, b):
    return max(0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])) * max(0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))


class Page:
    """Where phrases stand. Letters are compared without spaces, because recognition joins and splits words."""

    def __init__(self, words):
        self.words, self.width = words, 0  # Of the picture.
        self.runs = list(paragraphs(lines(words)))

    def _streams(self, exact):
        for run in self.runs:
            text, owner = "", []
            for n, row in enumerate(run):
                for w in row:
                    s = plain(w[0], exact)
                    owner += [(n, w, i, len(s)) for i in range(len(s))]
                    text += s
            yield run, text, owner

    @staticmethod
    def _rects(run, owner, a, b):
        """One rectangle per line for the letters a to b, as high as the line."""
        rows = {}
        for n, w, i, size in owner[a:b]:
            row = rows.setdefault(n, {})
            _, lo, hi, _ = row.get(id(w), (w, i, i, size))
            row[id(w)] = w, min(lo, i), max(hi, i), size
        out = []
        for n, row in rows.items():
            parts = []
            _, top, _, tall = box(run[n])
            for (text, x, y, w, h), lo, hi, size in row.values():
                # Punctuation around a word is not part of it.
                lead = len(text) - len(text.lstrip("\"'([{“‘*•-"))
                trail = len(text) - len(text.rstrip("\"')]}.,;:!?”’"))
                letter = w / len(text) * 0.6
                left = x + (lead * letter if lo == 0 else w * lo / size)
                right = x + (w - trail * letter if hi == size - 1 else w * (hi + 1) / size)
                parts.append([text, left, y, max(1, right - left), h])
            x, y, w, h = box(parts)
            if h < tall < 2 * h:  # Else something bigger stands in the same line.
                y, h = top, tall
            out.append([x, y, w, h])
        return out

    def find(self, phrase):
        """Every place where the phrase stands, each a list of rectangles."""
        found = []
        for exact in (True, False):  # With its punctuation, or else without.
            want = plain(phrase, exact)
            for run, text, owner in self._streams(exact) if want else ():
                at = text.find(want)
                while at >= 0:
                    end = at + len(want)
                    # Whole words only. Punctuation may stick to them.
                    head = owner[at][2] == 0 or not (text[at - 1].isalnum() and want[0].isalnum())
                    tail = owner[end - 1][2] == owner[end - 1][3] - 1 or not (text[end].isalnum() and want[-1].isalnum())
                    if head and tail:
                        found.append(self._rects(run, owner, at, end))
                    at = text.find(want, end if head and tail else at + 1)
            if found:
                break
        return found or self._similar(plain(phrase))

    @staticmethod
    def nearest(found, near):
        def far(rects):  # Lines are close together, so up and down counts more.
            return min(max(x - near[0], 0, near[0] - x - w) ** 2 + (3 * max(y - near[1], 0, near[1] - y - h)) ** 2
                       for x, y, w, h in rects)

        return [min(found, key=far)] if found else []

    def _similar(self, want):
        """The best matches for a phrase that was not recognised exactly."""
        if len(want) < 4:
            return []
        best = []
        for run, text, owner in self._streams(False):
            starts = [i for i, o in enumerate(owner) if o[2] == 0]
            ends = [i + 1 for i, o in enumerate(owner) if o[2] == o[3] - 1]
            for a in starts:
                b = min((e for e in ends if e > a), key=lambda e: abs(e - a - len(want)))
                if 0.7 < (b - a) / len(want) < 1.4:
                    m = SequenceMatcher(None, want, text[a:b], autojunk=False)
                    if m.real_quick_ratio() > 0.78 and m.quick_ratio() > 0.78 and (r := m.ratio()) > 0.78:
                        best.append((r, self._rects(run, owner, a, b)))
        top = max((r for r, _ in best), default=0)
        return [rects for r, rects in best if r > top - 0.02]

    def at(self, x, y):
        """The line of text under a point or right next to it, for a control that does not say its name."""
        best = None
        for run in self.runs:
            for row in run:
                a, b, w, h = box(row)
                far = max(a - x, 0, x - a - w) + 2 * max(b - y, 0, y - b - h)
                if far < 14 and (best is None or far < best[0]):
                    best = far, " ".join(word[0] for word in row)
        return best[1] if best else ""

    def text(self, box=None):
        """Everything, top to bottom, for apps that do not give their text away."""
        inside = [
            run for run in self.runs
            if not box or box[0] <= run[0][0][1] < box[0] + box[2] and box[1] <= run[0][0][2] < box[1] + box[3]
        ]
        return "\n".join(" ".join(w[0] for row in run for w in row) for run in inside)
