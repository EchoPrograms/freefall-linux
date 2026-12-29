"""Pictures over the screen, without a display. Run with the bundled Python: ../squashfs-root/python/bin/python3 -I test_picture.py"""
import asyncio
import io
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agents
import native
import picture
import httpx
from PIL import Image
from freefall.commands import Command, Rejected

GOOD = {
    'place "~/Pictures/a cat.png" 10 20 300': ("~/Pictures/a cat.png", [10, 20, 300, 0], None, None),
    'place "https://site/cat.png" -5 -6 4000 3000': ("https://site/cat.png", [-5, -6, 4000, 3000], None, None),
    "place clipboard 0 0 1 1": ("clipboard", [0, 0, 1, 1], None, None),
    "place screen 1 2 3": ("screen", [1, 2, 3, 0], None, None),
    "place screen 1 2 3 4 from=-10,0,50,60": ("screen", [1, 2, 3, 4], [-10, 0, 50, 60], None),
    "place @ff3 1 2 3": ("@ff3", [1, 2, 3, 0], None, "ff3"),
}
BAD = ['place "a.png"', 'place "a.png" 1 2', 'place "a.png" 1 2 0', 'place "a.png" 1 2 3 0', 'place "a.png" 1 2 -3',
       'place "a.png" 1 2 3 4 5', 'place "a.png 1 2 3', "place ~/a.png 1 2 3", "place clipboard 1 2 3 from=1,2,3,4",
       "place screen 1 2 3 from=1,2,3", "place screen 1 2 3 from=1,2,0,4", "place @ff3", 'place "a.png" 1 2 3 size=4']


def png(mode="RGB", size=(20, 10), color="red", kind="PNG"):
    out = io.BytesIO()
    Image.new(mode, size, color).save(out, kind)
    return out.getvalue()


def refused(call, *args):
    try:
        got = call(*args)
        if asyncio.iscoroutine(got):
            asyncio.run(got)
    except RuntimeError as exc:
        return str(exc)


for line, (source, box, area, id) in GOOD.items():
    cmd = agents.parse_line(line, width=1000, height=500)
    assert isinstance(cmd, Command) and cmd.verb == "place", (line, cmd)
    assert cmd.args == dict(source=source, box=box, area=area, id=id), cmd.args
for line in BAD:
    assert isinstance(agents.parse_line(line), Rejected), line
for line in ("place the cursor there", "place screen reader next to it", "Place the window on the left."):
    assert not isinstance(agents.parse_line(line), (Command, Rejected)), line

tmp = Path(tempfile.mkdtemp())
os.environ["XDG_RUNTIME_DIR"] = str(tmp)


def load(source, **about):
    path, name = asyncio.run(picture.load(str(source), **about))
    return Path(path), name


for mode, color in (("RGB", "red"), ("RGBA", (255, 0, 0, 100))):
    (tmp / "a.png").write_bytes(png(mode, color=color))
    path, name = load(tmp / "a.png")
    with Image.open(path) as image:
        assert name == "a.png" and image.size == (20, 10) and image.mode == mode and image.format == "PNG"
    assert path.parent == tmp / "freefall-guide/pictures"
    assert path.stat().st_mode & 0o777 == 0o600 and path.parent.stat().st_mode & 0o777 == 0o700
(tmp / "big.jpg").write_bytes(png(size=(8000, 2000), kind="JPEG"))
assert Image.open(load(tmp / "big.jpg")[0]).size == (3840, 960)
(tmp / "a.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"/>')
(tmp / "a.txt").write_text("hello")
(tmp / "broken.png").write_bytes(png()[:40])
(tmp / "a.eps").write_text("%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 10 10\n")
for name in ("a.svg", "a.txt", "broken.png", "a.eps"):
    assert "png with run" in refused(load, tmp / name), name
assert refused(load, tmp / "missing.png") and refused(load, tmp)
picture.MOST_FILE = 10
assert "50 MB" in refused(load, tmp / "a.png")
picture.MOST_FILE = 50_000_000
Image.MAX_IMAGE_PIXELS, most = 150, Image.MAX_IMAGE_PIXELS
assert "too many pixels" in refused(load, tmp / "a.png")
Image.MAX_IMAGE_PIXELS = most

# The screen: `from` is in pixels of the frame, the grab is in full size.
assert picture.crop([10, 20, 30, 40], (100, 100), (200, 300)) == (20, 60, 80, 180)
assert picture.crop([-50, 50, 100, 900], (100, 100), (200, 200)) == (0, 100, 100, 200)
assert refused(picture.crop, [100, 0, 10, 10], (100, 100), (200, 200))


async def grab(output):
    assert output == "DP-1"
    return png(size=(2560, 1440))


path, name = load("screen", area=[640, 360, 2000, 100], output="DP-1", frame=(1280, 720), grab=grab)
assert name == "screenshot" and Image.open(path).size == (1280, 200)
assert Image.open(load("screen", output="DP-1", frame=(1280, 720), grab=grab)[0]).size == (2560, 1440)


def site(request):
    where = request.url.path
    if where == "/to-http":
        return httpx.Response(302, headers={"location": "http://site/cat.png"})
    if where == "/moved":
        return httpx.Response(302, headers={"location": "https://site/cat.png"})
    if where == "/none":
        return httpx.Response(404)
    return httpx.Response(200, content=png())


def get(address):
    return picture.download(address, transport=httpx.MockTransport(site))


assert asyncio.run(get("https://site/moved")) == png()
for address in ("http://site/cat.png", "https://site/to-http", "https://user@site/cat.png", "ftp://site/cat.png"):
    assert refused(get, address), address
try:
    asyncio.run(get("https://site/none"))
    raise AssertionError("a 404 loaded")
except httpx.HTTPStatusError:
    pass
picture.MOST_DOWNLOAD = 10
assert "20 MB" in refused(get, "https://site/cat.png")
assert picture.subject("https://site/a%20cat.png?x=1") == "a cat.png"


# The commands, in the worker.
async def worker():
    said, b = [], SimpleNamespace(feedback=[])
    c = native.Connection(SimpleNamespace(local=False), None, lambda **e: said.append(e))
    c.key, c.ink, c.steered, c.over, c.size = 1, [], [], False, [1000, 500]
    c.answer = c.written = c.shown = ""
    c.keep = False
    c.desktop = SimpleNamespace(output="DP-1")
    c.session = SimpleNamespace(drawings='Visible Freefall drawings: [["@ff3", "image", "a.png", [1, 2, 3, 4]]]', planning=b, stopping=False, mode="dry-run", cmd_id=1,
                                ring=SimpleNamespace(newest=lambda: frame))
    frame = SimpleNamespace(width=1000, height=500)

    async def cleared():
        pass

    c.cleared = cleared

    async def do(line):
        b.feedback.clear()
        await c.extra(agents.parse_line(line), frame)
        return b.failed, b.feedback[0]

    failed, told = await do(f'place "{tmp / "a.png"}" 1 2 300')
    assert not failed and told == "a.png was placed."
    kind, box, text, about = c.ink[0]
    assert (kind, box, text, about["subject"]) == ("image", [1, 2, 300, 0], "", "a.png") and Path(about["path"]).is_file()
    assert said[-1]["ink"] == c.ink
    failed, told = await do("place @ff3 5 6 70 80")
    assert not failed and len(c.ink) == 1 and said[-1]["token"] == c.edit_token == 1
    assert said[-1]["edit"] == dict(verb="move", args=dict(id="ff3", box=[5, 6, 70, 80]))
    for line in ('place "/no/such.png" 1 2 3', 'place "http://site/a.png" 1 2 3', 'place "a\0b" 1 2 3', "place @ff4 1 2 3"):
        failed, told = await do(line)
        assert failed and "failed" in told and len(c.ink) == 1, line
    assert c.doing(agents.parse_line("place screen 1 2 3")) == ("Placing", "screenshot")
    assert c.doing(agents.parse_line("place @ff3 1 2 3")) == ("Moving", "")
    before = list((tmp / "freefall-guide/pictures").iterdir())
    await c.dispatch(dict(line=f'place "{tmp / "a.png"}" 1 2 300', mode="dry-run", cmd_id=1))
    assert len(c.ink) == 1 and list((tmp / "freefall-guide/pictures").iterdir()) == before
    c.quiet = True  # Half a sentence places nothing.
    try:
        await do("place clipboard 1 2 3")
        raise AssertionError("ran ahead")
    except ValueError:
        pass


asyncio.run(worker())
print("picture ok")
