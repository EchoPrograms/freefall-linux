"""Event hooks: wait for agents, messages, screen text, windows, files or time, then hand the bar an event to act on."""

import asyncio
import glob
import html
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
from contextlib import suppress
from datetime import datetime, timedelta
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compositor
import lockscreen
import textmark

STATES = ("done", "failed", "ended")
ENDS = ("done", "failed", "stopped")
LIMIT = 20
GAP = 60  # Seconds a repeating hook rests, so that what it does cannot set it off again at once.
PUBLIC = ("id", "name", "when", "do", "repeat", "until", "to", "fired")
MONITOR = ["busctl", "--user", "--json=short", "--match",
           "type='method_call',interface='org.freedesktop.Notifications',member='Notify'", "monitor"]
NO_MESSAGES = "Message notifications cannot be watched here. Watch the screen or a window title instead"
HOW = ('Write triggers like: agent "NAME" done, message from "Sam" in "Signal", screen shows "text", '
       'window "title" opens, file "/path" changes, in 10m or at 18:30, joined with and/or')
TOKEN = re.compile(r"""\s*(?:"((?:\\.|[^"\\])*)"|'((?:\\.|[^'\\])*)'|([(),])|([^\s(),"'][^\s(),]*))""", re.S)


def clock():
    return time.time()


def capture(output):
    data = subprocess.run(["grim", "-o", output, "-t", "ppm", "-"], capture_output=True, timeout=3, check=True).stdout
    return Image.open(io.BytesIO(data)).convert("RGB")


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")[:32].strip("-")


def duration(text):
    m = re.fullmatch(r"\s*(\d{1,9}(?:\.\d+)?)\s*([smhd])\s*", str(text).lower())
    if not m or not float(m[1]):
        raise ValueError(f"Write a time like 90s, 10m, 2h or 1d, not {str(text)[:40]}")
    return float(m[1]) * dict(s=1, m=60, h=3600, d=86400)[m[2]]


def tokens(text):
    """(text, quoted) pairs."""
    out, at = [], 0
    text = text.rstrip()
    while at < len(text):
        m = TOKEN.match(text, at)
        if not m:
            raise ValueError(f"A quote is not closed. {HOW}")
        quoted = m[1] if m[1] is not None else m[2]
        if quoted is not None:
            out.append((re.sub(r"""\\(["'\\])""", r"\1", quoted), True))
        else:
            out.append((m[3] or m[4], False))
        at = m.end()
    return out


def trigger(part):
    """The triggers one clause stands for: several only for a list of agent names."""
    words = [None if quoted else text.lower() for text, quoted in part]  # Keywords are never quoted.
    first, rest, n = words[0], part[1:], len(part)
    quoted = [q for _, q in part]
    if first in ("agent", "agents", "command") and n > 2 and words[-1] in STATES:
        state, middle = words[-1], part[1:-1]
        if first == "agents" and len(middle) == 1 and words[1] == "all":
            return [dict(kind="agents", state=state)]
        names = [[]]
        for token in middle:
            if token == (",", False):
                names.append([])
            else:
                names[-1].append(token)
        if first != "agents" and len(names) > 1:
            raise ValueError(f"Use agents for several names. {HOW}")
        if all(name and (len(name) == 1 or not any(q for _, q in name)) for name in names):
            joined = [" ".join(t for t, _ in name).strip() for name in names]
            if all(joined):
                return [dict(kind="agent", name=name, state=state) for name in joined]
    elif first == "message":
        spec, i = {"from": None, "in": None}, 1
        while i + 1 < n and words[i] in spec and quoted[i + 1] and part[i + 1][0].strip() and spec[words[i]] is None:
            spec[words[i]] = part[i + 1][0].strip()
            i += 2
        if i == n and any(spec.values()):
            return [dict(kind="message", **spec)]
    elif first == "screen":
        if words[1:] == ["changes"]:
            return [dict(kind="screen", op="changes", text="")]
        if n == 3 and words[1] in ("shows", "loses") and quoted[2]:
            if not re.search(r"[^\W_]", rest[1][0]):
                raise ValueError(f"The screen text needs a letter or a digit. {HOW}")
            return [dict(kind="screen", op=words[1], text=rest[1][0])]
    elif first == "window":
        if n == 3 and quoted[1] and rest[0][0].strip() and words[2] in ("opens", "closes"):
            return [dict(kind="window", title=rest[0][0], op=words[2])]
    elif first == "file":
        if n == 3 and quoted[1] and words[2] == "changes":
            path = os.path.expanduser(rest[0][0])
            if not os.path.isabs(path) or "\0" in path:
                raise ValueError(f"A file needs a full path, starting with / or ~. {HOW}")
            return [dict(kind="file", path=path)]
    elif first == "in" and n > 1 and not any(quoted):
        return [dict(kind="in", seconds=duration("".join(words[1:])))]
    elif first == "at" and n == 2 and not quoted[1]:
        if (m := re.fullmatch(r"(\d\d?):(\d\d)", words[1])) and int(m[1]) < 24 and int(m[2]) < 60:
            return [dict(kind="at", time=f"{int(m[1]):02}:{m[2]}")]
    raise ValueError(HOW)


def parse_when(text):
    """An OR of ANDs of triggers."""
    groups, part = [[]], []
    for token in [*tokens(str(text)), ("or", False)]:
        word = None if token[1] else token[0].lower()
        if word in ("(", ")"):
            raise ValueError(f"Parentheses are not understood, and binds tighter than or. {HOW}")
        if word not in ("and", "or"):
            part.append(token)
            continue
        if not part:
            raise ValueError(HOW)
        groups[-1] += trigger(part)
        part = []
        if word == "or":
            groups.append([])
    return groups[:-1]  # The closing "or" opened an empty one.


def says(text, phrase):
    """Whether the words of the phrase stand in the text, whatever is between them."""
    words = re.findall(r"[^\W_]+", phrase.casefold())
    pattern = r"(?<![^\W_])" + r"[\W_]*".join(map(re.escape, words)) + r"(?![^\W_])"
    return bool(words) and re.search(pattern, text.casefold()) is not None


def sent_by(name, summary, body):
    name = rf"(?<!\w){re.escape(name.casefold())}(?!\w)"
    # "Sam: hi" in the body is how a group chat names the sender.
    return bool(re.search(name, summary.casefold()) or re.match(name + r"[^:\n]{0,40}:", body.casefold()))


def markup(text):
    return html.unescape(re.sub(r"</?[a-zA-Z][^>]*>", "", str(text))).strip()


def fingerprint(path):
    out = {}
    for found in glob.glob(path, recursive=True):
        with suppress(OSError):
            stat = os.stat(found)
            out[found] = [stat.st_mtime_ns, stat.st_size]
    return out


def thumb(img, mask):
    return [i.resize((160, 90), Image.BOX) for i in (img.convert("L"), mask)]


def differs(a, b):
    """More than 1% of the cells, leaving out those Freefall covered in either picture."""
    diff = ImageChops.difference(a[0], b[0]).point(lambda v: 255 if v > 16 else 0)
    diff.paste(0, mask=ImageChops.lighter(a[1], b[1]).point(lambda v: 255 if v else 0))
    return diff.histogram()[255] > 160 * 90 // 100


def crop(img, area):
    if not area:
        return img
    x, y, w, h = area
    left, top = min(round(x * img.width), img.width - 1), min(round(y * img.height), img.height - 1)
    return img.crop((left, top, max(left + 1, round((x + w) * img.width)), max(top + 1, round((y + h) * img.height))))


async def look(output):
    """The screen with Freefall's own surfaces painted over, and where that was. None while locked."""
    if await asyncio.to_thread(lockscreen.locked):
        return None
    img = await asyncio.to_thread(capture, output)
    levels = (await compositor.query("layers")).get(output, {}).get("levels", {}).values()
    surfaces = [s for level in levels for s in level if str(s.get("namespace")).startswith("freefall-")]
    mask = Image.new("L", img.size, 0)
    if surfaces:
        m = next(m for m in await compositor.query("monitors") if m["name"] == output)
        for s in surfaces:
            x, y = (s["x"] - m["x"]) * m["scale"], (s["y"] - m["y"]) * m["scale"]
            w, h = s["w"] * m["scale"], s["h"] * m["scale"]
            # The ink overlay always covers everything, and is see-through.
            if s["namespace"] != "freefall-guide" and w >= img.width - 1 and h >= img.height - 1:
                continue
            # shortcut: text under the bar counts as gone, remember what was there if "loses" fires falsely.
            box = [round(x), round(y), round(x + w) - 1, round(y + h) - 1]
            if box[2] >= box[0] and box[3] >= box[1]:
                ImageDraw.Draw(img).rectangle(box, fill=(0, 0, 0))
                ImageDraw.Draw(mask).rectangle(box, fill=255)
    return img, mask


async def visible(img, phrase):
    return says(textmark.Page(await textmark.read(img)).text(), phrase)


def next_at(text):
    hour, minute = map(int, text.split(":"))
    now = datetime.fromtimestamp(clock())
    due = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return (due if due > now else due + timedelta(days=1)).timestamp()


def arm(t):
    if t["kind"] == "in":
        t["due"] = clock() + t["seconds"]
    elif t["kind"] == "at":
        t["due"] = next_at(t["time"])


def triggers(hook, *kinds):
    return [t for group in hook["groups"] for t in group if not kinds or t["kind"] in kinds]


def public(hook):
    return {k: hook[k] for k in PUBLIC}


class Hooks:
    def __init__(self, dir, fire, changed, find, working):
        self.dir = Path(dir)
        self.dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.file = self.dir / "hooks.json"
        self.fire, self.changed, self.find, self.working = fire, changed, find, working
        self.hooks, self.recent, self.warned = {}, {}, set()
        self.listener, self.slow, self.dirty = None, 0, False
        self.load()

    # Persistence

    def load(self):
        try:
            data = json.loads(self.file.read_text())
            self.hooks = {h["id"]: h for h in data["hooks"]}
            # Command numbers start again with the process: a later job-1 is not the one that was meant.
            for h in self.hooks.values():
                for t in triggers(h, "agent"):
                    if t["job"] and not t.get("gone") and not self.item(t["id"]):
                        self.gone(h, t)
        except FileNotFoundError:
            return
        except (ValueError, KeyError, TypeError):
            self.hooks = {}
            self.file.replace(self.file.with_suffix(".broken"))  # Keep it for a person to look at.
            return
        if self.dirty:
            self.save()

    def save(self):
        self.dirty = False
        # Keys with an underscore are what was last seen, and a new start looks afresh.
        hooks = [{**h, "groups": [[{k: v for k, v in t.items() if not k.startswith("_")} for t in g]
                                  for g in h["groups"]]} for h in self.hooks.values()]
        tmp = self.file.with_suffix(".tmp")
        with open(tmp, "w", opener=lambda p, f: os.open(p, f, 0o600)) as f:
            f.write(json.dumps(dict(hooks=hooks)))
            f.flush()
            os.fsync(f.fileno())
        tmp.replace(self.file)

    def warn(self, kind, exc):
        # Only the type: a message text must not reach the log.
        if (key := f"{kind}: {type(exc).__name__}") not in self.warned:
            self.warned.add(key)
            print(f"hooks: {key}", file=sys.stderr)

    # Requests

    def public(self):
        return [public(h) for h in self.hooks.values()]

    def room(self, id):
        if id not in self.hooks and len(self.hooks) >= LIMIT:
            raise ValueError(f"There are already {LIMIT} hooks. Stop one first")

    async def add(self, m):
        texts = {}
        for key, limit in (("name", 60), ("when", 2000), ("do", 4000), ("request", 4000)):
            value = m.get(key) or ""
            if not isinstance(value, str) or len(value) > limit:
                raise ValueError(f"The {key} must be text of at most {limit} characters")
            texts[key] = value.strip()
        name = texts["name"] = " ".join(texts["name"].split())
        if missing := [k for k in ("name", "when", "do") if not texts[k]]:
            raise ValueError(f"The hook needs a {missing[0]}")
        repeat, to, until = m.get("repeat"), m.get("to") or [], m.get("until") or None
        if repeat not in (None, True, False):
            raise ValueError("repeat must be true or false")
        if not isinstance(to, list) or not all(isinstance(x, str) for x in to):
            raise ValueError("to must be a list of names")
        id = slug(name) or name.casefold()
        self.room(id)
        groups = self.resolve(parse_when(texts["when"]), bool(repeat))
        hook = dict(id=id, name=name, when=texts["when"], do=texts["do"], repeat=bool(repeat),
                    until=clock() + duration(until) if until else None, to=list(to), fired=0,
                    request=texts["request"], screen=None, hold=0, groups=groups)
        if triggers(hook, "message") and (os.environ.get("FREEFALL_WINDOWS") == "1" or not shutil.which(MONITOR[0])):
            raise ValueError(NO_MESSAGES)
        if triggers(hook, "window"):
            try:
                clients = await compositor.query("clients")
            except Exception:
                raise ValueError("The windows cannot be listed") from None
            for t in triggers(hook, "window"):
                self.window(t, clients)
                if t["op"] == "closes" and not t["_seen"]:
                    raise ValueError(f'There is no window "{t["title"]}" now')
        for t in triggers(hook, "file"):
            t["base"] = t["_last"] = await asyncio.to_thread(fingerprint, t["path"])
        if triggers(hook, "screen"):
            await self.first_look(hook, m.get("screen"))
        self.room(id)  # Others may have been added while the screen was read.
        self.hooks[id] = hook
        self.save()
        self.changed()
        return public(hook)

    def resolve(self, groups, repeat):
        """Agent names become the ids they stand for now."""
        out = []
        for group in groups:
            found = []
            for t in group:
                if t["kind"] == "agents":
                    items = self.working()
                    if not items:
                        raise ValueError("No agent is working")
                    found += [self.watch(item, t["state"], repeat) for item in items]
                elif t["kind"] == "agent":
                    found.append(self.watch(self.find(t["name"]), t["state"], repeat))
                else:
                    arm(t)
                    found.append(dict(t, hit=None))
            out.append(found)
        return out

    def watch(self, item, state, repeat):
        job = "command" in item
        over = item["state"] in ENDS
        t = dict(kind="agent", id=item["id"], name=item["id"] if job else item.get("name") or item["id"],
                 job=job, state=state, ended=item.get("ended"), over=over, hit=None)
        if over and not repeat and state in (item["state"], "ended"):
            t["hit"] = self.ending(t, item)
        return t

    async def first_look(self, hook, screen):
        """Done while adding, so that the user hears what does not work."""
        output = screen.get("output") if isinstance(screen, dict) else None
        if not isinstance(output, str) or not output:
            raise ValueError("Say which screen to watch")
        area = screen.get("area")
        if area is not None:
            if not (isinstance(area, list) and len(area) == 4 and all(type(n) in (int, float) for n in area)
                    and 0 <= area[0] < 1 and 0 <= area[1] < 1 and 0 < area[2] <= 1 and 0 < area[3] <= 1):
                raise ValueError("The screen area must be four fractions: x, y, width, height")
        hook["screen"] = dict(output=output, area=area)
        try:
            shot = await look(output)
            if not shot:
                raise RuntimeError("locked")
        except Exception:
            raise ValueError("The screen cannot be captured") from None
        img, mask = (crop(i, area) for i in shot)
        for t in triggers(hook, "screen"):
            if t["op"] == "changes":
                t["_base"] = thumb(img, mask)
                continue
            try:
                there = await visible(img, t["text"])
            except Exception:
                raise ValueError("The screen cannot be read") from None
            if t["op"] == "shows" and there:
                raise ValueError(f'The screen shows "{t["text"]}" already')
            if t["op"] == "loses" and not there:
                raise ValueError(f'The screen does not show "{t["text"]}" now')
            t.update(_there=there, _small=img.convert("L").reduce(4).tobytes())

    def stop(self, name):
        want = slug(name) or str(name).casefold()
        if str(name).casefold() == "all":
            found = list(self.hooks)
        elif want in self.hooks:
            found = [want]
        else:
            found = [i for i, h in self.hooks.items() if want and (want in i or want in slug(h["name"]))]
            if len(found) > 1:
                raise ValueError(f"Several hooks match {name}: {', '.join(found)}")
        if not found:
            raise ValueError(f"There is no hook {name}. Hooks: {', '.join(self.hooks) or 'none'}")
        names = [self.hooks.pop(i)["name"] for i in found]
        self.save()
        self.changed()
        return names

    # Watching

    async def run(self):
        try:
            while True:
                try:
                    await self.tick()
                except Exception as exc:  # A full disk, say.
                    self.warn("loop", exc)
                await asyncio.sleep(1)
        finally:
            await self.deafen()

    async def tick(self):
        now = clock()
        expired = [i for i, h in self.hooks.items() if h["until"] and now >= h["until"]]
        for i in expired:
            del self.hooks[i]
        if expired:
            self.save()
            self.changed()
        if any(triggers(h, "message") for h in self.hooks.values()):
            if not self.listener and shutil.which(MONITOR[0]):
                self.listener = asyncio.create_task(self.listen())
        else:
            await self.deafen()
        self.agents()
        for h in self.hooks.values():
            for t in triggers(h, "in", "at"):
                if not t["hit"] and now >= t["due"]:
                    t["hit"] = f"The time {t['time']} has come" if t["kind"] == "at" else "The waiting time is over"
                    self.dirty = True
        if now >= self.slow:
            self.slow = now + 2
            for kind, watch in (("windows", self.windows), ("files", self.files), ("screen", self.screens)):
                try:
                    await watch()
                except Exception as exc:
                    self.warn(kind, exc)
        self.check()
        if self.dirty:
            self.save()

    def check(self):
        for h in list(self.hooks.values()):
            if self.hooks.get(h["id"]) is not h or clock() < h["hold"]:
                continue
            group = next((g for g in h["groups"] if all(t["hit"] for t in g)), None)
            if group is None:
                continue
            why = [t["hit"] for t in group]
            message = any(t["kind"] == "message" for t in group)
            h["fired"] += 1
            if h["repeat"]:
                h["hold"] = clock() + GAP
                for t in triggers(h):
                    t["hit"] = None
                    t.pop("msgs", None)
                    arm(t)
                    for key in ("_there", "_small", "_base", "_miss", "_next"):
                        t.pop(key, None)
            else:
                del self.hooks[h["id"]]
            self.save()
            try:
                self.fire(dict(public(h), request=h["request"], messages=message), why)
                self.changed()
            except Exception as exc:
                self.warn("fire", exc)

    # Agents and commands

    def item(self, id):
        """The agent or job with exactly this id: find also takes part of a name."""
        try:
            item = self.find(id)
        except ValueError:
            return None
        return item if item["id"] == id else None

    def gone(self, h, t):
        t["gone"] = self.dirty = True
        # Dismissing one that had ended already is not news.
        if not t["over"] and t["state"] == "ended":
            t["hit"] = self.ending(t, dict(state="stopped"))

    def ending(self, t, item):
        state = item["state"]
        what = f"The {'command' if t['job'] else 'agent'} {t['name']} "
        what += {"done": "is done", "failed": "failed", "stopped": "was stopped"}[state]
        if state != "stopped":
            if t["job"] and (output := str(item.get("output") or "")[-500:].strip()):
                what += f'. Its output ends: "{output}"'
            elif not t["job"] and (result := str(item.get("result") or "")[:1500].strip()):
                what += f'. Its last message: "{result}"'
        return what

    def agents(self):
        for h in list(self.hooks.values()):
            for t in triggers(h, "agent"):
                if t.get("gone"):
                    continue
                try:
                    item = self.item(t["id"])
                    if not item:
                        self.gone(h, t)
                        continue
                    over = item["state"] in ENDS
                    if over != t["over"]:
                        t["over"], self.dirty = over, True
                    if over and item.get("ended") and item["ended"] != t["ended"]:
                        t["ended"], self.dirty = item["ended"], True
                        if t["state"] in (item["state"], "ended"):
                            t["hit"] = self.ending(t, item)
                except Exception as exc:
                    self.warn("agents", exc)

    # Messages

    async def listen(self):
        while True:
            proc = None
            try:
                # Pictures in a notification make very long lines.
                proc = await asyncio.create_subprocess_exec(
                    *MONITOR, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL, limit=1 << 24)
                while line := await proc.stdout.readline():
                    try:
                        app, _, _, summary, body, _, hints, _ = json.loads(line)["payload"]["data"]
                        entry = str((hints.get("desktop-entry") or {}).get("data") or "")
                        self.notified(str(app), entry, markup(summary), markup(body))
                    except Exception as exc:
                        self.warn("messages", exc)
            except Exception as exc:
                self.warn("messages", exc)
            finally:
                if proc:
                    with suppress(ProcessLookupError):
                        proc.kill()
                    await proc.wait()
            await asyncio.sleep(5)

    async def deafen(self):
        if self.listener:
            task, self.listener = self.listener, None
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)  # Still lets a cancel of run() through.

    def notified(self, app, entry, summary, body):
        if app.casefold() == "freefall":
            return
        now = clock()
        self.recent = {k: at for k, at in self.recent.items() if now - at < 2}
        if (app, summary, body) in self.recent:
            return
        self.recent[app, summary, body] = now
        places = [p.casefold() for p in (app, entry, body.split("\n")[0])]
        for h in self.hooks.values():
            for t in triggers(h, "message"):
                if t["in"] and not any(t["in"].casefold() in p for p in places):
                    continue
                if t["from"] and not sent_by(t["from"], summary, body):
                    continue
                said = f'{summary or "Someone"} in {app or entry or "an app"} wrote: "{body[:1000]}"'
                t["msgs"] = [*t.get("msgs", []), said][-10:]
                t["hit"] = "\n".join(t["msgs"])
                self.dirty = True

    # Windows, files, screen

    def window(self, t, clients):
        want = t["title"].casefold()
        now = {c["address"] for c in clients
               if want in str(c.get("title", "")).casefold() or want in str(c.get("class", "")).casefold()}
        before, t["_seen"] = t.get("_seen"), now
        if before is None:
            return
        if t["op"] == "opens" and now - before:
            t["hit"] = f'A window "{t["title"]}" opened'
        elif t["op"] == "closes" and before and not now:
            t["hit"] = f'The window "{t["title"]}" closed'
        else:
            return
        self.dirty = True

    async def windows(self):
        if not any(triggers(h, "window") for h in self.hooks.values()):
            return
        clients = await compositor.query("clients")
        for h in list(self.hooks.values()):
            for t in triggers(h, "window"):
                self.window(t, clients)

    async def files(self):
        for h in list(self.hooks.values()):
            for t in triggers(h, "file"):
                found = await asyncio.to_thread(fingerprint, t["path"])
                # A download that still grows is not finished: it must look the same twice.
                if found != t["base"] and found == t.get("_last"):
                    paths = sorted(p for p in {*found, *t["base"]} if found.get(p) != t["base"].get(p))
                    t["hit"] = "Changed: " + ", ".join(paths[:5])
                    t["base"], self.dirty = found, True
                t["_last"] = found

    async def screens(self):
        shots = {}
        for h in list(self.hooks.values()):
            wanted = [t for t in triggers(h, "screen") if not t["hit"]]
            if not wanted or clock() < h["hold"] or self.hooks.get(h["id"]) is not h:
                continue
            output, area = h["screen"]["output"], h["screen"]["area"]
            if output not in shots:
                try:
                    shots[output] = await look(output)
                except (OSError, subprocess.SubprocessError):
                    shots[output] = None  # An unplugged monitor comes back.
                except Exception as exc:
                    self.warn("screen", exc)
                    shots[output] = None
            if not shots[output]:
                continue
            img, mask = (crop(i, area) for i in shots[output])
            for t in wanted:
                try:
                    await self.screen(t, img, mask)
                except Exception as exc:
                    self.warn("screen", exc)

    async def screen(self, t, img, mask):
        if t["op"] == "changes":
            now = thumb(img, mask)
            if "_base" not in t:
                t["_base"] = now
            elif differs(t["_base"], now):
                t["hit"], self.dirty = "The screen changed", True
            return
        small = img.convert("L").reduce(4).tobytes()
        # Reading takes a CPU for a while, so a video must not make it read all the time.
        if clock() < t.get("_next", 0) or small == t.get("_small") and not t.get("_miss"):
            return
        start = time.monotonic()
        there = await visible(img, t["text"])
        t["_next"] = clock() + max(2, 5 * (time.monotonic() - start))
        t["_small"] = small
        before = t.get("_there")
        if t["op"] == "shows":
            t["_there"] = there
            if before is False and there:
                t["hit"], self.dirty = f'The screen shows "{t["text"]}"', True
        elif there or before is None:
            t["_there"], t["_miss"] = there, 0
        elif before:
            # Recognition misses a word now and then, so it must be gone twice.
            t["_miss"] = t.get("_miss", 0) + 1
            if t["_miss"] > 1:
                t["_there"], t["_miss"] = False, 0
                t["hit"], self.dirty = f'The screen no longer shows "{t["text"]}"', True
