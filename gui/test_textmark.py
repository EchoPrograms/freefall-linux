"""Finding words on a picture of the screen, and the command lines that use it. No model, no screen.

Run: ../squashfs-root/python/bin/python3 -I test_textmark.py
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agents
import textmark
from PIL import Image, ImageDraw, ImageFont


def row(text, x, y):
    """Words of one line, 10 pixels per letter."""
    out = []
    for w in text.split():
        out.append([w, x, y, 10 * len(w), 14])
        x += 10 * len(w) + 6
    return out


page = textmark.Page(row("Old notes", 10, 100) + row("The old, smooth engine is not cold. It costs", 300, 100) + row("four dollars a month.", 300, 122))
page.width = 1200
old = page.find("old")
assert len(old) == 2, old  # Whole words only: not in "cold".
assert textmark.Page.nearest(old, (340, 105)) == [old[1]]
assert old[1][0][2] < 32, old  # Without the comma.
assert len(page.find("costs four dollars")[0]) == 2  # Goes on in the next line.
assert page.find("srnooth engine"), "a misread letter"
assert not page.find("purple")
assert page.at(20, 106) == "Old notes"
assert "month." in page.text() and "Old" not in page.text([290, 90, 600, 60])
op, coords, note, opts = textmark.mark(page, old[1][0], "underline", note="here", k=1.5)
assert op == "line" and coords[1] == coords[3] and note == "here" and "spot" in opts

size = dict(width=1280, height=800)


def parsed(line):
    return agents.parse_line(line, **size)


m = parsed('mark circle "Total" 400 300 "Due" area=0,0,600,500 color=#ff0000')
assert m.verb == "mark" and m.args["how"] == "circle" and m.args["spots"][0] == ("Total", [400, 300]) and m.args["spots"][1][0] == "Due", m.args
d = parsed('dictate 600 700 "Hello there" send=Return')
assert d.verb == "dictate" and d.args["field"] == [600, 700] and d.args["text"] == "Hello there", d.args
assert not d.args["exact"] and parsed('dictate 6 7 "Hi" exact').args["exact"]
assert parsed("hide").verb == "hide" and parsed("fast on").args == {"on": True}
for bad in ("mark", 'mark circle', 'dictate "no field"', "fast maybe"):
    try:
        got = parsed(bad)
    except ValueError:
        continue
    assert getattr(got, "verb", None) not in ("mark", "dictate", "fast"), (bad, got)

# The real recognition, light on dark as in many apps.
img = Image.new("RGB", (900, 400), "#1a1b20")
font = ImageFont.truetype("/usr/share/fonts/noto/NotoSans-Regular.ttf", 18) if Path("/usr/share/fonts/noto/NotoSans-Regular.ttf").exists() else ImageFont.load_default(18)
ImageDraw.Draw(img).text((200, 180), "Export the report", font=font, fill="#dddddd")
real = textmark.Page(asyncio.run(textmark.read(img)))
(x, y, w, h), = real.find("Export")[0]
assert abs(x - 200) < 6 and 170 < y < 195 and 40 < w < 75, (x, y, w, h)
print("ok")
