"""Whether the screen is locked. Hyprland knows: a hyprlock may be gone after a crash with the lock still there, or stay
after the lock has ended, because its password check still waits (for a security key to be touched, for example)."""

import json
import os
import re
import signal
import socket
from pathlib import Path

PROC = Path("/proc")


def heeds(entry):
    """Whether it handles SIGUSR1. swaylock's password checker has its name and does not: the signal
    would kill it, and the lock would be left with nothing that can end it."""
    try:
        mask = int(re.search(r"^SigCgt:\s*(\w+)", (entry / "status").read_text(), re.M)[1], 16)
    except (OSError, TypeError):
        return True
    return bool(mask >> (signal.SIGUSR1 - 1) & 1)


def lockers(names=("hyprlock", "swaylock")):
    """The processes of screen lockers. The ones named by default unlock on SIGUSR1."""
    names = {name + "\n" for name in names}
    found = []
    for entry in PROC.glob("[0-9]*"):
        try:
            if (entry / "comm").read_text() in names and entry.stat().st_uid == os.getuid():
                if (entry / "comm").read_text() != "swaylock\n" or heeds(entry):
                    found.append(int(entry.name))
        except OSError:
            continue
    return found


def others():
    """A locker that runs and that nothing but its own password ends."""
    return lockers(("gtklock", "waylock"))


def locked():
    if os.environ.get("FREEFALL_WINDOWS") == "1":
        from winbridge import request
        try:
            return request("locked") is not False
        except (OSError, ValueError, KeyError):
            return True
    env = os.environ
    try:
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(1)
            sock.connect(f"{env['XDG_RUNTIME_DIR']}/hypr/{env['HYPRLAND_INSTANCE_SIGNATURE']}/.socket.sock")
            sock.sendall(b"j/locked")
            return json.loads(sock.makefile("rb").read())["locked"] is True
    except (OSError, KeyError, ValueError):  # No answer, or Sway, which cannot say: rather locked too often than open.
        return bool(lockers() or others())
