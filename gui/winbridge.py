#!/usr/bin/python3
"""WSL end of the desktop bridge. Only the launcher needs Windows interop."""
import base64
import json
import os
import socket
import subprocess
import sys
from pathlib import Path


def address():
    return str(Path(os.environ["XDG_RUNTIME_DIR"]) / "freefall-guide/windows.sock")


def request(op, **fields):
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(8)
        sock.connect(address())
        sock.sendall(json.dumps(dict(op=op, **fields)).encode() + b"\n")
        answer = sock.makefile("rb").readline()
    if not answer:
        raise OSError("Windows desktop bridge stopped")
    reply = json.loads(answer)
    if "error" in reply:
        raise OSError(reply["error"])
    return reply["result"]


def serve(python, script):
    """Serialize desktop operations, never retry an ambiguous input operation."""
    import fcntl
    import select
    os.umask(0o077)
    path = Path(address())
    path.parent.mkdir(mode=0o700, exist_ok=True)
    with path.with_suffix(".lock").open("w") as lock, socket.socket(socket.AF_UNIX) as server:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        path.unlink(missing_ok=True)
        server.bind(str(path))
        server.listen(16)
        with subprocess.Popen([python, "-I", "-u", script], stdin=-1, stdout=-1) as host:
            server.settimeout(1)
            try:
                while host.poll() is None:
                    try:
                        client, _ = server.accept()
                    except TimeoutError:
                        continue
                    with client:
                        client.settimeout(4)
                        try:
                            line = client.makefile("rb").readline(80 << 20)
                            if not line.endswith(b"\n"):
                                continue
                            # A timed-out caller may have cancelled the action while queued.
                            if select.select([client], [], [], 0)[0] and not client.recv(1, socket.MSG_PEEK):
                                continue
                            host.stdin.write(line)
                            host.stdin.flush()
                            if not select.select([host.stdout], [], [], 12)[0]:
                                host.kill()
                                raise RuntimeError("Windows helper stopped responding")
                            answer = host.stdout.readline()
                            if not answer:
                                raise RuntimeError("Windows helper exited")
                            client.sendall(answer)
                        except (ConnectionError, TimeoutError):
                            continue
            finally:
                path.unlink(missing_ok=True)
                host.stdin.close()


def option(args, flag, default=None):
    return args[args.index(flag) + 1] if flag in args else default


def tool(name, args):
    if name == "grim":
        return base64.b64decode(request("capture", output=option(args, "-o"), fmt=option(args, "-t", "png"),
                                        quality=int(option(args, "-q", 85)), scale=float(option(args, "-s", 1))))
    if name == "wl-copy":
        request("copy", mime=option(args, "--type", "text/plain"), data=base64.b64encode(sys.stdin.buffer.read()).decode())
    elif name == "wl-paste":
        return base64.b64decode(request("paste", types="--list-types" in args))
    elif name == "wtype":
        request("text", text=sys.stdin.read())
    elif name == "freefall-wayland":
        output = option(args, "--output")
        print("ready", flush=True)
        try:
            for line in sys.stdin:
                request("input", output=output, event=json.loads(line))
                print("ok", flush=True)
        finally:
            request("release")
    elif name in ("wpctl", "playerctl", "brightnessctl"):
        return request("media", name=name, args=args).encode()
    elif name == "notify-send":
        request("notify", title=args[-2], text=args[-1])
    elif name == "xdg-open":
        if Path(args[0]).is_dir():
            from winpaths import convert
            request("folder", path=convert("-w", Path(args[0]).resolve()))
        elif args[0].startswith(("https://", "http://", "mailto:")):
            request("open", name=args[0])
        else:
            os.execv("/usr/bin/xdg-open", ["xdg-open", *args])
    elif name == "flm":
        import signal
        import time
        port = int(option(args, "--port"))
        decision = "--decision" in args
        if args[0] != "serve" or option(args, "--host") != "127.0.0.1":
            raise ValueError("Only private local inference is supported")
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        request("model", action="start", port=port, model=args[2 if decision else 1], decision=decision)
        try:
            while request("model", action="poll", port=port) is None:
                time.sleep(.5)
        finally:
            request("model", action="stop", port=port)
    elif name == "winbridge.py":
        if args[0] == "serve":
            serve(*args[1:])
        else:
            request("action", action=args[0], arg=args[1] if len(args) > 1 else None)
    else:
        raise ValueError(name)


if __name__ == "__main__":
    sys.stdout.buffer.write(tool(Path(sys.argv[0]).name, sys.argv[1:]) or b"")
