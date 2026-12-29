"""Everything spoken must be on screen. Needs a Wayland session. No mic, model or sound.

Run: GDK_BACKEND=wayland /usr/bin/python3 test_speech.py
"""

import tempfile
from pathlib import Path

import app
from speak import spoken


class Process:
    stdin = stdout = None
    pid = 0

    def poll(self):
        return 0


tmp = Path(tempfile.mkdtemp())
app.STATE, app.PREFERENCE, app.VOICE_PREFERENCE, app.FAST = tmp, tmp / "model", tmp / "voice", tmp / "fast"
app.launch = lambda *a, **k: Process()
app.background = lambda fn: None
g = app.init()
g.worker = Process()
g.prompt = "test"
g.send = lambda **k: None
said = []


def say(text):
    shown = g.hint.get_text().split("\n")[0] if g.confirmation else g.ink.written
    assert text == shown, (text, shown)
    said.append(text)


g.say = say


def respond(**ev):
    said.clear()
    g.spoken = ""
    g.pending = True
    base = dict(id=g.epoch, answer="", ink=[], size=[1, 1])
    g.response(g.worker, {**base, **ev})
    return list(said)


assert respond(answer="Opened firefox.", done=True) == []  # Result of an action.
assert respond(answer="Let me look.", written="") == []  # Narration.
assert respond(preview="Par", written="Par") == []  # Still being written.
assert respond(answer="Paris.", written="Paris.", done=True) == ["Paris."]
g.response(g.worker, dict(id=g.epoch, answer="Paris.", written="Paris.", ink=[], done=True))
assert said == ["Paris."]  # Once.
assert respond(aside="Opening YouTube.") == ["Opening YouTube."]
assert respond(answer="Which one?", written="Which one?", failure="x", done=True) == ["Which one?"]
g.tts = False
assert respond(answer="Rome.", written="Rome.", done=True) == []

# Streaming speech starts on visible words, then flushes once on commit.
g.tts = True
streams = []
g.say = streams.append
first = "The trip costs $3.50 today. The"
full = first + " train leaves at 10:30."
respond(preview=first, written=first)
assert len(streams) == 1
opening = streams[0].queue.get_nowait()
assert opening == "The trip costs $3.50 today."
for caption in (first, full, full):
    g.response(g.worker, dict(id=g.epoch, preview=caption, written=caption))
for _ in range(2):
    g.response(g.worker, dict(id=g.epoch, answer=full, written=full, ink=[], done=True))
assert len(streams) == 1 and list(streams[0]) == ["The train leaves at 10:30."]
respond(preview=first, written=first)
g.speak_toggle()
assert streams[-1].closed
g.speak_toggle()
g.response(g.worker, dict(id=g.epoch, answer=full, written=full, ink=[], done=True))
assert len(streams) == 2
g.interrupted = ""
g.say = say

# Permission questions and steering, by voice.
sent = []
g.send = lambda **k: sent.append(k)
g.tts = True
g.brain = "codex"
g.mode, g.sharing = "drive", True
mic = g.voice = Process()
question = "Press “Place order”?"


def hear(**ev):
    g.event(mic, ev)


def task():
    g.cancel_turn()
    g.accepted = g.listening = True
    g.voice = mic
    hear(text="Order the socks")
    assert g.acting
    sent.clear()


def ask_permission(n):
    said.clear()
    g.response(g.worker, dict(id=g.epoch, confirm=dict(confirm_id=n, summary=question)))


def answers():
    return [m["approved"] for m in sent if m["op"] == "confirm"]


def ops():
    return [m["op"] for m in sent]


task()
ask_permission(1)
assert said == [question]
assert g.notice.get_visible()
assert g.hint.get_text() == question + "\nSay “yes” or “no”."
ask_permission(1)
assert said == []  # Once.
hear(speaking=True)
hear(heard="ye")
assert g.partial and ops() == []  # No heard, sample or cancel.
hear(text="Yes.")
assert answers() == [True] and g.confirmation is None and g.acting and not g.partial

task()
ask_permission(2)
hear(speaking=True)
hear(candidate="yes")
assert answers() == []  # "Yes, but change the address" also starts like this.
hear(text="Yes.")
hear(speaking=False)
assert ops() == ["confirm"] and answers() == [True]

for n, word in enumerate(["No.", "nope", "don't", "cancel"], 3):
    task()
    ask_permission(n)
    hear(speaking=True)
    hear(candidate=word)
    hear(candidate=word)
    hear(text=word)
    assert answers() == [False] and ops() == ["confirm"], (word, sent)
    assert g.acting and g.listening

task()
hear(speaking=True)  # Talking before the question appears.
ask_permission(7)
assert said == []  # Not over the speaker.
sent.clear()
hear(candidate="yeah")
hear(text="Yeah.")
hear(text="")
assert ops() == [] and g.confirmation == 7
hear(text="no")  # A no counts at any time.
assert answers() == [False]

task()
ask_permission(8)
epoch = g.epoch
hear(speaking=True)
hear(text="Yes but change the address first")
assert answers() == [False] and ops() == ["confirm", "steer"] and g.epoch == epoch

for word in ["Stop.", "stop listening", "stop freefall"]:
    task()
    ask_permission(9)
    hear(speaking=True)
    hear(text=word)
    assert True not in answers() and g.acting == (word == "stop listening"), word  # Which only mutes.
    if word == "stop listening":
        g.judged(g.judgements, "yes")
        assert g.standby and g.listening and g.confirmation
        g.wake()
    else:
        assert g.listening == (word == "Stop."), word
    g.cancel_turn()

task()
ask_permission(10)
g.entry.set_text("Use the other card")
g.submit()
assert answers() == [False] and "steer" in ops() and not g.entry.get_text()

task()
epoch = g.epoch
hear(text="Actually click the blue one")
hear(text="Then open the receipt")
assert [(m["op"], m["now"], m["id"]) for m in sent] == [("steer", True, epoch), ("steer", False, epoch)]
assert g.acting and g.epoch == epoch
sent.clear()
hear(text="What are you doing?")
assert ops() == ["aside"]
done = dict(id=epoch, answer="Ordered.", ink=[], size=[1, 1], done=True, unheard="Open the receipt")
sent.clear()
g.response(g.worker, done)
g.response(g.worker, done)
g.response(g.worker, dict(id=epoch, unheard="Open the receipt"))
assert [m["question"] for m in sent if m["op"] == "ask"] == ["Open the receipt"]
assert g.history[-2] == ("user", "Order the socks / then: Actually click the blue one / then: Then open the receipt")

task()
hear(text="Then open the receipt")
epoch = g.epoch
g.response(g.worker, dict(id=epoch, answer="", ink=[], size=[1, 1], done=True))
hear(speaking=True)  # New speech moves the epoch before unheard arrives.
sent.clear()
g.response(g.worker, dict(id=epoch, unheard="Then open the receipt"))
assert ops() == ["ask"]

task()
hear(text="Stop.")
assert "cancel" in ops() and not g.acting

# Choosing a voice, also while a task runs. The introduction is on screen like all speech.
for words, name in [("Change your voice.", "Bella"), ("Switch to the George voice", "George"),
                    ("change the voice to Emma", "Emma"), ("use Puck's voice please", "Puck")]:
    task()
    said.clear()
    hear(text=words)
    assert g.speaker == name and said == [f"Hi, I'm {name}."] and ops() == [] and g.acting, (words, g.speaker, said)
    assert app.VOICE_PREFERENCE.read_text() == name
hear(text="Change the voice memo to Emma")  # Something on screen, not this voice.
assert g.speaker == "Puck" and ops() == ["steer"]

# The agents panel is the only thing about agents that is matched here.
task()
hear(text="Show my agents")
assert g.agents_panel.get_visible() and ops() == []
hear(text="Hide the agents panel.")
assert not g.agents_panel.get_visible() and ops() == []
hear(text="What are my agents doing?")
assert not g.agents_panel.get_visible() and ops() == ["aside"]

pieces = app.pieces
assert pieces("Paris.") == ["Paris."] and pieces("It is 3.5 km. Go!") == ["It is 3.5 km.", "Go!"] and pieces(" … ") == []
assert pieces("The video says sourdough needs a warm kitchen, a patient baker, and about eighteen hours.") == [
    "The video says sourdough needs a warm kitchen,", "a patient baker, and about eighteen hours."]
for text, aloud in [("$24.99, or $1", "24 dollars and 99 cents, or 1 dollar"), ("£1,250.50.", "1,250 pounds and 50 pence."),
                    ("$2.5 million", "2.5 million dollars"), ("$20.00", "20 dollars"), ("$3.01", "3 dollars and 1 cent"),
                    ("7:30, 7:05 and 8:00 pm", "7 30, 7 oh 5 and 8 pm"), ("**Bold** `ls`", "Bold ls")]:
    assert spoken(text) == aloud, spoken(text)
print("ok")
