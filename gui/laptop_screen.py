#!/usr/bin/python3
"""Black out the laptop OLED after desktop capture. Leave the compositor running."""
import argparse
import os
import select
import socket
import json
import time
import fcntl
import re
import subprocess
from pathlib import Path

STATE = Path.home() / ".local/state/freefall"
BACKLIGHT = Path("/sys/class/backlight")


def request(text, call):
    words = " ".join(text.lower().split()).strip(" .!?,")
    words = re.sub(rf"^(?:(?:hey|ok|okay)[, ]+)?{call}\b[,.!: ]*", "", words)
    words = re.sub(r"^(?:(?:(?:can|could|would|will) you|please)[, ]+)+", "", words)
    words = re.sub(r"[, ]+please$", "", words)
    if words in ("black out the screen", "black out my screen", "blackout on", "hide my screen"):
        return "off"
    if words in ("blackout off", "show my screen again"):
        return "on"
    panel = r"(?:(?:the|my|this) )?(?:laptop(?:'s)? )?(?:screen|display)"
    if words in ("restore brightness", "restore the brightness", "restore my brightness") or re.fullmatch(
        rf"restore {panel}(?: brightness)?", words
    ):
        return "on"
    if match := re.fullmatch(
        rf"(?:(?:turn|switch) )?(?:(off|(?:back )?on) {panel}|{panel} (off|(?:back )?on))", words
    ):
        return "off" if "off" in match.groups() else "on"


def backlight():
    device, = [p for p in BACKLIGHT.iterdir() if any(x.endswith("-eDP-1") for x in p.resolve().parts)]
    return device


def visible():
    """Whether the built-in panel is lit. None: there is none, or Hyprland does not say."""
    env = os.environ
    try:
        level = int((backlight() / "brightness").read_text())
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(1)
            sock.connect(f"{env['XDG_RUNTIME_DIR']}/hypr/{env['HYPRLAND_INSTANCE_SIGNATURE']}/.socket.sock")
            sock.sendall(b"j/monitors")
            monitors = json.loads(sock.makefile("rb").read())
        return level > 0 and any(m["name"] == "eDP-1" and m["dpmsStatus"] is True for m in monitors)
    except (OSError, KeyError, TypeError, ValueError):
        return None


def put(device, target):
    # User services have no logind session of their own.
    service = "org.freedesktop.login1"
    seat = subprocess.check_output([
        "busctl", "--json=short", "get-property", service,
        "/org/freedesktop/login1/seat/seat0", service + ".Seat", "ActiveSession"
    ], timeout=2)
    session = json.loads(seat)["data"][1]
    subprocess.run(["busctl", "call", service, session, service + ".Session",
                    "SetBrightness", "ssu", "backlight", device.name, str(target)],
                   check=True, timeout=2)
    for _ in range(25):
        if int((device / "brightness").read_text()) == target:
            return
        time.sleep(.01)
    raise OSError("Brightness change failed")


def brightness(action, *, maintain=False):
    device = backlight()
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (STATE / "brightness.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        saved = STATE / "brightness"
        level = device / "brightness"
        current = int(level.read_text())
        maximum = int((device / "max_brightness").read_text())
        if action == "off":
            if current > 0 and not maintain:
                temp = saved.with_suffix(".tmp")
                temp.write_text(str(current))
                temp.replace(saved)
            target = 0
        elif action == "on":
            try:
                target = int(saved.read_text())
            except (FileNotFoundError, ValueError):
                target = current
            if not 0 < target <= maximum:
                target = max(1, maximum // 4)
        else:
            raise ValueError(action)
        if maintain and saved.exists():
            # Hypridle remembered our 0 as the level to put back at the next touch. Under the black filter nobody sees this.
            put(device, int(saved.read_text()))
            subprocess.run(["brightnessctl", "-q", "-d", device.name, "-s"], check=True, timeout=2, stdout=subprocess.DEVNULL)
            put(device, 0)
        elif current != target:
            put(device, target)
        if action == "on":
            saved.unlink(missing_ok=True)
        return "Laptop brightness is at minimum." if action == "off" else "Laptop brightness restored."


UNIT = "freefall-curtain.service"
MARK = Path(os.environ.get("XDG_RUNTIME_DIR", "/run/user/" + str(os.getuid()))) / "freefall-virtual-input"


def change(action):
    if action not in ("off", "on"):
        raise ValueError(action)
    subprocess.run(["systemctl", "--user", "start" if action == "off" else "stop", UNIT],
                   check=True, timeout=12)
    if action == "on":
        return brightness("on")
    return "Laptop screen blacked out. Touch the laptop to restore it."


def counters():
    # Interrupt counts only. No access to raw input or key contents.
    wanted = {"i8042", "ELAN9008:00", "ASUE120C:00"}
    return [p.parent / "per_cpu_count" for p in Path("/sys/kernel/irq").glob("*/actions")
            if p.read_text().strip() in wanted]


def snapshot(paths):
    return tuple(p.read_bytes() for p in paths)


def virtual():
    try:
        return time.time() - MARK.stat().st_mtime < .12  # In the future while Freefall types something long.
    except FileNotFoundError:
        return False


def watch():
    paths = counters()
    helper = subprocess.Popen([str(Path(__file__).with_name("curtain"))],
                              stdout=subprocess.PIPE, bufsize=0)
    try:
        if helper.stdout.readline() != b"ready\n":
            raise RuntimeError("Output filter unavailable")
        start = snapshot(paths)
        brightness("off")
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.sendto(b"READY=1", os.environ["NOTIFY_SOCKET"].replace("@", chr(0), 1))
        level = BACKLIGHT / "amdgpu_bl1" / "brightness"
        next_check = 0
        while True:
            if select.select([helper.stdout], [], [], .04)[0]:
                if helper.stdout.readline() != b"activity\n" or not virtual():
                    return
            if snapshot(paths) != start:
                return
            # Hypridle can apply its own dim level after a minute. Preserve the
            # original saved value and leave the normal lock policy intact.
            if time.monotonic() >= next_check:
                if int(level.read_text()) != 0:
                    brightness("off", maintain=True)
                next_check = time.monotonic() + .25
    finally:
        helper.terminate()
        helper.wait(timeout=1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("off", "on", "watch", "restore"))
    action = parser.parse_args().action
    if action == "watch":
        watch()
    elif action == "restore":
        if (STATE / "brightness").exists():
            brightness("on")
    else:
        print(change(action))
