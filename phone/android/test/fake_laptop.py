"""A fake daemon and bar for LinkTest: prints its port, then does what a typed request says."""
import json, socket, struct, sys, time

server = socket.create_server(("127.0.0.1", 0))
server.settimeout(30)
print(server.getsockname()[1], flush=True)


def send(c, kind, payload):
    c.sendall(struct.pack(">I", len(payload) + 1) + kind + payload)


def event(c, **m):
    send(c, b"J", json.dumps(m).encode())


def file(c, header, data):
    h = json.dumps(header).encode()
    send(c, b"B", struct.pack(">H", len(h)) + h + data)


def exact(c, n):
    b = b""
    while len(b) < n:
        part = c.recv(n - len(b))
        if not part:
            raise EOFError
        b += part
    return b


def frame(c):
    n = struct.unpack(">I", exact(c, 4))[0]
    body = exact(c, n)
    return body[:1], body[1:]


def serve(c):
    c.settimeout(10)
    kind, body = frame(c)
    hello = json.loads(body)
    assert kind == b"J" and hello["op"] == "hello" and hello["version"] == 1 and hello["device"] == "Test \"S25\" \u00e4"
    if hello.get("token") == "old":
        event(c, ev="denied", reason="This phone was removed.", forget=True)
        return
    if hello.get("token") is None:
        if "code" not in hello:
            event(c, ev="pair")
            pings = 0
            while (hello := json.loads(frame(c)[1])) == {"op": "ping"}:  # the user is typing
                pings += 1
            assert hello["op"] == "hello" and pings >= 2, (hello, pings)  # nothing else before welcome
        assert hello["key"] == "a2V5", hello
        if hello["code"] != "123456":
            event(c, ev="denied", reason="Wrong code.")
            return
        event(c, ev="welcome", laptop="fake", locked=True, challenge="Yw==", token="secret")
    else:
        assert hello["token"] == "secret", hello
        event(c, ev="welcome", laptop="fake", locked=False, challenge="Yw==")
    sound, pictures = 0, []
    while True:
        kind, body = frame(c)
        if kind == b"A":
            sound += len(body)
            send(c, b"A", body)
            continue
        if kind == b"B":
            n = struct.unpack(">H", body[:2])[0]
            assert json.loads(body[2:2 + n]) == {"kind": "picture", "name": "a.jpg"}, body
            pictures.append(body[2 + n:])
            continue
        m = json.loads(body)
        if m["op"] == "ping":
            event(c, ev="got", op="ping")
        elif m["op"] == "bye":
            assert sound == 1280
            print("bye", flush=True)
            return
        elif m["op"] == "say":
            t = m["text"]
            if t == "pictures":
                event(c, ev="text", text=str([len(p) for p in pictures]), done=True)
            elif t == "drop":
                return
            elif t == "file":
                file(c, {"kind": "file", "mime": "text/plain", "name": "../a/\u202e.no\ttes.md"}, bytes(range(256)) * 4000)
            elif t == "big":
                c.sendall(struct.pack(">I", 32 * 1024 * 1024 + 1) + b"J")
                time.sleep(1)
                return
            elif t == "quiet":
                time.sleep(2.5)  # longer than the client's time limit
                return
            else:
                event(c, ev="unknown", later={"a": [1, None, True]})
                event(c, ev="text", text=t, done=True)


while True:
    conn, _ = server.accept()
    with conn:
        try:
            serve(conn)
        except (EOFError, ConnectionError):
            pass
        except Exception as e:  # tell the test
            print("FAIL " + repr(e), file=sys.stderr, flush=True)
            sys.exit(1)
