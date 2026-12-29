"""Resolve an upstream open command through the desktop application registry."""

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path
from gi.repository import Gio, GLib


def key(s):
    return "".join(c for c in s.casefold() if c.isalnum())


def terminal(app):
    return "TerminalEmulator" in (app.get_categories() or "").split(";")


def launch(app):
    if not app.get_boolean("Terminal"):
        return app.launch([], None)
    # GLib knows only a few terminals and fails without them.
    for term in Gio.AppInfo.get_all():
        if term.should_show() and terminal(term):
            args = [a for a in shlex.split(app.get_commandline()) if not a.startswith("%")]
            subprocess.Popen([term.get_executable(), "-e", *args], start_new_session=True)
            return True
    return False


def open_target(name, lookup=False, check=False):
    """lookup: only the app's window class and whether it is a terminal. check: whether anything would open."""
    if name.startswith(("https://", "http://", "mailto:")):
        Gio.AppInfo.launch_default_for_uri(name, None)
        if name.startswith("mailto:"):
            return {"open": "draft"}
        browser = Gio.AppInfo.get_default_for_uri_scheme("https")
        names = [browser.get_startup_wm_class(), browser.get_id()] if browser else []
        return {"open": "url", "browser": [n for n in names if n]}
    target = key(name)
    if not target:
        return None
    matches = {}
    roles = {}
    related = {}
    for app in Gio.AppInfo.get_all():
        if not app.should_show() or not app.get_id():
            continue
        names = [
            app.get_name(),
            app.get_display_name(),
            app.get_id().removesuffix(".desktop").split(".")[-1],
            Path(app.get_executable() or "").name,
        ]
        if target in map(key, filter(None, names)):
            matches[app.get_id()] = app
        keywords = list(app.get_keywords() or [])
        generic = (app.get_generic_name() or "").lower()
        if generic.endswith(" emulator"):
            generic = generic.removesuffix(" emulator")
        if generic and key(generic) == target:
            roles[app.get_id()] = app
        if target in map(key, keywords):
            related[app.get_id()] = app
    matches = matches or roles or related
    if len(matches) == 1:
        app = next(iter(matches.values()))
        if check:
            return True
        if lookup:
            return [app.get_startup_wm_class() or app.get_name(), terminal(app)]
        if launch(app):
            return {"open": "app", "name": app.get_name()}
    if lookup:
        return None
    if not matches and name not in (".", "..") and "/" not in name:
        folders = [
            Path.home(),
            *(
                p
                for p in Path.home().iterdir()
                if not p.name.startswith(".") and p.is_dir()
            ),
        ]
        found = [
            p
            for p in folders
            if key(p.name) == target or (p == Path.home() and target == "home")
        ]
        if len(found) == 1:
            if check:
                return True
            Gio.AppInfo.launch_default_for_uri(found[0].as_uri(), None)
            return {"open": "folder"}
    if check:
        return None
    apps = matches.values() or [a for a in Gio.AppInfo.get_all() if a.should_show()]
    return {"open": None, "fit": bool(matches), "apps": sorted({a.get_name() for a in apps})}


if __name__ == "__main__":
    # GUI children must not hold the protocol pipe open.
    # Qt apps hide their controls from accessibility unless this is set.
    os.environ["QT_LINUX_ACCESSIBILITY_ALWAYS_ON"] = "1"
    reply = os.fdopen(os.dup(1), "w")
    os.dup2(2, 1)
    try:
        print(
            json.dumps(
                open_target(
                    sys.stdin.read().strip(),
                    "--lookup" in sys.argv,
                    "--check" in sys.argv,
                )
            ),
            file=reply,
        )
    except (OSError, GLib.Error):
        print("null", file=reply)
