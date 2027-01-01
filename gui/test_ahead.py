"""Offline check of mid-sentence steps. No model, microphone or desktop.

Run: ../squashfs-root/python/bin/python3 -I test_ahead.py
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import guide
from ahead import ready, remaining

READY = {
    "Open Firefox": [],
    "Open Firefox and": [],
    "Open Firefox and go": ["open firefox"],
    "Hey Freefall, can you open Spotify. Then play jazz": ["open spotify"],
    "Open Firefox, then go to YouTube and search": ["open firefox", "go to youtube"],
    "Search for cats and dogs": [],
    "Search how to open and close files": [],
    "Click send and open Firefox": [],
    "Delete that file and open Firefox": [],
    "Type hello and open Firefox": [],
    "Press enter and go back": [],
    "Open Firefox and go, wait": None,
    "Open Firefox, no, actually open Chromium": None,
    "Open Firefox and click it after you close": None,
}


class Native:
    def __init__(self, ok=True):
        self.log, self.ok = [], ok

    async def ahead(self, r):
        self.log.append("start " + r["question"])
        await asyncio.sleep(0.05)
        self.log.append("end " + r["question"])
        return self.ok

    async def run(self, r):
        self.log.append(("rest", r["question"], r["progress"]))


async def speak(partials, final, ok=True, gap=0.01):
    s = guide.Session(False)
    n = s.native = Native(ok)
    base = dict(id=1, mode="drive", image=True, history=[], drive_consent=True)
    for text in partials:
        s.heard(dict(base, question=text))
        await asyncio.sleep(gap)
    if s.ahead and s.ahead["task"]:
        await s.finish(s.ahead, dict(base, question=final))
    return n.log


async def main():
    for text, want in READY.items():
        assert ready(text) == want, (text, ready(text))
    done = ["open firefox"]
    assert remaining("Open Firefox and type Hi, Bob.", done) == "type Hi, Bob."
    assert remaining("Open Fire Fox and go home", done) is None

    # The step in flight lands first, and is never repeated.
    log = await speak(["Open Firefox and go"], "Open Firefox and go to YouTube.")
    assert log[:2] == ["start open firefox", "end open firefox"]
    assert log[2][1] == "go to YouTube." and "open firefox" in log[2][2]

    # A correction stops the step in flight. The rest sees that it was tried.
    log = await speak(
        ["Open Firefox and go", "Open Firefox and go, no"],
        "Open Firefox and go, no, open Chromium",
    )
    assert "end open firefox" not in log and "half done" in log[-1][2]

    # A failed step goes back to the full sentence, where it can ask the user.
    log = await speak(["Open Foo and go"], "Open Foo and go home", ok=False, gap=0.1)
    assert log[-1][1] == "Open Foo and go home" and len(log) == 3

    # A changed transcript stops further early steps.
    log = await speak(
        ["Open Firefox and go", "Open Fire and go to x and click"],
        "Open Fire and go to x and click y",
        gap=0.1,
    )
    assert log[-1][1] == "Open Fire and go to x and click y" and len(log) == 3

    # Unfinished or risky speech starts nothing.
    assert await speak(["Click send and open Firefox"], "x") == []
    print("ok")


asyncio.run(main())

from ahead import reply, while_working

for kind, lines in {
    "stop": ["Stop.", "Wait, stop!", "Freefall stop", "Hold on.", "Never mind.", "Please cancel that.", "No."],
    "now": [
        "Open Spotify", "Can you scroll down?", "No, the other tab.", "Actually open Chromium",
        "I meant the second one", "Okay cool. Now open the terminal.", "Stop the music",
        "I want you to click downloads", "Not that one.", "Use Chrome instead.", "Actually make it a green one",
    ],
    "later": [
        "And then go to YouTube.", "Also open Spotify", "Then search for cats", "The red one",
        "Under twenty dollars", "The afternoon session, and she's vegetarian", "And the black one too",
        "I was talking to my friend about that.",
    ],
    "ask": ["What are you doing?", "How long will this take?", "Why did you do that?"],
    "keep": [
        "Yeah that looks good.", "Okay.", "Keep going.", "No problem.", "Nice, thanks.",
        "Look at that, it works", "Mm-hmm", "Go ahead.", "Actually that's great", "",
    ],
}.items():
    for line in lines:
        assert while_working(line) == kind, (line, while_working(line), kind)

for answer, lines in {
    True: ["Yes.", "Yeah, go ahead.", "Yep", "Sure, do it", "Yes please!", "Okay."],
    False: ["No.", "Nope", "Don't do it", "No, stop", "Cancel", "Stop.", "No thanks", "Not yet"],
    None: [
        "Yes but change the address first", "Say yes or no", "Yes or no", "yes I know, I saw that film",
        "What is it?", "The red one", "", "Do it later", "Yesterday",
    ],
}.items():
    for line in lines:
        assert reply(line) is answer, (line, reply(line), answer)

from ahead import composes, unfinished

for text in [
    "Prompt this agent to fix the tests", "Hey Freefall, can you tell Ana I'm late", "Text mum", "Okay, message Bob.",
    "Write a reply saying yes", "Reply to this", "I want you to email the landlord", "I'd like to dictate a note",
    "Ask the agent what broke", "Send Ana a message", "Please send a quick email to Bo",
]:
    assert composes(text), text
for text in ["Open Firefox", "Tell me the time", "Ask me first", "Click the text box", "Send it", "What did she write?"]:
    assert not composes(text), text
for text in ["I want you to.", "Open the", "Search for cats and", "Tell Bob that", "Move it to my...", "Scroll down and then."]:
    assert unfinished(text), text
for text in ["Log in.", "Turn it on", "Turn it off.", "Scroll up", "Sign out", "Zoom in.", "What is it for?", "Open Firefox", "Plan a"[:4]]:
    assert not unfinished(text), text
from ahead import dictates, sends

for text in ["Tell Maya I'm late", "Text mum that I'm on my way", "Send hi to Parker", "Send it", "Okay, send it.", "Prompt this agent to fix it", "Open Discord and message Bo hello",
             "Can you let Parker know I'm late", "Write Maya that I'm late and send it", "Don't send it yet. Okay, now send it", "Reply yes", 'The user then said: "send that"']:
    assert sends(text), text
for text in ["Write a reply saying yes", "Tell me the time", "Ask me first", "What does this message say?", "Tell Maya I'm late but don't send it yet", "Open my last message",
             "Draft an email to Bo", "Write this", "Open the text editor", "Type it without sending it"]:
    assert not sends(text), text
for text in ["Write down exactly what I'm saying", "Dictate what I'm saying", "dictate what I’m saying to this agent", "Start dictation", "Type everything I say", "Write what I say"]:
    assert dictates(text), text
for text in ["Tell it this", "Write this", "Write this down", "Tell this agent what I want", "Prompt it to add a dark mode and also", "Write a note that says hi", "Write Maya that I'm late"]:
    assert not dictates(text), text
print("speech ok")
