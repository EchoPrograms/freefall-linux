"""The desktop Freefall runs on: Hyprland or Sway. Stdlib only, so both the system and the bundled Python can use it.

Queries answer in the shape of Hyprland's JSON, whatever the compositor. Importing never fails and asks nothing.
"""

import asyncio
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time
from functools import cache
from pathlib import Path

MISSING = "Freefall needs Hyprland or Sway for now."
# Sway's names, in the order of Wayland's numbers (which Hyprland reports): Sway counts the quarter turns the other way.
TRANSFORMS = ["normal", "270", "180", "90", "flipped", "flipped-270", "flipped-180", "flipped-90"]
moved = None  # Where Freefall last put the pointer: Sway does not tell where it is.


def platform():
    return "windows" if os.environ.get("FREEFALL_WINDOWS") == "1" else "linux"


def kind():
    if platform() == "windows":
        return "windows"
    if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        return "hyprland"
    if os.environ.get("SWAYSOCK"):
        return "sway"


def _out(*argv, timeout=3):
    """What a program printed, or "" if it could not."""
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _json(*argv):
    p = subprocess.run(argv, capture_output=True, timeout=3)
    if p.returncode:
        raise RuntimeError(f"{argv[0]} failed")
    return json.loads(p.stdout)


def version():
    try:
        if kind() == "sway":
            return _json("swaymsg", "-r", "-t", "get_version")["human_readable"]
        v = _json("hyprctl", "-j", "version")
        return str(v.get("tag") or v.get("version") or "").lstrip("v")
    except (OSError, ValueError, KeyError, AttributeError, RuntimeError, subprocess.SubprocessError):
        return ""


_lua = None


def lua():
    """Whether Hyprland takes Lua dispatchers. 0.55 brought Lua configs next to the old ones, 0.57 dropped the old ones."""
    global _lua
    if _lua is None:
        m = re.match(r"(\d+)\.(\d+)", version())
        if not m:
            return True  # No answer: the current form, and ask again next time.
        v = int(m[1]), int(m[2])
        # In between, it depends on the user's config, and only a Lua one can eval.
        _lua = v >= (0, 57) or v >= (0, 55) and "only supported" not in _out("hyprctl", "eval", "return 1")
    return _lua


def valid(address):
    return bool(re.fullmatch(r"\d+" if kind() == "sway" else "0x[0-9a-fA-F]+", str(address)))


def command(action, arg=None):
    """The program that does this. arg may hold {n}, filled in by the caller."""
    if action == "focus" and not valid(arg):
        raise ValueError("Invalid window handle")
    if kind() == "windows":
        return ["/usr/bin/python3", str(Path(__file__).with_name("winbridge.py")), action,
                *([] if arg is None else [str(arg)])]
    if action == "lock":
        return ["/usr/bin/python3", str(Path(__file__).resolve()), "lock"]
    if kind() == "sway":
        side = {"e+1": "next_on_output", "e-1": "prev_on_output"}
        return ["swaymsg", {
            "focus": f"[con_id={arg}] focus",
            "close": "kill",
            "workspace": f"workspace {side.get(arg, f'number {arg}')}",
            "move": f"move container to workspace number {arg}; workspace number {arg}",  # Hyprland follows the window.
            "fullscreen": "fullscreen toggle",
            "float": "floating toggle",
            "cycle": "focus next",
            "dpms": f"output * power {'on' if arg else 'off'}",
            "exec": f"exec {arg}",
        }[action]]
    if lua():
        return ["hyprctl", "dispatch", "hl.dsp." + {
            "focus": f'focus({{window="address:{arg}"}})',
            "close": "window.close()",
            "workspace": f'focus({{ workspace = "{arg}" }})',
            "move": f'window.move({{ workspace = "{arg}" }})',
            "fullscreen": "window.fullscreen()",
            "float": 'window.float({ action = "toggle" })',
            "cycle": "window.cycle_next()",
            "dpms": f'dpms({{ action = "{"enable" if arg else "disable"}" }})',
            "exec": f"exec_cmd({json.dumps(arg)})",
        }[action]]
    return ["hyprctl", "dispatch", *{
        "focus": ["focuswindow", f"address:{arg}"],
        "close": ["killactive"],
        "workspace": ["workspace", str(arg)],
        "move": ["movetoworkspace", str(arg)],
        "fullscreen": ["fullscreen"],
        "float": ["togglefloating"],
        "cycle": ["cyclenext"],
        "dpms": ["dpms", "on" if arg else "off"],
        "exec": ["exec", str(arg)],
    }[action]]


def argv(cmd):
    """A program as listed, or ("@action", arg) for the window manager."""
    return command(cmd[0][1:], *cmd[1:]) if cmd[0].startswith("@") else list(cmd)


def run(action, arg=None):
    subprocess.run(command(action, arg), check=True, capture_output=True, timeout=3)


def clear_lock():
    """Ask for a crashed lock to be cleared. False: this compositor cannot."""
    if kind() in ("sway", "windows") or not lua():
        return None
    return ["hyprctl", "eval", "hl.clear_crashed_lockscreen()"]


def lockers():
    """Commands to try, in this order, until the screen is locked."""
    if kind() == "windows":
        return [command("lock")]
    session = ["loginctl", "lock-session"]  # Needs hypridle, swayidle or the like to listen.
    if kind() != "sway" and shutil.which("hyprlock"):
        start = command("exec", "hyprlock")
        return [start, start, session]  # loginctl last: from a service it may pick another session of this user.
    return [session, *([command("exec", "swaylock -f")] if shutil.which("swaylock") else [])]


def lock():
    from lockscreen import locked

    for cmd in [["loginctl", "lock-session"], *[c for c in lockers()[-2:] if c[0] != "loginctl"]]:
        _out(*cmd)
        for _ in range(10):
            if locked():
                return True
            time.sleep(0.1)
    return False


def locked():
    from lockscreen import locked

    return locked()


# --- queries


def query_sync(which):
    """monitors, activewindow, clients, cursorpos, binds or layers, in Hyprland's shape."""
    if kind() == "windows":
        from winbridge import request
        return request("query", which=which)
    if kind() == "sway":
        return _sway(which)
    if not kind():
        raise RuntimeError(MISSING)
    return _json("hyprctl", "-j", which)


async def query(which):
    return await asyncio.to_thread(query_sync, which)


def _swaymsg(what):
    return _json("swaymsg", "-r", "-t", what)


def _sway(which):
    if which == "cursorpos":
        return moved
    if which == "binds":
        return _binds()
    if which in ("monitors", "layers"):
        outputs = [o for o in _swaymsg("get_outputs") if o.get("active", True)]
        if which == "layers":
            return {o["name"]: {"levels": {"0": [
                {"namespace": s["namespace"], "x": o["rect"]["x"] + s["extent"]["x"], "y": o["rect"]["y"] + s["extent"]["y"],
                 "w": s["extent"]["width"], "h": s["extent"]["height"]} for s in o.get("layer_shell_surfaces", [])
            ]}} for o in outputs}
        spaces = {w["name"]: w["id"] for w, _ in _walk(_swaymsg("get_tree")) if w.get("type") == "workspace"}
        found = []
        for o in outputs:
            scale, turn = o.get("scale") or 1, o.get("transform", "normal")
            turn = TRANSFORMS.index(turn) if turn in TRANSFORMS else 0
            mode = o.get("current_mode")
            if not mode:  # A virtual output without modes: only the logical size is known.
                a, b = round(o["rect"]["width"] * scale), round(o["rect"]["height"] * scale)
                mode = dict(width=b, height=a) if turn % 2 else dict(width=a, height=b)
            found.append(dict(
                id=o["name"], name=o["name"], width=mode["width"], height=mode["height"], scale=scale, transform=turn,
                x=o["rect"]["x"], y=o["rect"]["y"], focused=bool(o.get("focused")),
                activeWorkspace=dict(id=spaces.get(o.get("current_workspace")), name=o.get("current_workspace")),
            ))
        return found
    tree = _swaymsg("get_tree")
    windows, focused = [], {}
    order = {}  # Window id -> how long ago it had the focus.

    def recent(node):
        children = {c["id"]: c for c in node.get("nodes", []) + node.get("floating_nodes", [])}
        if not children and node.get("pid"):
            order[node["id"]] = len(order)
        for i in node.get("focus", []):
            if i in children:
                recent(children[i])

    recent(tree)
    for node, (output, space) in _walk(tree):
        if not node.get("pid"):
            continue
        rect, inner = node["rect"], node.get("window_rect") or {}
        window = {
            "address": str(node["id"]),
            "class": node.get("app_id") or (node.get("window_properties") or {}).get("class") or "",
            "title": node.get("name") or "",
            "pid": node["pid"],
            "at": [rect["x"] + inner.get("x", 0), rect["y"] + inner.get("y", 0)],
            "size": [inner.get("width") or rect["width"], inner.get("height") or rect["height"]],
            "mapped": True,
            "workspace": {"id": space},
            "monitor": output,
            "focusHistoryID": order.get(node["id"], len(order)),
        }
        windows.append(window)
        if node.get("focused"):
            focused = window
    return windows if which == "clients" else focused


def _walk(node, output=None, space=None):
    if node.get("type") == "output":
        output = node["name"]
    if node.get("type") == "workspace":
        space = node["id"]
    yield node, (output, space)
    for child in node.get("nodes", []) + node.get("floating_nodes", []):
        yield from _walk(child, output, space)


def _binds():
    """The bindsym lines that start a program, from the config Sway has loaded and the files it includes."""
    main = _swaymsg("get_version").get("loaded_config_file_name", "")
    variables, binds, seen = {}, [], set()
    mods = {"shift": 1, "lock": 2, "control": 4, "ctrl": 4, "mod1": 8, "alt": 8, "mod4": 64, "super": 64}

    def read(text, depth=0):
        submap, block = "", 0
        for line in text.replace("\\\n", " ").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            for name in sorted(variables, key=len, reverse=True):
                if not line.startswith("set "):
                    line = line.replace(name, variables[name])
            words = line.split()
            if line == "}":
                block -= 1
                if block <= 0:
                    submap, block = "", 0
            elif line.endswith("{"):
                block += 1
                if words[0] == "mode":
                    submap = words[-2].strip("\"'")
            elif words[0] == "set" and len(words) > 2:
                variables[words[1]] = " ".join(words[2:])
            elif words[0] == "include" and depth < 4:
                for pattern in words[1:]:
                    pattern = os.path.join(os.path.dirname(main), os.path.expandvars(os.path.expanduser(pattern)))
                    for path in sorted(glob.glob(pattern)):
                        if path not in seen:
                            seen.add(path)
                            try:
                                read(Path(path).read_text(errors="replace"), depth + 1)
                            except OSError:
                                pass
            elif words[0] == "bindsym":
                rest = [w for w in words[1:] if not w.startswith("--")]
                if len(rest) < 3 or rest[1] != "exec":
                    continue
                *held, key = rest[0].split("+")
                binds.append(dict(key=key, modmask=sum(mods.get(m.lower(), 0) for m in set(held)), submap=submap,
                                  dispatcher="exec", arg=" ".join(w for w in rest[2:] if not w.startswith("--"))))

    read(_swaymsg("get_config")["config"])
    return binds


# --- what this system is, for the model


@cache
def about():
    if kind() == "windows":
        return ("Windows desktop. Open apps by Start menu name. Background commands run under Bash in WSL. "
                "Use /mnt/c/ for Windows files. For Windows system information use powershell.exe -NoProfile "
                "-NonInteractive -Command with a quoted argument. Never type shell commands into the desktop.")
    name = {"hyprland": "Hyprland", "sway": "Sway"}.get(kind(), "")
    number = version().removeprefix("sway version ").split(" ")[0] if name else ""
    try:
        system = re.search(r'^PRETTY_NAME="?([^"\n]*)', Path("/etc/os-release").read_text(), re.M)[1]
    except (OSError, TypeError):
        system = "Linux"
    parts = [f"Linux desktop: {' '.join(filter(None, (name, number))) or 'unknown compositor'} on {system}."]
    if browser := _out("xdg-settings", "get", "default-web-browser", timeout=2).removesuffix(".desktop"):
        parts.append(f"Default browser: {browser}.")
    if terminal := os.environ.get("TERMINAL"):
        parts.append(f"Terminal: {Path(terminal.split()[0]).name}.")
    tools = ("playerctl", "brightnessctl", "wpctl", "tesseract")
    have = [t for t in tools if shutil.which(t)]
    parts.append(f"Installed: {', '.join(have) or 'none'} (of {', '.join(tools)}).")
    return " ".join(parts)


if __name__ == "__main__" and sys.argv[1:] == ["lock"]:
    sys.exit(0 if lock() else 1)
