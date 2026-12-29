"""The worker starts the way the bar starts it. The lab adds paths of its own, which once hid a missing module.

Run: python3 test_start.py
"""

import subprocess as sp
from pathlib import Path

HERE = Path(__file__).resolve().parent
BRAIN = HERE.parent / "squashfs-root/python/bin/python3"
for flags in ([], ["--claude"]):  # Without input it ends at once. --local would load the NPU.
    p = sp.run([BRAIN, "-I", HERE / "guide.py", *flags], input="", capture_output=True, text=True, timeout=15, cwd="/")
    assert not p.returncode and "Traceback" not in p.stderr, p.stderr
print("ok")
