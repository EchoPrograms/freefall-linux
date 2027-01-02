"""Freefall voice pipeline with a local, warm Parakeet transcriber."""

import asyncio
import json
import os
import signal
import sys
from array import array
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import transcribe_cpp

root = Path(__file__).resolve().parents[1]
sys.path.append(str(root / "squashfs-root/python/lib/python3.12/site-packages"))
from freefall.audio.voice import VoicePipeline
from freefall.audio import voice

sys.path.append(str(Path(__file__).resolve().parent))
import myvoice
from onlyme import Learner, OnlyMe
from standby import named

# On standby the name is looked for in the last 1.3 s, every 384 ms of speech and in each pause. The cost does not grow with the talk.
WINDOW, EVERY = 40, 12  # Blocks of 32 ms.
SURE = 8  # Blocks of 32 ms with speech before a sound may interrupt. Words that are recognised earlier may at once.


class Early(voice.EarlyTranscriber):
    """Begin local recognition in the pause, retaining upstream invalidation."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, pause_ms=20, **kwargs)

    @property
    def _window_bytes(self):
        # Judge 10 ms blocks so that a partial block doesn't add 30 ms.
        return self.rate // 100 * 2

    def feed(self, chunk, audio):
        # Someone who pauses often but goes on talking needs a longer pause to count.
        self.pause_ms = min(240, 20 + 40 * self.stats.discarded)
        super().feed(chunk, audio)

    def _start(self, pcm):
        # Right context keeps the recognizer from clipping the final phoneme.
        super()._start(pcm + bytes(5120))
        if self._task:
            self._task.add_done_callback(self.candidate)

    def candidate(self, task):
        if (
            self._valid
            and not task.cancelled()
            and not task.exception()
            and task.result()
        ):
            self.say(candidate=task.result())


# Only this isolated transcription process uses the shorter lookahead.
voice.EarlyTranscriber = Early


def event(**values):
    print(json.dumps(values), flush=True)


def samples(data):
    return array("f", (x / 32768 for x in array("h", data)))


class Speech:
    def __init__(self, stt, frugal, executor):
        self.stt, self.frugal = stt, frugal
        self.resting = False
        self.executor = executor

    async def transcribe(self, pcm, rate):
        # On standby nobody waits for the words, and all talk in the room is recognised.
        stt = self.frugal if self.resting else self.stt
        # Serialise partial and final jobs even if a partial is cancelled.
        return await asyncio.get_running_loop().run_in_executor(
            self.executor, lambda: stt.run(samples(pcm)).text.strip()
        )


class LiveVoice(VoicePipeline):
    pace = 0.45 if "--live" in sys.argv else float("inf")

    def say(self, **words):
        """Words prove that somebody speaks."""
        self.announce()
        event(**words)

    def announce(self):
        if not self.told:
            self.told = True
            event(speaking=True)

    def hush(self):
        if self.told:
            event(speaking=False)
        self.told = False

    def standby(self, on):
        """Only the name and finished sentences count then, so each one is recognised once."""
        self.resting = self.stt.resting = on
        self.early = not on
        self.partial_every_s = float("inf") if on else self.pace

    def look(self, recent):
        """Look for the name in the newest sound. False while the last look still runs."""
        if self.looking and not self.looking.done():
            return False
        self.looking = asyncio.create_task(self.spot(b"".join(recent) + bytes(5120)))
        return True

    async def spot(self, pcm):
        try:
            found = named(await self.stt.transcribe(pcm, 16000))
        except Exception as e:  # The finished sentence is still looked at.
            print(repr(e), file=sys.stderr, flush=True)
            return
        if found and self.resting and not self.found:
            self.found = True
            if self.in_voice:
                self.announce()
            event(called=True)

    async def _addressed(self, text, partial=False):
        if partial:
            if text:
                self.say(heard=text)
            if self.partial_every_s < float("inf"):
                # Each one recognises the whole recording again. In a room where the talk never pauses this took 7 cores.
                self.partial_every_s = max(self.pace, 4 * self.events[-1].stt_ms / 1000)
            return 0.0, 0.0  # The guide decides which steps can start.
        return await super()._addressed(text)

    async def _final(self, *args, **kwargs):
        try:
            await super()._final(*args, **kwargs)
        finally:
            self.in_voice = False
            self.hush()
            self.events.clear()
            if self.partial_every_s < float("inf"):
                self.partial_every_s = self.pace


class Ears:
    """The microphone: as it is, only the user, or to learn the user's voice."""

    def __init__(self, reader, room):
        self.reader, self.room = reader, room
        self.only = None  # Everybody.
        self.mic, self.learner = "laptop", None

    def told(self, order):
        """The bar says which microphone it is, whether to hear only the user, or to learn."""
        if "learn" in order:
            self.learner = Learner(self.mic) if order["learn"] else None
        if "mic" in order:
            self.mic = order["mic"]
            self.choose(order["on"])

    def choose(self, on):
        self.only = None
        path = myvoice.recording(self.mic)
        try:
            if on and path.exists():
                self.only = OnlyMe(path)
        except Exception as e:  # Better to hear everybody than nobody.
            print(repr(e), file=sys.stderr, flush=True)
            event(unfiltered=True)

    async def blocks(self):
        loop = asyncio.get_running_loop()
        with ThreadPoolExecutor(max_workers=1) as pool:
            while True:
                try:
                    data = await self.reader.readexactly(1024)
                except asyncio.IncompleteReadError:
                    return
                if not (self.learner or self.only):
                    yield data
                    continue
                probability = float(self.room.stream_feed(samples(data)).probs[0])
                if self.learner:
                    if news := self.learner.feed(data, probability):
                        if "learned" in news:
                            self.learner = None
                            if news["learned"]:
                                self.choose(myvoice.enabled())
                        event(**news)
                    yield bytes(1024)  # Ends a sentence that was being said.
                    continue
                for block in await loop.run_in_executor(pool, self.only.push, data, probability):
                    yield block


async def audio(ears, detector, pipe):
    from collections import deque

    pre = deque(maxlen=8)
    recent = deque(maxlen=WINDOW)
    hits = quiet = new = 0
    async for data in ears.blocks():
        probability = float(detector.stream_feed(samples(data)).probs[0])
        recent.append(data)
        if not pipe.in_voice:
            pre.append(data)
            hits = hits + 1 if probability > 0.5 else 0
            if hits < 2:
                continue
            pipe.in_voice = True
            pipe.found = False
            quiet = new = 0
            while pre:
                yield pre.popleft(), 16000
        else:
            quiet = quiet + 1 if probability < 0.15 else 0
            hits += probability > 0.5
            if hits == SURE:
                pipe.announce()
            new += 1
            if pipe.resting and not pipe.found and (new >= EVERY and quiet < 2 or quiet >= 2 and new > quiet) and pipe.look(recent):
                new = 0
            yield data, 16000
        # A very brief sound may pass Silero without opening Freefall's energy gate.
        if pipe.in_voice and quiet == 10:
            # Silero has heard 320 ms of silence. Finish the energy gate's
            # hangover without waiting for another 180 ms of real audio.
            for _ in range(7):
                yield bytes(1024), 16000
                if not pipe.in_voice:
                    break
        if pipe.in_voice and quiet >= 20:
            for _ in range(17):
                yield bytes(1024), 16000
            if pipe.in_voice:
                pipe.in_voice = False
                pipe.hush()
        if not pipe.in_voice:
            hits = 0


async def main():
    hub = (
        Path.home()
        / ".cache/huggingface/hub/models--handy-computer--parakeet-unified-en-0.6b-gguf/snapshots"
    )
    path = next(hub.glob("*/parakeet-unified-en-0.6b-Q8_0.gguf"))
    reader = asyncio.StreamReader()
    await asyncio.get_running_loop().connect_read_pipe(
        lambda: asyncio.StreamReaderProtocol(reader), sys.stdin.buffer
    )
    with (
        transcribe_cpp.Model(path, backend="cpu") as model,
        model.session(n_threads=8) as session,
        model.session(n_threads=2) as frugal,  # Half the processor time of 8, for 60 ms more.
        transcribe_cpp.Model(root / "silero.gguf", backend="cpu") as detector,
        detector.vad_session(n_threads=1) as vad,
        detector.vad_session(n_threads=1) as room,
        ThreadPoolExecutor(max_workers=1) as pool,
    ):
        # Only Drive needs periodic recognition, to start steps mid-sentence.
        # Early recognition still runs inside pauses and can supply a local draft.
        pipe = LiveVoice(
            Speech(session, frugal, pool),
            None,
            early=True,
            partial_every_s=LiveVoice.pace,
            act_threshold=1.1,
            on_final=lambda text: pipe.say(text=text),
        )
        pipe.in_voice = pipe.told = pipe.resting = pipe.found = False
        pipe.looking = None
        Early.say = pipe.say  # The pipe makes its own Early, which doesn't know the pipe.
        loop = asyncio.get_running_loop()
        loop.add_signal_handler(signal.SIGUSR1, pipe.standby, True)
        loop.add_signal_handler(signal.SIGUSR2, pipe.standby, False)
        ears = Ears(reader, room)
        if "--control" in sys.argv:
            orders = int(sys.argv[sys.argv.index("--control") + 1])

            def order():
                lines = os.read(orders, 4096)  # The bar writes whole lines.
                if not lines:
                    loop.remove_reader(orders)
                for line in lines.splitlines():
                    ears.told(json.loads(line))

            loop.add_reader(orders, order)
        event(ready=True)
        await pipe.run(audio(ears, vad, pipe))


if __name__ == "__main__":
    asyncio.run(main())
