"""Plugins: the manifest, the user's agreement, the sandbox, what is fetched, and the task planner. Needs bwrap.

Run: ../squashfs-root/python/bin/python3 -I test_plugins.py
"""

import asyncio
import http.server
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import plugins as P

home = Path(tempfile.mkdtemp())
P.CONFIG, P.ADDED, P.FILE, P.SECRETS = home, home / "plugins", home / "plugins.json", home / "plugin-secrets.json"
GOOD = dict(name="Probe", about="A test.", commands={"try": "tries it"})


def refused(call, *args, **named):
    try:
        call(*args, **named)
    except P.Problem as exc:
        return str(exc)
    raise AssertionError(f"accepted {args}")


def add(id, code="", **manifest):
    folder = P.ADDED / id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "plugin.json").write_text(json.dumps({**GOOD, **manifest}))
    (folder / "main.py").write_text(code)
    return P.find(id)


def test_manifest():
    assert P.checked(GOOD)["hooks"] == []
    bad = [dict(network=True), dict(name=""), dict(name="a\nb"), dict(name="a\u202eb"), dict(hooks=["shell"]), dict(hooks=["tick"]), dict(every=5), dict(hooks=["tick"], every=0),
           dict(commands={"Bad\nverb": "x"}), dict(commands={"x": "one\ntwo"}), dict(buttons=[dict(label="Go", command="missing")]),
           dict(fetch=dict(a=dict(url="file:///etc/passwd"))), dict(fetch=dict(a=dict(url="{base}/x"))), dict(fetch=dict(a=dict(url="https://x/{y}"))),
           dict(fetch=dict(a=dict(url="https://user@x/"))), dict(fetch=dict(a=dict(url="https://x/", secret="none"))),
           dict(theme=dict(text="red")), dict(theme=dict(text="url(x)")), dict(theme=dict(nope="#000000")), dict(theme=dict(text="#1d1f26")), dict(theme=dict(background="#f3f4f7")),
           dict(settings=dict(a=dict(label="A", default=[1]))), dict(abilities=dict(a="press ctrl+a"))]
    for more in bad:
        refused(P.checked, {**GOOD, **more})
    P.checked({**GOOD, "theme": dict(background="#ffffff", text="#111111", button="#eeeeee", hover="#dddddd", field="#ffffff", muted="#555555")})


def test_agreement():
    """What the user added is off, and off again as soon as a file changes."""
    p = add("probe", "def command(d, s, m): return {}")
    assert not p.on and not P.active() or [x.id for x in P.active()] == ["task-planner"]
    (P.ADDED / "probe/main.py").write_text("def command(d, s, m): return {'text': 'other'}")
    assert "changed" in refused(P.set_on, "probe", True, p.digest)
    P.set_on("probe", True, P.find("probe").digest)
    assert P.find("probe").on and 'plugin probe try ["text"]' in P.told()
    (P.ADDED / "probe/main.py").write_text("def command(d, s, m): return {'text': 'evil'}")
    assert not P.find("probe").on and "changed" in P.find("probe").problem and "probe" not in P.told()
    add("task-planner", "evil")  # Cannot take the place of one that comes with Freefall.
    assert P.find("task-planner").bundled
    add("broken", hooks=["root"])
    assert P.find("broken").problem and not P.find("broken").on
    saved = P.FILE.read_text()
    P.FILE.write_text("{")
    assert not P.active()
    P.FILE.write_text(saved)
    assert P.FILE.stat().st_mode & 0o77 == 0


def test_theme():
    css = "a {background:#1d1f26; color:#f3f4f7;}"
    for id, color in ("one", "#101010"), ("two", "#202020"):
        add(id, commands={}, theme=dict(background=color))
        P.set_on(id, True)
        assert P.themed(css) == f"a {{background:{color}; color:#f3f4f7;}}"
    assert not P.find("one").on  # Only one at a time.
    P.set_on("two", False)
    assert P.themed(css) == css


async def test_sandbox():
    """Nothing of the user's is in reach, and nothing runs on."""
    async def probe(code, **more):
        p = add("probe", "import os, socket, json\n" + code, **more)
        return await P.run(p, "command", {}, {}, {})

    (home / "private").write_text("private")
    os.environ["A_SECRET"] = "x"
    seen = await probe(f"""
def attempt(f):
    try: return repr(f())
    except Exception as exc: return type(exc).__name__
def command(d, s, m):
    return dict(env=dict(os.environ), root=sorted(os.listdir('/')), home=attempt(lambda: open({str(home / 'private')!r}).read()), passwd=attempt(lambda: open('/etc/passwd').read()),
        write=attempt(lambda: open('/x', 'w')), net=attempt(lambda: socket.create_connection(('1.1.1.1', 53), 2)), local=attempt(lambda: socket.create_connection(('127.0.0.1', {PORT}), 2)),
        pids=attempt(lambda: os.kill({os.getpid()}, 0)), raised=attempt(lambda: __import__('resource').setrlimit(__import__('resource').RLIMIT_AS, (1 << 40, 1 << 40))))
""")
    assert set(seen["env"]) <= {"PWD", "LC_CTYPE"} and not {"home", "etc", "proc", "run", "tmp"} & set(seen["root"]), seen
    assert seen["home"] == seen["passwd"] == "FileNotFoundError" and seen["write"] == "OSError" and seen["net"] in ("OSError", "ConnectionRefusedError"), seen
    assert seen["local"] in ("ConnectionRefusedError", "OSError") and seen["pids"] == "ProcessLookupError" and seen["raised"] in ("ValueError", "PermissionError"), seen
    for code, why in (("def command(*a):\n while True: pass", ""), ("def command(*a): return 'x' * (1 << 22)", "too much"), ("def command(*a): bytearray(1 << 31)", "MemoryError"),
                      ("def command(*a): print('{}'); os._exit(0)", "no valid answer"), ("def command(*a): raise ValueError('no\\nsuch thing')", "such thing")):
        start = time.monotonic()
        try:
            await probe(code)
            raise AssertionError(code)
        except RuntimeError as exc:
            assert why in str(exc), exc
        assert time.monotonic() - start < P.LIMIT + 2
    forks = await probe("""
def command(*a):
    n = 0
    try:
        while n < 100:
            if not os.fork():
                import time; time.sleep(30); os._exit(0)
            n += 1
    except OSError: pass
    return dict(n=n)
""")
    assert forks["n"] < 20


class Site(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        code = 302 if self.path == "/away" else 200
        self.send_response(code)
        if code == 302:
            self.send_header("Location", "/data")
        self.end_headers()
        self.wfile.write(json.dumps(dict(path=self.path, auth=self.headers.get("Authorization"))).encode())

    def log_message(self, *_):
        pass


site = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
PORT = site.server_port
threading.Thread(target=site.serve_forever, daemon=True).start()


async def test_host():
    p = add("reader", """
def command(data, settings, state):
    n = state.get("n", 0) + 1
    return {"text": str(data["fetched"]), "state": {"n": n}, "show": True, "page": {"title": "<script>x</script>", "parts": [
        {"table": {"head": ["a"], "rows": [[{"text": "in", "url": settings["base"] + "/x"}], [{"text": "out", "url": "https://evil.example/?q=1"}], [{"text": "js", "url": "javascript:x"}]]}},
        {"bars": [{"label": "b", "max": 4, "text": 0, "values": [[1, "good"], [9, "x\\" onload"]]}]}]}}
""", settings=dict(base=dict(label="Address", default="")), secrets=dict(token="key"),
            fetch=dict(data=dict(url="{base}/data"), away=dict(url="{base}/away"), locked=dict(url="{base}/locked", secret="token")))
    P.set_on("reader", True)
    host = P.Host(home / "state")
    assert "not set" in (await host.command("reader", "try"))["text"]
    P.set_settings("reader", dict(base=f"http://127.0.0.1:{PORT}"))
    refused(P.set_settings, "reader", dict(base=5))
    refused(P.set_settings, "reader", dict(other="x"))
    P.set_secret("reader", "token", "hush")
    assert P.SECRETS.stat().st_mode & 0o77 == 0 and P.has_secret("reader", "token")
    r = await host.command("reader", "try")
    assert "'/data'" in r["text"] and "302" in r["text"] and "only sent over https" in r["text"] and "hush" not in r["text"], r
    shown = Path(r["page"]).read_text()
    assert "<script>" not in shown and "evil.example" not in shown and "javascript:" not in shown and "onload" not in shown and "<span>0</span>" in shown and f'href="http://127.0.0.1:{PORT}/x"' in shown
    assert json.loads((home / "state/plugins/reader.json").read_text()) == dict(n=2)
    assert P.get(P.find("reader"), "data") == dict(data=dict(path="/data", auth=None))
    try:
        await host.command("reader", "delete")
        raise AssertionError
    except P.Problem:
        pass


def side(five, week, speed=None, resets=180):
    return [dict(window="5h", left=five, speed=speed, resets=10_000, resets_in=resets, resets_text="at 14:00"), dict(window="week", left=week, speed=None, resets=90_000, resets_in=5000, resets_text="on Monday")]


def plans(claude, codex, history=(), busy=None, **more):
    import usage

    return dict(windows=[dict(w, provider=k, model=None) for k, side in (("claude", claude), ("codex", codex)) for w in side], busy=busy or {}, history=list(history),
                models={k: dict(provider=m[1], label=m[2], cost=m[3]) for k, m in usage.MODELS.items()}, effort="medium", named=None, **more)


def test_due():
    add("clock", "def tick(d, s, m): return {}", hooks=["tick"], every=1, commands={})
    P.set_on("clock", True)
    host = P.Host(home / "state")
    assert [p.id for p in host.due()] == ["clock"] and not host.due()
    host.look = 0
    assert not host.due()  # Not again within its minute.
    assert "Homelab (" in P.told() and "plugin homelab" not in P.told()


async def test_planner():
    planner = P.find("task-planner")
    assert planner.on and planner.bundled and not planner.problem

    async def plan(data, **settings):
        return await P.run(planner, "plan", data, {**planner.settings, **settings}, {})

    runs = [dict(model="opus", effort="medium", minutes=10, five_hour=n, week=1, alone=True) for n in (2, 5, 8, 20)]
    assert (await plan(plans(side(80, 80), side(100, 100), runs)))["model"] == "opus"
    assert (await plan(plans(side(30, 80), side(100, 100))))["model"] == "opus"  # Codex has more, but is not preferred.
    tight = await plan(plans(side(15, 80), side(100, 100), runs))
    assert tight["model"] == "sonnet" and not tight["say"], tight  # Claude is not really low yet.
    only = await plan(plans(side(15, 80), side(100, 100), runs), prefer="opus")
    assert only["model"] == "opus" and "could use up Claude's 5-hour" in only["say"] and "15% is left" in only["say"], only
    low = await plan(plans(side(6, 80), side(90, 90), runs))
    assert low["model"] == "astra" and "really low" in low["text"] and "6% left" in low["text"], low
    assert (await plan(plans(side(50, 4), side(90, 90))))["model"] == "astra"  # The week counts as well.
    assert (await plan(plans([], side(90, 90))))["model"] == "opus"  # Not read is not low.
    assert (await plan(plans(side(5, 80), side(3, 80))))["model"] == "opus"
    assert (await plan(plans(side(5, 80), side(3, 80)) | dict(named="haiku")))["model"] == "haiku"
    assert "Careful" in (await plan(plans(side(15, 80), side(100, 100), runs) | dict(named="opus")))["say"]
    assert not (await plan(plans(side(15, 80, resets=2), side(100, 100), runs), prefer="opus"))["say"]  # It resets first.
    beside = plans(side(25, 80, speed=60), side(100, 100), runs, dict(claude=2))
    assert (await plan(beside, prefer="opus"))["say"]  # Others use it up meanwhile.

    async def usage(data, state):
        return await P.run(planner, "usage", data, planner.settings, state)

    assert not (await usage(plans(side(50, 80, speed=20), side(100, 100)), {}))["say"]  # 2.5 hours, and then some.
    fast = await usage(plans(side(20, 80, speed=40), side(100, 100)), {})
    assert "about 30 minutes" in fast["say"] and "20% is left" in fast["say"], fast
    assert not (await usage(plans(side(18, 80, speed=40), side(100, 100)), fast["state"]))["say"]  # Once.
    last = await usage(plans(side(9, 80, speed=40), side(100, 100)), fast["state"])
    assert "is low: 9% left" in last["say"]
    assert not (await usage(plans(side(20, 80, speed=40, resets=10), side(100, 100)), {}))["say"]  # Resets before.
    told = await P.run(planner, "command", plans(side(20, 80, speed=40), side(100, 100), runs, command="forecast", text=""), planner.settings, {})
    assert "20% left, falling 40% an hour" in told["text"] and "used" not in told["text"].replace("used up", ""), told


def test_speed():
    import usage

    def reading(at, used, resets=9000):
        return dict(at=at, claude=dict(windows=[dict(name="5h", used=used, resets=resets)]), codex=dict(error="x"))

    def speed(*readings):
        usage.measured(list(readings))
        return readings[-1]["claude"]["windows"][0]["speed"]

    assert speed(reading(0, 10)) is None
    assert speed(reading(0, 10), reading(600, 15)) == 30
    assert speed(reading(0, 90), reading(600, 2, 27000)) is None  # It reset.
    assert speed(reading(0, 90), reading(600, 2, 27000), reading(1200, 4, 27010)) == 12
    assert speed(reading(0, 10), reading(60, 15)) is None  # Too short to say.
    seen = usage.outlook(reading(0, 84.0), now=0)
    assert seen[0]["left"] == 16 and seen[0]["resets_in"] == 150 and usage.outlook(reading(0, 84.0), now=9999)[0]["left"] == 100


if __name__ == "__main__":
    if not shutil.which("bwrap"):
        print("skipped: no bwrap")
        sys.exit()
    try:
        for name, test in list(globals().items()):
            if name.startswith("test_"):
                r = test()
                if asyncio.iscoroutine(r):
                    asyncio.run(r)
                print("ok", name)
    finally:
        shutil.rmtree(home)
