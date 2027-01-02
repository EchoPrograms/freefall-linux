#!/usr/bin/python3
"""Black out the laptop's own screen after desktop capture. Leave the compositor running."""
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

import compositor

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


INTERNAL = ("eDP", "LVDS", "DSI")  # How the connector of a built-in screen is named.


def panel():
    """The output name of the built-in screen, or None."""
    try:
        return next((m["name"] for m in compositor.query_sync("monitors") if m["name"].startswith(INTERNAL)), None)
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError):
        return None


def backlight(name=None):
    """The backlight of that screen, else the only one there is."""
    devices = list(BACKLIGHT.iterdir())
    found = [p for p in devices if name and any(x.endswith("-" + name) for x in p.resolve().parts)]
    found = found or (devices if len(devices) == 1 else [])
    if len(found) != 1:
        raise OSError("No backlight for the built-in screen")
    return found[0]


def visible():
    """Whether the built-in panel is lit. None: there is none, or the desktop does not say."""
    try:
        if compositor.kind() == "windows":
            import winbridge
            return winbridge.request("screen")
        name = panel()
        if not name:
            return None
        level = int((backlight(name) / "brightness").read_text())
        return level > 0 and any(m["name"] == name and m["dpmsStatus"] is True for m in compositor.query_sync("monitors"))
    except (OSError, KeyError, TypeError, ValueError, RuntimeError, subprocess.SubprocessError):
        return None


def put(device, target, subsystem="backlight"):
    # User services have no logind session of their own.
    service = "org.freedesktop.login1"
    seat = subprocess.check_output([
        "busctl", "--json=short", "get-property", service,
        "/org/freedesktop/login1/seat/seat0", service + ".Seat", "ActiveSession"
    ], timeout=2)
    session = json.loads(seat)["data"][1]
    subprocess.run(["busctl", "call", service, session, service + ".Session",
                    "SetBrightness", "ssu", subsystem, device.name, str(target)],
                   check=True, timeout=2)
    for _ in range(25):
        if int((device / "brightness").read_text()) == target:
            return
        time.sleep(.01)
    raise OSError("Brightness change failed")


def brightness(action, *, maintain=False):
    if compositor.kind() == "windows" and action in ("brightness up", "brightness down"):
        import winbridge
        return winbridge.request("media", name="brightnessctl", args=["10%+" if action.endswith("up") else "10%-"])
    device = backlight(panel())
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
        elif action in ("brightness up", "brightness down"):
            if not current:
                raise ValueError("Screen off")
            # Match the fourth-power curve of the laptop keys, through the active login session.
            step = .1 if action == "brightness up" else -.1
            value = min(1, max(0, (current / maximum) ** .25 + step))
            target = max(2, round(maximum * value ** 4))
            if current != target:
                put(device, target)
            return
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


CURTAIN = Path(__file__).with_name("curtain")


def unsupported():
    """Why the screen cannot be blacked out here, or None."""
    if compositor.kind() != "hyprland":
        return "I can only turn off the laptop screen on Hyprland."
    if not CURTAIN.exists():
        return "The screen curtain is not built on this computer, so the screen stays on."
    if not panel():
        return "I found no built-in laptop screen."


def change(action):
    if action not in ("off", "on"):
        raise ValueError(action)
    if compositor.kind() == "windows":
        import winbridge
        visible = winbridge.request("screen", action=action)
        return "Screen on." if visible else "Laptop screen blacked out. Touch the laptop to restore it."
    if why := unsupported():
        return why
    subprocess.run(["systemctl", "--user", "start" if action == "off" else "stop", UNIT],
                   check=True, timeout=12)
    if action == "on":
        line = brightness("on")
        # The idle timer or the lock may have switched the display off as well.
        compositor.run("dpms", True)
        return line
    return "Laptop screen blacked out. Touch the laptop to restore it."


def counters(irqs=Path("/sys/kernel/irq"), i2c=Path("/sys/bus/i2c/devices")):
    """Interrupt counts of the keyboard and touch devices. No access to raw input or key contents."""
    wanted = {"i8042"}
    for device in i2c.glob("*"):
        try:
            if os.readlink(device / "driver").rsplit("/", 1)[-1].startswith("i2c_hid"):
                wanted |= {device.name.removeprefix("i2c-"), (device / "name").read_text().strip()}
        except OSError:
            continue
    return [p.parent / "per_cpu_count" for p in irqs.glob("*/actions")
            if wanted & set(p.read_text().strip().split(","))]


def snapshot(paths):
    return tuple(p.read_bytes() for p in paths)


def virtual():
    try:
        return time.time() - MARK.stat().st_mtime < .12  # In the future while Freefall types something long.
    except FileNotFoundError:
        return False


def watch():
    paths = counters()  # None found: the curtain's own activity events still end it.
    name = panel()
    helper = subprocess.Popen([str(CURTAIN), *([name] if name else [])],
                              stdout=subprocess.PIPE, bufsize=0)
    try:
        if helper.stdout.readline() != b"ready\n":
            raise RuntimeError("Output filter unavailable")
        start = snapshot(paths)
        brightness("off")
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.sendto(b"READY=1", os.environ["NOTIFY_SOCKET"].replace("@", chr(0), 1))
        level = backlight(name) / "brightness"
        next_check = 0
        while True:
            if select.select([helper.stdout], [], [], .04)[0]:
                if helper.stdout.readline() != b"activity\n" or not virtual():
                    print("Ended by input that is not Freefall's", flush=True)
                    return
            if snapshot(paths) != start:
                print("Ended by the laptop's own keyboard, touchpad or touchscreen", flush=True)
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
