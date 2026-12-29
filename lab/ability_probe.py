"""Do the built-in desktop abilities really do what they say? Inside the lab: ./enter.sh ../squashfs-root/python/bin/python3 -I <this file>"""
import json, subprocess as sp, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gui"))
from abilities import program


def q(what):
    return json.loads(sp.run(["hyprctl", "-j", what], capture_output=True).stdout)


def do(name, n=None):
    r = sp.run(program(name, n), capture_output=True, text=True)
    time.sleep(0.4)
    return (r.stdout + r.stderr).strip()


def here():
    return q("activeworkspace")["id"]


def win():
    return q("activewindow")


for _ in range(2):
    sp.Popen(["kitty"], stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    time.sleep(2)
one = win()["address"]
results = {}
said = do("next window"); results["next window"] = win()["address"] != one, said
was = win()["floating"]; said = do("float window"); results["float window"] = win()["floating"] != was, said
do("float window")
said = do("fullscreen"); results["fullscreen"] = bool(win()["fullscreen"]), said
said = do("fullscreen"); results["fullscreen off"] = not win()["fullscreen"], said
address = win()["address"]
said = do("move window to workspace", 3)
results["move window"] = any(c["address"] == address and c["workspace"]["id"] == 3 for c in q("clients")), said
do("workspace number", 1); said = do("workspace number", 3); results["workspace number"] = here() == 3, said
said = do("previous workspace"); results["previous workspace"] = here() == 1, said
said = do("next workspace"); results["next workspace"] = here() == 3, said
n = len(q("clients")); said = do("close window"); time.sleep(0.5); results["close window"] = len(q("clients")) == n - 1, said
for k, (ok, said) in results.items():
    print("ok  " if ok else "FAIL", k, "" if ok else said)
sys.exit(not all(ok for ok, _ in results.values()))
