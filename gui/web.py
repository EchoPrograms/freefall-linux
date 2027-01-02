"""The web app's server: the files in ../phone/web over HTTPS, and the phone protocol in binary WebSocket messages.

phone.py owns it. It sees a browser as one more phone, through the Reader and Writer here.
"""

import asyncio
import base64
import datetime
import hashlib
import ipaddress
import json
import os
import socket
import ssl
from pathlib import Path

PORT = 47616
FILES = Path(__file__).resolve().parent.parent / "phone/web"
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".svg": "image/svg+xml"}
HEAD = 16 << 10  # Bytes of a request, and of a message before the welcome.
BROWSERS = 10  # Paired at a time; the oldest goes first.


def config():
    return Path(os.environ["HOME"]) / ".config/freefall/web.json"


def settings():
    """on, port and the paired browsers. Off until someone switches it on."""
    try:
        data = json.loads(config().read_text())
    except (OSError, ValueError):
        data = {}
    data = data if isinstance(data, dict) else {}
    port, browsers = data.get("port"), data.get("browsers")
    return dict(on=data.get("on") is True, port=port if valid_port(port) else PORT,
                browsers=browsers if isinstance(browsers, list) else [])


def valid_port(port):
    return type(port) is int and 1024 <= port <= 65535


# --- the certificate


def own_certificate(cert, key, name, ip):
    """A self-signed one, for browsers to ask about once. Kept while it fits, or they would ask again."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    now = datetime.datetime.now(datetime.timezone.utc)
    names = [x509.DNSName(n) for n in dict.fromkeys((name, name.split(".")[0])) if n] + [x509.IPAddress(ipaddress.ip_address(ip))]
    try:
        old = x509.load_pem_x509_certificate(cert.read_bytes())
        # cryptography before 42, as in Ubuntu 24.04, has only the one without a time zone.
        ends = getattr(old, "not_valid_after_utc", None) or old.not_valid_after.replace(tzinfo=datetime.timezone.utc)
        if list(old.extensions.get_extension_for_class(x509.SubjectAlternativeName).value) == names \
                and ends > now + datetime.timedelta(days=30) and key.exists():
            return
    except (OSError, ValueError, x509.ExtensionNotFound):
        pass
    private = ec.generate_private_key(ec.SECP256R1())
    who = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "Freefall")])
    made = (x509.CertificateBuilder().subject_name(who).issuer_name(who).public_key(private.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=397))  # Browsers refuse longer ones.
            .add_extension(x509.SubjectAlternativeName(names), False).sign(private, hashes.SHA256()))
    key.parent.mkdir(parents=True, exist_ok=True)
    with os.fdopen(os.open(key, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as out:
        out.write(private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    cert.write_bytes(made.public_bytes(serialization.Encoding.PEM))


async def certificate(context, run, ip):
    """Loads one into the context and returns the name to open. Tailscale's, if the tailnet has HTTPS on: browsers trust it."""
    try:
        status = json.loads(await run("tailscale", "status", "--json"))
        name = status["Self"]["DNSName"].rstrip(".")
        trusted = name in (status.get("CertDomains") or [])
    except (TypeError, ValueError, KeyError, AttributeError):
        name, trusted = "", False
    folder = config().parent
    if trusted:
        cert, key = folder / "web-tailscale.crt", folder / "web-tailscale.key"
        folder.mkdir(parents=True, exist_ok=True)
        if await run("tailscale", "cert", "--cert-file", str(cert), "--key-file", str(key), name, timeout=60) is not None:
            context.load_cert_chain(cert, key)
            return name
    cert, key = folder / "web.crt", folder / "web.key"
    own_certificate(cert, key, name or socket.gethostname(), ip)
    context.load_cert_chain(cert, key)
    return name or ip


def new_context():
    return ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)


# --- requests


async def request(reader):
    """Path and headers of a GET, or None."""
    head = await reader.readuntil(b"\r\n\r\n")
    if len(head) > HEAD:
        return None
    first, *lines = head.decode("latin-1").split("\r\n")
    words = first.split(" ")
    if len(words) != 3 or words[0] != "GET":
        return None
    headers = {}
    for line in lines:
        name, colon, value = line.partition(":")
        if colon:
            headers[name.strip().lower()] = value.strip()
    return words[1].partition("?")[0], headers


def answer(path, host):
    """A whole HTTP response with one of the app's files."""
    name = "index.html" if path == "/" else path[1:]
    try:
        found = {p.name: p for p in FILES.iterdir() if p.suffix in TYPES}.get(name)
        body = found.read_bytes() if found else None
    except OSError:
        body = None
    status, kind = ("200 OK", TYPES[found.suffix]) if body is not None else ("404 Not Found", "text/plain")
    body = b"Not found" if body is None else body
    host = host if all(c.isalnum() or c in ".-:[]" for c in host) else ""
    # A document in a blob: frame inherits this, so a file from the laptop reaches no network and runs nothing.
    policy = (f"default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; "
              f"connect-src 'self' wss://{host}; frame-src blob:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
    return (f"HTTP/1.1 {status}\r\nContent-Type: {kind}\r\nContent-Length: {len(body)}\r\nCache-Control: no-cache\r\n"
            f"Content-Security-Policy: {policy}\r\nX-Content-Type-Options: nosniff\r\nReferrer-Policy: no-referrer\r\n"
            f"Permissions-Policy: microphone=(self), camera=(), geolocation=()\r\nConnection: close\r\n\r\n").encode() + body


def upgrade(headers):
    """The response that turns the request into a WebSocket. None for anything but this app's own page."""
    key = headers.get("sec-websocket-key", "")
    if headers.get("upgrade", "").lower() != "websocket" or not key or headers.get("sec-websocket-version") != "13" \
            or headers.get("origin") != "https://" + headers.get("host", ""):
        return None
    accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
    return f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: {accept}\r\n\r\n".encode()


def packet(opcode, data):
    size = len(data)
    head = bytes([0x80 | opcode]) + (bytes([size]) if size < 126 else b"\x7e" + size.to_bytes(2, "big") if size < 65536
                                     else b"\x7f" + size.to_bytes(8, "big"))
    return head + data


def unmask(data, mask):
    """XOR as one large number: byte by byte a picture would take a second."""
    size = len(data)
    return (int.from_bytes(data, "little") ^ int.from_bytes((mask * (size // 4 + 1))[:size], "little")).to_bytes(size, "little")


class Reader:
    """The bytes inside the WebSocket messages, as the one thing that phone.read_frame needs."""

    def __init__(self, reader, writer):
        self.reader, self.writer = reader, writer
        self.buffer = bytearray()
        self.limit = HEAD  # Raised after the welcome.

    async def readexactly(self, count):
        while len(self.buffer) < count:
            await self.more()
        data = bytes(self.buffer[:count])
        del self.buffer[:count]
        return data

    async def more(self):
        first, second = await self.reader.readexactly(2)
        size = second & 127
        if size > 125:
            size = int.from_bytes(await self.reader.readexactly(2 if size == 126 else 8), "big")
        if not second & 128 or first & 0x70 or size > self.limit:
            raise ValueError("websocket frame")
        mask = await self.reader.readexactly(4)
        data = unmask(await self.reader.readexactly(size), mask)
        opcode = first & 15
        if opcode in (0, 2):
            self.buffer += data
        elif opcode == 9:
            self.writer.raw(packet(10, data[:125]))
        elif opcode != 10:  # Closed, or text.
            raise EOFError


class Writer:
    """An asyncio.StreamWriter whose writes are WebSocket messages. Each holds whole frames of the protocol."""

    def __init__(self, writer):
        self.writer = writer

    def __getattr__(self, name):
        return getattr(self.writer, name)

    def raw(self, data):
        self.writer.write(data)

    def write(self, data):
        self.raw(packet(2, data))

    def close(self):
        if not self.writer.is_closing():
            self.raw(packet(8, b""))
        self.writer.close()


async def accept(reader, writer):
    """Answers a request for a file, or returns the Reader and Writer of a WebSocket."""
    got = await request(reader)
    if not got:
        return None
    path, headers = got
    if path != "/link":
        writer.write(answer(path, headers.get("host", "")))
        await writer.drain()
        return None
    hello = upgrade(headers)
    if not hello:
        writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
        return None
    writer.write(hello)
    wrapped = Writer(writer)
    return Reader(reader, wrapped), wrapped
