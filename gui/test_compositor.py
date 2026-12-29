"""Hyprland and Sway behind one shape, against fake programs. Nothing real is asked or changed.

Run: ../squashfs-root/python/bin/python3 -I test_compositor.py
"""

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compositor
import lockscreen

ROOT = Path(tempfile.mkdtemp())
for name in ("HYPRLAND_INSTANCE_SIGNATURE", "SWAYSOCK"):
    os.environ.pop(name, None)
os.environ.update(PATH=str(ROOT), XDG_RUNTIME_DIR=str(ROOT))
lockscreen.PROC = ROOT / "proc"

# Importing and building commands needs no compositor. Asking does, and says so.
assert compositor.kind() is None
try:
    compositor.query_sync("monitors")
except RuntimeError as exc:
    assert str(exc) == compositor.MISSING
else:
    raise AssertionError("no compositor")

FAKE = f"""#!{sys.executable} -IS
import json, os, sys
root, name, args = {str(ROOT)!r}, os.path.basename(__file__), sys.argv[1:]
reply = json.load(open(root + "/replies.json")).get(" ".join([name, *args]), "")
print(reply if isinstance(reply, str) else json.dumps(reply))
"""


def fake(*names):
    for name in names:
        (ROOT / name).write_text(FAKE)
        (ROOT / name).chmod(0o755)


def answer(table):
    (ROOT / "replies.json").write_text(json.dumps(table))


fake("hyprctl", "swaymsg")


def hyprland(version, eval_reply="ok"):
    os.environ["HYPRLAND_INSTANCE_SIGNATURE"] = "test"
    compositor._lua = None
    answer({"hyprctl -j version": {"tag": version}, "hyprctl eval return 1": eval_reply,
            "hyprctl -j monitors": [{"name": "DP-1", "focused": True}]})


for version, reply, lua in (("v0.54.3", "ok", False), ("v0.55.2", "ok", True),
                            ("v0.56.2", "eval is only supported with the lua config manager", False), ("v0.57.2", "", True)):
    hyprland(version, reply)
    assert compositor.lua() is lua, version
    assert compositor.command("close") == (["hyprctl", "dispatch", "hl.dsp.window.close()"] if lua else ["hyprctl", "dispatch", "killactive"])
    assert bool(compositor.clear_lock()) is lua

hyprland("v0.57.2")
assert compositor.query_sync("monitors")[0]["name"] == "DP-1"
assert compositor.command("focus", "0x1f")[-1] == 'hl.dsp.focus({window="address:0x1f"})'
assert compositor.command("workspace", "e+1")[-1] == 'hl.dsp.focus({ workspace = "e+1" })'
assert compositor.command("dpms", False)[-1] == 'hl.dsp.dpms({ action = "disable" })'
assert compositor.command("exec", "swaylock -f")[-1] == 'hl.dsp.exec_cmd("swaylock -f")'
hyprland("v0.50.0")
for action, arg, want in (("focus", "0x1f", "focuswindow address:0x1f"), ("workspace", "e-1", "workspace e-1"),
                          ("move", 3, "movetoworkspace 3"), ("float", None, "togglefloating"), ("cycle", None, "cyclenext"),
                          ("fullscreen", None, "fullscreen"), ("dpms", True, "dpms on"), ("exec", "hyprlock", "exec hyprlock")):
    assert " ".join(compositor.command(action, arg)) == "hyprctl dispatch " + want
for bad in ("12", "0x1f; rm", "address:0x1"):
    try:
        compositor.command("focus", bad)
    except ValueError:
        continue
    raise AssertionError(bad)

# Which locker: hyprlock when there is one, else the session's, then swaylock.
hyprland("v0.57.2")
session = ["loginctl", "lock-session"]
assert compositor.lockers() == [session]
fake("swaylock")
assert compositor.lockers() == [session, compositor.command("exec", "swaylock -f")]
fake("hyprlock")
assert compositor.lockers()[0] == compositor.command("exec", "hyprlock") and compositor.lockers()[-1] == session

del os.environ["HYPRLAND_INSTANCE_SIGNATURE"]
os.environ["SWAYSOCK"] = str(ROOT / "sway")
assert compositor.lockers() == [session, ["swaymsg", "exec swaylock -f"]]
assert compositor.clear_lock() is None and not compositor.locked()
(ROOT / "proc/7").mkdir(parents=True)
(ROOT / "proc/7/comm").write_text("swaylock\n")
assert compositor.locked() and lockscreen.lockers() == [7] and not lockscreen.others()
(ROOT / "proc/6").mkdir()
(ROOT / "proc/6/comm").write_text("swaylock\n")
(ROOT / "proc/6/status").write_text("SigCgt:\t0000000000000000\n")  # Its password checker is never signalled.
assert lockscreen.lockers() == [7]


def view(i, app, focused=False, x=0, **more):
    return dict(id=i, type="con", pid=100 + i, app_id=app, name=f"title {i}", focused=focused, nodes=[], floating_nodes=[], focus=[],
                rect=dict(x=x, y=30, width=640, height=570), window_rect=dict(x=2, y=2, width=636, height=566), **more)


tree = dict(type="root", id=1, focus=[2], nodes=[dict(type="output", id=2, name="eDP-1", focus=[3], nodes=[
    dict(type="workspace", id=3, name="1", focus=[9, 4], nodes=[view(4, "foot")],
         floating_nodes=[view(9, None, True, 640, window_properties={"class": "Gimp"})])])])
output = dict(name="eDP-1", active=True, focused=True, scale=1.5, transform="90", current_workspace="1",
              rect=dict(x=10, y=0, width=800, height=1280), current_mode=dict(width=1920, height=1200),
              layer_shell_surfaces=[dict(namespace="freefall-guide", extent=dict(x=5, y=6, width=100, height=40))])
config = """
set $mod Mod4
set $term foot
bindsym $mod+Return exec $term
bindsym --to-code $mod+Shift+d exec --no-startup-id wmenu-run
bindsym $mod+f fullscreen
include extra.conf
mode "resize" {
    bindsym r exec true
}
"""
(ROOT / "extra.conf").write_text("bindsym $mod+b exec browser\n")
answer({"swaymsg -r -t get_outputs": [output], "swaymsg -r -t get_tree": tree, "swaymsg -r -t get_config": {"config": config},
        "swaymsg -r -t get_version": {"human_readable": "1.10.1", "loaded_config_file_name": str(ROOT / "config")}})
monitor, = compositor.query_sync("monitors")
assert monitor == dict(id="eDP-1", name="eDP-1", width=1920, height=1200, scale=1.5, transform=3, x=10, y=0, focused=True,
                       activeWorkspace=dict(id=3, name="1"))
clients = asyncio.run(compositor.query("clients"))
assert [(c["address"], c["class"], c["focusHistoryID"], c["monitor"], c["workspace"]["id"]) for c in clients] == [
    ("4", "foot", 1, "eDP-1", 3), ("9", "Gimp", 0, "eDP-1", 3)], clients
assert clients[0]["at"] == [2, 32] and clients[0]["size"] == [636, 566] and clients[0]["pid"] == 104
assert compositor.query_sync("activewindow") == clients[1]
assert compositor.query_sync("layers")["eDP-1"]["levels"]["0"] == [dict(namespace="freefall-guide", x=15, y=6, w=100, h=40)]
binds = compositor.query_sync("binds")
assert [(b["key"], b["modmask"], b["submap"], b["arg"]) for b in binds] == [
    ("Return", 64, "", "foot"), ("d", 65, "", "wmenu-run"), ("b", 64, "", "browser"), ("r", 0, "resize", "true")], binds
assert compositor.query_sync("cursorpos") is None
assert compositor.command("focus", "9") == ["swaymsg", "[con_id=9] focus"] and compositor.valid("9") and not compositor.valid("0x9")
assert compositor.command("workspace", "e+1")[1] == "workspace next_on_output"
assert compositor.command("workspace", "{n}")[1] == "workspace number {n}"
assert compositor.command("dpms", True)[1] == "output * power on"
compositor.about.cache_clear()
assert compositor.about().startswith("Linux desktop: Sway 1.10.1 on "), compositor.about()
print("ok")
