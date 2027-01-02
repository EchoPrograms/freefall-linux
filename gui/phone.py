"""The laptop side of "Freefall on the phone", see ../phone/PROTOCOL.md.

phone.py serve | pair | forget | status | web [start | stop | PORT]
"""

import asyncio
import base64
import errno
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
import control
import web
from lockscreen import locked, lockers, others

PORT = 47615
PROC, SYS = Path("/proc"), Path("/sys")
HELLO, IDLE, PING, STALL, TICK = 10, 45, 15, 20, 1
RELOCK, CODE_TTL, BLOCK = 60, 300, 600
ADDRESS_EVERY, CERT_EVERY, MAINS_EVERY, LID_EVERY, SUSPEND_AFTER, BAR_WAIT = 10, 86400, 5, 2, 10, 30
LOCK_WAIT, UNLOCK_WAIT, PASSWORD_WAIT = 5, 3, 8
LIVE_EVERY, LIVE_FAST, LIVE_AHEAD = 0.1, 0.04, 2  # Seconds between pictures, and how many may be under way: more would only make them late.
MAX_FRAME, HELLO_FRAME = 32 << 20, 16 << 10
TO_BAR = ("mic", "say", "answer", "stop", "hush", "clear", "sound", "tasks", "task", "tell", "model",
          "screen", "override", "companion", "laptop", "do", "notes",
          "kept", "keep", "later")
# What a phone that waits does to have the bar again.
TAKES = ("say", "tell", "clear", "answer", "stop")
OWN_EVENTS = ("welcome", "pair", "denied", "lock", "bar", "web", "monitors")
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


def store(data, path=None):
    path = path or config()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=path.parent)  # 0600
    with os.fdopen(fd, "w") as file:
        json.dump(data, file)
        file.flush()
        os.fsync(file.fileno())
    os.replace(temp, path)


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


async def monitors():
    try:
        return [m for m in await compositor.query("monitors") if m["name"]]
    except (TypeError, ValueError, KeyError, OSError, RuntimeError, sp.SubprocessError):
        return []


async def monitor():
    """The name of the one in use, or None."""
    return next((m["name"] for m in await monitors() if m["focused"]), None)


async def dpms(action):
    if compositor.kind() == "windows":
        return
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
    def __init__(self, writer, who):
        self.writer, self.sent = writer, time.monotonic()
        self.who = who  # "app", or the hash of a browser's token.
        self.control = None  # The mouse and keyboard, once used.
        self.shown = None  # The monitor in the live view.
        self.wanted = ""  # The one that was chosen for it.
        self.challenge = self.bar = self.bar_task = self.live = None
        self.pending = []
        self.unseen = 0  # Live pictures that the phone has not shown yet.

    def post(self, data):
        """Without waiting, so that a stuck side cannot stall whoever calls."""
        self.sent = time.monotonic()
        self.writer.write(data)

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
        self.phones = []  # All that are connected. self.phone is the one that has the bar; the others wait for it.
        self.unlocker = None  # Who unlocked it: when that one goes, it locks.
        self.web = None  # The web app's server.
        self.web_at = self.web_cert = None  # Address and port, and when the certificate was looked at.
        self.web_error = self.web_name = ""
        self.web_turn = asyncio.Lock()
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
        if compositor.kind() == "windows":
            return await self.refuse(phone, "Unlock Windows on the computer first.")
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
            if locked() and phone in self.phones:
                self.seen = True
                self.unlocker = phone.who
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

    async def password(self, phone, text):
        """Typed into the real lock screen, which checks it. For browsers, which have no fingerprint key."""
        if compositor.kind() == "windows":
            return await self.refuse(phone, "Unlock Windows on the computer first.")
        if not isinstance(text, str) or not 0 < len(text) <= 500 or not text.isprintable():
            return await self.refuse(phone, "Enter the laptop's password.")
        if now() < self.no_unlock_until:
            return await self.refuse(phone, "Too many wrong tries. Unlock is off for 10 minutes.")
        async with self.screen:
            if locked() and phone in self.phones:
                self.seen = True
                self.unlocker = phone.who
                self.marker.touch()
                await dpms("enable")
                hands = phone.control = phone.control or control.Control()
                try:
                    where = next(m for m in await monitors() if m["focused"])
                    for name in ("Escape", None, "Enter"):  # Escape: what may be in the field already.
                        if name is None:
                            await hands.handle(dict(kind="text", text=text), where)
                            continue
                        for down in (True, False):
                            await hands.handle(dict(kind="key", key=name, down=down), where)
                except (OSError, TimeoutError, ValueError, StopIteration):
                    await phone.send(message(ev="error", text="The password could not be typed on the laptop."))
                else:
                    if await until(lambda: not locked(), PASSWORD_WAIT):
                        self.wrong = 0
                    else:
                        self.wrong += 1
                        if self.wrong >= 5:
                            self.wrong, self.no_unlock_until = 0, now() + BLOCK
                        await phone.send(message(ev="error", text="The laptop did not accept the password."))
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
        if changed or always:
            for phone in self.phones:
                phone.challenge = base64.b64encode(secrets.token_bytes(32)).decode()
                phone.post(message(ev="lock", locked=is_locked, challenge=phone.challenge))

    # --- inhibitors, power, lid

    def held(self, what):
        return what in self.holds and self.holds[what].returncode is None

    async def hold(self, what, on, why):
        if compositor.kind() == "windows":
            if what == "idle" and getattr(self, "awake", False) != on:
                import winbridge
                try:
                    await asyncio.to_thread(winbridge.request, "awake", on=on)
                    self.awake = on
                except OSError:
                    pass
            return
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
            if self.phones or self.marker.exists():
                await self.sync()
            else:
                self.seen = None
            await self.hold("idle", bool(self.phones) and self.seen is False, "The phone is connected")
            for phone in self.phones:
                if time.monotonic() - phone.sent > PING:
                    phone.post(message(ev="ping"))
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
            if closed and was is False and self.held("handle-lid-switch") and not (self.phones and self.marker.exists()):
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
            await self.serve_web()
            await asyncio.sleep(ADDRESS_EVERY)

    def drop(self, who=None):
        for phone in self.phones:
            if who is None or phone.who != who:
                phone.writer.transport.abort()

    # --- the web app

    async def serve_web(self):
        """Makes the server what the settings say. The old one stays if the new port cannot be had."""
        async with self.web_turn:
            wanted = web.settings()
            at = (self.ip, wanted["port"]) if wanted["on"] and self.server and self.ip else None
            if at == self.web_at and not (at and now() - self.web_cert > CERT_EVERY):
                return
            before = self.web_status()
            try:
                if at:
                    if at == self.web_at:  # Only the certificate, which Tailscale renews now and then.
                        await web.certificate(self.web_context, run, self.ip)
                        self.web_cert = now()
                        return
                    context = web.new_context()
                    name = await web.certificate(context, run, self.ip)
                    server = await asyncio.start_server(self.browser, *at, ssl=context, ssl_handshake_timeout=HELLO, limit=1 << 20)
                    self.web_context, self.web_name, self.web_cert = context, name, now()
                else:
                    server = None
                if self.web:
                    self.web.close()
                self.web, self.web_at, self.web_error = server, at, ""
                if not server:
                    self.drop("app")
            except (OSError, ValueError) as error:  # ssl.SSLError is an OSError.
                self.web_error = (f"Port {wanted['port']} is in use by another program." if getattr(error, "errno", 0) == errno.EADDRINUSE
                                  else "The web app could not start.")
            if self.web_status() != before:
                self.tell_web()

    def web_status(self):
        wanted = web.settings()
        running = self.web is not None
        port = self.web_at[1] if running else wanted["port"]
        error = self.web_error or ("" if self.server or not wanted["on"] else "Tailscale is not connected.")
        return dict(on=wanted["on"], running=running, port=port, url=f"https://{self.web_name}:{port}" if running else "",
                    browsers=len({p.who for p in self.phones if p.who != "app"}), error=error if wanted["on"] else "")

    def tell_web(self):
        for phone in self.phones:
            phone.post(message(ev="web", **self.web_status()))

    async def set_web(self, on=None, port=None):
        """Starts or stops it or moves it to another port. The reason if it cannot be."""
        before = web.settings()
        if port is not None and (not web.valid_port(port) or port == PORT):
            return f"The port must be a number from 1024 to 65535, and not {PORT}."
        wanted = before | (dict(on=on) if isinstance(on, bool) else {}) | (dict(port=port) if port is not None else {})
        if wanted != before:
            store(wanted, web.config())
        self.web_error = ""
        await self.serve_web()
        if self.web_error and self.web and wanted["port"] != before["port"]:  # It goes on at the old one.
            error, self.web_error = self.web_error, ""
            store(web.settings() | dict(port=before["port"]), web.config())
            return error
        return self.web_error

    async def web_order(self, order):
        port = order.get("port")
        on = order.get("on")
        error = await self.set_web(on, port)
        return self.web_status() | (dict(error=error) if error else {})

    async def browser(self, reader, writer):
        """A request for a page, or a browser's side of the protocol."""
        if self.waiting >= 12:  # A page loads its files next to each other.
            return writer.transport.abort()
        self.waiting += 1
        link = node = None
        try:
            async with asyncio.timeout(HELLO):
                node = await identify(writer.get_extra_info("peername"))
                link = await web.accept(reader, writer) if node else None
        except (OSError, EOFError, ValueError, TimeoutError, asyncio.LimitOverrunError):
            pass
        finally:
            self.waiting -= 1
            if not link:
                writer.close()
        if link:
            await self.connection(*link, node)

    async def connection(self, reader, writer, node=None):
        """node: of a browser, which has shown already where it is."""
        if self.waiting >= 4 and not node:
            return writer.transport.abort()
        self.waiting += 1
        phone = None
        try:
            try:
                phone = await self.greet(reader, writer, node)
            finally:
                self.waiting -= 1
            if phone:
                if node:
                    reader.limit = MAX_FRAME + 4
                await self.serve_phone(reader, phone)
        except (OSError, EOFError, ValueError, TimeoutError):
            pass
        except Exception as error:  # the type only: the text could hold what a peer sent
            print("connection failed:", type(error).__name__, file=sys.stderr, flush=True)
        finally:
            writer.close()
            if phone:
                await self.left(phone)

    async def greet(self, reader, writer, browser=None):
        """Everything before the welcome. The Phone when welcomed."""
        async with asyncio.timeout(HELLO):
            node = browser or await identify(writer.get_extra_info("peername"))
            if not node:
                return None
            kind, payload = await read_frame(reader, HELLO_FRAME)
        deadline = now() + CODE_TTL
        while True:
            hello = parse(payload) if kind == b"J" else {}
            if hello.get("op") != "hello" or hello.get("version") != 1:
                return None
            name = re.sub(r"[^A-Za-z0-9 ._-]", "", str(hello.get("device", ""))).lstrip("- .")[:40] or "Phone"
            token, who = None, "app"
            if "token" in hello:
                known = web.settings()["browsers"] if browser else [paired()]
                known = next((k for k in known if k and isinstance(hello["token"], str) and k["node"] == node
                              and same(digest(hello["token"]), k["token"])), None)
                if not known:
                    return self.deny(writer, f"This {'browser' if browser else 'phone'} is not paired with the laptop any more.", forget=True)
                who = known["token"] if browser else "app"
            elif locked():
                return self.deny(writer, LOCK_FIRST)
            elif "code" in hello:
                reason = self.check_code(hello["code"])
                if reason:
                    return self.deny(writer, reason)
                token = secrets.token_urlsafe(32)
                if browser:
                    who = digest(token)
                    data = web.settings()
                    data["browsers"] = [*data["browsers"], {"node": node, "token": who, "device": name}][-web.BROWSERS:]
                    store(data, web.config())
                else:
                    try:
                        der = base64.b64decode(hello["key"], validate=True)
                        key = serialization.load_der_public_key(der)
                        assert isinstance(key, ec.EllipticCurvePublicKey) and key.curve.name == "secp256r1"
                    except Exception:
                        return self.deny(writer, "The phone sent a key the laptop cannot use.")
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
            return await self.welcome(writer, token, who)

    def deny(self, writer, reason, **more):
        writer.write(message(ev="denied", reason=reason, **more))

    async def welcome(self, writer, token, who):
        phone = Phone(writer, who)
        old = next((p for p in self.phones if p.who == who), None)
        if self.lost and who == self.unlocker:
            self.lost.cancel()
            self.lost = None
        is_locked = locked()
        if is_locked and self.seen is False:
            self.marker.unlink(missing_ok=True)
        self.seen = is_locked
        self.phones.append(phone)
        if old:
            old.writer.transport.abort()
        phone.challenge = base64.b64encode(secrets.token_bytes(32)).decode()
        await phone.send(message(ev="welcome", laptop=socket.gethostname(), locked=is_locked, challenge=phone.challenge,
                                 **({"token": token} if token else {})))
        # One that only comes back from a lost network does not take the bar from the one in use.
        if self.phone in (None, old):
            await self.activate(phone)
        else:
            phone.post(message(ev="bar", up=False))
        self.tell_web()
        return phone

    async def activate(self, phone):
        """This one has the bar from now on."""
        old, self.phone = self.phone, phone
        if old and old is not phone and old.bar_task:
            old.bar_task.cancel()
            old.pending.clear()
            if old in self.phones:
                old.post(message(ev="bar", up=False))
        if not phone.bar_task or phone.bar_task.done():
            phone.bar_task = self.spawn(self.bar(phone))

    async def serve_phone(self, reader, phone):
        while phone in self.phones:
            kind, payload = await asyncio.wait_for(read_frame(reader), IDLE)
            if phone not in self.phones:
                return
            data = parse(payload) if kind == b"J" else {}
            op = data.get("op")
            if op == "unlock":
                await self.unlock(phone, data.get("signature"))
            elif op == "password":
                await self.password(phone, data.get("text"))
            elif op == "front":  # Its screen is the one that is looked at now.
                if phone is not self.phone:
                    await self.activate(phone)
            elif op == "web":
                status = await self.web_order(data)
                phone.post(message(ev="web", **status))
            elif op == "input":
                await self.input(phone, data)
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
                phone.shown = None
                phone.wanted = data["monitor"] if isinstance(data.get("monitor"), str) else ""
                phone.live = self.spawn(self.live(phone, LIVE_FAST if data.get("fast") is True else LIVE_EVERY)) if data.get("on") is True else None
            elif op == "seen":
                phone.unseen = max(0, phone.unseen - 1)
            elif op == "bye":
                if self.marker.exists() and phone.who == self.unlocker:
                    await self.lock()
                return
            elif kind in (b"A", b"B") or (kind == b"J" and op in TO_BAR):
                await self.to_bar(phone, kind, payload, op, data.get("on") is True)

    async def input(self, phone, event):
        """Mouse and keyboard of computer mode, where the live view is."""
        if self.seen is not False:  # Looked at every second. Only the password goes to the lock screen.
            return
        try:
            if event.get("kind") == "release":
                if phone.control:
                    await phone.control.handle(event, None)
                return
            if not phone.shown:
                return
            phone.control = phone.control or control.Control()
            await phone.control.handle(event, phone.shown)
        except (OSError, TimeoutError, ValueError, KeyError, TypeError):
            await phone.send(message(ev="error", text="The laptop did not take the input."))

    async def left(self, phone):
        if phone in self.phones:
            self.phones.remove(phone)
        if phone.bar_task:
            phone.bar_task.cancel()
        if phone.live:
            phone.live.cancel()
        if phone.control:
            await phone.control.close()
        if self.phone is phone:
            self.phone = None
            if self.phones and not self.stop.is_set():
                await self.activate(self.phones[-1])
        if self.marker.exists() and not self.stop.is_set() and not self.lost \
                and not any(p.who == self.unlocker for p in self.phones):
            self.lost = self.spawn(self.relock_later())
        if phone.who != "app":
            self.tell_web()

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

    async def live(self, phone, every=LIVE_EVERY):
        """The screen as it changes. A slow network gets fewer pictures, not older ones."""
        phone.unseen = 0
        last = name = told = None
        looked, failed = -9, False
        while phone in self.phones:
            start = time.monotonic()
            if locked():
                last = None  # The phone put its picture away.
            elif phone.unseen < LIVE_AHEAD:
                if start - looked > 1:  # Another monitor may be in use now.
                    found = await monitors()
                    shown = next((m for m in found if m["name"] == phone.wanted), None) or next((m for m in found if m["focused"]), None)
                    looked, phone.shown, name = start, shown, shown and shown["name"]
                    if told != (told := ([m["name"] for m in found], name)):
                        await phone.send(message(ev="monitors", items=told[0], shown=name))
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
            await asyncio.sleep(max(0, start + every - time.monotonic()))

    # --- the bar

    async def to_bar(self, phone, kind, payload, op, on=False):
        data = frame(kind, payload)
        if phone is not self.phone:
            if kind != b"B" and op not in TAKES and not (on and op in ("mic", "companion")):
                return
            await self.activate(phone)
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
        if phone is self.phone:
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
                if (known := web.settings())["browsers"]:
                    store(known | dict(browsers=[]), web.config())
                self.code = None
                self.drop()
                if self.marker.exists():
                    await self.lock()
                reply = "The phone and all browsers are forgotten."
            elif command.startswith("web"):  # With JSON as in the protocol, or alone for the status.
                reply = json.dumps(await self.web_order(parse(command[3:].encode())))
            else:
                known = paired()
                reply = (f"paired: {known['device'] if known else 'no'}\nconnected: {'yes' if self.phone else 'no'}\n"
                         f"listening: {'yes' if self.server else 'no (is Tailscale up?)'}\n{web_line(self.web_status())}")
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
        orders = await asyncio.start_unix_server(self.control, path)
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
            for server in (self.server, self.web, orders):
                if server:
                    server.close()
            self.drop()
            try:
                if self.marker.exists():
                    await self.lock()
            finally:
                if getattr(self, "awake", False):
                    await self.hold("idle", False, "")
                for what in list(self.holds):
                    await self.hold(what, False, "")


def web_line(status):
    said = f"web app: {'running at ' + status['url'] if status['running'] else 'on, but not running' if status['on'] else 'stopped'}"
    return said + (f" ({status['error']})" if status["error"] else "")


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
    elif command == "web":
        what = (sys.argv[2:] or [""])[0]
        order = {"start": {"on": True}, "stop": {"on": False}, "": {}}.get(what) if not what.isdigit() else {"port": int(what)}
        if order is None:
            sys.exit(__doc__)
        try:
            print(web_line(json.loads(asyncio.run(ask("web " + json.dumps(order))))))
        except OSError:
            sys.exit("The phone service is not running.")
    elif command in ("pair", "forget", "status"):
        try:
            print(asyncio.run(ask(command)), end="")
        except OSError:
            if command != "forget":
                sys.exit("The phone service is not running.")
            config().unlink(missing_ok=True)  # a lost phone must be removable without the service
            if (known := web.settings())["browsers"]:
                store(known | dict(browsers=[]), web.config())
            print("The phone and all browsers are forgotten.")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
