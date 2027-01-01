"""Instant abilities without the model. Run with the bundled Python: ../squashfs-root/python/bin/python3 -I test_abilities.py"""
import asyncio
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import abilities
import agents
import alexa
from abilities import BASE, Abilities, learn, learned, number, simple
from freefall.commands import Command

abilities.FILE = Path(tempfile.mkdtemp()) / "x/abilities.json"
alexa.ready = lambda: False  # Whatever this computer has.

# What the main model may teach it, and what not.
learn("Notes board", "Show the notes they keep on a hidden desktop", "press super+x")
learn("music", "Bring up the music player", "open Spotify")
learn("music", "Bring up the music player", "open Amberol")
assert learned()["music"]["do"] == "open Amberol" and "notes board" in learned() and "super+x" in abilities.told()
for bad in (("close window", "Close it now", "press super+q"), ("house lights", "Turn on the lights", "press super+q"), ("x", "Too short a name", "press super+x"), ("run it", "Run a command", 'run "rm -rf ~"'),
            ("two lines", "Do\nthis thing", "press super+x"), ("typing", "Write a text", 'type "hello"'), ("nokey", "Press nonsense", "press blorb+q"),
            ("link", "Open a website", "open https://example.com"), ("close window",), ("never there",)):
    try:
        learn(*bad)
    except ValueError:
        continue
    raise AssertionError(bad)
learn("music")
assert list(learned()) == ["notes board"]
abilities.FILE.write_text(json.dumps({"lock": dict(when="Lock the computer", do="press super+q"), "fine": dict(when="A fine thing", do="press super+y"), "odd": 3}))
assert learned() == {}  # Not ours any more.
abilities.FILE.write_text(json.dumps({"lock": dict(when="Lock the computer", do="press super+q"), "fine": dict(when="A fine thing", do="press super+y")}))
assert list(learned()) == ["fine"]

for text in ("Slide over to the next desktop, please.", "make it louder", "close that window"):
    assert simple(text), text
for text in ("Is the sound muted?", "go to the next tab and close it", "don't close this", "when it is done close the window", "", "a " * 20):
    assert not simple(text), text
assert [number(t) for t in ("go to desktop three", "the 2nd workspace", "desktop 12", "from one to two", "the next one over there")] == [3, 2, None, None, 1]

for line, args in (('ability "notes" when="show my notes" do="press super+x"', dict(name="notes", when="show my notes", do="press super+x")),
                   ('ability forget "notes"', dict(name="notes"))):
    cmd = agents.parse_line(line)
    assert isinstance(cmd, Command) and cmd.verb == "ability" and cmd.args == args, cmd
cmd = agents.parse_line('do "workspace number" 3')
assert cmd.verb == "do" and abilities.program(**cmd.args)[-1] == 'hl.dsp.focus({ workspace = "3" })'
for bad in (("workspace number", None), ("lock", "3"), ("new tab", None), ("rm", None)):
    try:
        abilities.program(*bad)
    except ValueError:
        continue
    raise AssertionError(bad)
assert not isinstance(agents.parse_line('ability "notes" do="press super+x"'), Command)


# Other words for a light order they taught, for any device, and nothing looser.
alexa.ready = lambda: True
kept = abilities.FILE.read_text()
abilities.FILE.unlink()
for name, do in (("turn off the lamp", "turn off lamp A"), ("turn on the desk light", "turn on the desk light"),
                 ("switch the fan off", "turn off the fan light")):
    learn(name, "say: " + name, "alexa " + do)
for said, want in (("Lamp off", "turn off lamp A"), ("switch off my lamp A", "turn off lamp A"), ("lamp a off, please", "turn off lamp A"),
                   ("desk light on", "turn on the desk light"), ("Freefall, switch on the desk light", "turn on the desk light"),
                   ("turn the fan off", "turn off the fan light"), ("turn off the fan", "turn off the fan light")):
    assert abilities.exact(said) == (want and ("house lights", want)), (said, abilities.exact(said))
for said in ("lamp on", "desk light off", "turn on the desk", "turn off the desk light and the fan", "lamp b off", "is the desk light on"):
    assert abilities.exact(said) is None, said
alexa.ready = lambda: False
abilities.FILE.write_text(kept)


async def main():
    a, asked = Abilities(), []
    a.url, answers = "x", {}

    async def ask(text, **q):
        asked.append(q["type"])
        await asyncio.sleep(0.01)
        name, p, sure = answers[abilities.plain(text)]
        return dict(choice=name, probabilities={name: p}) if q["type"] == "choice" else dict(noul=sure)

    a.ask = ask
    answers.update({
        "slide over to the next desktop": ("next workspace", 0.99, 0.97), "bring me to desktop three": ("workspace number", 0.99, 0.97),
        "bring me to my desktop": ("workspace number", 0.99, 0.97), "set the volume to half": ("volume down", 0.99, 0.97),
        "close the tab named youtube": ("close tab", 0.99, 0.69), "close this tab": ("close tab", 0.99, 0.97), "find me a gift": ("something else", 0.99, 1),
        "do the fine thing": ("fine", 0.99, 0.97)})
    assert await a.take("Slide over to the next desktop.") == ("next workspace", BASE["next workspace"][1])
    assert (await a.take("Bring me to desktop three"))[1][-1] == 'hl.dsp.focus({ workspace = "3" })'
    for text in ("Bring me to my desktop", "Set the volume to half", "Close the tab named YouTube", "Find me a gift", "Is this the next desktop?"):
        assert await a.take(text) is None, text
    assert await a.take("Close this tab", "kitty") is None and (await a.take("Close this tab", "firefox"))[1] == "press ctrl+w"
    assert (await a.take("Do the fine thing"))[1] == "press super+y"
    asked.clear()  # Heard in the pause: decided once, also when the end mark changes, and given up when more words follow.
    a.guess("close this")
    a.guess("Close this tab")
    await asyncio.sleep(0.05)
    assert await a.take("Close this tab.", "firefox") and asked == ["choice", "noul"], asked

    async def choose(text, **q):
        if q["type"] == "noul":
            return dict(noul=0.97)
        name = "house lights" if "house lights" in q["criteria"] else "something else"
        return dict(choice=name, probabilities={name: 0.99})

    a.ask = choose
    assert await a.take("Turn off the kitchen lights") is None  # No login, not offered.
    alexa.ready = lambda: True
    assert await a.take("Set the lamp to 40 percent") == ("house lights", "Set the lamp to 40 percent")
    assert await a.take("Hey Freefall turn off the lights.") == ("house lights", "turn off the lights.")
    for text in ("Turn off the lights and unlock the door", "Unlock the front door", "Open the garage door", "Turn off the TV",
                 "Turn on the lights and open YouTube"):
        assert await a.take(text) is None, text

    a.ask = None  # A song on a named Echo asks no model.
    assert await a.take("Freefall, play Blinding Lights on the Studio Dot.") == (abilities.MUSIC, "play Blinding Lights on the Studio Dot.")
    abilities.FILE.unlink()  # The broken entry above blocks saving.
    assert await a.take("Hey Freefall, stop the music on the Studio Dot.") == (abilities.MUSIC, "stop the music on the Studio Dot.")
    assert abilities.teaching("When I say party time, tell Alexa to play Thriller on the Studio Dot") == "Ability party time saved."
    assert await a.take("Party time!") == (abilities.MUSIC, "play Thriller on the Studio Dot")

    async def fails(text, **q):
        raise abilities.httpx.ConnectError("gone")

    a.ask = fails
    assert await a.take("Close this tab", "firefox") is None
    a.url = None
    assert await a.take("Close this tab", "firefox") is None
    await a.close()


asyncio.run(main())
print("ok")
