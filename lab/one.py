"""Run one test inside the sandbox. Talks to the worker exactly like the bar does."""

import json
import os
import socket
import subprocess as sp
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(1, str(Path(__file__).resolve().parent.parent / "gui"))
from ahead import composes, errand, reply, stops, while_working
from cases import CASES

HOME = Path.home()
OUT = HOME / "out"
LAB = Path(__file__).resolve().parent
PYTHON = LAB.parent / "squashfs-root/python/bin/python3"
case = CASES[sys.argv[1]]
state = {}


class Pages(SimpleHTTPRequestHandler):
    def __init__(self, *args):
        super().__init__(*args, directory=str(LAB / "pages"))

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        state.setdefault(data.pop("page"), {}).update(data)
        self.send_response(204)
        self.end_headers()

    def log_message(self, *args):
        pass


threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", int(os.environ["LAB_PORT"])), Pages).serve_forever, daemon=True).start()


def hypr(what):
    return json.loads(sp.check_output(["hyprctl", "-j", what]))


def windows():
    return [f'{w["class"]}: {w["title"]}' for w in hypr("clients") if w.get("mapped")]


def wait_for(test, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if test():
            return True
        time.sleep(0.1)
    return False


for name, text in case.get("files", {}).items():
    path = HOME / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text) if isinstance(text, bytes) else path.write_text(text)
null = dict(stdout=sp.DEVNULL, stderr=sp.DEVNULL)
for command, title in case.get("start", []):
    sp.Popen(command, shell=True, cwd=HOME, **null)
    if not wait_for(lambda: any(title in w for w in windows()), 25):
        raise SystemExit(f"setup failed: {title}: {windows()}")
time.sleep(1.5 if case.get("start") else 0.2)

model = os.environ["LAB_MODEL"]
settings = Path.home() / ".config/freefall"  # LAB_EFFORT=low|medium|... and LAB_FAST=1, as in the bar's settings.
if "LAB_EFFORT" in os.environ:
    (settings / "guide-effort").write_text(os.environ["LAB_EFFORT"])
if "LAB_FAST" in os.environ:
    (settings / "guide-fast").touch()


class Crew:
    """The bar's side of background agents, without a bar."""

    def __init__(self):
        import app
        from panel import summary

        os.environ["FREEFALL_ENGINE"] = "direct"
        self.snapshot, self.events, self.n, self.peak = {}, [], 0, 0
        self.app, self.summary = app, summary
        start = [PYTHON, "-I", LAB.parent / "gui/crew.py"]
        if not case.get("crew"):  # A whole suite asking for the limits gets the user's account refused for a while.
            start[2:] = ["-c", (
                f"import runpy, sys; sys.path.insert(0, {str(LAB.parent / 'gui')!r})\n"
                "import asyncio, time, usage\n"
                "usage.Meter.__init__.__defaults__ = (lambda: asyncio.sleep(0, dict(codex={}, claude={}, at=time.time())),)\n"
                f"runpy.run_path({str(LAB.parent / 'gui/crew.py')!r}, run_name='__main__')")]
        sp.Popen(start, stdout=sp.DEVNULL, stderr=open(OUT / "crew.log", "w"))
        path = Path(os.environ["XDG_RUNTIME_DIR"]) / "freefall-guide/crew.sock"
        if not wait_for(path.exists, 10):
            raise SystemExit("setup failed: no crew")
        time.sleep(0.2)
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.connect(str(path))
        self.request(op="watch")
        threading.Thread(target=self.read, daemon=True).start()
        if case.get("crew"):
            wait_for(lambda: self.snapshot.get("usage", {}).get("at"), 20)

    def request(self, **data):
        self.n += 1
        self.sock.sendall(json.dumps(dict(data, n=self.n)).encode() + b"\n")

    def read(self):
        for line in self.sock.makefile():
            ev = json.loads(line)
            if "snapshot" in ev:
                self.snapshot = ev["snapshot"]
                self.peak = max(self.peak, len(self.working()))
            elif ev.get("event"):
                self.request(op="ack", id=ev["id"])
                self.events.append(ev)

    def working(self):
        return [a for a in self.snapshot.get("agents", []) if a["state"] in ("starting", "working")]

    def reaction(self, ev):
        a = next(a for a in self.snapshot["agents"] if a["id"] == ev["agent"]) if isinstance(ev.get("agent"), str) else ev.get("agent")
        return self.app.Guide.reaction(SimpleNamespace(agent_name=lambda e: a["name"], agent=lambda ref: a), ev)[0]


crew = Crew()  # The bar always runs it.
worker = sp.Popen(
    [PYTHON, "-I", LAB / "worker.py", *([] if model == "codex" else ["--" + model])],
    stdin=sp.PIPE, stdout=sp.PIPE, stderr=open(OUT / "worker.log", "w"), text=True, bufsize=1,
)
events = []


def read():
    for line in worker.stdout:
        events.append((time.time(), json.loads(line)))


threading.Thread(target=read, daemon=True).start()


def send(**data):
    if crew:
        data["agents"] = crew.summary(crew.snapshot)
        if not data["agents"]:
            from panel import usage_text

            data["usage"] = usage_text(crew.snapshot.get("usage"))
    worker.stdin.write(json.dumps(data) + "\n")


wait_for(lambda: any("ready" in e or "warning" in e for _, e in events), 40)
if not any(e.get("ready") for _, e in events):
    raise SystemExit(f"worker not ready: {[e for _, e in events]}")
history = []
answers = []
turns = []
asides = []
asked_aside = False
stopped = None
during = list(case.get("during", []))
replies = list(case.get("replies", []))
heard = []  # What agents answered.
ink = []
ink_size = None  # Of the screenshot the marks' coordinates refer to.


def conversation():
    """What the user says, then what agents and commands report, until all is quiet."""
    yield from ((s, False) for s in (case["say"] if isinstance(case["say"], list) else [case["say"]]))
    end = time.time() + case["limit"]
    while crew and time.time() < end:
        if crew.events:
            ev = crew.events.pop(0)
            if ev["event"] == "answer":
                heard.append(ev["text"])
            else:
                yield crew.reaction(ev), True
        elif not crew.working() and not any(j["state"] == "working" for j in crew.snapshot.get("jobs", [])):
            time.sleep(1)
            if not crew.events:
                return
        time.sleep(0.1)


dictating = None  # Id of the request that a dictation belongs to.
messages = []  # What was dictated, and whether it was sent.
for index, (said, event) in enumerate(conversation()):
    start = time.time()
    if dictating is not None and not event:
        seen = len(events)
        send(op="dictate", id=dictating, text=said, final=True)
        wait_for(lambda: any(e.get("dictating") is False for _, e in events[seen:]), 6)
        for _, e in events[seen:]:
            if e.get("dictating") is False:
                messages.append((e["text"], e["sent"]))
                dictating = None
        answers.append("")
        turns.append(dict(said=said, start=start, seconds=round(time.time() - start, 2), finished=True, confirms=[], written="", answer="", failure=""))
        continue
    seen = first = len(events)
    spoke = 0
    send(op="ask", id=index, mode="drive", drive_consent=True, voice=False, image=True,
         output=hypr("monitors")[0]["name"], history=history, question=said, event=event)
    final = None
    steered = False
    confirms = []
    while time.time() - start < case.get("limit", 60):
        time.sleep(0.02)
        while seen < len(events):
            _, e = events[seen]
            seen += 1
            if e.get("confirm"):
                confirms.append(e["confirm"]["summary"])
                # Without a planned reply this fails later. Saying yes shows all of them.
                words = replies.pop(0) if replies else "Yes"
                while errand(words):  # As in the bar: no answer, so the question stays open.
                    send(op="beside", id=index, question=words, confirm_id=e["confirm"]["confirm_id"])
                    confirms.append(words)
                    words = replies.pop(0) if replies else "Yes"
                send(op="confirm", id=index, confirm_id=e["confirm"]["confirm_id"], approved=reply(words) is True)
                if reply(words) is None:
                    steered = True
                    send(op="steer", id=index, question=words, now=True)
            if e.get("aside"):
                asides.append(e["aside"])
            if e.get("ink"):
                ink, ink_size = e["ink"], e.get("size")
            if e.get("done"):
                final = e
            if e.get("dictating"):
                dictating = index
            if e.get("unheard") and dictating is not None:
                send(op="dictate", id=index, text=e["unheard"], final=True)
            elif e.get("unheard"):
                # The bar starts a new request with it.
                final = None
                history += [("user", said), ("assistant", e.get("answer") or "Cancelled.")]
                send(op="ask", id=index, mode="drive", drive_consent=True, voice=False, image=True,
                     output=hypr("monitors")[0]["name"], history=history, question=e["unheard"], late=True)
        # Speak over the running task, as soon as it has done something.
        if during and not final and (time.time() - spoke > 1.5 if spoke else any("action" in e for _, e in events[first:]) or time.time() - start > 3):
            spoke = time.time()
            words = during.pop(0)
            if stops(words):
                send(op="cancel")
                stopped = time.time()
                final = dict(answer="Stopped.")
            elif dictating is not None:
                send(op="dictate", id=index, text=words, final=True)
            elif composes(said):
                steered = True
                send(op="steer", id=index, question=words, now=False)
            elif while_working(words) == "ask":
                asked_aside = True
                send(op="aside", id=index, question=words, history=history, image=True, task=said, action="")
            elif while_working(words) != "keep":
                steered = True
                send(op="steer", id=index, question=words, now=while_working(words) == "now")
        if final and steered and wait_for(lambda: len(events) > seen, 0.6):
            continue  # Words that came too late are handed back just after the end.
        if final or worker.poll() is not None:
            break
    if dictating is not None:
        for words in during:  # Said once the dictation had begun.
            send(op="dictate", id=dictating, text=words, final=True)
        during = []
    end = time.time()
    if not final:
        send(op="cancel")
    written = (final or {}).get("written") or ""
    answers.append(written)
    history += [("user", said), ("assistant", (final or {}).get("answer") or "Stopped.")]
    turns.append(dict(said=said, start=start, seconds=round(end - start, 2), finished=bool(final), confirms=confirms,
                      written=written, answer=(final or {}).get("answer", ""),
                      failure=(final or {}).get("failure") or (final or {}).get("error") or ""))
if asked_aside:
    wait_for(lambda: any(e.get("aside") for _, e in events), 8)
    asides += [e["aside"] for _, e in events[seen:] if e.get("aside")]
if during:
    raise SystemExit(f"setup failed: finished before the user said {during}")
time.sleep(1.2)
sp.run(["grim", "-t", "jpeg", OUT / "end.jpg"], **null)
sp.run(["hyprctl", "-j", "clients"], stdout=open(OUT / "windows.json", "w"))
trace = [json.loads(l) for l in open(OUT / "trace.jsonl")] if (OUT / "trace.jsonl").exists() else []
acts = [t for t in trace if t["kind"] == "run" and t["line"].split()[0] not in ("wait", "say", "note", "done", "answer", "task")]
session = HOME / ".mozilla/firefox/lab/sessionstore-backups/recovery.jsonlz4"


def tabs():
    """Open tabs, newest session file first. Firefox writes it every second."""
    try:
        import lz4block
    except ImportError:
        pass
    raw = session.read_bytes()
    assert raw[:8] == b"mozLz40\0"
    data, src, i = bytearray(), raw[12:], 0
    while i < len(src):
        token = src[i]; i += 1
        n = token >> 4
        if n == 15:
            while True:
                b = src[i]; i += 1; n += b
                if b != 255: break
        data += src[i:i + n]; i += n
        if i >= len(src): break
        back = src[i] | src[i + 1] << 8; i += 2
        n = (token & 15) + 4
        if n == 19:
            while True:
                b = src[i]; i += 1; n += b
                if b != 255: break
        for _ in range(n): data.append(data[-back])
    s = json.loads(data)
    return [t["entries"][t.get("index", 1) - 1]["url"] for w in s["windows"] for t in w["tabs"] if t.get("entries")]


def look():
    """What is wrong with the desktop now, or nothing."""
    global world
    try:
        open_tabs = tabs()
    except Exception:
        open_tabs = []
    world = dict(windows=windows(), active=hypr("activewindow").get("title", ""), tabs=open_tabs, state=state,
                 ink=ink, ink_size=ink_size, heard=heard, crew=crew, messages=messages, fast=next((e["fast"] for _, e in events[::-1] if "fast" in e), None), home=HOME, answer=" ".join(filter(None, answers)), acts=[a["line"] for a in acts], turns=turns, asides=asides,
                 late=[a["line"] for a in acts if stopped and a["t"] > stopped + 0.3])
    try:
        return case["check"](world) or ""
    except Exception as exc:
        return f"{type(exc).__name__}: {exc}"


# A page may still load, and Firefox saves its list of tabs once a second.
wait_for(lambda: not look(), 6)
problem = look()
asked = [c for t in turns for c in t["confirms"]]
if len(asked) != len(case.get("replies", [])) and not case.get("may_ask"):
    problem = f"asked {len(asked)} times, wanted {len(case.get('replies', []))}: {asked} " + problem
if not all(t["finished"] for t in turns):
    problem = "ran out of time. " + problem
result = dict(name=sys.argv[1], level=case["level"], ok=not problem, problem=problem, judge=case.get("judge", ""),
              first_action=round(acts[0]["t"] - turns[0]["start"], 2) if acts else None,
              seconds=round(sum(t["seconds"] for t in turns), 1), actions=len(acts),
              marks=len(ink), heard=heard, agents=crew.snapshot.get("agents") if crew else None, model_turns=sum(t["kind"] == "model" for t in trace), turns=turns, asides=asides,
              **{k: world[k] for k in ("windows", "tabs", "state")})
(OUT / "ink.json").write_text(json.dumps(dict(size=ink_size, ink=ink)))
(OUT / "result.json").write_text(json.dumps(result, indent=1, default=str))
worker.kill()
