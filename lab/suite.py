"""Run Freefall's test tasks in disposable virtual desktops.

    python3 suite.py                   everything
    python3 suite.py shop form         some tests
    python3 suite.py --level 1 2       by difficulty
    python3 suite.py --model codex     another model (claude, codex, local)

Uses your model subscription. Results go to results/<time>/.
"""

import argparse
import json
import os
import shutil
import subprocess as sp
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from cases import CASES

LAB = Path(__file__).resolve().parent
parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument("names", nargs="*")
parser.add_argument("--level", nargs="*", type=int)
parser.add_argument("--model", default="claude", choices=["claude", "codex", "local"])
parser.add_argument("--repeat", type=int, default=1)
parser.add_argument("-j", type=int, default=4, help="desktops at once")
args = parser.parse_args()
names = args.names or [n for n, c in CASES.items() if not args.level or c["level"] in args.level]
root = LAB / "results" / (time.strftime("%m%d-%H%M%S") + "-" + args.model)


def run(job):
    name, i = job
    out = root / (f"{name}.{i}" if args.repeat > 1 else name)
    out.mkdir(parents=True)
    env = dict(os.environ, LAB_OUT=str(out), LAB_MODEL=args.model)
    inside = "/home/{0}/.local/opt/freefall/lab/one.py".format(os.environ["USER"])
    with open(out / "run.log", "w") as log:
        try:
            sp.run([LAB / "enter.sh", "python3", inside, name], env=env, stdout=log, stderr=log, timeout=CASES[name]["limit"] * 2 + 90)
        except sp.TimeoutExpired:
            pass
    try:
        r = json.loads((out / "result.json").read_text())
    except (OSError, ValueError):
        log = (out / "run.log").read_text().splitlines()
        tail = [l for l in log if "not ready" in l or "setup failed" in l or "Error" in l][-1:] or log[-1:]
        r = dict(name=name, level=CASES[name]["level"], ok=False, problem=f"HARNESS: {tail}", first_action=None, seconds=0, actions=0, model_turns=0, turns=[])
    show = "ok  " if r["ok"] else "FAIL"
    first = f"{r['first_action']:.1f}s" if r["first_action"] is not None else "-"
    print(f"{show} {r['level']} {name:16} first {first:>6}  total {r['seconds']:>6}s  actions {r['actions']:>3}  model {r['model_turns']:>2}  {r['problem'][:150]}", flush=True)
    return r


with ThreadPoolExecutor(args.j) as pool:
    results = list(pool.map(run, [(n, i) for n in names for i in range(args.repeat)]))
(root / "summary.json").write_text(json.dumps(results, indent=1))
print(f"\n{sum(r['ok'] for r in results)}/{len(results)} passed, {sum(r['seconds'] for r in results):.0f}s of task time. {root}")
