"""Pictures that are placed over the screen: fetched, decoded and saved as PNG for the bar."""

import asyncio
import io
import os
import re
import secrets
from contextlib import suppress
from pathlib import Path
from urllib.parse import unquote, urlsplit

import httpx
from PIL import Image, ImageOps
from freefall.open_links import link_error
from freefall.types import Frame

from desktop import call

MOST_FILE = 50_000_000  # Bytes.
MOST_DOWNLOAD = 20_000_000
MOST_SHOWN = 30_000_000  # A frame to the phone holds 32 MiB.
LONGEST = 3840  # Pixels on the longer side.
# Only these: PIL would hand others, like eps, to outside programs.
FORMATS = ("PNG", "JPEG", "GIF", "WEBP", "BMP", "TIFF", "ICO", "AVIF")
UNREADABLE = "that is not a picture Freefall can read; something like svg or pdf can be converted to png with run first"


def subject(source):
    """What the picture is called."""
    if source in ("clipboard", "screen"):
        return "screenshot" if source == "screen" else source
    if "://" in source:
        url = urlsplit(source)
        return (unquote(url.path.rstrip("/").rpartition("/")[2]) or url.hostname or "picture")[:80]
    return Path(source).name[:80]


def read(source):
    path = Path(source).expanduser()
    if not path.is_file():
        raise RuntimeError("there is no such file")
    with path.open("rb") as file:
        data = file.read(MOST_FILE + 1)
    if len(data) > MOST_FILE:
        raise RuntimeError("that file is larger than 50 MB")
    return data


async def secure(request):
    if request.url.scheme != "https":  # Every step of a redirect.
        raise RuntimeError("only https addresses are loaded")


async def download(address, transport=None):
    if not address.lower().startswith("https://") or link_error(address):
        raise RuntimeError("only plain https addresses are loaded")
    data = bytearray()
    async with asyncio.timeout(10):
        async with httpx.AsyncClient(follow_redirects=True, event_hooks={"request": [secure]}, transport=transport) as client:
            async with client.stream("GET", address) as reply:
                reply.raise_for_status()
                async for chunk in reply.aiter_bytes():
                    data += chunk
                    if len(data) > MOST_DOWNLOAD:
                        raise RuntimeError("that picture is larger than 20 MB")
    return bytes(data)


async def clipboard():
    try:
        types = (await call("wl-paste", "--list-types")).decode(errors="replace").split()
    except RuntimeError:  # Nothing is copied at all.
        types = []
    images = sorted((t for t in types if t.startswith("image/")), key=lambda t: (t != "image/png", "svg" in t))
    if not images:
        raise RuntimeError("there is no image in the clipboard")
    return await call("wl-paste", "--type", images[0], timeout=10)


async def grim(output):
    return await call("grim", "-o", output, "-t", "png", "-", timeout=10)


def crop(area, frame, full):
    """`area` (x, y, w, h) in pixels of the frame, as a box in the full picture, clipped to it."""
    x, y, w, h = area
    kx, ky = full[0] / frame[0], full[1] / frame[1]
    box = (max(0, round(x * kx)), max(0, round(y * ky)),
           min(full[0], round((x + w) * kx)), min(full[1], round((y + h) * ky)))
    if box[0] >= box[2] or box[1] >= box[3]:
        raise RuntimeError("that area is not on the screen")
    return box


def save(data, area=None, frame=None):
    """Decode what may be anything and write it where only the user can read it. The path of the PNG."""
    Image.init()
    try:
        image = Image.open(io.BytesIO(data), formats=[f for f in FORMATS if f in Image.OPEN])
        if image.width * image.height > Image.MAX_IMAGE_PIXELS:  # PIL itself only warns up to twice that.
            raise Image.DecompressionBombError
        image.load()
        image = ImageOps.exif_transpose(image)
        image = image.convert("RGBA" if image.has_transparency_data else "RGB")
    except Image.DecompressionBombError:
        raise RuntimeError("that picture has too many pixels") from None
    except Exception:  # noqa: BLE001 - a broken file raises nearly anything
        raise RuntimeError(UNREADABLE) from None
    if area:
        image = image.crop(crop(area, frame, image.size))
    image.thumbnail((LONGEST, LONGEST))
    folder = Path(os.environ["XDG_RUNTIME_DIR"], "freefall-guide", "pictures")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder.chmod(0o700)
    path = folder / (secrets.token_hex(8) + ".png")
    with open(path, "xb", opener=lambda p, flags: os.open(p, flags, 0o600)) as file:
        image.save(file, "PNG", compress_level=1)
    return str(path)


FROM = "Picture from the user: "  # What stands before the path of one that came from the phone.
SENT = Path(os.environ.get("FREEFALL_STATE") or Path.home() / ".local/state/freefall") / "pictures"


def sent(text, history=()):
    """Pictures of this message, for the model to see. Without any, those just before: "what is that on the left"."""
    recent = [content for role, content in history[-4:] if role == "user"]
    for said in (text, *reversed(recent)):
        frames = []
        for name in re.findall(rf"^{re.escape(FROM + str(SENT))}/([\w-]+\.jpg)$", said, re.M)[:4]:
            with suppress(OSError, ValueError):
                image = Image.open(SENT / name)
                image.thumbnail((1280, 1280))
                out = io.BytesIO()
                image.convert("RGB").save(out, "JPEG", quality=85)
                frames.append(Frame(out.getvalue(), *image.size, 0, label=f"a picture the user sent, not the screen. It is the file {SENT / name}"))
        if frames:
            return frames
    return []


async def load(source, area=None, output=None, frame=None, grab=grim):
    """The path of a PNG of `source` and what it is called. `frame`: the size that `area` is given in."""
    if source == "screen":
        data = await grab(output)
    elif source == "clipboard":
        data = await clipboard()
    elif "://" in source:
        data = await download(source)
    else:
        data = await asyncio.to_thread(read, source)
    return await asyncio.to_thread(save, data, area, frame), subject(source)
