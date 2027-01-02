"""Instant abilities: a small decision model on the NPU maps free wording to one simple action, without the main model.

"Slide over to the next desktop" means "next workspace" in any words. The model first picks one ability, then judges
whether that alone is all the user asked for. Whatever it is not sure of goes to the main model as before.
BASE never changes. What the main model learns for this user is kept in FILE and can trigger a shortcut, app, built-in action or checked Alexa order for lights or a song, through the same safety gate as everything else.
"""

import asyncio
import json
import os
import re
import shutil
import socket
from contextlib import suppress
from pathlib import Path

import httpx
from freefall.act.keys import parse_combo
from freefall.instant import is_browser
from name import CALL

import alexa
import compositor
import plugins
from ahead import HOLD, informational, steps
from standby import ASKS

MODEL = "d3:lite"
SURE = 0.9  # 0.85 let 4% of tricky near misses through, 0.9 about 1%. See ../lab/ability_bench.py.
LONGEST = 12  # Words. Longer sentences name something else as well.
MOST = 40
FILE = Path.home() / ".config/freefall/abilities.json"
PANEL = str(Path(__file__).with_name("laptop_screen.py"))
OTHER = "Anything else: a question, several steps, a named app, website, button or text, something to write, find, make or buy"
# Offered only with a login for Alexa. What it does is the user's own sentence.
LIGHTS = "house lights"
MUSIC = "music on an echo"
LIGHTS_WHEN = "Turn the lights or lamps in the house on or off, dim them, or change their brightness or colour"


def wm(action, *arg):
    """What the window manager does. compositor.argv turns it into its program when it is run."""
    return ["@" + action, *arg]


def sound(*args):
    return ["wpctl", *args]


# name: (when it is meant, what it does). Text goes on as an instant phrase, a list is a program. {n}: a number they say.
BASE = {
    "next workspace": ("Go to the next desktop or workspace, one to the right", wm("workspace", "e+1")),
    "previous workspace": ("Go to the previous desktop or workspace, one to the left", wm("workspace", "e-1")),
    "workspace number": ("Go to the desktop or workspace with a given number", wm("workspace", "{n}")),
    "move window to workspace": ("Move or send the current window to the desktop with a given number", wm("move", "{n}")),
    "fullscreen": ("Make the current window fullscreen, or leave fullscreen", wm("fullscreen")),
    "close window": ("Close the current window or quit the current app", wm("close")),
    "float window": ("Make the current window float or tile again", wm("float")),
    "next window": ("Switch to the next or other window", wm("cycle")),
    "new tab": ("Open a new empty browser tab", "press ctrl+t"),
    "close tab": ("Close the current browser tab", "press ctrl+w"),
    "reopen tab": ("Bring back the browser tab that was just closed", "press ctrl+shift+t"),
    "next tab": ("Go to the next browser tab", "press ctrl+tab"),
    "previous tab": ("Go to the previous browser tab", "press ctrl+shift+tab"),
    "back": ("Go back one page", "press alt+left"),
    "forward": ("Go forward one page", "press alt+right"),
    "reload": ("Reload or refresh the page", "press ctrl+r"),
    "scroll down": ("Scroll down", "scroll down"),
    "scroll up": ("Scroll up", "scroll up"),
    "top": ("Go to the very top of the page", "press ctrl+home"),
    "bottom": ("Go to the very bottom of the page", "press ctrl+end"),
    "volume up": ("Make the computer's sound louder", sound("set-volume", "-l", "1", "@DEFAULT_AUDIO_SINK@", "10%+")),
    "volume down": ("Make the computer's sound quieter", sound("set-volume", "@DEFAULT_AUDIO_SINK@", "10%-")),
    "mute": ("Mute or unmute the computer's sound", sound("set-mute", "@DEFAULT_AUDIO_SINK@", "toggle")),
    "play pause": ("Pause or resume the music or video", ["playerctl", "play-pause"]),
    "next track": ("Skip to the next song or video", ["playerctl", "next"]),
    "brightness up": ("Make the screen brighter", ["brightnessctl", "-e4", "-n2", "set", "10%+"]),
    "brightness down": ("Make the screen darker or dimmer", ["brightnessctl", "-e4", "-n2", "set", "10%-"]),
    "undo": ("Undo the last change", "press ctrl+z"),
    "zoom in": ("Make everything on the page bigger", "zoom in"),
    "zoom out": ("Make everything on the page smaller", "zoom out"),
    "screen off": ("Turn the laptop's own screen off or black, while everything goes on", ["/usr/bin/python3", PANEL, "off"]),
    "screen on": ("Turn the laptop's own screen back on", ["/usr/bin/python3", PANEL, "on"]),
    "lock": ("Lock the computer", wm("lock")),
}
# For the main model only: laptop_screen.request() has the plain orders, and the small model was never measured on these.
PLANNED = {"screen off", "screen on"}
# What can run next to a task on the screen without getting in its way.
BESIDE = {LIGHTS, MUSIC, "volume up", "volume down", "mute", "play pause", "next track", "brightness up", "brightness down"}
# These keys mean something else in other programs: ctrl+r searches the history of a shell, ctrl+z stops its program.
BROWSER = {"new tab", "close tab", "reopen tab", "next tab", "previous tab", "back", "forward", "reload", "top", "bottom", "zoom in", "zoom out", "undo"}

_WORDS = "one two three four five six seven eight nine ten".split()
_ORDER = "first second third fourth fifth sixth seventh eighth ninth tenth".split()
NUMBER = {**{w: i + 1 for i, w in enumerate(_WORDS)}, **{w: i + 1 for i, w in enumerate(_ORDER)}}
_AMOUNT = re.compile(rf"\d|%|\b(?:percent|half|full|max\w*|min\w*|all|every|twice|{'|'.join(_WORDS[1:])})\b")


# For the main model, which knows the shortcuts but not the commands of this desktop.
NAMES = ", ".join(f'"{k}"' + " N" * ("{n}" in str(v[1])) for k, v in BASE.items() if isinstance(v[1], list))


def program(name, n=None):
    """The command of a built-in ability that is one."""
    do = BASE.get(name, (0, 0))[1]
    if not isinstance(do, list) or ("{n}" in str(do)) != (n is not None):
        raise ValueError(f"write do with one of: {NAMES}")
    return compositor.argv([part.replace("{n}", str(n)) for part in do])


def plain(text):
    return re.sub(r"\s+", " ", text.lower().replace("’", "'")).strip(" .!?,")


def called(text):
    """Without the name in front: "Freefall, close this tab"."""
    return re.sub(rf"^\s*(?:(?:hey|ok|okay)[, ]+)?{CALL}\b[,.!:]*\s*", "", text, flags=re.I)


def simple(text):
    """Cheap look at the words: only one short order can be an ability."""
    text = plain(text)
    return bool(text) and len(text.split()) <= LONGEST and not HOLD.search(text) and len(steps(text)) == 1 and not informational(text)


def number(text):
    found = re.findall(rf"\b(\d{{1,2}}|{'|'.join(NUMBER)})(?:st|nd|rd|th)?\b", plain(text))
    if len(found) == 1 and 1 <= (n := int(NUMBER.get(found[0], found[0]))) <= 10:
        return n


def learned(*, writing=False):
    try:
        saved = json.loads(FILE.read_text())
        valid = {k: v for k, v in saved.items() if not problem(k, v["when"], v["do"])}
        if writing and len(valid) != len(saved):
            raise ValueError("Invalid saved ability")
        return valid
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        if writing:
            raise ValueError("Cannot read the saved abilities safely")
        return {}


def known():
    """What they taught, and what their plugins bring. Their own goes first."""
    given = {k: v for k, v in plugins.abilities().items() if not problem(k, v["when"], v["do"])}
    return {**given, **learned()}


def problem(name, when, do):
    """Why this cannot be learned, or None."""
    if name in BASE or name in (LIGHTS, MUSIC):
        return f"{name} is built in and cannot be changed"
    if not re.fullmatch(r"[a-z0-9][\w -]{1,39}", name):
        return "the name is 2 to 40 letters in lower case"
    if not 5 <= len(when) <= 140 or "\n" in when:
        return "when says in 5 to 140 characters what the user means"
    if when.startswith("say: ") and (not simple(when[5:]) or plain(when[5:]) != name):
        return "use the same short, single request as the name and spoken phrase"
    if do.startswith("alexa "):
        if when.startswith("say: ") and (alexa.light(do[6:]) or alexa.song(do[6:]) or alexa.hush(do[6:])):
            return None
        return "Alexa needs an exact say: phrase and one safe light command, play SONG on ECHO or stop the music on ECHO"
    if do.startswith("do ") and do[3:] in BASE and "{n}" not in str(BASE[do[3:]][1]):
        return None
    if m := re.fullmatch(r"press (\S+)", do):
        if keys := parse_combo(m[1]):
            return None if keys else "unknown key"
    elif re.fullmatch(r"open [\w .+'-]{1,60}", do):
        return None
    return 'use press super+x, open Firefox, do volume up, or an exact Alexa light or song command'


def learn(name, when=None, do=None):
    """Add or change one ability. Without do it is forgotten. Returns what the model is told."""
    name, saved = plain(name), learned(writing=True)
    if do is None:
        if name in BASE or name == LIGHTS:
            raise ValueError(f"{name} is built in and cannot be removed")
        if not saved.pop(name, None):
            raise ValueError(f"There is no learned ability {name}")
    else:
        if why := problem(name, when or "", do):
            raise ValueError(why)
        if name not in saved and len(saved) >= MOST:
            raise ValueError(f"{MOST} abilities are the most. Forget one first")
        saved[name] = dict(when=when, do=do)
    FILE.parent.mkdir(parents=True, exist_ok=True)
    new = FILE.with_suffix(".new")
    new.write_text(json.dumps(saved, indent=1, ensure_ascii=False))
    new.replace(FILE)
    return f"Ability {name} {'forgotten' if do is None else 'saved'}."


def told():
    """For the main model, which keeps the list."""
    mine = "; ".join(f'"{k}" when="{v["when"]}" do="{v["do"]}"' for k, v in learned().items())
    return "\nInstant abilities you taught it: " + (mine or "none") + "."


def teaching(text):
    """Handle explicit voice definitions locally. Leave ambiguous requests to the model."""
    text = called(text).strip(" .!,")
    if m := re.fullmatch(r"forget (?:the |my )?instant command (.+)", text, re.I):
        name = plain(m[1])
        if name in learned():
            return learn(name)
        return
    m = re.fullmatch(r"(?:(?:create|make|add) (?:an? )?instant command[,: ]+)?when i say ([\w -]+?)[, ]+(press|open|do|tell alexa to) (.+)", text, re.I)
    if m:
        name, verb, value = plain(m[1]), m[2].lower(), m[3].strip()
    elif m := re.fullmatch(r"make ([\w -]+) an instant shortcut for (.+)", text, re.I):
        name, verb, value = plain(m[1]), "press", m[2]
    elif m := re.fullmatch(r"(?:create|make|add) an instant command called ([\w -]+) to open (.+)", text, re.I):
        name, verb, value = plain(m[1]), "open", m[2]
    else:
        return
    if verb == "press":
        value = re.sub(r"\s*(?:\+|\bplus\b|[ -])\s*", "+", value.lower().replace("control", "ctrl").replace("windows", "super"))
    elif verb == "do":
        value = plain(value)
    elif verb == "tell alexa to":
        verb = "alexa"
    try:
        return learn(name, "say: " + name, verb + " " + value)
    except ValueError:
        return None  # The model can clarify or handle other wording.


def power(order):
    """("on" or "off", device) of "turn on the desk light", "desk light on" and the like."""
    if m := re.fullmatch(r"(?:(?:turn|switch) )?(?:(on|off) (?:the |my )?(.+)|(?:the |my )?(.+) (on|off))", order):
        return m[1] or m[4], m[2] or m[3]


def exact(text):
    """Explicit phrases bypass the model. Normalize only equivalent light orders."""
    key = plain(called(text))
    if alexa.song(called(text)) or alexa.hush(called(text)):  # Before simple(), which holds back "stop" and "Don't Stop Believin'".
        return resolve(key, "alexa " + called(text))
    if not simple(key):
        return
    saved = known()
    entry = saved.get(key)
    if not entry:
        order = re.sub(r"^(?:(?:please|can you|could you|would you|will you)[, ]+)+", "", key)
        order = re.sub(r"[, ]+please$", "", order)
        if said := power(order):
            # The same order for a device they taught, under its name there or the one Alexa has for it.
            found = [v for k, v in saved.items() if v["do"].startswith("alexa ") and (taught := power(k)) and taught[0] == said[0]
                     and said[1] in (taught[1], (power(plain(v["do"][6:])) or (None, None))[1])]
            if len({v["do"] for v in found}) == 1:
                entry = found[0]
    if entry and entry["when"].startswith("say: "):
        return resolve(key, entry["do"])


def resolve(name, do):
    if do.startswith("alexa "):
        if alexa.ready() and (alexa.song(do[6:]) or alexa.hush(do[6:])):  # First: "Blinding Lights" is a song.
            return MUSIC, do[6:]
        if alexa.ready() and alexa.light(do[6:]):
            return LIGHTS, do[6:]
        return
    if do.startswith("do "):
        name = do[3:]
        do = BASE[name][1]
    return name, do


class Abilities:
    def __init__(self):
        self.server = self.url = None
        self.key = self.task = None
        self.http = httpx.AsyncClient(trust_env=False, timeout=3)

    async def start(self):
        """Without the model, or an NPU for it, everything goes to the main model as before."""
        models = Path.home() / ".config/flm/models"
        native = compositor.kind() == "windows" and os.environ.get("FREEFALL_WINDOWS_D3") == "1"
        if not (shutil.which("flm") and (native or (models / "D3-Lite-NPU2").exists())):
            return
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        runtime = Path(__file__).resolve().parents[1] / "xrt/usr"  # Only some installs carry their own.
        own = dict(XILINX_XRT=str(runtime), LD_LIBRARY_PATH=str(runtime / "lib")) if runtime.is_dir() else {}
        self.server = await asyncio.create_subprocess_exec(
            "flm", "serve", "--decision", MODEL, "--host", "127.0.0.1", "--port", str(port),
            env=dict(os.environ, **own),
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
        )
        url = f"http://127.0.0.1:{port}/v1/"
        for _ in range(200):
            if self.server.returncode is not None:
                return
            with suppress(httpx.HTTPError):
                await self.http.get(url + "models", timeout=1)
                self.url = url
                return
            await asyncio.sleep(0.15)

    async def close(self):
        if self.task:
            self.task.cancel()
        if self.server and self.server.returncode is None:
            self.server.terminate()
            try:
                await asyncio.wait_for(self.server.wait(), 3)
            except TimeoutError:
                self.server.kill()
                await self.server.wait()
        await self.http.aclose()

    async def ask(self, text, state='The user says to their computer: "{}"', **question):
        state = state.format(text)
        r = await self.http.post(self.url + "systemone", json=dict(state=state, questions=dict(q=question)))
        r.raise_for_status()
        return r.json()["answers"]["q"]

    async def asks(self, text):
        """How likely it is that something said in the room is meant for Freefall. 0 without the model."""
        if not self.url:
            return 0
        a = await self.ask(text[:1500], 'The microphone of a computer with a voice assistant heard: "{}"', type="noul", instructions=ASKS)
        return a["noul"]

    async def pick(self, text):
        """(name, what it does), or None."""
        mine = {k: v for k, v in known().items() if not v["when"].startswith("say: ")}
        when = {**{k: v[0] for k, v in BASE.items() if k not in PLANNED}, **{k: v["when"] for k, v in mine.items()}}
        if alexa.ready():
            when[LIGHTS] = LIGHTS_WHEN
        a = await self.ask(text, type="choice", instructions="Which single desktop action does this spoken request ask for?",
                           criteria={**when, "something else": OTHER})
        name = a["choice"]
        if name not in when or (p := a["probabilities"][name]) < SURE:
            return None
        if name == LIGHTS:
            # Its words were checked one by one, which is stricter than the second question below.
            return (name, text) if alexa.light(text) else None
        do = BASE[name][1] if name in BASE else mine[name]["do"]
        if "{n}" in str(do):
            if not (n := number(text)):
                return None
            do = program(name, n)
        elif _AMOUNT.search(plain(text)):
            return None  # "Set the volume to half" is not one step down.
        sure = await self.ask(text, type="noul", instructions=f"If the computer does only this: {when[name]}, is the request completely fulfilled?")
        if p * sure["noul"] >= SURE:
            return (name, do) if name in BASE else resolve(name, do)

    def guess(self, text):
        """Decide in the pause after the words, before it is certain that they were the last."""
        text = called(text)
        key = plain(text)
        if self.url and key != self.key and simple(text) and not exact(text):
            if self.task:
                self.task.cancel()
            self.key, self.task = key, asyncio.create_task(self.pick(text))

    async def take(self, text, app=""):
        if found := exact(text):
            return found if found[0] not in BROWSER or is_browser(app) else None
        self.guess(text)
        if not self.task or self.key != plain(called(text)):
            return None
        task, self.key, self.task = self.task, None, None
        try:
            found = await asyncio.wait_for(task, 1.5)
        except (TimeoutError, httpx.HTTPError, ValueError, KeyError):
            return None
        if found and found[0] in BROWSER and not is_browser(app):
            return None
        return found
