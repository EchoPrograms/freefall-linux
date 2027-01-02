"""Windows desktop operations for the WSL client. No network listener or shell evaluator."""
import base64
import ctypes as c
import io
import json
import os
import re
import subprocess
import sys
from pathlib import Path, PureWindowsPath
from urllib.parse import urlsplit


def position(m, event):
    def axis(key, size):
        value, span = event[key], event[size]
        if not 0 <= value < span:
            raise ValueError("Point outside captured frame")
        return m[key] + min(m[size] - 1, round(value * m[size] / span))
    return axis("x", "width"), axis("y", "height")


def shortcut(chord):
    """Only accept the same single-key launcher chords as gui/shortcuts.py."""
    *mods, key = chord.lower().split("+")
    bits = {"ctrl": 4, "alt": 8, "shift": 1}
    if not mods or not re.fullmatch("[a-z0-9]", key) or not set(mods) <= bits.keys():
        return None
    return dict(key=key, modmask=sum(bits[m] for m in set(mods)), dispatcher="exec")


def launchers():
    import win32com.client
    import pywintypes
    result = [dict(key=key, modmask=64, dispatcher="exec") for key in ("e", "i")]
    try:
        shell = win32com.client.Dispatch("WScript.Shell")
        for folder in ("Desktop", "AllUsersDesktop", "Programs", "AllUsersPrograms"):
            root = shell.SpecialFolders(folder)
            if not root or root.startswith("\\\\"):
                continue
            for link in Path(root).rglob("*.lnk"):
                try:
                    if binding := shortcut(shell.CreateShortcut(str(link)).Hotkey or ""):
                        result.append(binding)
                except (OSError, pywintypes.com_error):
                    continue
    except (OSError, pywintypes.com_error, AttributeError):
        pass
    return result


def known_folder(name):
    """Respect redirected Documents, Desktop, Downloads and other shell folders."""
    import winreg
    key = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
    values = {"documents": "Personal", "desktop": "Desktop", "pictures": "My Pictures",
              "downloads": "{374DE290-123F-4565-9164-39C4925E467B}", "music": "My Music", "videos": "My Video"}
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as folders:
            value, _ = winreg.QueryValueEx(folders, values[name])
            return os.path.expandvars(value)
    except OSError:
        return str(Path.home() / name.capitalize())


def simple(name):
    return "".join(ch for ch in name.casefold() if ch.isalnum())


def application(name, apps):
    """Only registered programs, folders of the user and explicit web links."""
    url = urlsplit(name)
    if url.scheme in ("https", "http") and url.hostname and not any(ord(ch) < 32 for ch in name):
        return "url", name
    if url.scheme == "mailto" and url.path and not any(ord(ch) < 32 for ch in name):
        return "draft", name
    key = name.casefold()
    if key in ("documents", "desktop", "pictures", "downloads", "music", "videos"):
        return "folder", known_folder(key)
    if key in apps:
        return "app", apps[key]
    if (target := simple(name)) and not set(name) & set(':/\\'):
        found = {app for title, app in apps.items() if simple(title) == target}
        if len(found) == 1:
            return "app", found.pop()
        if target == "home":
            return "folder", str(Path.home())
        folders = [p for p in Path.home().iterdir() if simple(p.name) == target and p.is_dir()]
        if len(folders) == 1:
            return "folder", str(folders[0])
    raise ValueError("open_not_found")


def suggestions(name, apps):
    """What a name that opens nothing could have meant, in the shape of gui/launch_app.py."""
    fit = [title for title in apps if simple(name) and simple(name) in simple(title)]
    return {"open": None, "fit": bool(fit), "apps": sorted(fit or apps)}


def locked():
    handle = user.OpenInputDesktop(0, False, 1)
    if not handle:
        return True
    try:
        # Only act on our own interactive desktop. Do not switch desktops to probe it.
        names = []
        for desktop in (handle, user.GetThreadDesktop(kernel.GetCurrentThreadId())):
            name = c.create_unicode_buffer(256)
            if not user.GetUserObjectInformationW(c.c_void_p(desktop), 2, name, c.sizeof(name), c.byref(c.c_ulong())):
                return True
            names.append(name.value)
        return not names[0] or names[0] != names[1]
    finally:
        user.CloseDesktop(handle)


def monitors():
    active = api.MonitorFromWindow(gui.GetForegroundWindow(), 1)
    result = []
    for i, (handle, _, area) in enumerate(api.EnumDisplayMonitors()):
        left, top, right, bottom = area
        result.append(dict(id=i, name=api.GetMonitorInfo(handle)["Device"], focused=int(handle) == int(active),
                           width=right-left, height=bottom-top, x=left, y=top, scale=1, transform=0,
                           activeWorkspace={"id": 1}, dpmsStatus=True))
    return result


def monitor(name):
    return next(m for m in monitors() if m["name"] == name)


def window(hwnd, displays=None):
    if not hwnd:
        return {}
    pid = process.GetWindowThreadProcessId(hwnd)[1]
    left, top, right, bottom = gui.GetWindowRect(hwnd)
    info = api.GetMonitorInfo(api.MonitorFromWindow(hwnd, 2))
    app = gui.GetClassName(hwnd)
    try:
        handle = api.OpenProcess(0x1000, False, pid)
        try:
            buf = c.create_unicode_buffer(32768)
            if kernel.QueryFullProcessImageNameW(c.c_void_p(int(handle)), 0, buf, c.byref(c.c_ulong(len(buf)))):
                app = Path(buf.value).stem
        finally:
            handle.Close()
    except (OSError, api.error):
        pass
    # Hidden by the shell: on another virtual desktop, or a suspended Store app.
    cloaked = c.c_int()
    c.windll.dwmapi.DwmGetWindowAttribute(c.c_void_p(hwnd), 14, c.byref(cloaked), 4)
    return {"address": hex(hwnd), "class": app, "title": gui.GetWindowText(hwnd), "pid": pid,
            "at": [left, top], "size": [right-left, bottom-top], "mapped": not gui.IsIconic(hwnd),
            "workspace": {"id": 0 if cloaked.value else 1}, "monitor": next((m["id"] for m in (displays or monitors()) if m["name"] == info["Device"]), -1)}


def query(which):
    if which == "monitors":
        return monitors()
    if which == "cursorpos":
        x, y = api.GetCursorPos()
        return dict(x=x, y=y)
    if which == "activewindow":
        return window(gui.GetForegroundWindow())
    if which == "clients":
        clients, displays = [], monitors()
        def add(hwnd, _):
            if gui.IsWindowVisible(hwnd) and gui.GetWindowText(hwnd):
                try:
                    clients.append(window(hwnd, displays))
                except api.error:
                    pass
            return True
        gui.EnumWindows(add, None)
        return clients
    if which == "binds":
        return launchers()
    if which == "layers":
        return {}
    raise ValueError(which)


def capture(output, fmt, quality, scale):
    from PIL import ImageGrab
    m = monitor(output)
    x, y = m["x"], m["y"]
    img = ImageGrab.grab(bbox=(x, y, x+m["width"], y+m["height"]), all_screens=True)
    if scale != 1:
        img = img.resize(tuple(max(1, round(n * scale)) for n in img.size))
    out = io.BytesIO()
    img.save(out, format={"jpeg": "JPEG", "png": "PNG", "ppm": "PPM"}[fmt], quality=quality)
    if locked():
        raise PermissionError("Session locked")
    return base64.b64encode(out.getvalue()).decode()


def clipboard(op, data=None, mime=None, types=False):
    from PIL import Image, ImageGrab
    if op == "paste":
        img = ImageGrab.grabclipboard()
        if not isinstance(img, Image.Image):
            raise ValueError("No image on clipboard")
        out = io.BytesIO()
        img.save(out, "PNG")
        return base64.b64encode(b"image/png\n" if types else out.getvalue()).decode()
    raw = base64.b64decode(data)
    if mime == "image/png":
        out = io.BytesIO()
        Image.open(io.BytesIO(raw)).convert("RGB").save(out, "BMP")
        kind, value = 8, out.getvalue()[14:]
    else:
        kind, value = 13, raw.decode()
    clip.OpenClipboard()
    try:
        clip.EmptyClipboard()
        clip.SetClipboardData(kind, value)
    finally:
        clip.CloseClipboard()


# The desktop and web client already speak Linux input-event codes. Most
# correspond to set 1 scancodes, except extended keys and media buttons.
EXT = {96:28, 97:29, 98:53, 99:55, 100:56, 102:71, 103:72, 104:73, 105:75, 106:77,
       107:79, 108:80, 109:81, 110:82, 111:83, 113:32, 114:46, 115:48, 125:91, 126:92, 127:93}
MODS = {1:42, 4:29, 8:56, 64:125}
held = set()
buttons = set()


class Keyboard(c.Structure):
    # INPUT on x64 with KEYBDINPUT followed by padding to the size of MOUSEINPUT.
    _fields_ = [("kind", c.c_uint32), ("pad", c.c_uint32), ("vk", c.c_uint16),
                ("scan", c.c_uint16), ("flags", c.c_uint32), ("time", c.c_uint32),
                ("tag", c.c_uint64), ("tail", c.c_uint64)]


def inject(scan, flags):
    event = Keyboard(kind=1, scan=scan, flags=flags, tag=0x05C7D1FE)
    if user.SendInput(1, c.byref(event), c.sizeof(event)) != 1:
        raise OSError(kernel.GetLastError(), "Windows refused input")


def key(code, down):
    if down == (code in held):
        return
    inject(EXT.get(code, code), 8 | int(code in EXT) | (0 if down else 2))
    (held.add if down else held.discard)(code)


def button(code, down):
    flag = {272:2, 273:8, 274:32}[code]
    api.mouse_event(flag if down else flag * 2, 0, 0, 0, 0x05C7D1FE)
    (buttons.add if down else buttons.discard)(code)


def release():
    for code in list(held):
        key(code, False)
    for code in list(buttons):
        button(code, False)


def press(code, mods=0):
    before = held.copy()
    try:
        for mask, modifier in MODS.items():
            if mods & mask:
                key(modifier, True)
        key(code, True)
        key(code, False)
    finally:
        for k in held - before:
            key(k, False)


def send(output, event):
    m = monitor(output)
    op = event["op"]
    if op == "move":
        api.SetCursorPos(position(m, event))
    elif op == "button":
        button(event["code"], event["down"])
    elif op == "scroll":
        for flag, amount in ((0x800, -event["dy"]), (0x1000, event["dx"])):
            if amount:
                api.mouse_event(flag, 0, 0, int(amount * 120), 0x05C7D1FE)
    elif op == "key":
        key(event["code"], event["down"])
    elif op == "press":
        press(event["code"], event["mods"])
    elif op == "modifiers":
        if event.get("browser"):
            # Browser clients send physical modifiers separately.
            if bool(event["mods"] & 2) != bool(api.GetKeyState(20) & 1):
                press(58)
        else:
            for mask, code in MODS.items():
                key(code, bool(mask & event["mods"]))
    else:
        raise ValueError(op)


def write(text):
    raw = text.replace("\r\n", "\n").encode("utf-16-le")
    target = gui.GetForegroundWindow()
    for i in range(0, len(raw), 2):
        # A Return can open another window, so look again after each.
        if (i % 64 == 0 or raw[i-2:i] == b"\n\0") and (locked() or target != gui.GetForegroundWindow()):
            raise PermissionError("Focus changed")
        unit = int.from_bytes(raw[i:i+2], "little")
        if unit in (9, 10):  # Many programs ignore these as characters.
            press({9: 15, 10: 28}[unit])
            continue
        inject(unit, 4)
        inject(unit, 6)


def action(action, arg):
    if action == "lock":
        if not user.LockWorkStation():
            raise OSError("Could not lock Windows")
    elif action == "focus":
        hwnd = int(arg, 16)
        if gui.IsIconic(hwnd):
            gui.ShowWindow(hwnd, 9)
        # Windows only lets the program with the latest input raise a window. An empty mouse event is enough.
        api.mouse_event(0, 0, 0, 0, 0x05C7D1FE)
        gui.SetForegroundWindow(hwnd)
    elif action in ("cycle", "close", "fullscreen"):
        press(*{"cycle": (15, 8), "close": (62, 8), "fullscreen": (87, 0)}[action])
    elif action == "float":
        hwnd = gui.GetForegroundWindow()
        gui.ShowWindow(hwnd, 9 if gui.GetWindowPlacement(hwnd)[1] == 3 else 3)
    elif action == "workspace" and arg in ("e+1", "e-1"):
        press(106 if arg == "e+1" else 105, 68)
    elif action in ("workspace", "move"):
        from pyvda import VirtualDesktop, AppView
        desktop = VirtualDesktop(int(arg))
        if action == "move":
            AppView.current().move(desktop)
        desktop.go()
    else:
        raise ValueError("Unsupported Windows action")


def media(name, args):
    if name == "wpctl":
        from pycaw.pycaw import AudioUtilities
        volume = AudioUtilities.GetSpeakers().EndpointVolume
        level = volume.GetMasterVolumeLevelScalar()
        if args[0] == "get-volume":
            return f"Volume: {level:.2f}" + (" [MUTED]" if volume.GetMute() else "")
        if args[0] == "set-mute":
            volume.SetMute(not volume.GetMute(), None)
        elif args[0] == "set-volume":
            delta = float(args[-1][:-2]) / 100 * (1 if args[-1][-1] == "+" else -1)
            volume.SetMasterVolumeLevelScalar(max(0, min(1, level+delta)), None)
        else:
            raise ValueError("Unsupported volume command")
    elif name == "brightnessctl":
        import screen_brightness_control as brightness
        brightness.set_brightness("+10" if args[-1].endswith("+") else "-10", display=0)
    elif name == "playerctl":
        if args[0] == "metadata":
            import asyncio
            return asyncio.run(playing())
        vk = {"next": 176, "previous": 177, "play-pause": 179}[args[0]]
        api.keybd_event(vk, 0, 0, 0)
        api.keybd_event(vk, 0, 2, 0)
    return ""


async def playing():
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Manager
    session = (await Manager.request_async()).get_current_session()
    if not session:
        return "Stopped\t\t"
    info = await session.try_get_media_properties_async()
    state = "Playing" if session.get_playback_info().playback_status == 4 else "Paused"
    return f"{state}\t{info.title}\t{info.artist}"


def notify(title, text):
    """Windows shows the balloon of a tray icon as a notification. The icon goes after a minute."""
    import threading
    import time
    def show():
        hwnd = gui.CreateWindowEx(0, "Static", "Freefall", 0, 0, 0, 0, 0, -3, 0, 0, None)  # Message-only.
        try:
            gui.Shell_NotifyIcon(0, (hwnd, 0, 0x16, 0, gui.LoadIcon(0, 32512), "Freefall", text[:255], 0, title[:63], 1))
            shown.append(True)
            ready.set()
            time.sleep(60)
            gui.Shell_NotifyIcon(2, (hwnd, 0))
        finally:
            ready.set()
            gui.DestroyWindow(hwnd)
    shown, ready = [], threading.Event()
    threading.Thread(target=show, daemon=True).start()
    ready.wait(3)
    if not shown:
        raise OSError("Windows refused the notification")


def access(op, pid, title, **args):
    import uiautomation as ui
    hwnd = gui.GetForegroundWindow()
    if op == "at":
        left, top = gui.GetWindowRect(int(args["address"], 16))[:2]
        el = ui.ControlFromPoint(left+args["x"], top+args["y"])
    elif op == "focus":
        el = ui.GetFocusedControl()
    else:
        el = ui.ControlFromHandle(hwnd)
    if not el or el.ProcessId != pid:
        return {}
    if op == "text":
        parts = []
        for node, depth in ui.WalkControl(el, maxDepth=12):
            if not node.IsPassword and node.Name:
                parts.append(node.Name[:1000])
            if len(parts) >= 500:
                break
        text = "\n".join(parts)
        return dict(text=text[:args["max"]], before=0, after=max(0, len(text)-args["max"]), busy=False)
    if el.IsPassword:
        return {"el": {"role": "securetextfield"}}
    role = {"EditControl": "field", "DocumentControl": "document", "HyperlinkControl": "link",
            "ComboBoxControl": "combobox", "TabItemControl": "tab"}.get(el.ControlTypeName,
                                                                        el.ControlTypeName.removesuffix("Control").lower())
    return {"el": {"role": role, "title": el.Name[:200]}}


def browser():
    """The Start menu name of the default browser, or None."""
    import winreg
    key = r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as choice:
            program = winreg.QueryValueEx(choice, "ProgId")[0].lower()
    except OSError:
        return None
    names = {"chrome": "google chrome", "msedge": "microsoft edge", "firefox": "firefox", "brave": "brave"}
    return next((title for start, title in names.items() if program.startswith(start)), None)


def start_apps():
    # Start menu identifiers come from the OS, never from the planner.
    cmd = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | ConvertTo-Json -Compress"
    raw = subprocess.check_output(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", cmd],
                                  timeout=8, creationflags=subprocess.CREATE_NO_WINDOW)
    rows = json.loads(raw.decode("utf-8-sig"))
    apps = {row["Name"].casefold(): row["AppID"] for row in rows}
    for alias, title in {"edge":"microsoft edge", "chrome":"google chrome", "terminal":"windows terminal",
                         "firefox":"mozilla firefox", "files":"file explorer", "browser":browser(), "web browser":browser()}.items():
        if title in apps:
            apps.setdefault(alias, apps[title])
    return apps


class Curtain:
    """Temporary, capture-excluded black window on an internal panel."""
    def __init__(self):
        import threading
        self.stop = threading.Event()
        self.ready = threading.Event()
        self.error = None
        self.thread = None
        self.virtual = False
        self.last = None

    def visible(self):
        return not (self.thread and self.thread.is_alive())

    def set(self, on):
        import threading
        if on:
            self.stop.set()
            if self.thread:
                self.thread.join(2)
        elif self.visible():
            self.stop.clear()
            self.ready.clear()
            self.error = None
            self.thread = threading.Thread(target=self.run, daemon=True)
            self.thread.start()
            if not self.ready.wait(4):
                self.stop.set()
                raise TimeoutError("Could not cover display")
            if self.error:
                raise OSError(self.error)
        return self.visible()

    def run(self):
        hwnd = None
        try:
            import pythoncom
            pythoncom.CoInitialize()
            import wmi
            ids = {item.InstanceName.rsplit("\\", 1)[-1].rsplit("_", 1)[0].lower()
                   for item in wmi.WMI(namespace="wmi").WmiMonitorBrightness()}
            internal = [m for m in monitors()
                        if api.EnumDisplayDevices(m["name"], 0, 1).DeviceID.split("#")[2].lower() in ids]
            if len(internal) != 1:
                raise OSError("Could not identify one built-in display")
            m = internal[0]
            # STATIC with SS_BLACKRECT, WS_POPUP, NOACTIVATE, TOOLWINDOW and TOPMOST.
            hwnd = gui.CreateWindowEx(0x08000088, "Static", "", 0x80000004,
                                      m["x"], m["y"], m["width"], m["height"], 0, 0, 0, None)
            if not user.SetWindowDisplayAffinity(c.c_void_p(hwnd), 0x11):
                raise OSError("Capture exclusion unavailable")
            self.last = api.GetLastInputInfo()
            gui.ShowWindow(hwnd, 4)
            self.ready.set()
            while not self.stop.wait(.05):
                gui.PumpWaitingMessages()
                if locked() or (not self.virtual and self.last != api.GetLastInputInfo()):
                    break
        except Exception as exc:
            self.error = str(exc)
        finally:
            if hwnd:
                gui.DestroyWindow(hwnd)
            self.ready.set()


models = {}


def model(action, port, decision=False, model=None):
    """Keep native FLM servers bound to loopback. WSL must use mirrored networking."""
    if not 1024 <= port <= 65535:
        raise ValueError("Invalid local model port")
    if action == "start":
        import shutil
        executable = shutil.which("flm.exe")
        if not executable or port in models or model not in ("qwen3vl-it:4b", "d3:lite"):
            raise ValueError("Native FastFlowLM or model unavailable")
        flags = ["--decision"] if decision else []
        flags += [model, "--host", "127.0.0.1", "--port", str(port)]
        if not decision:
            flags += ["--ctx-len", "8192", "--img-pre-resize", "0", "--prefix-cache-mb", "512", "--preemption", "1"]
        models[port] = subprocess.Popen([executable, "serve", *flags], stdin=-3, stdout=-3, stderr=-3,
                                        creationflags=subprocess.CREATE_NO_WINDOW)
    if action == "stop":
        proc = models.pop(port, None)
        if proc and proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=3)
        return
    return models[port].poll()


def handle(op, **args):
    if op == "model" and args.get("action") in ("stop", "poll"):
        return model(**args)
    if op == "screen":
        if args.get("action") == "on":
            return curtain.set(True)
        if args.get("action") == "off":
            if locked():
                raise PermissionError("Windows locked")
            return curtain.set(False)
        return curtain.visible()
    if op == "awake":
        flags = 0x80000000
        if args["on"]:
            flags |= 1
        kernel.SetThreadExecutionState(c.c_uint(flags))
        return
    if op == "locked":
        return locked()
    if op == "release":
        return release()
    if locked():
        raise PermissionError("Unlock Windows locally first")
    if op == "t3":
        url = args.get("url")
        if url is None:
            return handle("open", name="T3 Code")
        if not re.fullmatch(r"t3code://threads/[a-zA-Z0-9_-]+/[a-zA-Z0-9_-]+", url):
            raise ValueError("Invalid T3 thread link")
        return os.startfile(url)
    if op == "model":
        return model(**args)
    if op == "query":
        return query(**args)
    if op == "action":
        return action(**args)
    if op == "capture":
        return capture(**args)
    if op in ("copy", "paste"):
        return clipboard(op, **args)
    if op == "input":
        event = args["event"]
        if event.get("address") and hex(gui.GetForegroundWindow()) != event["address"]:
            raise PermissionError("Target changed")
        return send(**args)
    if op == "text":
        if args.get("address") and hex(gui.GetForegroundWindow()) != args["address"]:
            raise PermissionError("Target changed")
        return write(args["text"])
    if op == "media":
        return media(**args)
    if op == "notify":
        return notify(**args)
    if op == "folder":
        if not os.path.isdir(args["path"]):
            raise ValueError("Not a folder")
        return os.startfile(args["path"])
    if op == "access":
        result = access(**args["fields"])
        if locked():
            raise PermissionError("Session locked")
        return result
    if op in ("check", "open"):
        try:
            kind, target = application(args["name"], apps)
        except ValueError:
            return False if op == "check" else suggestions(args["name"], apps)
        if op == "check":
            # An app's other name, by which an open window may be known.
            return [PureWindowsPath(target).stem] if kind == "app" else True
        os.startfile("shell:AppsFolder\\" + target if kind == "app" else target)
        return {"open": kind, "opened_app": args["name"]}
    raise ValueError("Unknown operation")


if __name__ == "__main__":
    import win32api as api
    import win32gui as gui
    import win32process as process
    import win32clipboard as clip
    user, kernel = c.windll.user32, c.windll.kernel32
    user.OpenInputDesktop.restype = c.c_void_p
    user.CloseDesktop.argtypes = [c.c_void_p]
    user.GetThreadDesktop.restype = c.c_void_p
    user.SetProcessDpiAwarenessContext(c.c_void_p(-4))
    curtain = Curtain()
    try:
        apps = start_apps()
    except (OSError, ValueError, subprocess.SubprocessError):
        apps = {}
    wire, sys.stdout = sys.stdout, sys.stderr  # Libraries must not write into the JSON stream.
    try:
        for line in sys.stdin.buffer:
            try:
                packet = json.loads(line)
                curtain.virtual = packet.get("op") in ("input", "release", "text", "action", "media")
                try:
                    reply = {"result": handle(**packet)}
                finally:
                    if curtain.virtual:
                        curtain.last = api.GetLastInputInfo()
                        curtain.virtual = False
            except Exception as exc:
                reply = {"error": str(exc) or type(exc).__name__}
            print(json.dumps(reply), file=wire, flush=True)
    finally:
        curtain.set(True)
        release()
        for port in list(models):
            model("stop", port)
