"""The words for the screen, whose input ends the blackout, and the level after hypridle dimmed in between. Touches no real screen."""
import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(tempfile.mkdtemp())
os.environ["XDG_RUNTIME_DIR"] = str(ROOT)
sys.path.insert(0, str(Path(__file__).parent))
import desktop
import laptop_screen as screen

for text, want in {
    "Turn the screen off.": "off", "Freefall, could you please turn off my laptop screen?": "off", "black out the screen": "off",
    "turn the screen back on": "on", "Show my screen again.": "on", "restore my brightness": "on",
    "turn off the lights": None, "turn the screen off when you are done": None, "share my screen": None, "screenshot": None,
}.items():
    assert screen.request(text, "(?:freefall|free fall)") == want, text

assert not screen.virtual()
desktop.mark_virtual_input()
assert screen.virtual()
time.sleep(.15)
assert not screen.virtual()  # The next input is the user's.
desktop.mark_virtual_input(25)
time.sleep(.15)
assert screen.virtual()  # Still typing.
desktop.mark_virtual_input()
time.sleep(.15)
assert not screen.virtual()


async def release():
    d = desktop.Desktop("eDP-1")
    d.dev = await asyncio.create_subprocess_exec("cat", stdin=asyncio.subprocess.PIPE)
    await d.release()


asyncio.run(release())
assert screen.virtual()  # Its keyboard and mouse went away: input for Hyprland, but not the user's.

panel = ROOT / "card0-eDP-1/amdgpu_bl1"
panel.mkdir(parents=True)
(ROOT / "backlight").mkdir()
(ROOT / "backlight/amdgpu_bl1").symlink_to(panel)
level, remembered = panel / "brightness", ROOT / "remembered"
level.write_text("700")
(panel / "max_brightness").write_text("1000")
(ROOT / "bin").mkdir()
(ROOT / "bin/busctl").write_text(f"""#!/bin/sh
case "$*" in *get-property*) echo '{{"data":["1","/s"]}}';; *) for a; do :; done; printf %s "$a" > {level};; esac
""")
(ROOT / "bin/brightnessctl").write_text(f"#!/bin/sh\ncat {level} > {remembered}\n")
for f in (ROOT / "bin").iterdir():
    f.chmod(0o755)
os.environ["PATH"] = f"{ROOT}/bin:" + os.environ["PATH"]
screen.STATE, screen.BACKLIGHT = ROOT / "state", ROOT / "backlight"
screen.brightness("off")
assert level.read_text() == "0"
screen.brightness("off")  # Asked twice.
remembered.write_text("0")  # brightnessctl -s set 10
level.write_text("10")
screen.brightness("off", maintain=True)
assert level.read_text() == "0" and remembered.read_text() == "700"  # What brightnessctl -r puts back.
screen.brightness("on")
assert level.read_text() == "700" and not (screen.STATE / "brightness").exists()
# Switched on, it is lit whatever put it out.
(ROOT / "bin/systemctl").write_text(f"#!/bin/sh\necho systemctl $* >> {ROOT}/calls\n")
(ROOT / "bin/systemctl").chmod(0o755)
lit = []
screen.unsupported, screen.compositor.run = lambda: None, lambda *a: lit.append(a)
screen.brightness("off")
screen.change("on")
assert level.read_text() == "700" and lit == [("dpms", True)]
assert (ROOT / "calls").read_text().splitlines() == ["systemctl --user stop freefall-curtain.service"]
print("LAPTOP_SCREEN_OK")
