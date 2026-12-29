from pathlib import Path

LEVELS = ("low", "medium", "high", "xhigh", "max", "ultra")
FILE = Path.home() / ".config/freefall/guide-effort"


def current(default="low"):
    try:
        level = FILE.read_text().strip()
    except OSError:
        return default
    return level if level in LEVELS else default


def save(combo):
    level = combo.get_active_id()
    if level in LEVELS:
        FILE.parent.mkdir(parents=True, exist_ok=True)
        FILE.write_text(level)
