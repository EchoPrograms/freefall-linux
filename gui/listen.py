"""Freefall voice pipeline with a local, warm Parakeet transcriber."""

import asyncio
import json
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
            event(candidate=task.result())


# Only this isolated transcription process uses the shorter lookahead.
voice.EarlyTranscriber = Early


def event(**values):
    print(json.dumps(values), flush=True)


def samples(data):
    return array("f", (x / 32768 for x in array("h", data)))


class Speech:
    def __init__(self, stt, executor):
        self.stt = stt
        self.executor = executor

    async def transcribe(self, pcm, rate):
        # Serialise partial and final jobs even if a partial is cancelled.
        return await asyncio.get_running_loop().run_in_executor(
            self.executor, lambda: self.stt.run(samples(pcm)).text.strip()
        )


class LiveVoice(VoicePipeline):
    pace = 0.45 if "--live" in sys.argv else float("inf")

    def standby(self, on):
        """Only finished sentences count then, so each one is recognised once."""
        self.early = not on
        self.partial_every_s = float("inf") if on else self.pace

    async def _addressed(self, text, partial=False):
        if partial:
            event(heard=text)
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
            event(speaking=False)
            self.events.clear()
            if self.partial_every_s < float("inf"):
                self.partial_every_s = self.pace


async def audio(reader, detector, pipe):
    from collections import deque

    pre = deque(maxlen=8)
    hits = quiet = 0
    while True:
        try:
            data = await reader.readexactly(1024)
        except asyncio.IncompleteReadError:
            break
        probability = float(detector.stream_feed(samples(data)).probs[0])
        if not pipe.in_voice:
            pre.append(data)
            hits = hits + 1 if probability > 0.5 else 0
            if hits < 2:
                continue
            event(speaking=True)
            pipe.in_voice = True
            hits = quiet = 0
            while pre:
                yield pre.popleft(), 16000
        else:
            quiet = quiet + 1 if probability < 0.15 else 0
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
                event(speaking=False)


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
        transcribe_cpp.Model(root / "silero.gguf", backend="cpu") as detector,
        detector.vad_session(n_threads=1) as vad,
        ThreadPoolExecutor(max_workers=1) as pool,
    ):
        # Only Drive needs periodic recognition, to start steps mid-sentence.
        # Early recognition still runs inside pauses and can supply a local draft.
        pipe = LiveVoice(
            Speech(session, pool),
            None,
            early=True,
            partial_every_s=LiveVoice.pace,
            act_threshold=1.1,
            on_final=lambda text: event(text=text),
        )
        pipe.in_voice = False
        loop = asyncio.get_running_loop()
        loop.add_signal_handler(signal.SIGUSR1, pipe.standby, True)
        loop.add_signal_handler(signal.SIGUSR2, pipe.standby, False)
        event(ready=True)
        await pipe.run(audio(reader, vad, pipe))


if __name__ == "__main__":
    asyncio.run(main())
