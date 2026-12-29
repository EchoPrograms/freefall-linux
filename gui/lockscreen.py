"""Whether the screen is locked. Hyprland knows: a hyprlock may be gone after a crash with the lock still there, or stay
after the lock has ended, because its password check still waits (for a security key to be touched, for example)."""

import json
import os
import socket
from pathlib import Path

PROC = Path("/proc")


def hyprlocks():
    found = []
    for entry in PROC.glob("[0-9]*"):
        try:
            if (entry / "comm").read_text() == "hyprlock\n" and entry.stat().st_uid == os.getuid():
                found.append(int(entry.name))
        except OSError:
            continue
    return found


def locked():
    env = os.environ
    try:
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(1)
            sock.connect(f"{env['XDG_RUNTIME_DIR']}/hypr/{env['HYPRLAND_INSTANCE_SIGNATURE']}/.socket.sock")
            sock.sendall(b"j/locked")
            return json.loads(sock.makefile("rb").read())["locked"] is True
    except (OSError, KeyError, ValueError):  # No answer: rather locked too often than open.
        return bool(hyprlocks())
