"""Lights and songs through Alexa: Freefall sends Alexa the plain sentence a person would say to an Echo.

aioamazondevices needs Python 3.13 and lives in an environment of its own, so this file has two halves: what the worker
imports, and what that environment runs as a script (alexa.py login, alexa.py serve).
"""

import asyncio
import json
import logging
import os
import re
import sys
from contextlib import suppress
from difflib import get_close_matches
from getpass import getpass
from pathlib import Path

from ahead import steps

FOLDER = Path.home() / ".config/freefall/alexa"
PYTHON = Path(__file__).resolve().parent.parent / "alexa-env/bin/python"
SCRIPT = Path(__file__).resolve()
TIMEOUT = 12
UNSURE = "Alexa did not confirm it, so it may or may not have happened."

_LIGHT = re.compile(
    r"\b(?:(?:head|night|spot|flood|down|up|back|porch|desk|table|floor|ceiling|bed|side|wall)?(?:light|lamp)s?"
    r"|light ?(?:bulb|strip)s?|bulbs?|leds?|chandeliers?|lanterns?)\b"
)
_ORDER = re.compile(  # Not open, start or activate: they begin skills and routines.
    r"(?:turn|switch|dim|brighten|darken|set|make|put|change|raise|lower|increase|decrease|close|shut|stop|pause|resume|play|(?:un)?mute)\b"
)
_LEAD = re.compile(r"^(?:(?:please|can you|could you|will you|would you|hey|alexa)\b[ ,]*)+")
# Where a word that was misheard could let somebody in, do damage or reach other people.
_MORE = re.compile(
    r"\b(?:(?:un)?lock|(?:front|back)?door|garage|gate|window|alarm|(?:dis)?arm|security|camera|oven|stove|cooker|heater|heating"
    r"|thermostat|fire|fireplace|plug|outlet|socket|freezer|fridge|water|valve|pump|kettle|iron|router|call|message|text|send"
    r"|announce|drop(?:ping)?[ -]?in|skill|routine|delete|remove|everything|(?:all|every) (?:\w+ )?device)(?:s|es|ed|ing)?\b"
)

# Nothing may be bought. A list of buying words never ends ("get me more paper towels"), so an order must also start like one for a device.
_DEVICE = re.compile(
    r"(?:turn|switch|dim|brighten|darken|set|make|put|change|raise|lower|increase|decrease|open|close|shut|(?:un)?lock"
    r"|(?:dis)?arm|start|stop|pause|resume|play|(?:un)?mute|activate|deactivate|announce)\b"
)
_BUY = re.compile(
    r"\b(?:(?:re|pre)?-?(?:buy|order|purchas)\w*|bought|shop\w*|cart|basket|check ?out|pay\w*|paid|spend\w*|subscri\w*|trial|membership"
    r"|rent\w*|donat\w*|tip|gift\w*|reserv\w*|book(?! ?(?:light|lamp|shelf|case))\w*|deliver\w*|deals?|upgrade|add|get|grab|need|want)\b"
)
_ECHO = r"(?:[\w'-]+ ){0,4}?(?:dot|alexa|echo(?: (?:dot|show|pop|spot|studio|flex|plus))?)"
_SONG = re.compile(rf"(?:(?:tell|ask) alexa to )?(?:play (?P<song>.+) on (?P<echo>{_ECHO})|on (?P<echo2>{_ECHO}),? play (?P<song2>.+))")
_HUSH = re.compile(rf"(?:(?:tell|ask) alexa to )?(?:(?:(?:stop|pause)(?: playing)?|turn off|shut off)(?: (?:the |my |this |that )?(?:music|songs?|playback|spotify))? on (?P<echo>{_ECHO})"
                   rf"|on (?P<echo2>{_ECHO}),? (?:stop|pause)(?: playing)?(?: (?:the |my )?(?:music|songs?|playback|spotify))?)")
_SPOTIFY = re.compile(r",? (?:on|from|with|using) spotify\b")
_OTHERS = re.compile(r"\b(?:on|from|with|using) (?:amazon music|i ?heart ?radio|tune ?in|my library|apple music|youtube|pandora)\b")
_NO_SONG = re.compile(  # What needs to know the conversation, and what is no music.
    r"(?:it|this|that|these|those|them)(?: (?:songs?|ones?|tracks?|again|now))*|the (?:next|previous|last|same) (?:song|one|track)(?: again)?"
    r"|.*\b(?:podcast|audio ?book|radio|news|movie|video|episode|game)s?"
)
NO_SALE = ("Freefall sends Alexa only one order in English for a device, starting with a word like turn, set, dim, lock or play, and never "
           "anything that buys, orders or subscribes. If the user wants to buy something, say that it is not possible through Alexa.")


def ready():
    return (FOLDER / "login.json").is_file() and PYTHON.exists()


def _order(text):
    return _LEAD.sub("", text.lower().replace("’", "'").strip(" .!?,"))


def song(text):
    """("thriller", "the studio dot") of "play Thriller on the Studio Dot", or None. It only ever becomes a search in
    Spotify, so a title may hold words that would buy or unlock something in a sentence for Alexa."""
    order = _SPOTIFY.sub("", re.sub(r",? please$", "", _order(text)))
    order = re.sub(rf"^(on {_ECHO}), ", r"\1 ", order)  # This comma begins no second step.
    if len(text) > 120 or _OTHERS.search(order) or len(steps(order)) != 1 or re.search(r"[!?;\n]|(?<!\b[mds][rst])(?<!\bmrs)(?<!\bft)(?<!\bvs)(?<!\bfeat)\.\s", order):
        return
    if m := _SONG.fullmatch(order):
        title, echo = (m["song"] or m["song2"]).strip(" ,"), m["echo"] or m["echo2"]
        if title and not _NO_SONG.fullmatch(title) and not re.search(rf"\bon {_ECHO}\b", title):  # Two Echos are two orders, or a correction.
            return title, echo


def hush(text):
    """"the studio dot" of "stop the music on the Studio Dot", or None."""
    if m := _HUSH.fullmatch(re.sub(r",? please$", "", _order(text))):
        return m["echo"] or m["echo2"]


def allowed(text):
    """What may reach Alexa at all, even after a yes."""
    if song(text) or hush(text):
        return True
    order = _order(text)
    return bool(_DEVICE.match(order) and not _BUY.search(order) and not re.search(r"[.!?;\n]\s*\S", order))


def harmless(text):
    """An order that runs without a question: they gave it already. Anything else is not refused here: the user is asked."""
    if song(text) or hush(text):
        return True
    order = _order(text)
    # "The garage light" is a light.
    return len(text) <= 120 and allowed(text) and bool(_ORDER.match(order)) and not _MORE.search(re.sub(rf"(?:\b\w+ )?{_LIGHT.pattern}", "light", order))


def light(text):
    """One harmless order about lights and nothing else, for what runs without the main model."""
    return harmless(text) and bool(_LIGHT.search(_order(text))) and len(steps(_order(text))) == 1


def told(devices=()):
    """For the main model. It goes with every request, so it is short."""
    if not ready():
        return ""
    names = ", ".join(f"{d['name']} ({d['kind']})" for d in devices if d["switch"])
    return ('\nYou control the house through Alexa: alexa "turn off the kitchen lights". Only when the user asks. Write what one '
            'would say to Alexa, complete, in English, naming lights as lights ("the kitchen lights", not "the kitchen"); '
            "several rooms or steps are several lines. A song on one Echo is alexa \"play Thriller by Michael Jackson on Studio Dot\", and \"stop the music on Studio Dot\" ends it. Never ask first, whatever the device: where it matters, as with locks, the user "
            "gets a yes or no question by itself. Buying, ordering or subscribing through Alexa is never possible, in no way: say so. No result comes back, so only claim it was sent; write done in the same turn if nothing else is left to do."
            "\nFor any question about whether lights or devices are on, off or reachable, write only the line house: next turn you get every device with its state "
            "right now. Never answer that from memory or by asking Alexa, and change nothing. Then answer in one or two short sentences. A plug "
            "mostly has a lamp on it: when they ask which lights are on, also name the plugs that are on. Offline means its state is unknown, not off."
            + (f"\nWhat can be switched, by its name in Alexa: {names}." if names else ""))


def listed(devices):
    """What the main model reads after house."""
    return "Devices in the house right now, names are only labels:\n" + "\n".join(f"{d['name']} ({d['kind']}): {d['state']}" for d in devices)


class Alexa:
    def __init__(self):
        self.process = None
        self.lock = asyncio.Lock()
        self.known = []  # The devices as last seen. Their names go with every request, their states do not.
        self.stale = 0  # Answers still to come for requests that were cancelled.

    async def start(self):
        """Log in before the first order, which would otherwise wait for it, and learn what is in the house."""
        if ready():
            with suppress(RuntimeError):
                await self.devices()

    async def spawn(self):
        if not self.process or self.process.returncode is not None:
            self.process = await asyncio.create_subprocess_exec(
                str(PYTHON), str(SCRIPT), "serve",
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            )
            self.stale = 0

    async def say(self, text):
        await self.request(dict(say=text), UNSURE)

    async def devices(self):
        """Every device with its state right now."""
        self.known = (await self.request(dict(devices=True), "Alexa did not answer, so the states are unknown."))["devices"]
        return self.known

    async def request(self, what, failed):
        if not ready():
            raise RuntimeError("Alexa is not set up.")
        async with self.lock:
            sent = False
            try:
                async with asyncio.timeout(TIMEOUT):
                    await self.spawn()
                    self.process.stdin.write(json.dumps(what).encode() + b"\n")
                    sent = True
                    await self.process.stdin.drain()
                    while True:
                        reply = json.loads(await self.process.stdout.readline())  # The end of the pipe is no JSON.
                        if not self.stale:
                            break
                        self.stale -= 1
            except asyncio.CancelledError:
                self.stale += sent
                raise
            except (OSError, ValueError) as exc:  # TimeoutError is an OSError.
                await self.kill()
                raise RuntimeError(failed) from exc
        if not reply.get("ok"):
            raise RuntimeError(reply.get("error") or failed)
        return reply

    async def kill(self):
        process, self.process = self.process, None
        if process:
            if process.returncode is None:
                process.kill()
            await process.wait()

    async def close(self):
        if self.process:
            self.process.stdin.close()
            with suppress(TimeoutError):
                await asyncio.wait_for(self.process.wait(), 3)
            await self.kill()


# From here on: the environment of its own.


def save(data):
    FOLDER.mkdir(parents=True, exist_ok=True)
    FOLDER.chmod(0o700)
    new = FOLDER / "login.json.new"
    new.unlink(missing_ok=True)
    with os.fdopen(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        json.dump(data, f)
    new.replace(FOLDER / "login.json")


def why(exc):
    """One plain sentence, without what the library's message may carry along."""
    kind = type(exc).__name__
    if kind == "LookupError":  # Our own words.
        return str(exc)
    if kind == "CannotConnect":
        return "Amazon cannot be reached."
    if kind == "NoOnlineDevicesError":
        return "No Echo is online."
    said = " ".join(re.sub(r"\S*://\S+|\S+@\S+", "", str(exc)).split())[:200].rstrip(" .:")
    if kind == "CannotAuthenticate":
        return f"Amazon did not accept the login{': ' + said if said else ''}."
    return f"Alexa failed ({kind}{': ' + said if said else ''})."


async def login():
    from aiohttp import ClientSession
    from aioamazondevices.api import AmazonEchoApi
    from aioamazondevices.structures import AmazonSaveDataConfig

    print("Freefall logs in to your Amazon account and appears there as one more device.\n"
          "Amazon's two-step verification with an authenticator app must be on.\n"
          "This is an unofficial way in, so Amazon can break it at any time.\n")
    email = input("Amazon e-mail: ").strip()
    password = getpass("Amazon password: ")
    code = getpass("6-digit code of your authenticator app: ").strip()
    async with ClientSession() as session:
        api = AmazonEchoApi(session, email, password, save_data=AmazonSaveDataConfig(FOLDER))
        data = await api.login.login_mode_interactive(code)
        save(data)
        print(f"Logged in. The login is stored in {FOLDER}, your e-mail and password are not.")
        devices = [d for d in (await api.get_devices_data()).values() if d.online and d.voice_control_supported]
        save(data)  # The library may have refreshed it.
        if not devices:
            print("No Echo that takes orders is online. Switch one on and log in again.")
            return
        for i, device in enumerate(devices, 1):
            print(f"  {i}. {device.account_name}")
        while True:
            choice = input("Which Echo carries out the orders? Number [1]: ").strip() or "1"
            if choice.isdecimal() and 1 <= int(choice) <= len(devices):
                break
        device = devices[int(choice) - 1]
        await api.set_default_device(device)
    print(f"{device.account_name} carries out the orders. Restart Freefall to use it.\n"
          f"To take the access away: delete {FOLDER} and deregister the device in your Amazon account.")


def device(endpoint, features):
    """One device in plain words, or None for what is no device, like the apps on a television."""
    def text(value):
        return " ".join(str(((value or {}).get("value") or {}).get("text") or "").split())[:60]

    category = ((endpoint.get("displayCategories") or {}).get("primary") or {}).get("value") or "OTHER"
    name = text(endpoint.get("friendlyNameObject"))
    if not name or category == "APPLICATION":
        return None
    values = {}
    for feature in features or []:
        for p in feature.get("properties") or []:
            for key in ("powerStateValue", "brightnessStateValue", "reachabilityStatusValue"):
                if p.get(key) is not None:
                    values[key] = p[key]
    switch = any(f.get("name") == "power" for f in features or [])
    power, reach = values.get("powerStateValue"), values.get("reachabilityStatusValue")
    if reach == "UNREACHABLE":
        state = "offline"
    elif power:
        state = power.lower()
        if power == "ON" and "brightnessStateValue" in values:
            state += f", brightness {values['brightnessStateValue']}%"
    else:
        state = "online" if reach == "OK" and not switch else "unknown"
    if category == "LIGHT" or switch and _LIGHT.search(name.lower()):
        kind = "light"
    elif category == "ALEXA_VOICE_ENABLED":
        kind = text(endpoint.get("model")) or "Alexa device"
    else:
        kind = dict(SMARTPLUG="plug").get(category, category.lower().replace("_", " "))
    return dict(name=name, kind=kind, state=state, switch=switch)


class Link:
    """One logged in connection."""

    async def open(self):
        from aiohttp import ClientSession
        from aioamazondevices.api import AmazonEchoApi
        from aioamazondevices.structures import AmazonSaveDataConfig

        self.data = json.loads((FOLDER / "login.json").read_text())
        self.saved = json.dumps(self.data)
        self.session = ClientSession()
        try:
            self.api = AmazonEchoApi(self.session, "", "", save_data=AmazonSaveDataConfig(FOLDER), login_data=self.data)
            await self.api.login.login_mode_stored_data()
            await self.api.get_devices_data()
            self.device = await self.api.get_default_device()
            self.keep()
        except BaseException:
            await self.session.close()
            raise
        return self

    def keep(self):
        if (now := json.dumps(self.data)) != self.saved:
            save(self.data)
            self.saved = now

    def echo(self, spoken):
        """The Echo of that name, also when it was misheard a little. "My Echo Dot" is the chosen one."""
        def key(name):
            return " ".join(re.sub(r"\b(?:the|my|echo|dot|alexa)\b", "", re.sub(r"['’]", "", name.lower())).split())

        if not key(spoken):
            return self.device
        echos = {key(d.account_name): d for d in self.api._device_handler.devices.values()
                 if d.voice_control_supported and d.device_family not in ("TABLET", "FIRE_TV")}
        if not (found := get_close_matches(key(spoken), echos, 1, 0.75)):
            raise LookupError(f"No Echo is called {spoken}. There are {', '.join(d.account_name for d in echos.values())}.")
        if not echos[found[0]].online:
            raise LookupError(f"{echos[found[0]].account_name} is offline.")
        return echos[found[0]]

    async def send(self, text):
        """The library sends a moment later in the background and only logs a failure, so wait and listen."""
        errors = []
        handler = logging.Handler(logging.ERROR)
        handler.emit = errors.append
        log = logging.getLogger("aioamazondevices")
        log.addHandler(handler)
        try:
            if spoken := hush(text):
                from aioamazondevices.structures import AmazonMediaControls

                await self.api.send_media_command(self.echo(spoken), AmazonMediaControls.Stop)
            elif found := song(text):
                await self.api.call_alexa_music(self.echo(found[1]), found[0], "SPOTIFY")
            else:
                await self.api.call_alexa_text_command(self.device, text)
            tasks = tuple(self.api._sequence_handler._tasks)
            if not tasks:
                raise RuntimeError("the chosen Echo takes no orders")
            await asyncio.gather(*tasks)
        finally:
            log.removeHandler(handler)
        if errors:
            raise (errors[0].exc_info or (None, None))[1] or RuntimeError(errors[0].getMessage())
        self.keep()

    async def ask(self, name, query, **variables):
        """The library has these queries and the login, but keeps only the Echos of what comes back."""
        from aioamazondevices.const.http import REQUEST_AGENT, URI_NEXUS_GRAPHQL

        http, state = self.api._http_wrapper, self.api._session_state_data
        _, reply = await http.session_request(
            "POST", state.alexa_website_url.joinpath(URI_NEXUS_GRAPHQL), [dict(operationName=name, variables=variables, query=query)], True,
            {"User-Agent": REQUEST_AGENT["Amazon"]}, fail_fast=True,
        )
        return json.loads(await reply.read())[0]["data"]["listEndpoints"]["endpoints"]

    async def devices(self):
        from aioamazondevices.const.queries import QUERY_DEVICE_DATA, QUERY_DEVICE_FEATURES

        found = {e["endpointId"]: e for e in await self.ask("getDevicesBaseData", QUERY_DEVICE_DATA) if device(e, [])}
        states = await self.ask("getEndpointFeatures", QUERY_DEVICE_FEATURES, endpointIds=list(found)) if found else []
        features = {s["endpointId"]: s.get("features") for s in states}
        self.keep()
        # What can be switched first, then by name.
        return sorted((device(e, features.get(key)) for key, e in found.items()), key=lambda d: (not d["switch"], d["name"].lower()))


async def serve(requests, replies):
    link = None
    with suppress(Exception):  # Reported at the first order, which tries again.
        link = await Link().open()
    while line := await asyncio.to_thread(requests.readline):
        request = json.loads(line)
        text = request.get("say", "")
        for _ in range(2):
            if "devices" not in request and not allowed(text):  # The last stop before Amazon, whoever asks.
                reply = dict(error=NO_SALE)
                break
            try:
                link = link or await Link().open()
                if "devices" in request:
                    reply = dict(ok=True, devices=await link.devices())
                else:
                    await link.send(text)
                    reply = dict(ok=True)
                break
            except Exception as exc:  # noqa: BLE001 - every failure goes back to the worker
                # Refused, or not even connected: a second try cannot dim twice. An order without a reply may have arrived.
                # A missing Echo was not sent to either, and a new login knows what was renamed or switched on since.
                again = not link or "devices" in request or type(exc).__name__ in ("CannotAuthenticate", "LookupError")
                reply = dict(error=why(exc) if again or type(exc).__name__ != "CannotConnect" else UNSURE)
                if link:
                    await link.session.close()
                    link = None
                if not again:
                    break
        replies.write(json.dumps(reply) + "\n")
        replies.flush()
    if link:
        await link.session.close()


if __name__ == "__main__":
    os.umask(0o077)
    # The library would print its own messages, with details of the account.
    log = logging.getLogger("aioamazondevices")
    log.addHandler(logging.NullHandler())
    log.propagate = False
    if sys.argv[1:] == ["serve"]:
        out, sys.stdout = sys.stdout, sys.stderr  # Nothing but answers may reach the worker.
        asyncio.run(serve(sys.stdin, out))
    elif sys.argv[1:] == ["devices"]:
        async def show():
            link = await Link().open()
            try:
                print(listed(await link.devices()))
            finally:
                await link.session.close()

        try:
            asyncio.run(show())
        except Exception as exc:  # noqa: BLE001 - a sentence, not a traceback
            sys.exit(why(exc))
    elif sys.argv[1:] == ["login"]:
        try:
            asyncio.run(login())
        except (KeyboardInterrupt, EOFError):
            sys.exit("\nCancelled.")
        except Exception as exc:  # noqa: BLE001 - a sentence, not a traceback
            sys.exit(why(exc))
    else:
        sys.exit("usage: alexa.py login | devices")
