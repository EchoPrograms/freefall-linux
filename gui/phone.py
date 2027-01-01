"""The laptop side of "Freefall on the phone", see ../phone/PROTOCOL.md.

phone.py serve | pair | forget | status
"""

import asyncio
import base64
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import signal
import socket
import subprocess as sp
import sys
import tempfile
import time
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

import compositor
from lockscreen import locked, lockers, others

PORT = 47615
PROC, SYS = Path("/proc"), Path("/sys")
HELLO, IDLE, PING, STALL, TICK = 10, 45, 15, 20, 1
RELOCK, CODE_TTL, BLOCK = 60, 300, 600
ADDRESS_EVERY, MAINS_EVERY, LID_EVERY, SUSPEND_AFTER, BAR_WAIT = 10, 5, 2, 10, 30
LOCK_WAIT, UNLOCK_WAIT = 5, 3
LIVE_EVERY, LIVE_AHEAD = 0.1, 2  # Seconds between pictures, and how many may be under way: more would only make them late.
MAX_FRAME, HELLO_FRAME = 32 << 20, 16 << 10
TO_BAR = ("mic", "say", "answer", "stop", "hush", "clear", "sound", "tasks", "task", "tell", "model",
          "screen", "override", "companion", "laptop", "do", "notes")
OWN_EVENTS = ("welcome", "pair", "denied", "lock", "bar")
LOCK_FIRST = "Unlock the laptop first, the code is shown there."
kill = os.kill


def now():
    return time.clock_gettime(time.CLOCK_BOOTTIME)  # codes and blocks must run out during suspend too


def config():
    return Path(os.environ["HOME"]) / ".config/freefall/phone.json"


def runtime():
    return Path(os.environ["XDG_RUNTIME_DIR"]) / "freefall-guide"


def paired():
    try:
        return json.loads(config().read_text())
    except (OSError, ValueError):
        return None


def store(data):
    config().parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=config().parent)  # 0600
    with os.fdopen(fd, "w") as file:
        json.dump(data, file)
        file.flush()
        os.fsync(file.fileno())
    os.replace(temp, config())


def same(a, b):
    return isinstance(a, str) and hmac.compare_digest(a.encode(errors="replace"), b.encode())


def digest(token):
    return hashlib.sha256(token.encode(errors="replace")).hexdigest()


def frame(kind, payload):
    return (len(payload) + 1).to_bytes(4, "big") + kind + payload


def message(**fields):
    return frame(b"J", json.dumps(fields).encode())


def picture(kind, name, image):
    header = json.dumps({"kind": kind, "mime": "image/jpeg", "name": name}).encode()
    return frame(b"B", len(header).to_bytes(2, "big") + header + image)


def parse(payload):
    try:
        data = json.loads(payload.decode())
    except (ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


async def read_frame(reader, limit=MAX_FRAME):
    size = int.from_bytes(await reader.readexactly(4), "big")
    if not 0 < size <= limit:
        raise ValueError("frame size")
    data = await reader.readexactly(size)
    return data[:1], data[1:]


async def drain(writer):
    """Waits as long as the other side reads; one that takes nothing for STALL seconds is cut off."""
    while True:
        before = writer.transport.get_write_buffer_size()
        try:
            return await asyncio.wait_for(writer.drain(), STALL)
        except TimeoutError:
            if writer.transport.get_write_buffer_size() >= before:
                writer.transport.abort()
                raise ConnectionError("stalled") from None


async def run(*argv, timeout=5):
    """The output of a program, or None if it failed."""
    try:
        process = await asyncio.create_subprocess_exec(*argv, stdin=-3, stdout=-1, stderr=-3)
    except OSError:
        return None
    try:
        out, _ = await asyncio.wait_for(process.communicate(), timeout)
        return out if process.returncode == 0 else None
    except TimeoutError:
        return None
    finally:
        if process.returncode is None:
            process.kill()


async def address():
    try:
        ip = ipaddress.ip_address((await run("tailscale", "ip", "-4") or b"").decode().split()[0])
    except (ValueError, IndexError):
        return None
    return str(ip) if ip in ipaddress.ip_network("100.64.0.0/10") else None


async def identify(peer):
    """The StableID of a peer that is this user's own untagged device, else None."""
    try:
        who = json.loads(await run("tailscale", "whois", "--json", f"{peer[0]}:{peer[1]}"))
        me = json.loads(await run("tailscale", "status", "--json"))["Self"]["UserID"]
        node = who["Node"]
        if me and who["UserProfile"]["ID"] == me and not node.get("Tags") and isinstance(node["StableID"], str):
            return node["StableID"] or None
    except (TypeError, ValueError, KeyError, AttributeError):
        pass
    return None


async def until(condition, seconds):
    end = time.monotonic() + seconds
    while not condition():
        if time.monotonic() > end:
            return False
        await asyncio.sleep(0.1)
    return True


async def monitor():
    """The name of the one in use, or None."""
    try:
        return next(m["name"] for m in await compositor.query("monitors") if m["focused"])
    except (TypeError, ValueError, KeyError, StopIteration, OSError, RuntimeError, sp.SubprocessError):
        return None


async def dpms(action):
    await run(*compositor.command("dpms", action == "enable"))


def mains():
    for supply in (SYS / "class/power_supply").glob("*"):
        try:
            if (supply / "type").read_text().strip() == "Mains" and (supply / "online").read_text().strip() == "1":
                return True
        except OSError:
            continue
    return False


def lid():
    """True: closed. None: there is no lid."""
    states = [path.read_text() for path in PROC.glob("acpi/button/lid/*/state")]
    return any("closed" in state for state in states) if states else None


class Phone:
    def __init__(self, writer):
        self.writer, self.sent = writer, time.monotonic()
        self.challenge = self.bar = self.bar_task = self.live = None
        self.pending = []
        self.unseen = 0  # Live pictures that the phone has not shown yet.

    async def send(self, data):
        self.sent = time.monotonic()
        try:
            self.writer.write(data)
            await drain(self.writer)
        except OSError:
            self.writer.transport.abort()


class Daemon:
    def __init__(self):
        self.phone = self.code = self.server = self.ip = self.lost = self.seen = None
        self.waiting = self.wrong = 0
        self.no_code_until = self.no_unlock_until = 0
        self.snapping = False
        self.holds, self.tasks = {}, set()
        self.screen = asyncio.Lock()
        self.stop = asyncio.Event()
        self.marker = runtime() / "phone-unlocked"

    def spawn(self, coroutine):
        task = asyncio.create_task(coroutine)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return task

    # --- the screen lock

    async def lock(self):
        async with self.screen:
            # Lockers are started by the compositor: a child of ours would inherit NoNewPrivileges (no password check) and die with the service.
            for cmd in compositor.lockers():
                if locked():
                    break
                await run(*cmd)
                await until(locked, LOCK_WAIT)
            if locked():
                self.marker.unlink(missing_ok=True)
                await dpms("disable")
            else:
                print("could not lock the screen", file=sys.stderr, flush=True)

    async def unlock(self, phone, signature):
        challenge, phone.challenge = phone.challenge, None
        if now() < self.no_unlock_until:
            return await self.refuse(phone, "Too many wrong tries. Unlock is off for 10 minutes.")
        try:
            key = serialization.load_der_public_key(base64.b64decode(paired()["key"]))
            key.verify(base64.b64decode(signature, validate=True), b"freefall-unlock:" + challenge.encode(), ec.ECDSA(hashes.SHA256()))
        except Exception:  # anything that is not a valid signature is a wrong one
            self.wrong += 1
            if self.wrong >= 5:
                self.wrong, self.no_unlock_until = 0, now() + BLOCK
            return await self.refuse(phone, "The laptop did not accept the fingerprint.")
        self.wrong = 0
        async with self.screen:
            if locked() and self.phone is phone:
                self.seen = True
                self.marker.touch()  # before the signal: being killed in between must still end in a lock
                await dpms("enable")  # hyprlock ends the lock with a frame, and a dark display draws none
                pids = lockers()
                for pid in pids:
                    self.tell(pid, signal.SIGUSR1)
                clear = None if pids or others() else compositor.clear_lock()
                if clear:  # It crashed.
                    await run(*clear)
                if not (pids or clear):
                    await phone.send(message(ev="error", text="The phone cannot unlock this screen locker."))
                elif await until(lambda: not locked(), UNLOCK_WAIT):
                    # One that still waits for a password would keep the next one from starting: hypridle looks for it.
                    await until(lambda: not lockers(), 0.5)
                    for pid in set(pids) & set(lockers()):
                        if not locked():
                            self.tell(pid, signal.SIGKILL)
                else:
                    await phone.send(message(ev="error", text="The laptop did not unlock."))
        await self.sync(always=True)

    @staticmethod
    def tell(pid, number):
        try:
            kill(pid, number)
        except ProcessLookupError:
            pass

    async def refuse(self, phone, text):
        await phone.send(message(ev="error", text=text))
        await self.sync(always=True)

    async def sync(self, always=False):
        """Follows the lock state and tells the phone, with a new challenge."""
        if self.screen.locked():
            return
        is_locked = locked()
        if is_locked and self.seen is False:
            self.marker.unlink(missing_ok=True)  # someone else locked it: the phone's unlock is over
        changed, self.seen = is_locked != self.seen, is_locked
        if self.phone and (changed or always):
            self.phone.challenge = base64.b64encode(secrets.token_bytes(32)).decode()
            await self.phone.send(message(ev="lock", locked=is_locked, challenge=self.phone.challenge))

    # --- inhibitors, power, lid

    def held(self, what):
        return what in self.holds and self.holds[what].returncode is None

    async def hold(self, what, on, why):
        if on and not self.held(what):
            try:
                self.holds[what] = await asyncio.create_subprocess_exec(
                    "systemd-inhibit", f"--what={what}", "--who=Freefall", f"--why={why}", "sleep", "infinity", stdin=-3, stdout=-3)
            except OSError:
                pass
        elif not on and what in self.holds:
            process = self.holds.pop(what)
            if process.returncode is None:
                process.terminate()
                await process.wait()

    async def watch(self):
        while True:
            if self.phone or self.marker.exists():
                await self.sync()
            else:
                self.seen = None
            await self.hold("idle", bool(self.phone) and self.seen is False, "The phone is connected")
            if phone := self.phone:  # written without drain, so that a stuck side cannot stall this loop
                if time.monotonic() - phone.sent > PING:
                    phone.sent = time.monotonic()
                    phone.writer.write(message(ev="ping"))
                if phone.bar and time.monotonic() - phone.bar_sent > PING:
                    phone.bar_sent = time.monotonic()
                    phone.bar.write(message(op="ping"))
            await asyncio.sleep(TICK)

    async def power(self):
        was = False
        while True:
            on = mains()
            await self.hold("handle-lid-switch", on, "On mains power the phone can reach the laptop")
            if was and not on and lid():
                asleep = now() - time.monotonic()
                await asyncio.sleep(SUSPEND_AFTER)
                # If the two clocks drifted apart it did suspend in between.
                if now() - time.monotonic() - asleep < 1 and lid() and not mains():
                    await run("systemctl", "suspend")
            was = on
            await asyncio.sleep(MAINS_EVERY)

    async def lid_watch(self):
        was = None
        while True:
            closed = lid()
            # A phone that unlocked it keeps it open; the marker makes it lock when that phone goes.
            if closed and was is False and self.held("handle-lid-switch") and not (self.phone and self.marker.exists()):
                await self.lock()
            was = closed
            await asyncio.sleep(LID_EVERY)

    # --- connections

    async def listen(self):
        while True:
            ip = await address()
            if self.server and ip != self.ip:
                self.server.close()
                self.server = None
                self.drop()
            if ip and not self.server:
                try:
                    self.server = await asyncio.start_server(self.connection, ip, PORT)
                    self.ip = ip
                except OSError:
                    pass
            await asyncio.sleep(ADDRESS_EVERY)

    def drop(self):
        if self.phone:
            self.phone.writer.transport.abort()

    async def connection(self, reader, writer):
        if self.waiting >= 4:
            return writer.transport.abort()
        self.waiting += 1
        phone = None
        try:
            try:
                phone = await self.greet(reader, writer)
            finally:
                self.waiting -= 1
            if phone:
                await self.serve_phone(reader, phone)
        except (OSError, EOFError, ValueError, TimeoutError):
            pass
        except Exception as error:  # the type only: the text could hold what a peer sent
            print("connection failed:", type(error).__name__, file=sys.stderr, flush=True)
        finally:
            writer.close()
            if phone:
                await self.left(phone)

    async def greet(self, reader, writer):
        """Everything before the welcome. The Phone when welcomed."""
        async with asyncio.timeout(HELLO):
            node = await identify(writer.get_extra_info("peername"))
            if not node:
                return None
            kind, payload = await read_frame(reader, HELLO_FRAME)
        deadline = now() + CODE_TTL
        while True:
            hello = parse(payload) if kind == b"J" else {}
            if hello.get("op") != "hello" or hello.get("version") != 1:
                return None
            name = re.sub(r"[^A-Za-z0-9 ._-]", "", str(hello.get("device", ""))).lstrip("- .")[:40] or "Phone"
            token = None
            if "token" in hello:
                known = paired()
                if not (known and isinstance(hello["token"], str) and known["node"] == node
                        and same(digest(hello["token"]), known["token"])):
                    return self.deny(writer, "This phone is not paired with the laptop any more.", forget=True)
            elif locked():
                return self.deny(writer, LOCK_FIRST)
            elif "code" in hello:
                reason = self.check_code(hello["code"])
                if reason:
                    return self.deny(writer, reason)
                try:
                    der = base64.b64decode(hello["key"], validate=True)
                    key = serialization.load_der_public_key(der)
                    assert isinstance(key, ec.EllipticCurvePublicKey) and key.curve.name == "secp256r1"
                except Exception:
                    return self.deny(writer, "The phone sent a key the laptop cannot use.")
                token = secrets.token_urlsafe(32)
                store({"node": node, "token": digest(token), "key": base64.b64encode(der).decode(), "device": name})
                self.code = None
            else:
                if not await self.show_code(name):
                    return self.deny(writer, "Too many wrong codes. Try again in 10 minutes.")
                writer.write(message(ev="pair"))
                payload = None
                while payload is None or parse(payload).get("op") == "ping":  # the user is typing the code
                    kind, payload = await asyncio.wait_for(read_frame(reader, HELLO_FRAME), min(IDLE, deadline - now()))
                continue
            return await self.welcome(writer, token)

    def deny(self, writer, reason, **more):
        writer.write(message(ev="denied", reason=reason, **more))

    async def welcome(self, writer, token):
        old, phone = self.phone, Phone(writer)
        if self.lost:
            self.lost.cancel()
            self.lost = None
        is_locked = locked()
        if is_locked and self.seen is False:
            self.marker.unlink(missing_ok=True)
        self.seen = is_locked
        self.phone = phone
        if old:
            old.writer.transport.abort()
        phone.challenge = base64.b64encode(secrets.token_bytes(32)).decode()
        await phone.send(message(ev="welcome", laptop=socket.gethostname(), locked=is_locked, challenge=phone.challenge,
                                 **({"token": token} if token else {})))
        phone.bar_task = self.spawn(self.bar(phone))
        return phone

    async def serve_phone(self, reader, phone):
        while self.phone is phone:
            kind, payload = await asyncio.wait_for(read_frame(reader), IDLE)
            if self.phone is not phone:
                return
            data = parse(payload) if kind == b"J" else {}
            op = data.get("op")
            if op == "unlock":
                await self.unlock(phone, data.get("signature"))
            elif op == "lock":
                await self.lock()
                await self.sync()
            elif op == "snapshot":
                if not self.snapping:
                    self.snapping = True
                    self.spawn(self.snapshot(phone))
            elif op == "live":
                if phone.live:
                    phone.live.cancel()
                phone.live = self.spawn(self.live(phone)) if data.get("on") is True else None
            elif op == "seen":
                phone.unseen = max(0, phone.unseen - 1)
            elif op == "bye":
                if self.marker.exists():
                    await self.lock()
                return
            elif kind in (b"A", b"B") or (kind == b"J" and op in TO_BAR):
                await self.to_bar(phone, kind, payload, op)

    async def left(self, phone):
        if phone.bar_task:
            phone.bar_task.cancel()
        if phone.live:
            phone.live.cancel()
        if self.phone is phone:
            self.phone = None
            if self.marker.exists() and not self.stop.is_set():
                self.lost = self.spawn(self.relock_later())

    async def relock_later(self):
        await asyncio.sleep(RELOCK)
        self.lost = None  # from here on a returning phone no longer cancels the lock half way
        if self.marker.exists():
            await self.lock()

    async def snapshot(self, phone):
        try:
            if locked():
                return await phone.send(message(ev="error", text="Unlock the laptop first."))
            name = await monitor()
            image = await run("grim", "-o", name, "-t", "jpeg", "-q", "85", "-") if name else None
            data = picture("snapshot", time.strftime("Laptop %H:%M"), image or b"")
            if locked():
                await phone.send(message(ev="error", text="Unlock the laptop first."))
            elif not image or len(data) > MAX_FRAME:
                await phone.send(message(ev="error", text="The laptop could not take a picture."))
            else:
                await phone.send(data)
        finally:
            self.snapping = False

    async def live(self, phone):
        """The screen as it changes. A slow network gets fewer pictures, not older ones."""
        phone.unseen = 0
        last = name = None
        looked, failed = -9, False
        while self.phone is phone:
            start = time.monotonic()
            if locked():
                last = None  # The phone put its picture away.
            elif phone.unseen < LIVE_AHEAD:
                if start - looked > 1:  # Another monitor may be in use now.
                    looked, name = start, await monitor()
                # Not scaled down: grim needs six times as long for that as for the larger picture.
                image = await run("grim", "-c", "-o", name, "-t", "jpeg", "-q", "50", "-") if name else None
                if not image:
                    if not failed:
                        failed = True
                        await phone.send(message(ev="error", text="The laptop could not take a picture."))
                    await asyncio.sleep(1)
                elif image != last and not locked():
                    last, failed = image, False
                    phone.unseen += 1
                    await phone.send(picture("live", "Laptop", image))
            await asyncio.sleep(max(0, start + LIVE_EVERY - time.monotonic()))

    # --- the bar

    async def to_bar(self, phone, kind, payload, op):
        data = frame(kind, payload)
        if phone.bar:
            phone.bar_sent = time.monotonic()
            try:
                phone.bar.write(data)
                await drain(phone.bar)
            except OSError:
                phone.bar.transport.abort()
            return
        if phone.bar_task.done():
            if kind != b"B" and op not in ("mic", "say", "tell", "clear"):
                return
            phone.bar_task = self.spawn(self.bar(phone))
        # Kept until the bar is there; sound is not. A message goes after its pictures, so a full list loses it before them.
        if kind != b"A" and len(phone.pending) < 8:
            phone.pending.append(data)

    async def bar(self, phone):
        end, told = time.monotonic() + BAR_WAIT, False
        while True:
            try:
                reader, writer = await asyncio.open_unix_connection(runtime() / "phone.sock")
                break
            except OSError:
                if not told:
                    told = True
                    await phone.send(message(ev="bar", up=False))
                    await run("systemctl", "--user", "start", "freefall-guide.service", timeout=10)
                if time.monotonic() > end:
                    phone.pending.clear()
                    return
                await asyncio.sleep(0.5)
        try:
            writer.write(b"".join(phone.pending))
            phone.pending.clear()
            phone.bar, phone.bar_sent = writer, time.monotonic()
            await phone.send(message(ev="bar", up=True))
            while True:
                kind, payload = await asyncio.wait_for(read_frame(reader), IDLE)
                if kind != b"J" or ((data := parse(payload)) and data.get("ev") not in OWN_EVENTS):
                    await phone.send(frame(kind, payload))
        except (OSError, EOFError, ValueError, TimeoutError):
            pass
        finally:
            phone.bar = None
            writer.close()
        await phone.send(message(ev="bar", up=False))

    # --- pairing and the control socket

    async def show_code(self, name, force=False):
        """The open code, making one if there is none. None while blocked."""
        if not (self.code and now() < self.code["until"]):
            if now() < self.no_code_until and not force:
                return None
            self.no_code_until = 0
            self.code = {"code": f"{secrets.randbelow(10**6):06}", "until": now() + CODE_TTL, "tries": 0}
        code = self.code["code"]
        if not force:
            await run("notify-send", "-u", "critical", "Freefall phone pairing", f"{name}\nCode: {code}")
        return code

    def check_code(self, given):
        """None if right, else the reason."""
        if not (self.code and now() < self.code["until"]):
            return "No pairing code is open. Ask for a new one."
        if same(given, self.code["code"]):
            return None
        self.code["tries"] += 1
        if self.code["tries"] >= 5:
            self.code, self.no_code_until = None, now() + BLOCK
        return "Wrong code."

    async def control(self, reader, writer):
        try:
            command = (await asyncio.wait_for(reader.readline(), 5)).decode().strip()
            if command == "pair":
                reply = f"Code: {await self.show_code('', force=True)}"
            elif command == "forget":
                config().unlink(missing_ok=True)
                self.code = None
                self.drop()
                if self.marker.exists():
                    await self.lock()
                reply = "The phone is forgotten."
            else:
                known = paired()
                reply = (f"paired: {known['device'] if known else 'no'}\nconnected: {'yes' if self.phone else 'no'}\n"
                         f"listening: {'yes' if self.server else 'no (is Tailscale up?)'}")
            writer.write(reply.encode() + b"\n")
            await writer.drain()
        except (OSError, ValueError, TimeoutError):
            pass
        finally:
            writer.close()

    async def serve(self):
        runtime().mkdir(mode=0o700, exist_ok=True)
        path = runtime() / "phone-ctl.sock"
        try:
            (await asyncio.open_unix_connection(path))[1].close()
            sys.exit("phone.py is already running")
        except OSError:
            path.unlink(missing_ok=True)
        control = await asyncio.start_unix_server(self.control, path)
        path.chmod(0o600)  # until here the 0700 folder keeps others out
        for number in (signal.SIGTERM, signal.SIGINT):
            asyncio.get_running_loop().add_signal_handler(number, self.stop.set)
        jobs = []
        try:
            if self.marker.exists():
                await self.lock()
            jobs = [asyncio.create_task(job) for job in (self.stop.wait(), self.listen(), self.watch(), self.power(), self.lid_watch())]
            done, _ = await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
            for job in done:
                job.result()  # a loop that failed ends the daemon, systemd starts it again
        finally:
            self.stop.set()
            for job in jobs:
                job.cancel()
            if self.server:
                self.server.close()
            control.close()
            self.drop()
            try:
                if self.marker.exists():
                    await self.lock()
            finally:
                for what in list(self.holds):
                    await self.hold(what, False, "")


async def ask(command):
    reader, writer = await asyncio.open_unix_connection(runtime() / "phone-ctl.sock")
    writer.write(command.encode() + b"\n")
    reply = await asyncio.wait_for(reader.read(), 30)
    writer.close()
    return reply.decode()


def main():
    command = (sys.argv[1:] or ["serve"])[0]
    if command == "serve":
        async def serve():
            await Daemon().serve()
        asyncio.run(serve())
    elif command in ("pair", "forget", "status"):
        try:
            print(asyncio.run(ask(command)), end="")
        except OSError:
            if command != "forget":
                sys.exit("The phone service is not running.")
            config().unlink(missing_ok=True)  # a lost phone must be removable without the service
            print("The phone is forgotten.")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
