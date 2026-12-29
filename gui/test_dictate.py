"""Offline check of dictation. No model, microphone or desktop.

Run: ../squashfs-root/python/bin/python3 -I test_dictate.py
"""

import asyncio
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dictate
from dictate import Dictation


class Field:
    def __init__(self):
        self.text, self.log, self.broken = "", [], False

    async def write(self, old, new):
        if self.broken:
            raise OSError("no field")
        assert old == self.text, (old, self.text)
        self.text = new
        self.log.append(new)


class Model:
    """Gives the scripted replies in order. An exception is raised, a float only waits."""

    def __init__(self, *replies, delay=0):
        self.replies, self.delay, self.asked, self.busy = list(replies), delay, [], False

    async def __call__(self, messages):
        assert not self.busy, "calls overlap"
        self.busy = True
        try:
            self.asked.append(messages[-1].content)
            reply = self.replies.pop(0)
            await asyncio.sleep(reply if isinstance(reply, float) else self.delay)
            if isinstance(reply, Exception):
                raise reply
            yield "" if isinstance(reply, float) else reply
        finally:
            self.busy = False


class Test(unittest.IsolatedAsyncioTestCase):
    async def make(self, *replies, start="", **kw):
        self.field, self.model = Field(), Model(*replies, **kw)
        d = Dictation(self.field.write, self.model)
        await d.start(start)
        return d

    async def test_live_words(self):
        d = await self.make('add "Fix the login page."')
        for words in ("Fix", "Fix the", "Fix the log in", "Fix the login page", "Fix the login page."):
            await d.partial(words)
        self.assertEqual(self.field.log, ["Fix", "Fix the", "Fix the login"])
        self.assertEqual(await d.final("Fix the login page."), "")
        self.assertEqual(self.field.text, "Fix the login page.")

    async def test_no_flicker(self):
        d = await self.make()
        for words in ("I want tea", "I want tea and", "I want", "I want tea and milk"):
            await d.partial(words)
        self.assertEqual(self.field.log, ["I want tea"])
        await d.partial("I want tea and milk now")
        self.assertEqual(self.field.text, "I want tea and milk")

    async def test_instruction_is_not_typed_live(self):
        d = await self.make('change "Monday" "Tuesday"', start="See you Monday.", delay=0.02)
        for words in ("No wait", "No wait Tuesday", "No wait Tuesday not"):
            await d.partial(words)
        task = asyncio.create_task(d.final("No wait, Tuesday not Monday."))
        await asyncio.sleep(0.01)
        self.assertEqual(self.field.text, "See you Monday.")
        await task
        self.assertEqual(self.field.log, ["See you Monday.", "See you Tuesday."])

    async def test_words_during_a_call(self):
        d = await self.make('add "One."', 'add "Two." \nadd "Three."', delay=0.03)
        first = asyncio.create_task(d.final("um One."))
        await asyncio.sleep(0.01)
        rest = [asyncio.create_task(d.final(w)) for w in ("Two.", "Three.")]
        await asyncio.sleep(0.01)
        self.assertEqual(self.field.text, "um One. Two. Three.")
        await asyncio.gather(first, *rest)
        self.assertEqual(self.field.text, "One. Two. Three.")
        self.assertEqual(len(self.model.asked), 2)
        self.assertIn('New: "Two."\nNew: "Three."', self.model.asked[1])

    async def test_bad_model_keeps_words(self):
        bad = [OSError("down"), "Sure! Here you go.", "", 'change "nothing like it" "x"', 'add "a" "b', 'add "ok"\nbanana', 1.0]
        d = await self.make(*bad)
        old, dictate.TIMEOUT = dictate.TIMEOUT, 0.02
        try:
            for i in range(len(bad)):
                self.assertEqual(await d.final(f"Word{i}."), "")
        finally:
            dictate.TIMEOUT = old
        self.assertEqual(self.field.text, " ".join(f"Word{i}." for i in range(len(bad))))

    async def test_change_earlier_and_scratch(self):
        d = await self.make(
            'change "login page" "settings page"', 'change "also add, tests" ""',
            start="Fix the Login Page today. Also add tests.",
        )
        await d.final("Change login page to settings page.")
        self.assertEqual(self.field.text, "Fix the settings page today. Also add tests.")
        await d.final("Scratch that.")
        self.assertEqual(self.field.text, "Fix the settings page today.")

    async def test_send_waits_for_edits(self):
        d = await self.make('add "Hi Maya."', delay=0.03)
        first = asyncio.create_task(d.final("um hi Maya."))
        await asyncio.sleep(0.01)
        self.assertEqual(await d.final("Okay, send it."), "send")
        self.assertEqual(self.field.text, "Hi Maya.")
        self.assertEqual(await first, "")
        self.assertEqual(len(self.model.asked), 1)

    async def test_no_send_if_they_go_on(self):
        d = await self.make('add "A."', 'add "B."', delay=0.03)
        first = asyncio.create_task(d.final("A."))
        await asyncio.sleep(0.01)
        send = asyncio.create_task(d.final("Send it."))
        await asyncio.sleep(0.01)
        await d.final("B.")
        self.assertEqual((await send, await first), ("", ""))

    async def test_notes(self):
        """Not word for word: nothing raw is typed, and talk to Freefall stays out."""
        d = await self.make('message "Hi Maya, I am late."', "keep", 'style exact', 'add "See you."', ValueError("down"))
        d.exact, d.request = False, "Write to Maya"
        await d.partial("So um I am")
        self.assertEqual(self.field.log, [])
        self.assertEqual(await d.final("So um I am like late"), "")
        self.assertEqual(self.field.log, ["Hi Maya, I am late."])
        await d.final("Are you listening?")
        await d.final("Write it word for word.")
        self.assertTrue(d.exact)
        await d.final("See you.")
        self.assertIn("- maybe for you: Are you listening?", self.model.asked[-1])
        self.assertIn('Request: "Write to Maya"\nStyle: exact', self.model.asked[-1])
        await d.final("Freefall, what is this?")  # The model fails: its own name is never typed.
        self.assertEqual(self.field.text, "Hi Maya, I am late. See you.")
        for words in ("Stop.", "Okay, stop it.", "Freefall, stop.", "Cancel."):
            self.assertEqual(await d.final(words), "end", words)

    async def test_phrases(self):
        for words in ("send", "Send it.", "Send that, please.", "I'm ready.", "I’m ready to send.",
                      "Okay, go ahead and send it now.", "That's it, send it."):
            self.assertEqual(await (await self.make()).final(words), "send", words)
        for words in ("Stop dictating.", "Stop writing.", "Cancel the message."):
            self.assertEqual(await (await self.make()).final(words), "end", words)
        for words in ("Send the report to Ana.", "Send it to production when the tests pass.", "Send it?"):
            d = await self.make(f'add "{words}"')
            self.assertEqual(await d.final(words), "", words)
            self.assertEqual(self.field.text, words)

    async def test_model_send(self):
        d = await self.make('add "Bye."\nsend', "send", 'command "scroll down"')
        self.assertEqual(await d.final("Bye, you can ship it."), "send")
        self.assertEqual(await d.final("Tell the agent."), "")  # Does not sound like sending.
        self.assertEqual(await d.final("Freefall, scroll down."), ("command", "scroll down"))
        self.assertEqual(self.field.text, "Bye.")

    async def test_write_raising(self):
        d = await self.make('add "One."', 'add "Two."')
        self.field.broken = True
        await d.final("one")
        self.assertEqual((d.shown, d.text), ("", "One."))
        self.assertEqual(await d.final("Send it."), "")  # The field is empty.
        self.field.broken = False
        await d.final("two")
        self.assertEqual((self.field.text, d.shown), ("One. Two.", "One. Two."))

    async def test_no_model(self):
        field = Field()
        d = Dictation(field.write)
        await d.start("Hi.")
        self.assertEqual(await d.final("No, scratch that."), "")
        self.assertEqual(await d.final("Send it."), "send")
        self.assertEqual(field.text, "Hi. No, scratch that.")

    async def test_join_and_newlines(self):
        d = await self.make('join "when the tests pass."', 'add "a\\nb"', 'add "\\nc"', start="Deploy it.")
        await d.final("When the tests pass.")
        self.assertEqual(self.field.text, "Deploy it when the tests pass.")
        await d.final("a b")
        self.assertNotIn("\n", self.field.text)
        await d.final("New line c.")
        self.assertIn("\nc", self.field.text)

    async def test_cleanup(self):
        d = await self.make('add "Um, fix it and."', 'join ", uh, test it."')
        await d.final("one")
        await d.final("two")
        self.assertEqual(self.field.text, "Fix it and, test it.")

    async def test_close(self):
        d = await self.make('add "x"', delay=5)
        task = asyncio.create_task(d.final("x"))
        await asyncio.sleep(0.01)
        await d.close()
        self.assertEqual(await task, "")


if __name__ == "__main__":
    unittest.main()
