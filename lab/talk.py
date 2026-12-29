"""Print what was said in one or more results: python3 talk.py results/<run>/<case> ..."""
import json, sys
for d in sys.argv[1:]:
    r = json.load(open(d + "/result.json"))
    print(f"== {d.split('/')[-2][-6:]}/{r['name']} {'ok' if r['ok'] else r['problem']} marks={r.get('marks')}")
    for t in r["turns"]:
        print(f"  [{t['seconds']}s] {t['said'][:200]!r} -> {t['written']!r} ({t['answer'][:60]!r}) {t['confirms'] or ''} {t['failure']}")
    for k in ("asides", "heard"):
        if r.get(k): print("  ", k, r[k])
    for a in r.get("agents") or []:
        print("   agent", a["name"], a["label"], a["effort"], a["state"], a["dir"], "| task:", a["task"][:250], "| then:", a.get("then"))
