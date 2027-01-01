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
import sys
import tempfile
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lockscreen
import phone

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
    print(json.dumps([{"name": "other", "focused": False}, {"name": "eDP-1", "focused": True}]))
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

with socket.socket() as probe:
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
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
    ops = ("screen", "override", "companion", "laptop", "do", "notes")
    for op in ops:
        client.send(op=op, on=True)
    await wait(lambda: len(bar_got) == 14)
    assert tuple(json.loads(data)["op"] for _, data in bar_got[8:]) == ops
    stranger = await Client().open()  # No hello: its picture reaches nobody.
    stranger.writer.write(phone.frame(b"B", b"file"))
    assert await stranger.closed() == [] and len(bar_got) == 14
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

    # Forget locks and removes the pairing.
    client = await unlocked()
    assert "forgotten" in await phone.ask("forget")
    await client.closed()
    assert LOCK.exists() and not phone.paired()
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
