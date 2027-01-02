"""The phone daemon against fake programs and a fake /proc and /sys. Nothing real is locked, started or listened to beyond 127.0.0.1.

Run: /usr/bin/python3 test_phone.py
"""

import asyncio
import base64
import json
import os
import shutil
import signal
import socket
import ssl
import sys
import tempfile
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

sys.path.insert(0, str(Path(__file__).resolve().parent))
import control
import lockscreen
import phone
import web

temp = tempfile.TemporaryDirectory()
ROOT = Path(temp.name)
BIN, RUN, PROC, SYS = ROOT / "bin", ROOT / "run", ROOT / "proc", ROOT / "sys"
for folder in (BIN, RUN / "freefall-guide", PROC, SYS / "class/power_supply/AC0", ROOT / "home"):
    folder.mkdir(parents=True)
os.environ.update(HOME=str(ROOT / "home"), XDG_RUNTIME_DIR=str(RUN), PATH=str(BIN))

FAKE = r'''#!/usr/bin/python3 -IS
import json, os, sys, time
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
name, args = os.path.basename(__file__), sys.argv[1:]
with open(root + "/log", "a") as log:
    log.write(json.dumps([name, *args]) + "\n")
if name == "tailscale":
    if args[0] == "status":
        print(json.dumps({"Self": {"UserID": 1}}))
    else:
        print(open(root + "/whois").read())
elif name == "hyprctl" and "exec_cmd" in args[-1]:
    os.makedirs(root + "/proc/999999", exist_ok=True)
    open(root + "/proc/999999/comm", "w").write("hyprlock\n")
elif name == "hyprctl" and args[:2] == ["-j", "monitors"]:
    print(json.dumps([{"name": "other", "focused": False}, {"name": "eDP-1", "focused": True, "width": 1920, "height": 1200, "transform": 0}]))
elif name == "hyprctl" and args[0] == "eval":
    os.remove(root + "/crashed")
elif name == "grim":
    sys.stdout.write(open(root + "/screen").read() if "-c" in args else "JPEG")
elif name == "systemd-inhibit":
    time.sleep(60)
'''
os.environ["HYPRLAND_INSTANCE_SIGNATURE"] = "test"
for name in ("tailscale", "hyprlock", "hyprctl", "loginctl", "grim", "notify-send", "systemctl", "systemd-inhibit"):
    (BIN / name).write_text(FAKE)
    (BIN / name).chmod(0o755)



def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


port, web_port = free_port(), free_port()
SHORT = dict(PORT=port, PROC=PROC, SYS=SYS, HELLO=1, STALL=0.5, TICK=0.05, LIVE_EVERY=0.02, RELOCK=0.6, ADDRESS_EVERY=0.1,
             MAINS_EVERY=0.05, LID_EVERY=0.05, SUSPEND_AFTER=0.3, BAR_WAIT=5)
vars(phone).update(SHORT)


async def here():
    return "127.0.0.1"


phone.address = here
MARKER = RUN / "freefall-guide/phone-unlocked"
LOCK = PROC / "999999"


def lock_screen():
    LOCK.mkdir(exist_ok=True)
    (LOCK / "comm").write_text("hyprlock\n")


linger = []  # With "slow", hyprlock ends the lock but not itself.


def fake_kill(pid, number):
    assert pid == 999999
    if number == signal.SIGUSR1 and linger == ["slow"]:
        linger[:] = ["open"]
        return
    assert number == (signal.SIGKILL if linger else signal.SIGUSR1)
    linger.clear()
    shutil.rmtree(LOCK)


phone.kill = fake_kill
phone.locked = lambda: LOCK.exists() and linger != ["open"] or (ROOT / "crashed").exists()
lockscreen.PROC = PROC


def whois(user=1, node="phone-1", tags=None):
    (ROOT / "whois").write_text(json.dumps({"Node": {"StableID": node, **({"Tags": tags} if tags else {})}, "UserProfile": {"ID": user}}))


def log():
    try:
        return [json.loads(line) for line in (ROOT / "log").read_text().splitlines()]
    except OSError:
        return []


HYPRLOCK = "hyprctl", "dispatch", 'hl.dsp.exec_cmd("hyprlock")'


def calls(*start):
    return sum(call[:len(start)] == list(start) for call in log())


async def wait(condition, seconds=4):
    assert await phone.until(condition, seconds), "timed out"


KEY = ec.generate_private_key(ec.SECP256R1())
PUBLIC = base64.b64encode(KEY.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)).decode()


class Client:
    async def open(self, say=False, **hello):
        self.reader, self.writer = await asyncio.open_connection("127.0.0.1", port)
        if hello or say:
            self.send(op="hello", version=1, device="Test <b>phone</b>", **hello)
        return self

    def send(self, **fields):
        self.writer.write(phone.message(**fields))

    async def frame(self):
        return await asyncio.wait_for(phone.read_frame(self.reader), 4)

    async def event(self, name):
        while True:
            kind, payload = await self.frame()
            if kind == b"J" and (data := json.loads(payload))["ev"] == name:
                return data

    async def closed(self):
        """True when the daemon hangs up; returns what it said before."""
        said = []
        try:
            while True:
                said.append(await self.frame())
        except (EOFError, ConnectionError):
            return said

    def unlock(self, challenge, key=KEY):
        signature = key.sign(b"freefall-unlock:" + challenge.encode(), ec.ECDSA(hashes.SHA256()))
        self.send(op="unlock", signature=base64.b64encode(signature).decode())


class Browser(Client):
    """The same over HTTPS and a WebSocket."""

    async def request(self, path, **headers):
        context = ssl.create_default_context(cafile=str(web.config().with_name("web.crt")))
        self.raw, self.writer = await asyncio.open_connection("127.0.0.1", web_port, ssl=context)
        lines = "".join(f"{k.replace('_', '-')}: {v}\r\n" for k, v in dict(Host="laptop", **headers).items())
        self.writer.write(f"GET {path} HTTP/1.1\r\n{lines}\r\n".encode())
        return (await asyncio.wait_for(self.raw.readuntil(b"\r\n\r\n"), 4)).decode()

    async def open(self, origin="https://laptop", **hello):
        head = await self.request("/link", Upgrade="websocket", Origin=origin, Sec_WebSocket_Version=13, Sec_WebSocket_Key="dGhlIHNhbXBsZSBub25jZQ==")
        assert "101" in head and "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=" in head, head
        self.got = bytearray()
        self.send(op="hello", version=1, device="Test browser", **hello)
        return self

    def write(self, data, opcode=2):
        mask = b"\x01\x02\x03\x04"
        size = bytes([0x80 | len(data)]) if len(data) < 126 else b"\xfe" + len(data).to_bytes(2, "big")
        self.writer.write(bytes([0x80 | opcode]) + size + mask + web.unmask(data, mask))

    def send(self, **fields):
        self.write(phone.message(**fields))

    async def readexactly(self, count):
        while len(self.got) < count:
            first, size = await self.raw.readexactly(2)
            size = size if size < 126 else int.from_bytes(await self.raw.readexactly(2 if size == 126 else 8), "big")
            data = await self.raw.readexactly(size)
            if first & 15 == 8:
                raise EOFError
            if first & 15 == 2:
                self.got += data
        data = bytes(self.got[:count])
        del self.got[:count]
        return data

    async def frame(self):
        return await asyncio.wait_for(phone.read_frame(self), 4)


async def denied(**hello):
    client = await Client().open(say=True, **hello)
    (kind, payload), = await client.closed()
    data = json.loads(payload)
    assert data["ev"] == "denied", data
    return data


bar_got, bar_writers = [], []


async def bar_connection(reader, writer):
    bar_writers.append(writer)
    try:
        while True:
            bar_got.append(await phone.read_frame(reader))
    except (EOFError, OSError):
        pass


async def browsers(daemon, token):
    """The web app: its server, its pairing, and two devices at a time."""
    assert "stopped" in await phone.ask("status") and not daemon.web
    (ROOT / "screen").write_text("one")
    shutil.rmtree(LOCK, ignore_errors=True)
    app = await Client().open(token=token)
    assert (await app.event("web"))["on"] is False
    await wait(lambda: daemon.phone and daemon.phone.bar)

    # Started and moved from a phone or the bar. A port that is taken changes nothing.
    for bad in (80, 70000, "x", True, port):
        app.send(op="web", port=bad)
        assert "port must be" in (await app.event("web"))["error"]
    app.send(op="web", on=True, port=web_port)
    while not (status := await app.event("web"))["running"]:
        pass
    assert status["port"] == web_port and status["url"].endswith(f":{web_port}") and not status["error"]
    assert web.config().with_name("web.key").stat().st_mode & 0o777 == 0o600
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        reply = json.loads(await phone.ask("web " + json.dumps(dict(port=taken.getsockname()[1]))))
    assert "in use" in reply["error"] and reply["running"] and reply["port"] == web_port == web.settings()["port"]

    # Pages, and who may open a link.
    head = await Browser().request("/")
    assert "200 OK" in head and "default-src 'none'" in head
    for path in ("/../PROTOCOL.md", "/..%2fPROTOCOL.md", "//etc/passwd", "/nothing.js"):
        assert "404" in await Browser().request(path)
    for origin in ("https://evil.example", "http://laptop"):
        assert "403" in await Browser().request("/link", Upgrade="websocket", Origin=origin, Sec_WebSocket_Version=13, Sec_WebSocket_Key="a")
    whois(user=2)
    try:
        assert not await Browser().request("/")
    except (EOFError, OSError):
        pass
    whois()

    # Pairing keeps the app's own. The app's token does not work here.
    client = await Browser().open(token=token)
    assert (await client.event("denied"))["forget"]
    code = (await phone.ask("pair")).split()[1]
    client = await Browser().open(code=code)
    welcome = await client.event("welcome")
    mine = welcome["token"]
    assert phone.paired() and mine not in web.config().read_text()

    # The app keeps the bar until the browser is looked at, and has it again when that goes.
    assert (await client.event("bar"))["up"] is False and daemon.phone.who == "app"
    client.send(op="front")
    assert (await client.event("bar"))["up"] is True and daemon.phone.who != "app"
    while (await app.event("bar"))["up"]:
        pass
    app.send(op="mic", on=False)
    app.send(op="notes", on=True)
    await asyncio.sleep(0.1)
    assert daemon.phone.who != "app"
    client.send(op="say", text="x" * 300)
    await wait(lambda: b"x" * 300 in bar_got[-1][1])
    app.send(op="say", text="here")
    assert (await app.event("bar"))["up"] is True
    await wait(lambda: b"here" in bar_got[-1][1])

    # Mouse and keyboard go to the monitor in the live view, and nothing stays held.
    hands = ROOT / "hands"
    (BIN / "freefall-wayland").write_text(f"""#!/usr/bin/python3 -IS
import sys
print("ready", flush=True)
for line in sys.stdin:
    open({str(hands)!r}, "a").write(line)
    print("ok", flush=True)
""")
    (BIN / "wtype").write_text(f"#!/usr/bin/python3 -IS\nimport sys\nopen({str(hands)!r}, 'a').write('text ' + sys.stdin.read() + chr(10))\n")
    for name in ("freefall-wayland", "wtype"):
        (BIN / name).chmod(0o755)
    control.HELPERS = ROOT / "none"
    done = lambda: hands.read_text().splitlines() if hands.exists() else []
    client.send(op="input", kind="key", key="KeyA", down=True)  # No live view: it goes nowhere.
    client.send(op="live", on=True, fast=True)
    assert (await client.event("monitors")) == dict(ev="monitors", items=["other", "eDP-1"], shown="eDP-1")
    for event in (dict(kind="move", x=1, y=0.5), dict(kind="move", x=-4, y="no"), dict(kind="button", button="left", down=True),
                  dict(kind="key", key="ControlLeft", down=True), dict(kind="key", key="KeyC", down=True),
                  dict(kind="key", key="KeyC", down=True), dict(kind="key", key="Nonsense", down=True), dict(kind="scroll", dx=0, dy=2),
                  dict(kind="text", text="h\u00e9\x1b")):
        client.send(op="input", **event)
    await wait(lambda: done()[-1:] == ["text h\u00e9"])
    sent = [json.loads(line) for line in done()[:-1]]
    assert [(e["op"], e.get("x"), e.get("y")) for e in sent[:2]] == [("move", 1919, 600), ("move", 0, 0)]
    assert sent[2:] == [dict(op="button", code=272, down=True), dict(op="key", code=29, down=True), dict(op="modifiers", mods=4),
                        dict(op="key", code=46, down=True), dict(op="scroll", dx=0, dy=2)]
    client.writer.close()
    await wait(lambda: len(daemon.phones) == 1)
    ended = [json.loads(line) for line in done()[8:]]
    assert dict(op="key", code=46, down=False) in ended and dict(op="modifiers", mods=0) in ended and dict(op="button", code=272, down=False) in ended

    # Locked: no input but the password, and it locks again when the one who unlocked it goes, although the app stays.
    client = await Browser().open(token=mine)
    await client.event("welcome")
    client.send(op="live", on=True)
    await client.event("monitors")
    lock_screen()
    await wait(lambda: daemon.seen)
    count = len(done())
    client.send(op="input", kind="key", key="KeyA", down=True)
    await asyncio.sleep(0.1)
    assert len(done()) == count
    phone.PASSWORD_WAIT = 0.3
    client.send(op="password", text="wrong")
    assert "password" in (await client.event("error"))["text"]
    assert "text wrong" in done() and LOCK.exists() and "wrong" not in (ROOT / "log").read_text()
    phone.PASSWORD_WAIT = 3
    client.send(op="password", text="right")
    await wait(lambda: done()[-1] == json.dumps(dict(op="key", code=28, down=False)) and "text right" in done())
    shutil.rmtree(LOCK)
    while (await client.event("lock"))["locked"]:
        pass
    assert MARKER.exists()
    client.writer.close()
    await wait(LOCK.exists)
    assert len(daemon.phones) == 1
    shutil.rmtree(LOCK)

    # Stopping it ends the browsers and leaves the app.
    client = await Browser().open(token=mine)
    await client.event("welcome")
    assert not json.loads(await phone.ask('web {"on": false}'))["running"]
    await client.closed()
    await wait(lambda: [p.who for p in daemon.phones] == ["app"])
    app.send(op="bye")
    await app.closed()
    lock_screen()


async def test():
    whois()
    daemon = phone.Daemon()
    task = asyncio.create_task(daemon.serve())
    await wait(lambda: daemon.server)
    assert (RUN / "freefall-guide/phone-ctl.sock").stat().st_mode & 0o777 == 0o600

    # Who may connect.
    for setup in (dict(user=2), dict(tags=["tag:x"]), None):
        whois(**setup) if setup else (ROOT / "whois").write_text("nonsense")
        assert await (await Client().open()).closed() == []
    whois()
    big = await Client().open()
    big.writer.write((17000).to_bytes(4, "big") + bytes(17000))
    assert await big.closed() == []
    assert await (await Client().open()).closed() == [], "no hello"
    waiting = [await Client().open() for _ in range(5)]
    assert await waiting[4].closed() == [] and daemon.waiting == 4
    for client in waiting:
        client.writer.close()
    await wait(lambda: daemon.waiting == 0)

    # Pairing.
    lock_screen()
    assert (await denied())["reason"] == phone.LOCK_FIRST and not daemon.code
    shutil.rmtree(LOCK)
    client = await Client().open()
    client.send(op="hello", version=1, device="Evil <i>\n" + "x" * 80)
    assert (await client.event("pair"))
    client.send(op="ping")
    await wait(lambda: calls("notify-send"))
    shown = log()[-1]
    assert shown[1:4] == ["-u", "critical", "Freefall phone pairing"] and "<" not in shown[4] and shown[4].count("\n") == 1
    client.writer.close()
    code = daemon.code["code"]
    assert await phone.ask("pair") == f"Code: {code}\n"
    wrong = "000000" if code != "000000" else "000001"
    for _ in range(5):
        assert (await denied(code=wrong, key=PUBLIC))["reason"] == "Wrong code."
    assert not daemon.code and "10 minutes" in (await denied())["reason"]
    assert "No pairing" in (await denied(code=code, key=PUBLIC))["reason"]
    code = (await phone.ask("pair")).split()[1]
    daemon.code["until"] = 0
    assert "No pairing" in (await denied(code=code, key=PUBLIC))["reason"]
    code = (await phone.ask("pair")).split()[1]
    assert "key" in (await denied(code=code, key="AAAA"))["reason"]
    assert not phone.paired()

    # The bar is down: it is started, and the phone is told.
    client = await Client().open(code=code, key=PUBLIC)
    welcome = await client.event("welcome")
    token = welcome["token"]
    assert not welcome["locked"] and not daemon.code
    assert phone.config().stat().st_mode & 0o777 == 0o600 and token not in phone.config().read_text()
    assert (await client.event("bar"))["up"] is False
    await wait(lambda: calls("systemctl", "--user", "start", "freefall-guide.service"))
    client.send(op="say", text="early")
    bar = await asyncio.start_unix_server(bar_connection, RUN / "freefall-guide/phone.sock")
    assert (await client.event("bar"))["up"] is True
    await wait(lambda: daemon.held("idle"))

    # Both directions, and what is not passed on.
    for op in ("welcome", "nonsense", "ping"):
        client.send(op=op)
    client.writer.write(phone.frame(b"B", b"file") + phone.frame(b"A", b"sound"))
    client.send(op="stop")
    await wait(lambda: len(bar_got) == 4)
    assert [k for k, _ in bar_got] == [b"J", b"B", b"A", b"J"] and b"early" in bar_got[0][1] and b"stop" in bar_got[3][1]
    client.send(op="tasks", on=True)
    client.send(op="task", id="a1")
    client.send(op="tell", id="a1", text="more")
    await wait(lambda: len(bar_got) == 7)
    client.send(op="model", scope="guide", id="claude")
    await wait(lambda: len(bar_got) == 8)
    ops = ("screen", "override", "companion", "laptop", "do", "notes", "kept", "keep", "later")
    for op in ops:
        client.send(op=op, on=True)
    await wait(lambda: len(bar_got) == 17)
    assert tuple(json.loads(data)["op"] for _, data in bar_got[8:]) == ops
    stranger = await Client().open()  # No hello: its picture reaches nobody.
    stranger.writer.write(phone.frame(b"B", b"file"))
    assert await stranger.closed() == [] and len(bar_got) == 17
    for name in phone.OWN_EVENTS:
        bar_writers[-1].write(phone.message(ev=name))
    bar_writers[-1].write(phone.frame(b"A", b"speech") + phone.message(ev="text", text="hi"))
    assert await client.frame() == (b"A", b"speech")
    assert json.loads((await client.frame())[1]) == {"ev": "text", "text": "hi"}
    bar_writers[-1].close()
    assert (await client.event("bar"))["up"] is False
    client.send(op="clear")
    assert (await client.event("bar"))["up"] is True
    await wait(lambda: b"clear" in bar_got[-1][1])

    # Token, device, frame size after the welcome, replacement.
    assert (await denied(token="nonsense"))["forget"]
    whois(node="phone-2")
    assert (await denied(token=token))["forget"]
    whois()
    other = await Client().open(token=token)
    await other.event("welcome")
    await client.closed()
    other.writer.write((phone.MAX_FRAME + 1).to_bytes(4, "big"))
    await other.closed()

    # Snapshot.
    client = await Client().open(token=token)
    await client.event("welcome")
    client.send(op="snapshot")
    while (got := await client.frame())[0] != b"B":
        pass
    size = int.from_bytes(got[1][:2], "big")
    assert json.loads(got[1][2:2 + size])["name"].startswith("Laptop ") and got[1][2 + size:] == b"JPEG"
    assert ["grim", "-o", "eDP-1", "-t", "jpeg", "-q", "85", "-"] in log()

    # Live: only what changed, two ahead at most, nothing while locked, and it ends when told.
    async def live():
        while (got := await client.frame())[0] != b"B":
            pass
        size = int.from_bytes(got[1][:2], "big")
        assert json.loads(got[1][2:2 + size])["kind"] == "live"
        return got[1][2 + size:]

    def screen(text):
        (ROOT / "new").write_text(text)
        os.replace(ROOT / "new", ROOT / "screen")

    async def quiet():
        taken = calls("grim", "-c")
        await asyncio.sleep(0.4)
        return calls("grim", "-c") - taken

    screen("one")
    client.send(op="live", on=True)
    assert await live() == b"one"
    assert await quiet() > 1 and daemon.phone.unseen == 1
    screen("two")
    assert await live() == b"two"
    await asyncio.sleep(0.2)
    screen("three")
    assert await quiet() == 0
    client.send(op="seen")
    assert await live() == b"three"
    client.send(op="seen")
    client.send(op="seen")
    lock_screen()
    await asyncio.sleep(0.2)
    screen("secret")
    assert await quiet() == 0
    screen("three")
    shutil.rmtree(LOCK)
    assert await live() == b"three"
    client.send(op="live", on=False)
    await asyncio.sleep(0.2)
    assert await quiet() == 0
    client.send(op="live", on=True)
    assert await live() == b"three"

    # Unlock. Not locked by itself: losing the phone locks nothing.
    client.writer.close()
    await asyncio.sleep(1)
    assert not calls(*HYPRLOCK) and await quiet() == 0
    lock_screen()
    client = await Client().open(token=token)
    challenge = (await client.event("welcome"))["challenge"]
    client.send(op="snapshot")
    assert "Unlock" in (await client.event("error"))["text"] and calls("grim", "-o") == 1
    client.unlock(challenge, ec.generate_private_key(ec.SECP256R1()))
    await client.event("error")
    fresh = (await client.event("lock"))["challenge"]
    assert fresh != challenge and LOCK.exists()
    client.unlock(challenge)  # the used one
    await client.event("error")
    challenge = (await client.event("lock"))["challenge"]
    client.unlock(challenge)
    assert (await client.event("lock"))["locked"] is False and MARKER.exists()
    assert ["hyprctl", "dispatch", 'hl.dsp.dpms({ action = "enable" })'] in log()
    before = len(log())
    client.send(op="bye")
    await client.closed()
    assert LOCK.exists() and not MARKER.exists() and calls(*HYPRLOCK) == 1
    await wait(lambda: ["hyprctl", "dispatch", 'hl.dsp.dpms({ action = "disable" })'] in log()[before:])

    async def unlocked():
        client = await Client().open(token=token)
        client.unlock((await client.event("welcome"))["challenge"])
        assert (await client.event("lock"))["locked"] is False
        return client

    # hyprlock dies: Hyprland is still locked, and only a fingerprint clears that.
    client = await Client().open(token=token)
    challenge = (await client.event("welcome"))["challenge"]
    (ROOT / "crashed").touch()
    (LOCK / "comm").unlink()
    LOCK.rmdir()
    await asyncio.sleep(0.3)
    client.send(op="snapshot")
    assert "Unlock" in (await client.event("error"))["text"]
    client.unlock(challenge)
    assert (await client.event("lock"))["locked"] is False and not (ROOT / "crashed").exists()
    client.send(op="bye")
    await client.closed()
    await wait(LOCK.exists)

    # A hyprlock that stays would keep hypridle from starting the next one.
    linger.append("slow")
    client = await unlocked()
    await wait(lambda: not LOCK.exists())
    client.send(op="bye")
    await client.closed()
    await wait(LOCK.exists)

    # Lost connection: back in time, then not.
    (await unlocked()).writer.close()
    await asyncio.sleep(0.2)
    client = await Client().open(token=token)
    await client.event("welcome")
    await asyncio.sleep(0.8)
    assert not LOCK.exists()
    client.writer.close()
    await wait(LOCK.exists)
    await wait(lambda: not MARKER.exists())

    # Five wrong ones block even a right one.
    client = await Client().open(token=token)
    await client.event("welcome")
    for _ in range(5):
        client.send(op="unlock", signature="AAAA")
        await client.event("lock")
    client.unlock(daemon.phone.challenge)
    assert "10 minutes" in (await client.event("error"))["text"] and LOCK.exists()
    daemon.no_unlock_until = 0
    client.writer.close()

    # A phone that does not read is dropped and does not block the bar.
    shutil.rmtree(LOCK)
    client = await Client().open(token=token)
    await client.event("welcome")
    await wait(lambda: daemon.phone and daemon.phone.bar)
    daemon.phone.writer.get_extra_info("socket").setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
    client.writer.transport.pause_reading()
    bar_writers[-1].write(phone.frame(b"A", bytes(8 << 20)) * 2)
    await wait(lambda: not daemon.phone, 6)
    client.writer.close()

    # Mains and lid.
    supply = SYS / "class/power_supply/AC0"
    state = PROC / "acpi/button/lid/LID/state"
    state.parent.mkdir(parents=True)
    state.write_text("state:      open\n")
    (supply / "type").write_text("Mains\n")
    (supply / "online").write_text("1\n")
    await wait(lambda: daemon.held("handle-lid-switch"))
    assert any("--what=handle-lid-switch" in call for call in log())
    before = calls(*HYPRLOCK)
    await asyncio.sleep(0.2)
    state.write_text("state:      closed\n")
    await wait(LOCK.exists)
    assert calls(*HYPRLOCK) == before + 1
    # Closed while a connected phone has it unlocked: locks only when the phone goes.
    state.write_text("state:      open\n")
    client = await unlocked()
    await asyncio.sleep(0.2)
    state.write_text("state:      closed\n")
    await asyncio.sleep(0.3)
    assert not LOCK.exists()
    client.send(op="bye")
    await client.closed()
    assert LOCK.exists()
    (supply / "online").write_text("0\n")
    await wait(lambda: calls("systemctl", "suspend"))
    assert not daemon.held("handle-lid-switch")

    await browsers(daemon, token)

    # Forget locks and removes the pairing.
    client = await unlocked()
    assert "forgotten" in await phone.ask("forget")
    await client.closed()
    assert LOCK.exists() and not phone.paired() and not web.settings()["browsers"]
    assert "paired: no" in await phone.ask("status")

    daemon.stop.set()
    await task
    bar.close()
    assert not daemon.holds

    # A killed daemon left its marker: the next one locks. SIGTERM with an unlock locks too.
    shutil.rmtree(LOCK)
    MARKER.touch()
    child = (f"import sys, asyncio; sys.path.insert(0, {str(Path(phone.__file__).parent)!r}); import lockscreen, phone; from pathlib import Path\n"
             f"lockscreen.PROC = phone.PROC = Path({str(PROC)!r}); phone.SYS = Path({str(SYS)!r})\n"
             "async def none(): return None\nphone.address = none\nphone.main()")
    process = await asyncio.create_subprocess_exec(sys.executable, "-c", child, "serve")
    await wait(lambda: LOCK.exists() and not MARKER.exists())
    await asyncio.sleep(0.3)
    shutil.rmtree(LOCK)
    MARKER.touch()
    process.terminate()
    assert await asyncio.wait_for(process.wait(), 10) == 0
    assert LOCK.exists() and not MARKER.exists()


asyncio.run(asyncio.wait_for(test(), 34))
print("ok")
