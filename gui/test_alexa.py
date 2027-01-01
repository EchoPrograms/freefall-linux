"""Lights and songs through Alexa, without Amazon or a display. Run with the bundled Python: ../squashfs-root/python/bin/python3 -I test_alexa.py"""
import asyncio
import io
import json
import logging
import stat
import sys
import tempfile
import time
from pathlib import Path
from types import ModuleType, SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import abilities
import agents
import alexa
import native
from freefall.commands import Command, Rejected
from freefall.config import load_config
from freefall.decide import get_decider
from freefall.types import Frame
from permission import question

tmp = Path(tempfile.mkdtemp())
alexa.FOLDER = tmp / "alexa"

GOOD = ["turn off the lights", "Turn off the kitchen lights.", "please turn on the lamp", "Can you dim the bedroom light?",
        "Alexa, switch off the porchlight", "set the lamp to 40 percent", "make the lights warmer", "change the light strip to blue",
        "brighten the chandelier", "put the desk lamp on", "turn on the nightlight", "turn off all the lights", "turn on the outdoor lights", "turn on lamp A and set it to blue", "raise lamp A to 80 percent",
        "lower the lights", "increase lamp A brightness", "turn off the garage light", "turn on the fireplace light", "turn off the kitchen", "turn it off",
        "turn off the lights and play music", "turn on the fan", "turn off the TV", "close the blinds"]
BAD = ["turn off the lights and unlock the door", "turn on the light in the garage", "turn off the lights. Then order pizza",
       "turn off the lights. Then play music", "turn off the lights. Goodbye", "unlock the front door", "open the garage door", "unlock the door lights",
       "turn off the heater", "turn off the lights and the oven", "turn on the fireplace", "turn off the plug of the lamp", "open Sleep Sounds", "activate movie night",
       "turn off everything and the lights", "turn off all devices and lights", "turn on the light and call mom", "buy a light bulb",
       "set an alarm with the lights",
       "what lights are on", "start the light routine", "drop in on the lamp", "turn on the lights\nunlock", "turn on the " + "very " * 30 + "light"]
for text in GOOD:
    assert alexa.harmless(text), text
for text in ["turn off the TV", "turn on the lights and open YouTube", "turn it off"]:
    assert not alexa.light(text), text
assert alexa.light("turn off lamp A")
for text in BAD:
    assert not alexa.harmless(text), text
SALE = ["order paper towels", "buy a light bulb", "get me more paper towels", "reorder batteries", "Alexa, purchase it", "yes", "add milk to my cart",
        "put batteries in my basket", "turn off the lights and order pizza", "turn off the lights and get me paper towels", "I need batteries",
        "turn off the lights. Paper towels please", "start my free trial", "start a subscription to Music Unlimited", "make a purchase", "make a donation",
        "turn on voice purchasing", "rent a movie", "play a movie rental", "book a taxi", "compra papel", "bestell Batterien", "tell alexa to buy it",
        "make Alexa re-order soap", "turn on the lights\nbuy it", "ask Domino's to deliver", "set up a pre-order"]
for text in SALE:
    assert not alexa.allowed(text), text
    assert isinstance(agents.parse_line("alexa " + json.dumps(text)), Rejected), text
for text in GOOD + ["unlock the front door", "set the heating to 20 degrees", "play some jazz", "turn on the book light", "open the garage door"]:
    assert alexa.allowed(text), text

for text, want in {
    "Play Thriller by Michael Jackson on the Studio Dot.": ("thriller by michael jackson", "the studio dot"),
    "please play Don't Stop Believin' on Robin's Echo Dot": ("don't stop believin'", "robin's echo dot"),
    "Alexa, play Dancing on the Ceiling on Attic Dot, please": ("dancing on the ceiling", "attic dot"),
    "tell Alexa to play Mr. Brightside on my Echo": ("mr. brightside", "my echo"),
    "On the studio dot, play All I Want for Christmas Is You": ("all i want for christmas is you", "the studio dot"),
    "play Hello on Spotify on the Echo Show": ("hello", "the echo show"),
    "play Hello on the Echo Show from Spotify": ("hello", "the echo show"),
    "play rock and roll on Alexa": ("rock and roll", "alexa"),
}.items():
    assert alexa.song(text) == want, (text, alexa.song(text))
    assert alexa.allowed(text) and alexa.harmless(text), text
for text in ("play Thriller", "play Thriller on the lamp", "don't play Thriller on Studio Dot", "play Hello on Amazon Music on Studio Dot",
             "play Thriller on Studio Dot, no wait, on Attic Dot", "play Hello on Studio Dot and play Bye on Attic Dot",
             "play Hello. Then unlock the door on Studio Dot", "play Hello on Studio Dot and unlock the door", "play it on Studio Dot",
             "play the next song on Studio Dot", "play the news on Studio Dot", "play on the Studio Dot", "play Hello on Studio Dot in ten minutes",
             "what plays on Studio Dot", "play " + "very " * 30 + "long on Studio Dot"):
    assert not alexa.song(text), text

for text, want in {"Stop the music on the Studio Dot.": "the studio dot", "please pause the music on my Echo Dot": "my echo dot", "stop playing on Robin's Echo Dot": "robin's echo dot",
                   "turn off the music on the garage echo": "the garage echo", "On the attic dot, stop the music, please": "the attic dot"}.items():
    assert alexa.hush(text) == want and alexa.harmless(text) and not alexa.song(text), (text, alexa.hush(text))
for text in ("stop", "stop the music", "stop talking to Alexa", "don't stop the music on Studio Dot", "turn off the lamp on Studio Dot", "turn off Studio Dot", "stop the alarm on Studio Dot",
             "stop the music on Studio Dot and unlock the door", "play Don't Stop the Music on Studio Dot", "stop it on Studio Dot, no, on Attic Dot"):
    assert not alexa.hush(text), text

assert not alexa.ready() and alexa.told() == ""

cmd = agents.parse_line('alexa "turn off the kitchen lights"')
assert isinstance(cmd, Command) and cmd.verb == "alexa" and cmd.args == dict(text="turn off the kitchen lights"), cmd
for line in ("alexa turn off the lights", 'alexa "a" "b"', 'alexa ""', 'alexa "' + "a" * 201 + '"', 'alexa "a', "alexa is nice, isn't it"):
    assert isinstance(agents.parse_line(line), Rejected), line

alexa.save(dict(token="x"))
alexa.save(dict(token="y"))
assert stat.S_IMODE(alexa.FOLDER.stat().st_mode) == 0o700 and stat.S_IMODE((alexa.FOLDER / "login.json").stat().st_mode) == 0o600
assert list(alexa.FOLDER.iterdir()) == [alexa.FOLDER / "login.json"]

# The worker half against a fake server.
FAKE = """import json, sys, time
for line in sys.stdin:
    r = json.loads(line)
    if "devices" in r:
        print(json.dumps(dict(ok=True, devices=[dict(name="Lamp A", kind="light", state="on", switch=True)])), flush=True)
        continue
    say = r["say"]
    if say == "hang":
        time.sleep(60)
    if say == "crash":
        sys.exit(1)
    if say == "slow":
        time.sleep(0.3)
    print(json.dumps(dict(error="No.") if say in ("error", "slow") else dict(ok=True)), flush=True)
"""
(tmp / "fake.py").write_text(FAKE)
alexa.PYTHON, alexa.SCRIPT, alexa.TIMEOUT = Path(sys.executable), tmp / "fake.py", 1
assert alexa.ready() and 'alexa "' in alexa.told()


async def failed(client, text):
    try:
        await client.say(text)
    except RuntimeError as exc:
        return str(exc)


async def client_half():
    a = alexa.Alexa()
    await a.start()
    first = a.process
    assert a.known == await a.devices() and "Lamp A (light)" in alexa.told(a.known) and "state=" not in alexa.told(a.known)
    await a.say("fine")
    assert await failed(a, "error") == "No." and a.process is first
    start = time.monotonic()
    assert await failed(a, "hang") == alexa.UNSURE and time.monotonic() - start < 3 and first.returncode is not None
    await a.say("fine")  # Anew.
    assert await failed(a, "crash") == alexa.UNSURE
    await a.say("fine")
    cancelled = asyncio.create_task(a.say("slow"))
    await asyncio.sleep(0.1)
    cancelled.cancel()
    await a.say("fine")  # Not the answer to the cancelled one.
    last = a.process
    await a.close()
    assert last.returncode == 0


# The server half with a library that is not there.
sent, opened, mode = [], [], ["ok"]
log = logging.getLogger("aioamazondevices")
log.propagate = False
log.addHandler(logging.NullHandler())


class CannotConnect(Exception):
    pass


class CannotAuthenticate(Exception):
    pass


def endpoint(key, name, category, **values):
    features = [dict(name="power", properties=[dict(powerStateValue=values["power"])])] if "power" in values else []
    features += [dict(name="connectivity", properties=[dict(reachabilityStatusValue=values.get("reach"))]), dict(name="x", properties=None)]
    if "level" in values:
        features.append(dict(name="brightness", properties=[dict(brightnessStateValue=values["level"])]))
    return dict(endpointId=key, friendlyNameObject=dict(value=dict(text=name)), displayCategories=dict(primary=dict(value=category)), features=features)


HOUSE = [endpoint("1", "Lamp A", "SMARTPLUG", power="ON", reach="OK"), endpoint("2", "Foyer", "SMARTPLUG", power="OFF", reach="OK"),
         endpoint("3", "Bed", "LIGHT", power="ON", reach="OK", level=40), endpoint("4", "Deck Lights", "SMARTPLUG", power=None, reach="UNREACHABLE"),
         endpoint("5", "com app", "APPLICATION"), endpoint("6", "Front\nDoor", "CAMERA", reach="OK"), endpoint("7", "Porch", "LIGHT", power=None),
         endpoint("8", "Old", "LIGHT", power="ON", reach="UNREACHABLE")]


class Http:
    async def session_request(self, method, url, data, *args, **kw):
        asked = data[0]["variables"].get("endpointIds")
        opened.append(asked)
        if mode[0] == "expired" and len(opened) < 3:
            raise CannotAuthenticate("Unauthorized")

        async def read():
            return json.dumps([dict(data=dict(listEndpoints=dict(endpoints=[e for e in HOUSE if asked is None or e["endpointId"] in asked])))])
        return None, SimpleNamespace(read=read)


class Api:
    _http_wrapper = Http()
    _session_state_data = SimpleNamespace(alexa_website_url=Path("/"))

    def __init__(self, session, email, password, *, save_data, login_data):
        opened.append(login_data)
        self._sequence_handler = SimpleNamespace(_tasks=set())
        self._device_handler = SimpleNamespace(devices={i: SimpleNamespace(
            account_name=name, device_family=family, voice_control_supported=family != "WHA", online=name != "Garage")
            for i, (name, family) in enumerate({"Studio Dot": "ECHO", "Attic Dot": "ECHO", "Robins Echo Dot": "ECHO", "Garage": "ECHO",
                                               "Echo Show": "KNIGHT", "Jenny's TV": "FIRE_TV", "Upstairs": "WHA"}.items())})
        self.login = SimpleNamespace(login_mode_stored_data=self.stored)
        self.data = login_data

    async def stored(self):
        self.data["token"] = "refreshed"

    async def get_devices_data(self):
        pass

    async def get_default_device(self):
        return "echo"

    async def call_alexa_text_command(self, device, text):
        async def batch():
            await asyncio.sleep(0.05)
            sent.append(text)
            if mode[0] != "ok":
                try:
                    raise dict(unclear=CannotConnect, refused=CannotAuthenticate)[mode[0]]("https://secret")
                except Exception:  # noqa: BLE001
                    log.exception("Failed to send batch")

        self._sequence_handler._tasks.add(asyncio.create_task(batch()))

    async def send_media_command(self, device, command):
        await self.call_alexa_text_command(device, (getattr(device, "account_name", device), command))

    async def call_alexa_music(self, device, phrase, provider):
        await self.call_alexa_text_command(device, (getattr(device, "account_name", device), phrase, provider))


async def close():
    pass


for name, about in {"aiohttp": dict(ClientSession=lambda: SimpleNamespace(close=close)), "aioamazondevices": {},
                    "aioamazondevices.api": dict(AmazonEchoApi=Api),
                    "aioamazondevices.structures": dict(AmazonSaveDataConfig=Path, AmazonMediaControls=SimpleNamespace(Stop="Stop")), "aioamazondevices.const": {},
                    "aioamazondevices.const.http": dict(REQUEST_AGENT=dict(Amazon="x"), URI_NEXUS_GRAPHQL="g"),
                    "aioamazondevices.const.queries": dict(QUERY_DEVICE_DATA="a", QUERY_DEVICE_FEATURES="b")}.items():
    sys.modules[name] = module = ModuleType(name)
    vars(module).update(about)


async def serve(how, say="turn on the lights", **request):
    mode[0] = how
    sent.clear()
    opened.clear()
    out = io.StringIO()
    await alexa.serve(io.StringIO(json.dumps(request or dict(say=say)) + "\n"), out)
    return [json.loads(line) for line in out.getvalue().splitlines()]


async def server_half():
    assert await serve("ok") == [dict(ok=True)] and sent == ["turn on the lights"] and len(opened) == 1
    assert await serve("ok", "order paper towels") == [dict(error=alexa.NO_SALE)] and not sent
    assert json.loads((alexa.FOLDER / "login.json").read_text()) == dict(token="refreshed")
    for spoken, name in (("the Studio Dot", "Studio Dot"), ("Robin's Echo Dot", "Robins Echo Dot"), ("the attic echo", "Attic Dot"),
                         ("the studios dot", "Studio Dot"), ("the Echo Show", "Echo Show"), ("my Echo Dot", "echo")):
        assert await serve("ok", f"Play I Want It That Way on {spoken}.") == [dict(ok=True)], spoken
        assert sent == [(name, "i want it that way", "SPOTIFY")], sent
    assert await serve("ok", "Stop the music on the Attic Dot.") == [dict(ok=True)] and sent == [("Attic Dot", "Stop")], sent
    assert "error" in (await serve("ok", "stop the music on the kitchen dot"))[0] and not sent  # Never another Echo instead.
    for spoken, error in (("the kitchen dot", "No Echo is called the kitchen dot. There are Studio Dot, "), ("the garage echo", "Garage is offline.")):
        [reply] = await serve("ok", f"play Thriller on {spoken}")
        assert reply["error"].startswith(error) and not sent and len(opened) == 2, reply  # Looked again, then said so.
    assert await serve("unclear") == [dict(error=alexa.UNSURE)] and sent == ["turn on the lights"]  # It may have arrived: never twice.
    assert await serve("refused") == [dict(error="Amazon did not accept the login.")]
    assert sent == ["turn on the lights"] * 2 and len(opened) == 2


async def states():
    for how in ("ok", "expired"):  # A login that ran out is renewed: reading twice does no harm.
        (reply,) = await serve(how, devices=True)
        assert not sent and {d["name"]: (d["kind"], d["state"]) for d in reply["devices"]} == {
            "Lamp A": ("light", "on"), "Foyer": ("plug", "off"), "Bed": ("light", "on, brightness 40%"), "Deck Lights": ("light", "offline"),
            "Front Door": ("camera", "online"), "Porch": ("light", "unknown"), "Old": ("light", "offline")}, reply
        assert "5" not in opened[-1]
    assert "Foyer (plug): off" in alexa.listed(reply["devices"]) and "Front Door" not in alexa.told(reply["devices"])


# The gate, the drive line and the instant ability.
class Socket:
    async def send(self, packet):
        pass


async def drive():
    cfg = load_config()
    cfg.drive_allowed = True
    s = native.DesktopSession(cfg, ws=Socket())
    s.warming = asyncio.create_task(asyncio.sleep(0))  # Do not start Codex.
    await s.create(dict(modes=["drive"], mode="drive", drive_consent=True, capture="screen", platform="linux",
                        confirmations=True, displays=[{"id": 0}]))
    s.cmd_id = "test"
    gate = native.HyprlandGate(s, get_decider("local", cfg))
    asked = []

    async def ask(cmd, verdict):
        asked.append(question(cmd, verdict, None, ""))
        return False

    gate.confirm = ask
    frame = Frame(b"", 1280, 800, time.monotonic())
    for line, want in (('alexa "turn off the lights"', []), ('alexa "Unlock the front door."', ["Ask Alexa to “Unlock the front door”?"])):
        asked.clear()
        cmd = agents.parse_line(line)
        v = await gate.finalize(cmd, await gate.assess(cmd, frame, "Task: lights"))
        assert asked == want and (v.action == "allow") == (not want), (line, v, asked)
    cmd = agents.parse_line("house")
    v = await gate.finalize(cmd, await gate.assess(cmd, frame, "Task: which lights are on"))
    assert v.action == "allow" and agents.parse_line("house music is on") is None
    await s.close()

    said, shown = [], []

    class House:
        error = ""

        async def devices(self):
            return [dict(name="Lamp A", kind="light", state="on", switch=True)]

        async def say(self, text):
            said.append(text)
            if self.error:
                raise RuntimeError(self.error)

    screen = SimpleNamespace(local=False, clear=lambda: None)
    c = native.Connection(screen, None, lambda **d: shown.append(d))
    c.alexa = house = House()
    b = SimpleNamespace(feedback=[], failed="")
    c.session = SimpleNamespace(planning=b)
    cmd = agents.parse_line('alexa "turn off the lights"')
    assert c.doing(cmd) == ("Alexa", "turn off the lights")
    await c.extra(cmd, None)
    assert b.feedback == ["Sent to Alexa."] and not b.failed
    await c.extra(agents.parse_line("house"), None)
    assert b.feedback[-1].endswith("Lamp A (light): on") and not b.failed and said == ["turn off the lights"]
    house.error = alexa.UNSURE
    await c.extra(cmd, None)
    assert alexa.UNSURE in b.failed and "Do not send it again" in b.feedback[-1]

    async def take(text, app):
        return "house lights", text

    async def translate(text):
        return text, ""

    async def query(what):
        return {}

    async def setup(r):
        raise AssertionError("the main model must not get it")

    native.query = query
    c = native.Connection(screen, None, lambda **d: shown.append(d))
    c.alexa, c.abilities, c.setup, c.session = house, SimpleNamespace(take=take), setup, None
    c.shortcuts = SimpleNamespace(translate=translate)
    c.view = lambda **d: shown.append(dict(d, answer=c.answer, written=c.written))
    c.abilities = abilities.Abilities()  # A song needs no decision model either.
    await c.run(dict(id=1, question="Freefall, play Don't Stop Believin' on the Studio Dot.", mode="drive", drive_consent=True))
    assert said.pop() == "play Don't Stop Believin' on the Studio Dot." and shown[-1]["done"], shown
    await c.abilities.close()
    c.abilities = SimpleNamespace(take=take)
    for error, written in (("", ""), (alexa.UNSURE, alexa.UNSURE)):
        house.error = error
        said.clear()
        shown.clear()
        await c.run(dict(id=1, question="turn off the lights", mode="drive", drive_consent=True))
        assert said == ["turn off the lights"] and shown[-1]["done"] and shown[-1]["written"] == written, shown


for part in (client_half, server_half, states, drive):
    asyncio.run(asyncio.wait_for(part(), 20))
print("ok")
