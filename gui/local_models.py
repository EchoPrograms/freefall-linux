"""Which local models there are: those of the OpenAI-compatible server the user named, and those npu.py can run itself.

A key is the source and the model: "local:NAME" is on that server, "flm:NAME" runs on the NPU of this computer.
Standard library only: the bar and the worker run on different Pythons.
"""

import http.client
import ipaddress
import json
import os
import re
import urllib.error
import urllib.request
from contextlib import suppress
from pathlib import Path
from urllib.parse import urlsplit

import npu
from model_preferences import read, write

ADDRESS = Path.home() / ".config/freefall/local-endpoint"
SOURCES = ("local", "flm")
NEAR = (".local", ".lan", ".home", ".internal", ".home.arpa", ".ts.net")
NO_CHAT = re.compile(r"embed|rerank|whisper|\btts\b", re.I)


def near(host):
    """This computer or the user's own network, where a server hardly ever has a certificate."""
    try:
        return not ipaddress.ip_address(host).is_global
    except ValueError:
        return "." not in host or host.lower().endswith(NEAR)


def address(text):
    """What the user typed, as the base URL of the server."""
    text = text.strip()
    try:
        parts = urlsplit(text if "://" in text else "http://" + text)
        host, _ = parts.hostname, parts.port
    except ValueError:
        host = None
    if not host or parts.scheme not in ("http", "https") or re.search(r"\s", text):
        raise ValueError("That is not a web address. Example: http://localhost:11434/v1")
    if "@" in parts.netloc:
        raise ValueError("The address must not hold a name or password.")
    if parts.scheme == "http" and not near(host):
        raise ValueError("Use https for a server outside your own network: it gets your words and screenshots.")
    path = re.sub(r"/(chat/completions|models)$", "", parts.path.rstrip("/"))
    return f"{parts.scheme}://{parts.netloc}{path or '/v1'}"


def endpoint():
    saved = read(ADDRESS)
    return address(saved) if saved else ""


def save(url):
    write(ADDRESS, url)


def names(reply):
    """The chat models in an answer to GET /models -> whether they see pictures, None if the server does not say."""
    found = {}
    for m in reply["data"] or []:
        name, kind = m["id"], m.get("architecture")
        kind = kind if isinstance(kind, dict) else {}
        if isinstance(name, str) and name.isprintable() and not NO_CHAT.search(name) and "text" in (kind.get("output_modalities") or ["text"]):
            found[name] = "image" in kind["input_modalities"] if kind.get("input_modalities") else None
    return found


def served(url):
    """The models of the server at url. ValueError says in one sentence what is wrong."""
    direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with direct.open(url + "/models", timeout=4) as reply:
            found = list(names(json.loads(reply.read(4_000_000))))
    except urllib.error.HTTPError as exc:
        raise ValueError("This server wants a key, which Freefall cannot send." if exc.code in (401, 403)
                         else f"{url} is not an OpenAI-compatible server (error {exc.code}).") from None
    except (OSError, http.client.HTTPException):
        raise ValueError(f"Nothing answers at {url}. Is the server running?") from None
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ValueError(f"{url} is not an OpenAI-compatible server.") from None
    if not found:
        raise ValueError("The server has no chat model yet. Download or load one there first.")
    return found


def find():
    """The keys of all that can be chosen now."""
    found = []
    with suppress(ValueError):
        if url := endpoint():
            found = ["local:" + name for name in served(url)]
    own = [name for name, room in npu.installed().items() if room >= npu.ROOM]
    return found + ["flm:" + name for name in sorted(own, key=lambda name: name != npu.DEFAULT)]


def is_local(key):
    return key.partition(":")[0] in SOURCES


def usable(key):
    """Whether this choice still makes sense, also while its server is down."""
    return bool(read(ADDRESS) if key.startswith("local:") else key.startswith("flm:") and npu.shutil.which("flm"))


def chosen():
    """The key for this worker. Without one from the bar, the first there is."""
    key = os.environ.get("FREEFALL_LOCAL_MODEL") or next(iter(find()), "")
    return key if not key or is_local(key) else "flm:" + key


def label(key):
    source, _, name = key.partition(":")
    return name.rstrip("/").rsplit("/", 1)[-1].removesuffix(".gguf") + (" · NPU" if source == "flm" else "")
