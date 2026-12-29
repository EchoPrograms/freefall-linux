"""Print the timeline of one or more results: python3 trace.py results/<run>/<case> ..."""
import json, sys
for d in sys.argv[1:]:
    print("==", d)
    for l in open(d + "/trace.jsonl"):
        e = json.loads(l)
        if e["kind"] == "model": print("MODEL %.1f/%.1fs %s" % (e["first"] or 0, e["total"], e["text"][:900].strip()))
        elif e["kind"] == "run": print("   RUN", e["took"], e["line"][:100], e["error"])
        else: print("  ", {k: v for k, v in e.items() if k != "t"})
