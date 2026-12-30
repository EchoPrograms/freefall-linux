"""Model defaults shared by the bar and the background worker launcher."""

from pathlib import Path
from tempfile import NamedTemporaryFile

AGENT = Path.home() / ".config/freefall/agent-model"
AUTO = "auto"
AGENT_MODELS = {  # key -> id, provider, label, cost relative to terra
    "astra": ("gpt-6.3-astra", "codex", "Astra 6.3", 8),
    "sol": ("gpt-6.2-sol", "codex", "Sol 6.2", 2),
    "terra": ("gpt-6.1-terra", "codex", "Terra 6.1", 1),
    "opus": ("claude-opus-5-6", "claude", "Opus 5.6", 4),
    "sonnet": ("claude-sonnet-5-6", "claude", "Sonnet 5.6", 2),
    "haiku": ("claude-haiku-5-5", "claude", "Haiku 5.5", 0.1),
}


def read(path):
    try:
        return path.read_text().strip()
    except OSError:
        return ""


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as file:
        temp = Path(file.name)
        try:
            file.write(value + "\n")
            file.close()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)
