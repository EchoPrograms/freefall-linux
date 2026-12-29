"""Stands in for alexa.py serve in the lab: writes down what Alexa would have been told."""
import json
import sys
from pathlib import Path

for line in sys.stdin:
    with open(Path.home() / "out/alexa.log", "a") as f:
        f.write(json.loads(line)["say"] + "\n")
    print('{"ok": true}', flush=True)
