"""Run inside the lab desktop: LAB_OUT=/tmp/acc ./enter.sh /usr/bin/python3 <this file>"""
import json
import os
import statistics
import subprocess as sp
import time
import traceback

import gi
gi.require_version("Atspi", "2.0")
from gi.repository import Atspi

H = os.path.expanduser("~/.local/opt/freefall/")
log = open(os.path.expanduser("~") + "/out/result.txt", "w", buffering=1)


def hypr(what):
    return json.loads(sp.check_output(["hyprctl", "-j", what]))


def window(command, match):
    proc = sp.Popen(command, stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    for _ in range(100):
        time.sleep(0.2)
        for c in hypr("clients"):
            if match in c["title"]:
                time.sleep(3)
                return proc, next(w for w in hypr("clients") if w["address"] == c["address"])
    raise AssertionError(f"no window {match}: {[c['title'] for c in hypr('clients')]}")


def close(proc):
    proc.terminate()
    proc.wait(10)
    for _ in range(50):
        if not hypr("clients"):
            return
        time.sleep(0.2)


helper = sp.Popen(["/usr/bin/python3", H + "gui/access.py"], stdin=sp.PIPE, stdout=sp.PIPE, text=True, bufsize=1)


def ask(op, w, **more):
    helper.stdin.write(json.dumps({"id": 1, "op": op, "pid": w["pid"], "title": w["title"], **more}) + "\n")
    answer = json.loads(helper.stdout.readline())
    assert answer["id"] == 1, answer
    return answer


def walk(el, depth=0):
    yield el
    if depth < 40:
        for i in range(min(el.get_child_count(), 200)):
            child = el.get_child_at_index(i)
            if child:
                yield from walk(child, depth + 1)


def center(w, role, name=None, after=None):
    """Window coordinates of the first element with this role and name (after: following that label)."""
    # Retried because Firefox builds its tree only once somebody asks for it.
    for _ in range(20):
        desk = Atspi.get_desktop(0)
        for i in range(desk.get_child_count()):
            app = desk.get_child_at_index(i)
            if app.get_process_id() != w["pid"]:
                continue
            app.clear_cache()
            seen = after is None
            for el in walk(app):
                seen = seen or el.get_name() == after
                if seen and el.get_role_name() == role and (name is None or el.get_name() == name):
                    r = el.get_extents(Atspi.CoordType.WINDOW)
                    if r.width > 0 and r.y >= 0:
                        return r.x + r.width // 2, r.y + r.height // 2
        time.sleep(0.5)
    raise AssertionError(f"no {role} {name} in the tree")


def at(w, point):
    return ask("at", w, x=point[0], y=point[1])["el"]


pointer = None


def click(w, point):
    global pointer
    monitor = hypr("monitors")[0]
    if not pointer:
        pointer = sp.Popen([H + "hypr/freefall-wayland", "--output", monitor["name"]],
                           stdin=sp.PIPE, stdout=sp.PIPE, text=True, bufsize=1)
        pointer.stdout.readline()
    for message in (dict(op="move", x=w["at"][0] + point[0], y=w["at"][1] + point[1], width=monitor["width"],
                         height=monitor["height"], transform="Normal"),
                    dict(op="button", code=272, down=True), dict(op="button", code=272, down=False)):
        pointer.stdin.write(json.dumps(message) + "\n")
        pointer.stdout.readline()
    time.sleep(0.5)  # the app needs a moment to move its focus


def median_ms(op, w, **more):
    times = []
    for _ in range(20):
        start = time.monotonic()
        ask(op, w, **more)
        times.append((time.monotonic() - start) * 1000)
    return round(statistics.median(times), 1)


def page(name, title):
    return window(["firefox", f"file://{H}lab/pages/{name}.html"], title)


def test_form():
    proc, w = page("form", "Event registration")
    name_box = center(w, "entry", after="Full name")
    el = at(w, name_box)
    assert el["role"] == "field" and el.get("title") in (None, "Full name"), el
    submit = center(w, "button", "Submit registration")
    el = at(w, submit)
    assert el == {"role": "button", "title": "Submit registration"}, el
    el = at(w, center(w, "check box"))
    assert el["role"] == "checkbox", el
    x, y = center(w, "label", "Send me the newsletter")
    el = at(w, (x - 200, y))  # on the label's words
    assert el["role"] == "checkbox", el
    click(w, center(w, "entry", after="Email"))
    el = ask("focus", w)["el"]
    assert el and el["role"] == "field", el
    print("median focus ms:", median_ms("focus", w), file=log)
    print("median at ms:", median_ms("at", w, x=name_box[0], y=name_box[1]), file=log)
    click(w, center(w, "combo box", "Search with Google or enter address"))
    el = ask("focus", w)["el"]
    assert el and el["role"] == "searchfield", el
    # 7: a bad pid is null and the helper lives on
    assert ask("at", {"pid": 999999, "title": "x"}, x=1, y=1)["el"] is None
    assert ask("text", {"pid": 999999, "title": "x"})["text"] is None
    # The open address bar list covers the top fields, so ask further down.
    assert at(w, submit)["role"] == "button"
    close(proc)


def test_shop():
    proc, w = page("shop", "Mug Shop")
    el = at(w, center(w, "button", "Only necessary"))
    assert el == {"role": "button", "title": "Only necessary"}, el
    close(proc)


def test_article():
    proc, w = page("article", "Halley")
    answer = ask("text", w)
    text = answer["text"]
    assert "Marta Quill" in text and "\ufffc" not in text, (answer["before"], answer["after"], text[:500])
    lines = text.split("\n")
    assert len(lines) == len(set(lines)) and "" not in lines, "repeated line"
    short = ask("text", w, max=3000)
    assert len(short["text"]) <= 3000 and short["after"] > 0 and short["before"] == 0, (short["before"], short["after"])
    monitor = hypr("monitors")[0]
    click(w, (20, monitor["height"] // 2))
    sp.run(["hyprctl", "dispatch", 'hl.dsp.send_shortcut({ mods = "", key = "End" })'], stdout=sp.DEVNULL)
    time.sleep(1.5)
    end = ask("text", w, max=3000)
    print("article at the end: before/after", end["before"], end["after"], file=log)
    assert end["before"] > 3000, (end["before"], end["after"], end["text"][:200])
    close(proc)


def test_wikipedia():
    proc, w = window(["firefox", "https://en.wikipedia.org/wiki/Malta"], "Malta")
    time.sleep(5)
    start = time.monotonic()
    answer = ask("text", w)
    took = time.monotonic() - start
    text = answer["text"]
    print(f"wikipedia text: {took:.2f} s, {len(text)} chars, after {answer['after']}", file=log)
    print(text[:700], file=log)
    assert took < 1.5 and len(text) > 20000 and "Mediterranean" in text, (took, len(text))
    close(proc)


def files(command, title):
    os.makedirs(os.path.expanduser("~") + "/d", exist_ok=True)
    open(os.path.expanduser("~") + "/d/report.txt", "w").close()
    return window(command + [os.path.expanduser("~") + "/d"], title)


def test_nemo():
    # Icon view gives its icons no position at all, so it cannot be hit; note it and test list view.
    proc, w = files(["nemo"], "d")
    seen = [at(w, (x, y)) for x in range(200, 320, 30) for y in range(90, 190, 30)]
    print("nemo icon view can hit report.txt:", any(e and "report.txt" in e.get("title", "") for e in seen), file=log)
    close(proc)
    sp.run(["gsettings", "set", "org.nemo.preferences", "default-folder-viewer", "list-view"], check=True)
    proc, w = files(["nemo"], "d")
    el = at(w, center(w, "table cell", "report.txt"))
    assert el["role"] in ("listitem", "cell") and "report.txt" in el.get("title", ""), el
    assert "report.txt" in ask("text", w)["text"]
    close(proc)


def test_dolphin():
    # Qt only publishes its tree when told that someone is listening.
    os.environ["QT_LINUX_ACCESSIBILITY_ALWAYS_ON"] = "1"
    proc, w = files(["dolphin"], "Dolphin")
    el = at(w, center(w, "list item", "report.txt"))
    assert el and el["role"] in ("listitem", "cell") and "report.txt" in el.get("title", ""), el
    close(proc)


try:
    assert json.loads(helper.stdout.readline()) == {"ready": True}
    failures = []
    for test in (test_form, test_shop, test_article, test_wikipedia, test_nemo, test_dolphin):
        try:
            test()
            print("passed", test.__name__, file=log)
        except Exception:
            failures.append(test.__name__)
            print(test.__name__, traceback.format_exc(), file=log)
            sp.run("pkill firefox; pkill nemo; pkill dolphin", shell=True)
            time.sleep(2)
    helper.stdin.close()
    assert helper.wait(5) == 0 and not helper.stdout.read()
    none = sp.run(["/usr/bin/python3", H + "gui/access.py"], input="", capture_output=True, text=True, timeout=10,
                  env={**os.environ, "DBUS_SESSION_BUS_ADDRESS": "unix:path=/nonexistent"})
    assert (none.returncode, none.stdout) == (0, '{"ready": false}\n'), (none.returncode, none.stdout, none.stderr)
    assert not failures, failures
    print("ok", file=log)
except Exception:
    traceback.print_exc(file=log)
