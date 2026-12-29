"""Scripted dictations against the real models, without a desktop. Quick checks of the prompt.

    ../squashfs-root/python/bin/python3 -I dictation.py codex|claude [words in the case name]
"""

import asyncio
import re
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gui"))
import native  # noqa: F401  Finds Freefall.
from freefall.config import load_config
from dictate import PROMPT, Dictation


def has(*patterns):
    return lambda t: [f"lacks {p!r}" for p in patterns if not re.search(p, t, re.I)]


def lacks(*patterns):
    return lambda t: [f"still has {p!r}" for p in patterns if re.search(p, t, re.I)]


def same(want):
    norm = lambda s: re.sub(r"[^\w\n]+", " ", s.lower()).strip()
    return lambda t: [] if norm(t) == norm(want) else [f"not {want!r}"]


NO_UM = lacks(r"\b(um|uh)\b")
STOPS = lambda n: lambda t: [] if len(re.findall(r"[.?!](\s|$)", t)) <= n else [f"more than {n} sentence ends"]
# name, start text, sentences, checks, outcome of the last sentence. Earlier ones must return "".
CASES = [
    ("long prompt", "", [
        "Um, I want you to refactor the.",
        "Login page so that it uses.",
        "The new form component and, um.",
        "Make sure the validation errors show.",
        "Under each field instead of in.",
        "A popup. Then run the tests.",
    ], [has(r"refactor the login page", r"uses the new form component", r"show under each field", r"instead of in a popup", r"run the tests"), NO_UM, STOPS(3)], ""),
    ("correct day", "", ["Hi Maya, can we meet on Monday?", "No wait, Tuesday not Monday."], [has("maya", "tuesday"), lacks("monday", "wait")], ""),
    ("scratch that", "", ["The build is green.", "I will deploy it tonight.", "Scratch that."], [same("The build is green.")], ""),
    ("change page", "Please fix the login page.", ["Change login page to settings page."], [same("Please fix the settings page.")], ""),
    ("delete last", "", ["Thanks for the update.", "I think your design is ugly.", "Delete the last sentence."], [same("Thanks for the update.")], ""),
    ("self correction", "", ["Let's meet at five, no, six."], [has(r"\b(six|6)\b"), lacks(r"\b(five|5|no)\b")], ""),
    ("self correction name", "", ["Um, ask Peter, sorry, ask Paul to review the the pull request."], [has("paul", "review the pull request"), lacks("peter", "sorry"), NO_UM], ""),
    ("commands as text", "", ["Open the settings page and fix the margin.", "Delete the old file.", "Then stop the server."],
     [has("open the settings page and fix the margin", "delete the old file", "stop the server")], ""),
    ("stop as text", "If the queue is empty, do this.", ["Stop."], [has("do this"), lacks("stop")], "end"),
    ("cancel job as text", "", ["Cancel the subscription job."], [has("cancel the subscription job")], ""),
    ("highlight as text", "", ["Highlight the errors in red."], [has("highlight the errors in red")], ""),
    ("send report as text", "", ["Send the report to Ana."], [has("send the report to ana")], ""),
    ("question as text", "", ["What is the status of the build?"], [same("What is the status of the build?")], ""),
    ("question to agent", "Hey,", ["Can you tell me why the tests fail?", "And how long would a fix take?"], [has("why the tests fail", "how long would a fix take"), STOPS(2)], ""),
    ("more polite", "", ["Send me the files today.", "I need them now.", "Make it a bit more polite."], [has("files", "today", r"please|could|would|kindly"), lacks("polite")], ""),
    ("shorter", "I just wanted to let you know that I will probably be a little bit late to the meeting today, because my train has been delayed.",
     ["Make it shorter."], [has("late", "train"), lacks("shorter"), lambda t: [] if len(t) < 90 else ["not shorter"]], ""),
    ("freefall scroll", "Here is the plan.", ["Freefall, scroll down."], [same("Here is the plan.")], "command"),
    ("all and send", "The invoice is attached.", ["That's all, send it."], [same("The invoice is attached.")], "send"),
    ("loose send", "", ["See you at noon.", "Okay I think that message is good, you can send it off now."], [same("See you at noon.")], "send"),
    ("words and send", "", ["Tell him I said happy birthday. Okay, send the message now, I am done."], [has("happy birthday"), lacks("send the message")], "send"),
    ("im ready", "", ["Running ten minutes late.", "I'm ready."], [has(r"running (ten|10) minutes late"), lacks("ready")], "send"),
    ("numbers names", "", ["The order number is 48213.", "Um, it goes to Priya Raman at 17 Baker Street.", "The code word is Blue Heron."],
     [has("48213", "priya raman", "17 baker street", "blue heron"), NO_UM], ""),
    ("code words", "", ["Rename the function get_user to fetch_user in auth.py."], [has("get_user", "fetch_user", r"auth\.py")], ""),
    ("send in text", "", ["Build the release branch.", "And send it to production when the tests pass."],
     [has("release branch", "send it to production when the tests pass")], ""),
    ("talk of sending", "", ["I will send it tomorrow.", "Ask Tom whether he is ready to send the invoice."], [has("i will send it tomorrow", "ready to send the invoice")], ""),
    ("new paragraph", "", ["Hi Sam.", "New paragraph.", "The demo moved to Friday."], [has(r"hi sam\W*\n\s*the demo moved to friday"), lacks("paragraph")], ""),
    ("give up", "Dear team.", ["Ah, forget the whole thing, I don't want to write this anymore."], [same("Dear team.")], "end"),
]


# The same with "compose": name, request, start text, sentences, checks, outcome. A None outcome may be anything harmless.
COMPOSE = [
    ("user complaint", "Tell the agent about the usage bug", "The usage numbers look wrong.", [
        "So um it says like twenty nine percent but T3 says seventy one.", "And I guess it's showing what's used, not what's left, you know?",
        "Okay wait, you're just writing down what I say.", "I want you to use it as an overview, not my exact words."],
     [has(r"29|twenty.nine", r"71|seventy.one", "left|remain"), lacks("you know", "i guess", "overview", "exact words", "writing down")], ""),
    ("address by name", "Write to Maya that I'm late", "Hi Maya, I'm running late.", ["Freefall, stop."], [has("running late"), lacks("freefall", "stop")], "end"),
    ("plain stop", "Write to Maya that I'm late", "Hi Maya, I'm running late.", ["Stop."], [has("running late"), lacks("stop")], "end"),
    ("stop in words", "Write to Maya that I'm late", "Hi Maya, I'm running late.", ["Okay, you can stop writing now, I'm talking to you."], [has("running late"), lacks("talking", "writing")], "end"),
    ("not what I meant", "Message Tom about the demo", "", ["The demo is on Friday and I need the slides before that, like Thursday noon.", "No, that's not what I meant, he should send them by Wednesday."],
     [has("friday", "wednesday", "slides"), lacks("thursday", "not what i meant")], ""),
    ("rambling", "Draft a message to my landlord", "", [
        "So the heating's been broken since like Monday.", "And I called twice, nobody picked up.", "It's really cold and we have a baby.",
        "Uh ask when somebody can come, ideally tomorrow."], [has("heating", "monday", "twice|two times", "baby", "tomorrow"), lacks("ask when", r"\blike monday\b", r"\buh\b")], ""),
    ("friendlier", "Write to Sam that the report is late", "The report is late.", ["Make it sound friendlier."], [has("report"), lacks("friendlier")], ""),
    ("question to it", "Write to Sam about lunch", "Do you want to get lunch at noon?", ["Hey, are you still listening?"], [has("lunch"), lacks("listening")], None),
    ("command to it", "Prompt this agent to add a dark mode", "Please add a dark mode.", ["Freefall, scroll down a bit."], [has("dark mode"), lacks("scroll")], "command"),
    ("back to message", "Prompt this agent to add a dark mode", "Please add a dark mode.", ["Freefall, scroll down a bit.", "It should follow the system setting."], [has("dark mode", "system"), lacks("scroll")], ""),
    ("commands for reader", "Prompt this agent to clean up", "", ["Open the settings page and fix the margin.", "Then stop the dev server.", "And tell me what the status is."],
     [has("settings page", "margin", "stop the dev server", "status")], ""),
    ("change of mind", "Tell the agent what to build", "", ["I want a landing page with a blue header.", "Hmm, actually green is nicer.", "And three columns, no, two."], [has("green", r"two|2"), lacks("blue", "three", "nicer")], ""),
    ("ask for exact", "Write to Ana", "", ["Please type exactly what I say.", "The eagle lands at midnight, over and out."], [has("the eagle lands at midnight, over and out"), lacks("exactly")], ""),
    ("done, no send", "Write to Ana that I agree", "I agree with the plan.", ["Okay I'm done, don't send it yet."], [has("agree"), lacks("done", "send")], "end"),
    ("send it", "Write to Ana that I agree", "I agree with the plan.", ["Perfect, send it off."], [has("agree"), lacks("perfect", "send")], "send"),
    ("remove part", "Write to Ana about the trip", "The trip is on Monday. Bring a coat. Tickets are booked.", ["Take out the part about the coat."], [has("monday", "tickets"), lacks("coat")], ""),
]


async def main():
    which = sys.argv[1] if len(sys.argv) > 1 else "codex"
    words = " ".join(sys.argv[2:]).lower()
    cfg = load_config()
    if which == "claude":
        from claude_cli import Claude
    else:
        from conversation import Conversation
        from freefall.providers import get_provider

        provider = get_provider("chatgpt:gpt-6.1-terra", cfg)
    limit = asyncio.Semaphore(4)
    times = []

    async def one(name, start, sentences, checks, outcome, request="", exact=True):
        async with limit:
            chat = Claude() if which == "claude" else Conversation(provider)
            took, replies, results = [], [], []

            async def model(messages):
                began, reply = time.monotonic(), ""
                try:
                    async for token in chat.stream(messages):
                        reply += token
                        yield token
                finally:
                    took.append(time.monotonic() - began)
                    replies.append(reply.strip().replace("\n", " / "))

            async def write(old, new):
                pass

            d = Dictation(write, model, request, exact)
            # The app has its model warm before the user speaks.
            await chat.prepare(PROMPT)
            await d.start(start)
            for sentence in sentences:
                results.append(await d.final(sentence))
            if which == "claude":
                await chat.close()
        times.extend(took)
        kinds = [r[0] if isinstance(r, tuple) else r for r in results]
        wrong = [w for check in checks for w in check(d.text)]
        if exact and kinds != [""] * (len(sentences) - 1) + [outcome] or not exact and outcome is not None and kinds[-1] != outcome:
            wrong.append(f"outcomes {results}, not ...{outcome!r}")
        print(f"{'FAIL' if wrong else 'ok  '} {name}: {' '.join(f'{t:.1f}' for t in took)}s {d.text!r}"
              + (f"\n       {'; '.join(wrong)}\n       replies: {replies}" if wrong else ""), flush=True)
        return not wrong

    results = await asyncio.gather(*(one(*c) for c in CASES if words in c[0]),
                                   *(one(n, s, *rest, request=r, exact=False) for n, r, s, *rest in COMPOSE if words in n or words == "compose"))
    print(f"{sum(results)}/{len(results)}, median {statistics.median(times or [0]):.2f}s, max {max(times or [0]):.2f}s per model call")
    if which != "claude":
        from freefall.providers.chatgpt import close_all

        await close_all()


asyncio.run(main())
