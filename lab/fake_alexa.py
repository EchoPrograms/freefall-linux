"""Stands in for alexa.py serve in the lab: writes down what Alexa would have been told."""
import json
import sys
from pathlib import Path

state = "on"
for line in sys.stdin:
    if "off" in json.loads(line).get("say", ""):
        state = "off"
    with open(Path.home() / "out/alexa.log", "a") as f:
        f.write(json.loads(line).get("say", "devices?") + "\n")
    print(json.dumps(dict(ok=True, devices=[dict(name="Lamp A", kind="light", state=state, switch=True)])), flush=True)
