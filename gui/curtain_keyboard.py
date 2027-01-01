"""Keep the ASUS keyboard dark for the lifetime of Freefall's curtain."""
import sys
import time
from pathlib import Path
from laptop_screen import put

device = Path("/sys/class/leds/asus::kbd_backlight")
level = device / "brightness"
saved = Path(sys.argv[2]) / "level"

def set_level(value):
    if int(level.read_text()) != value:
        put(device, value, "leds")

if sys.argv[1] == "restore":
    if saved.exists():
        set_level(int(saved.read_text()))
        saved.unlink()
else:
    if not saved.exists():
        saved.write_text(level.read_text())
    while True:
        set_level(0)
        time.sleep(.1)
