"""The phone as a second microphone, speaker and screen of the bar. ../phone/PROTOCOL.md says what goes over the wire.

phone.py, a process of its own, checks who connects and hands the frames over a unix socket. While a phone is there, the
sound that the bar records and plays goes through pipes to it instead of PipeWire, and its marks are shown there.
"""

import fcntl
import io
import json
import mimetypes
import os
import re
import socket
import subprocess as sp
import tempfile
import threading
import time
from contextlib import suppress
from difflib import SequenceMatcher
from pathlib import Path
from queue import Empty, Full, Queue

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib

import compositor
import laptop_screen
import memory
import notepad
from details import PLANS, remaining
from lockscreen import locked
from name import NAME
from panel import BUSY, OPEN, question, tasks, words

MOST = 32 << 20  # Bytes in one frame.
TICK = 0.1
WIDE = 1600  # Pixels of the picture of the marks.
GRACE = 60  # Seconds after which a phone that is gone does not come back.
PACE = 300_000  # Bytes a second for a drawing while it grows: the phone may be on mobile data.
AHEAD = 0.8  # Seconds of speech that the phone gets before they are due.
PICTURES, KEPT = 4, 50  # Of one message, and on the disk.
RATE = 24000
WAITING, STARTED = 20, 200  # Requests for later: waiting at most, and ids remembered.


# The buttons of the control pad. As in abilities.py, which needs the bundled Python and the bar has the system's.
PAD = {
    "volume up": ["wpctl", "set-volume", "-l", "1", "@DEFAULT_AUDIO_SINK@", "5%+"],
    "volume down": ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "5%-"],
    "mute": ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"],
    "play pause": ["playerctl", "play-pause"],
    "next track": ["playerctl", "next"],
    "previous track": ["playerctl", "previous"],
    "previous workspace": ["@workspace", "e-1"],
    "next workspace": ["@workspace", "e+1"],
    "next window": ["@cycle"],
    "fullscreen": ["@fullscreen"],
    "brightness up": None,
    "brightness down": None,
}
TEXT = {".md": "markdown", ".markdown": "markdown", ".html": "html", ".htm": "html"}
PAGE = """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'">
<style>:root{color-scheme:light dark}body{font:16px/1.5 sans-serif;margin:16px;overflow-wrap:break-word}pre,code{font:14px/1.45 monospace}
pre{overflow-x:auto;padding:10px;border:1px solid #8886;border-radius:4px}table{border-collapse:collapse;display:block;overflow-x:auto}
td,th{border:1px solid #8886;padding:4px 8px}img{max-width:100%}blockquote{margin-left:0;padding-left:12px;border-left:3px solid #8886}</style>
"""


def frame(kind, data):
    return (len(data) + 1).to_bytes(4, "big") + kind + data


def packed(header, data):
    head = json.dumps(header).encode()
    return frame(b"B", len(head).to_bytes(2, "big") + head + data)


def viewable(path, name):
    """A file as the phone's viewer takes it: header and bytes."""
    data = path.read_bytes()
    if not Path(name).suffix:
        name += path.suffix
    kind = TEXT.get(Path(name).suffix.lower())
    mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
    if kind == "markdown":
        import markdown

        with suppress(UnicodeDecodeError):
            body = markdown.markdown(data.decode(), extensions=["fenced_code", "tables", "sane_lists"])
            return dict(kind="file", mime="text/html", name=name), (PAGE + body).encode()
    if kind == "html":
        mime = "text/html"
    elif not (mime.startswith("image/") or mime == "application/pdf"):
        with suppress(UnicodeDecodeError):
            text = data.decode()
            if "\0" not in text:
                mime = "text/plain"
    return dict(kind="file", mime=mime, name=name), data


def state_folder():
    """What outlives a reboot, unlike the bar's own folder in XDG_RUNTIME_DIR."""
    return Path(os.environ.get("FREEFALL_STATE") or Path.home() / ".local/state/freefall")


def picture(data):
    """A picture from the phone, kept as a JPEG of our own without its metadata. None if it is not one."""
    from PIL import Image, ImageOps

    try:
        size = int.from_bytes(data[:2], "big")
        if size > min(4096, len(data) - 2) or json.loads(data[2 : 2 + size]).get("kind") != "picture":
            return None
        with Image.open(io.BytesIO(data[2 + size :]), formats=("JPEG", "PNG", "WEBP")) as image:
            if image.width * image.height > 40_000_000:
                return None
            image = ImageOps.exif_transpose(image).convert("RGB")
        image.thumbnail((2048, 2048))
        image.info.clear()
        folder = state_folder() / "pictures"
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = folder / f"phone-{time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns() % 10**9:09}.jpg"
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as out:
            image.save(out, "JPEG", quality=90)
        for old in sorted(folder.glob("phone-????????-??????-?????????.jpg"))[:-KEPT]:
            old.unlink(missing_ok=True)
        return path
    except Exception:  # Whatever a decoder makes of bytes from outside.
        return None


def keep_note(name, was, text):
    """A note as it was changed on the phone. Nothing that either side wrote is lost. Returns the name and text written, or None."""
    saved = notepad.notes()
    now = saved.get(notepad.find(name))
    if now == text:
        return None
    if now == was:
        return notepad.change(name, "delete" if text is None else "write", text or "")
    if text is None:  # Deleted there, changed here: the change stays.
        return None
    if now is None:
        return notepad.change(name, "write", text)
    number = 1
    while True:
        end = " phone" if number == 1 else f" phone {number}"
        copy = name[: 40 - len(end)].rstrip() + end
        there = saved.get(notepad.find(copy))
        if there is None:
            return notepad.change(copy, "write", text)
        if there == text:  # Sent again.
            return None
        number += 1


def keep_memory(was, text):
    """A memory as it was changed on the phone, found by its text."""
    was, text = (None if t is None else " ".join(t.split()) for t in (was, text))
    numbers = {" ".join(v.split()): n for n, v in memory.kept().items()}
    if text is not None and text in numbers:
        if was != text and was in numbers:
            memory.change(numbers[was])
    elif was in numbers:
        memory.change(numbers[was], text)
    elif text is not None:
        memory.change(None, text)


def keep_change(r):
    """Applies a "keep". Returns why not, "" when it is in, and the note that was written, if any."""
    was, text = r.get("was"), r.get("text")
    is_memory = r.get("memory") is True
    if not all(t is None or isinstance(t, str) for t in (was, text)) or not (is_memory or isinstance(r.get("note"), str)):
        return "That change could not be read.", None
    try:
        if is_memory:
            keep_memory(was, text)
            return "", None
        was, text = (None if t is None else t.replace("\r\n", "\n").replace("\r", "\n") for t in (was, text))  # As read back.
        return "", keep_note(r["note"], was, text)
    except (OSError, ValueError) as exc:
        why = str(exc)
        return why[:1].upper() + why[1:] + ".", None


def kept():
    """All notes, the last one changed first, and all memories."""
    return dict(notes=[dict(name=name, text=text) for name, text in reversed(notepad.notes().items())],
                memories=list(memory.kept().values()))


def started_ids():
    """Of the requests for later that were started. A damaged file raises: better none than one twice."""
    try:
        ids = json.loads((state_folder() / "later.json").read_text())
    except FileNotFoundError:
        return []
    if not isinstance(ids, list):
        raise ValueError("later.json is damaged")
    return ids


def mark_started(key):
    ids = [*started_ids(), key][-STARTED:]
    folder = state_folder()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=folder)  # 0600
    with os.fdopen(fd, "w") as file:
        json.dump(ids, file)
        file.flush()
        os.fsync(file.fileno())
    os.replace(temp, folder / "later.json")


def sp_run(cmd):
    return sp.run(cmd, capture_output=True, text=True, timeout=3, check=True).stdout


def sounds():
    """The laptop's volume in percent and what it plays. What cannot be told is left out."""
    out = {}
    with suppress(OSError, ValueError, IndexError, sp.SubprocessError):
        words = sp_run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"]).split()  # Volume: 0.40 [MUTED]
        out.update(volume=round(float(words[1]) * 100), muted="[MUTED]" in words)
    with suppress(OSError, ValueError, sp.SubprocessError):
        state, title, artist = sp_run(["playerctl", "metadata", "--format", "{{status}}\t{{title}}\t{{artist}}"]).strip("\n").split("\t")[:3]
        out.update(plays=state == "Playing", playing=" · ".join(filter(None, (title, artist)))[:200])
    return out


def row(key, item, job):
    name, meta, line = words(item, job)
    return dict(id=key, name=name, state=item.get("state", "working"), meta=meta, line=line)


def chat(item=None, job=False):
    """What was said in a task. [] only when there is no such task."""
    if item is None:
        return []
    if job:
        return [dict(who="output", text=str(item.get("output") or "").rstrip()[-3000:])]
    log = item.get("log") or []
    out = [dict(who="user" if e.get("kind") == "user" else "agent", text=str(e.get("text") or "").strip())
           for e in log if e.get("kind") in ("user", "message")]
    if not log or log[0].get("kind") != "user":  # Only the newest entries are kept.
        out.insert(0, dict(who="user", text=str(item.get("request") or item.get("task") or "").strip()))
    out += [dict(who="agent", text=question(r.get("type"), r.get("text"), [str(o.get("label", o) if isinstance(o, dict) else o) for o in r.get("options") or []]))
            for r in item.get("requests") or []]
    result = str(item.get("result") or "").strip()
    if result and item.get("state") not in OPEN and out[-1]["text"] != result[:4000].strip():  # The log cuts there.
        out.append(dict(who="agent", text=result))
    return out


class Remote:
    def __init__(self, bar, path):
        self.bar = bar
        self.link = None  # The connection, while a phone is there.
        self.path = path
        self.server = None
        self.before = None  # What was on the laptop before the phone came.
        self.leaving = None
        self.known = None  # The last answer that the phone got.
        self.over = ""  # The same as it was written on the screen, where it may still be when the phone comes back.
        self.place = path.with_name("on-phone")  # Is there while they talk on the phone, so a restart of the bar knows.
        self.here = not self.place.exists()  # They talked or typed at the laptop last, or not at all yet.
        self.speech_speed = 100
        self.tts = True  # Whether the phone speaks.
        self.noting = False  # The phone shows the notepad.
        self.keeping = False  # The phone keeps a copy of notes and memories.
        self.later = []  # Requests from the phone that wait until the bar is idle.
        self.companion = False  # It is a control pad: voice and microphone are at the laptop.
        self.folded = False  # The bar went to the side for that.
        self.sounds = {}

    @property
    def on(self):
        """The phone is the microphone, the speaker and the screen."""
        return self.link is not None and not self.here

    @property
    def blind(self):
        """Locked: a screenshot shows nothing, and keys and clicks would go to the lock screen."""
        return self.on and self.locked

    def listen(self):
        with suppress(FileNotFoundError):
            self.path.unlink()
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        before = os.umask(0o177)
        try:
            self.server.bind(str(self.path))
        finally:
            os.umask(before)
        self.server.listen(1)
        threading.Thread(target=self.accept, daemon=True).start()

    def accept(self):
        while True:
            try:
                link, _ = self.server.accept()
            except OSError:
                return
            GLib.idle_add(self.attach, link)

    def close(self):
        if self.server:
            self.server.close()
            with suppress(OSError):
                self.path.unlink()
        self.detach(self.link)

    # The phone comes and goes. All of this runs on the main loop, except read(), write() and play().

    def attach(self, link):
        self.detach(self.link)
        bar = self.bar
        self.link = link
        self.out = Queue(400)
        self.sent = {}  # Event -> what the phone was told last.
        self.text = ""  # The answer that is being written.
        self.wrote = False  # In this task.
        self.backed = None
        self.drawing = False
        self.drawn, self.painted_at, self.next_paint = None, 0, 0
        self.locked = locked()
        self.screen = laptop_screen.visible()
        self.checked = time.monotonic()
        self.noting = self.companion = self.keeping = False
        self.later, self.kept_at = [], 0
        self.listing, self.opened = False, ""  # What of the tasks the phone looks at.
        self.pictures = []  # Those of the message that comes next. None: one that could not be read.
        self.speech_speed = 100
        self.tts = True
        if self.leaving:
            GLib.source_remove(self.leaving)
            self.leaving = None
            self.move()
        else:
            if not self.here:
                self.before = dict(tts=bar.tts, strokes=list(bar.ink.strokes))
                self.move()
        for work in (self.read, self.write):
            threading.Thread(target=work, args=(link, self.out), daemon=True).start()
        self.sync(link)  # First of all: the phone gives no notice of what follows while they are at the laptop.
        if self.known is not None and bar.history[-1:] != self.known and not bar.ink.written:
            self.tell(ev="text", text=bar.history[-1][1], done=True)  # It came while the phone was away.
            del self.sent["text"]
        GLib.timeout_add(int(TICK * 1000), self.sync, link)

    def move(self):
        """Voice and marks go to the phone."""
        bar = self.bar
        self.here = False
        self.place.touch()
        bar.stop_speech()
        bar.listening = bar.standby = False
        bar.stop_voice()
        bar.accepted, bar.tts = True, self.tts
        self.backed = self.drawn = None
        bar.ink.away = True
        bar.ink.win.queue_draw()
        bar.refresh()

    def to_phone(self):
        if self.link and self.here:
            self.before = dict(tts=self.bar.tts, strokes=list(self.bar.ink.strokes))
            self.move()

    def to_laptop(self):
        """They unmuted or typed at the laptop: voice and marks are there again, and the phone only follows."""
        had = self.on or self.leaving
        if self.leaving:
            GLib.source_remove(self.leaving)
        if had:
            self.bar.stop_speech()
            self.bar.mute()
        self.here = True
        self.place.unlink(missing_ok=True)
        if had:
            self.home()

    def detach(self, link):
        if link is None or link is not self.link:
            return False
        self.link = None
        self.noting = self.companion = self.keeping = False
        self.later = []  # The phone sends them again.
        if self.folded:  # It may only have lost the network.
            GLib.timeout_add_seconds(GRACE, self.unfold)
        with suppress(OSError):
            link.shutdown(socket.SHUT_RDWR)
        with suppress(Full):
            self.out.put_nowait(None)
        bar = self.bar
        self.known = bar.history[-1:]
        if self.here:
            return False
        bar.stop_speech()
        bar.listening = bar.standby = False
        bar.stop_voice()
        bar.tts = False  # Nobody is at the laptop yet, and the phone may only have lost the network.
        bar.refresh()
        self.leaving = GLib.timeout_add_seconds(GRACE, self.home)
        return False

    def home(self):
        self.leaving = None
        bar = self.bar
        bar.tts = self.before["tts"]
        bar.ink.away = False
        # What was put on the phone would cover the laptop when they are back.
        bar.ink.strokes = [s for s in bar.ink.strokes if s in self.before["strokes"]]
        bar.ink.cache = None
        bar.ink.present()
        bar.refresh()
        return False

    def send(self, data, sound=False):
        if not self.link:
            return
        try:
            self.out.put_nowait(data)
        except Full:  # The phone does not keep up. Sound may be lost, anything else may not.
            if not sound:
                self.detach(self.link)

    def tell(self, **event):
        """The same thing is not told twice."""
        if self.sent.get(event["ev"]) != event:
            self.sent[event["ev"]] = event
            self.send(frame(b"J", json.dumps(event).encode()))

    def write(self, link, out):
        try:
            while True:
                try:
                    data = out.get(timeout=15)
                except Empty:
                    data = frame(b"J", b'{"ev":"ping"}')
                if data is None:
                    break
                link.sendall(data)
        except OSError:
            pass
        finally:
            link.close()
            GLib.idle_add(self.detach, link)

    def read(self, link, _):
        with suppress(OSError, ValueError, EOFError), link.makefile("rb") as pipe:
            while head := pipe.read(4):
                size = int.from_bytes(head, "big")
                if len(head) < 4 or not 0 < size <= MOST:
                    break
                data = pipe.read(size)
                if len(data) < size:
                    break
                if data[:1] == b"A":
                    reader = self.bar.reader
                    if self.link is link and reader and reader.stdin:
                        with suppress(OSError, ValueError):  # Muted at this moment.
                            reader.stdin.write(data[1:])
                            reader.stdin.flush()
                elif data[:1] == b"B":  # Decoded here, off the main loop and before what follows it.
                    GLib.idle_add(self.keep, link, picture(data[1:]))
                elif data[:1] == b"J" and isinstance(event := json.loads(data[1:]), dict):
                    GLib.idle_add(self.handle, link, event)
        GLib.idle_add(self.detach, link)

    def keep(self, link, path):
        if link is not self.link:
            return False
        self.pictures.append(path)
        if not path:
            self.error("A picture could not be read, so the message was not sent.")
        for old in self.pictures[:-PICTURES]:
            if old:
                old.unlink(missing_ok=True)
        del self.pictures[:-PICTURES]
        return False

    def take(self, claimed):
        """The pictures of a message. None: not all of them are there, so it must not go."""
        waiting, self.pictures = self.pictures, []
        if claimed in (None, 0):
            return []
        if type(claimed) is not int or not 0 < claimed <= len(waiting):
            self.error("The pictures did not all arrive, so the message was not sent.")
            return None
        taken = waiting[-claimed:]
        return None if None in taken else taken

    def tell_task(self, task, text, pictures):
        if task not in [a.get("id") for a in self.bar.snapshot.get("agents") or []]:
            self.error("That task is not there any more.")
            return
        text = "\n".join([*([text] if text else []), *(f"Picture from the user: {p}" for p in pictures)])
        self.bar.crew.request(dict(op="tell", agent=task, text=text),
                              lambda reply: reply.get("ok") or self.error(reply.get("error") or "That did not work."))

    def handle(self, link, r):
        if link is not self.link:
            return False
        bar, op, on = self.bar, r.get("op"), r.get("on") is True
        if op in ("tasks", "task", "notes"):  # Looking is not using it.
            if op == "tasks":
                self.listing = on
            elif op == "notes":
                self.noting = on
            else:
                self.opened = r["id"] if isinstance(r.get("id"), str) else ""
            self.sent.pop(op, None)  # Asked again: told again.
            return False
        if op == "kept":
            self.keeping, self.kept_at = on, 0
            self.sent.pop("kept", None)
            return False
        if op == "keep":
            error, note = keep_change(r)
            if note:
                bar.pad.edit(*note)  # Only if the box shows this one.
            self.sent.pop("keeps", None)
            self.tell(ev="keeps", id=r["id"] if isinstance(r.get("id"), str) else "", error=error)
            return False
        if op == "later":
            self.queue(r)
            return False
        if op in ("sound", "say", "mic"):
            speed = r.get("speechSpeed")
            if isinstance(speed, int) and speed in range(75, 201, 5):
                self.speech_speed = speed
        if op == "mic" and on and r.get("standby") is True:
            if not self.here:
                bar.rest()
        elif op == "mic" and on:
            self.to_phone()
            if bar.standby:
                bar.wake()
            elif not bar.listening:
                bar.authorize("")
        elif op == "mic":
            if not self.here and bar.listening:
                bar.mute()
        elif op in ("say", "tell") and isinstance(r.get("text"), str):
            text, pictures = r["text"].strip()[:4000], self.take(r.get("pictures"))
            if pictures is None or not (text or pictures):
                pass
            elif op == "tell":
                self.tell_task(r.get("id"), text, pictures)
            else:
                if r.get("stay") is not True:
                    self.to_phone()
                if text:
                    self.heard(text, True)
                if bar.confirmation and not pictures:
                    bar.fresh = True
                    bar.answer_question(dict(text=text))
                else:
                    bar.accepted = True
                    bar.ask(text, pictures=pictures) if pictures else bar.ask(text)
        elif op == "answer" and bar.confirmation and r.get("id") == self.question():
            bar.notice_action(bar.accept if r.get("yes") is True else bar.cancel)
        elif op == "model" and isinstance(r.get("id"), str):
            bar.select_model(r.get("scope"), r["id"])
        elif op == "stop":
            bar.cancel_turn()
        elif op == "override":
            if on and self.locked:
                self.error("The laptop is locked.")
            else:
                bar.set_override(on)
        elif op == "companion":
            self.control(on, r.get("independent") is True)
        elif op == "laptop":
            self.at_laptop(r)
        elif op == "do" and r.get("name") in PAD:
            if self.locked:
                self.error("The laptop is locked.")
            else:
                threading.Thread(target=self.press, args=(r["name"],), daemon=True).start()
        elif op == "screen":
            threading.Thread(target=self.switch, args=("on" if on else "off",), daemon=True).start()
        elif op == "hush":
            bar.stop_speech()
        elif op == "clear":
            bar.clear()
        elif op == "sound":
            self.tts = on
            if not self.here and on != bar.tts:
                bar.speak_toggle()
        bar.active = time.monotonic()
        bar.refresh()
        return False

    def queue(self, r):
        """Requests that were made while the laptop was away."""
        items, stay = r.get("items"), r.get("stay") is True
        for item in items if isinstance(items, list) else [None]:
            key, text = (item.get("id"), item.get("text")) if isinstance(item, dict) else (None, None)
            if not (isinstance(key, str) and 0 < len(key) <= 64 and isinstance(text, str) and text.strip() and len(text) <= 2000):
                self.error("A waiting request could not be read.")
                continue
            try:
                done = key in started_ids()
            except (OSError, ValueError):
                return self.error("The waiting requests could not be checked, so none was started.")
            if done:
                self.acknowledge(key)
            elif len(self.later) < WAITING and key not in [k for k, _, _ in self.later]:
                self.later.append((key, text.strip(), stay))

    def acknowledge(self, key):
        self.sent.pop("later", None)
        self.tell(ev="later", id=key)

    def start_later(self):
        """The next request, once the bar is idle and nobody is speaking."""
        bar = self.bar
        if not self.later or bar.pending or bar.acting or bar.speech or bar.confirmation or bar.dictating or bar.partial or bar.held or bar.judging:
            return
        key, text, stay = self.later.pop(0)
        try:
            mark_started(key)  # First, so that it never runs twice.
        except (OSError, ValueError):
            self.later = []  # Not out of their order.
            return self.error("A waiting request could not be saved, so it was not started.")
        self.locked = locked()
        if not stay or self.locked:  # Locked: only on the phone does "blind" guard the lock screen.
            self.to_phone()
        self.heard(text, True)
        bar.accepted = True
        bar.ask(text)
        self.acknowledge(key)
        bar.active = time.monotonic()
        bar.refresh()

    def switch(self, action):
        """The laptop's own screen. It takes a moment, so not on the main loop."""
        try:
            laptop_screen.change(action)
        except (OSError, ValueError, sp.SubprocessError):
            GLib.idle_add(self.error, "The laptop's screen could not be switched.")
        self.checked = 0  # Look at once.

    def control(self, on, independent=False):
        """The phone becomes a control pad, or is the whole Freefall again."""
        bar, was = self.bar, self.companion
        self.companion = on
        for ev in ("companion", "plans"):
            self.sent.pop(ev, None)
        if not on:
            self.unfold()
            return
        listening = bar.listening
        if independent:
            self.to_phone()
        elif self.on:
            self.to_laptop()
            if listening:  # The laptop's microphone goes on where the phone's was.
                bar.authorize("")
        if not bar.tucked:
            bar.tuck(True)
            self.folded = True
        if not was:
            self.asked_usage = 0
            threading.Thread(target=self.listen_in, args=(self.link,), daemon=True).start()

    def unfold(self):
        if self.folded and not self.companion:
            self.folded = False
            if self.bar.tucked:
                self.bar.tuck(False)
        return False

    def listen_in(self, link):
        while self.companion and self.link is link:
            self.sounds = sounds()
            time.sleep(1)

    def at_laptop(self, r):
        """The laptop's own microphone and voice, which stay there."""
        bar, mic = self.bar, r.get("mic")
        if mic == "on" and bar.standby:
            bar.wake()
        elif mic == "on" and not bar.listening or mic == "off" and bar.listening:
            bar.toggle()
        elif mic == "standby":
            bar.rest()
        if isinstance(r.get("sound"), bool) and self.here and r["sound"] != bar.tts:
            bar.speak_toggle()

    def press(self, name):
        try:
            if PAD[name] is None:
                laptop_screen.brightness(name)
            else:
                sp_run(compositor.argv(PAD[name]))
        except (OSError, ValueError, sp.SubprocessError):
            GLib.idle_add(self.error, f"That did not work: {name}.")
        self.sounds = sounds()

    def notes(self):
        """All of them, the last one changed first. None of their text while the laptop is locked."""
        if self.locked:
            return []
        try:
            return [dict(name=name, text=text) for name, text in reversed(notepad.notes().items())]
        except (OSError, ValueError):
            return [dict(name="Notepad", text="It could not be read.")]

    def notepad(self, on):
        """The assistant opens or closes it there."""
        self.sent.pop("notepad", None)
        self.tell(ev="notepad", on=on)

    # What the bar shows, told to the phone when it changes.

    def question(self):
        return str(self.bar.confirmation)

    def heard(self, text, final):
        if self.link:
            self.sent.pop("heard", None)  # The same words may well be said twice.
            self.tell(ev="heard", text=text, final=final)

    def error(self, text):
        if self.link:
            self.sent.pop("error", None)
            self.tell(ev="error", text=text[:600])

    def ended(self, summary):
        """At the laptop one sees that it is done. From afar it has to be said, unless an answer does."""
        if self.link:
            if summary and not self.wrote and self.bar.ink.written in ("", self.over):
                self.sent.pop("text", None)
                self.tell(ev="text", text=summary, done=True)
            self.wrote = False

    def sync(self, link):
        if link is not self.link:
            return False
        bar, now = self.bar, time.monotonic()
        if now - self.checked > 1:
            self.checked = now
            self.locked = locked()
            self.screen = laptop_screen.visible()
        busy = bool(bar.pending or bar.acting or bar.speech)
        items = tasks(bar.snapshot)
        working = sum(item.get("state") in BUSY for item, _ in items.values())
        screen = {} if self.screen is None else dict(screen=self.screen)
        self.tell(ev="state", here=self.here, status="On the computer" if self.here else bar.status.get_text(), line=bar.line.get_child().get_text() if bar.line.get_visible() else "",
                  model=bar.model.get_label().removesuffix(" ▾"), name=NAME, mic=self.on and bar.listening, standby=self.on and bar.standby, busy=busy, override=bar.override,
                  working=working, tasks=len(items), **screen)
        if self.listing:
            self.tell(ev="tasks", items=[row(key, *item) for key, item in items.items()])
        if self.opened:
            self.tell(ev="task", id=self.opened, chat=chat(*items.get(self.opened, ())))
        if self.companion:
            self.tell(ev="companion", status=bar.status.get_text(), mic=bar.listening, standby=bar.standby, sound=bar.tts, **self.sounds)
            usage = bar.snapshot.get("usage")
            plans = [(name, *remaining(key, usage)) for key, name in PLANS.items()]
            self.tell(ev="plans", items=[dict(name=name, fiveHour=left.get("5h"), week=left.get("week"), text=text) for name, left, text in plans])
            if now - self.asked_usage > 300 or not self.asked_usage:  # The crew reads it anew at most that often.
                self.asked_usage = now
                bar.crew.request({"op": "usage"}, bar.got_usage)
        if self.noting:
            self.tell(ev="notes", items=self.notes())
        if self.keeping and not self.locked and now - self.kept_at >= 1:
            self.kept_at = now
            with suppress(OSError, ValueError):
                self.tell(ev="kept", **kept())
        self.tell(ev="models", **bar.model_options())
        self.tell(ev="usage", fiveHour=bar.left.get("5h"), week=bar.left.get("week"), text=bar.left_text)
        written = bar.ink.written
        if written and written != self.text and written != self.over:
            start = self.text[:80]
            # Only alike: the whole answer has tidier quotes than its pieces.
            if start and SequenceMatcher(None, start, written[: len(start)]).ratio() < 0.7:
                self.tell(ev="text", text=self.text, done=True)
            self.text = written
        if self.text:
            self.wrote = self.wrote or bar.pending
            done = not written or not bar.pending
            self.tell(ev="text", text=self.text, done=done)
            if done:  # It may stay on the screen while the next task runs.
                self.over, self.text = self.text, ""
        elif not written:  # Gone, so the next one is new, even with the same words.
            self.over = ""
            self.sent.pop("text", None)
        asked = self.sent.get("ask")
        if asked and (not bar.confirmation or asked["id"] != self.question()):
            del self.sent["ask"]
            self.sent.pop("asked", None)
            self.tell(ev="asked", id=asked["id"])
        if bar.confirmation:
            self.tell(ev="ask", id=self.question(), text=bar.summary)
        self.stage(now)
        self.start_later()
        return True

    def stage(self, now):
        if self.here:
            self.tell(ev="stage", back=False, ink=False)
            return
        strokes, width = self.bar.ink.strokes, self.bar.ink.win.get_allocated_width()
        on_screen = [s for s in strokes if "at" not in s.opts and s.mark[0] != "image"]
        if not on_screen:
            self.backed = None
        elif self.backed != (what := tuple(map(id, on_screen))) and not self.drawing and not self.locked:
            self.backed = what
            self.drawing = True
            threading.Thread(target=self.photograph, args=(self.link,), daemon=True).start()
        look = [(id(s), id(s.mark)) for s in strokes]
        if strokes and width > 1 and not self.drawing and now >= self.next_paint and (look != self.drawn or any(s.end > self.painted_at for s in strokes)):
            self.drawn, self.painted_at, self.drawing = look, now, True
            layer = self.bar.ink.layer(WIDE / width, now)
            threading.Thread(target=self.paint, args=(self.link, layer), daemon=True).start()
        if not strokes:
            self.drawn = None
        self.tell(ev="stage", back=bool(on_screen), ink=bool(strokes))

    def photograph(self, link):
        from PIL import Image

        try:
            data = sp.run(["grim", "-o", self.bar.output, "-t", "jpeg", "-"], capture_output=True, timeout=5, check=True).stdout
            image = Image.open(io.BytesIO(data))
            image.thumbnail((WIDE, WIDE))
            self.deliver(link, "back", image, quality=80)
        except (OSError, sp.SubprocessError):
            GLib.idle_add(self.painted, link)

    def paint(self, link, layer):
        from PIL import Image

        size = layer.get_width(), layer.get_height()
        image = Image.frombuffer("RGBa", size, bytes(layer.get_data()), "raw", "BGRa", layer.get_stride(), 1).convert("RGBA")
        self.deliver(link, "ink", image, quality=80, alpha_quality=90, method=0)

    def deliver(self, link, part, image, **how):
        out = io.BytesIO()
        image.save(out, "WEBP", **how)
        data = packed(dict(kind="stage", mime="image/webp", part=part), out.getvalue())
        GLib.idle_add(self.painted, link, data)

    def painted(self, link, data=None):
        if link is self.link:
            self.drawing = False
            if data:
                self.next_paint = time.monotonic() + len(data) / PACE
                self.send(data)
        return False

    def show(self, path, name):
        """A file that the model wants on the phone."""
        link = self.link

        def work():
            try:
                data = packed(*viewable(Path(path), name))
            except OSError as exc:
                data = frame(b"J", json.dumps(dict(ev="error", text=f"{name} could not be read: {exc.strerror}.")).encode())
            if Path(path).parent.name == "pictures" and "freefall-guide" in path:  # Only the hand-over copy.
                with suppress(OSError):
                    os.unlink(path)
            GLib.idle_add(lambda: self.link is link and self.send(data) and False)

        if link:
            threading.Thread(target=work, daemon=True).start()

    # Sound. The bar's own code writes into pipes and stops processes, so that is what it gets here too.

    def microphone(self, target):
        return sp.Popen(["cat"], stdin=sp.PIPE, stdout=target, stderr=sp.DEVNULL, start_new_session=True)

    def speaker(self):
        """Stands in for paplay: takes 24 kHz samples and lasts as long as the speech does."""
        # Not cat: that makes its output pipe large again, and then ends long before the speech does.
        p = sp.Popen(["dd", "bs=4800", "status=none"], stdin=sp.PIPE, stdout=sp.PIPE, start_new_session=True, pipesize=1 << 20)
        fcntl.fcntl(p.stdout, fcntl.F_SETPIPE_SZ, 4096)
        threading.Thread(target=self.play, args=(p, self.link), daemon=True).start()
        return p

    def play(self, p, link):
        due = 0  # When what was sent so far has been heard.
        while data := os.read(p.stdout.fileno(), RATE // 10 * 2):  # Python's own buffer would take seconds of it at once.
            if (p.poll() or 0) < 0:
                break
            now = time.monotonic()
            due = max(due, now) + len(data) / 2 / RATE
            if self.link is link:
                self.send(frame(b"A", data), sound=True)
            time.sleep(max(0, due - now - AHEAD))
        if p.wait() < 0 and self.link is link:  # Stopped in the middle.
            self.send(frame(b"J", b'{"ev":"hush"}'))
