"""The listener's side of "only listen to me": learn a voice, then remove everybody else's before speech is detected.

VoxLock (../voxlock) keeps the voice of the recording and silences the rest. It now and then silences the user too. So
what it silenced is compared with the user's voice print, and comes back if it was the user. All on this computer.
"""

import sys
from collections import deque
from pathlib import Path

import numpy as np

import myvoice

sys.path.append(str(Path(__file__).resolve().parents[1]))
BLOCK = 1024  # Bytes: 32 ms, one step of the speech detector.
SILENCE = bytes(BLOCK)
SPEECH, PAUSE, LONGEST = 190, 38, 940  # Blocks. 6 s of speech and then a pause of 1.2 s are wanted, within 30 s.
AWAKE = 31  # Blocks. The filter rests after 1 s without any speech in the room.
REFRESH = 94  # Blocks. 3 s in which only others spoke.
CHECK, SHORTEST = 31, 12  # Blocks with speech. Silenced speech is checked after 1 s, or at its end if it has 0.4 s.
BACK = 124  # Blocks. At most the last 4 s come back, so not a whole talk of others before the user joined in.
ALIKE = 0.35  # On 40 public voices: 94% of a user's sentences are above it, 1% of other people's.
CLEAR = 10  # dB the voice must stand out from the room.


def floats(data):
    return np.frombuffer(data, "<i2").astype(np.float32) / 32768


class Learner:
    """Records until enough speech was heard."""

    def __init__(self, mic):
        self.mic = mic
        self.audio = bytearray()
        self.speech, self.room = [], []
        self.quiet = 0

    def feed(self, data, probability):
        """What to tell the bar, or None while there is nothing new."""
        self.audio += data
        level = 10 * np.log10(np.mean(floats(data) ** 2) + 1e-10)
        if probability > 0.5:
            self.speech.append(level)
        elif probability < 0.15:
            self.room.append(level)
        self.quiet = 0 if probability > 0.5 else self.quiet + 1
        heard = len(self.speech)
        over = len(self.audio) >= LONGEST * BLOCK
        # What they still read aloud must not become a request.
        if heard >= SPEECH and (self.quiet >= PAUSE or over):
            if self.room and np.median(self.speech) - np.median(self.room) < CLEAR:
                return dict(learned=False, why="It is too loud here to learn your voice. Try again in a quieter place.")
            try:
                myvoice.keep(self.mic, bytes(self.audio))
            except OSError:
                return dict(learned=False, why="Your voice could not be saved.")
            return dict(learned=True)
        if over:
            return dict(learned=False, why="I did not hear enough speech. Check the microphone and try again.")
        if probability > 0.5 and heard % 8 == 0:
            return dict(learning=min(1, round(heard / SPEECH, 2)))


class VoicePrint:
    """What makes a voice this person's, as numbers. Two of the same person point the same way."""

    def __init__(self, path):
        import onnxruntime as ort

        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self.net = ort.InferenceSession(str(path), options)
        # 80 mel bands, computed the way Kaldi does, which the network was trained with.
        mel = lambda hz: 1127 * np.log(1 + np.asarray(hz) / 700)
        edges = np.linspace(mel(20), mel(8000), 82)
        at = mel(np.arange(257) * 16000 / 512)[:, None]
        up, down = (at - edges[:-2]) / np.diff(edges)[:-1], (edges[2:] - at) / np.diff(edges)[1:]
        self.bands = np.maximum(0, np.minimum(up, down))
        self.bands[256] = 0

    def __call__(self, audio):
        x = np.lib.stride_tricks.sliding_window_view(audio * 32768, 400)[::160]
        x = x - x.mean(1, keepdims=True)
        x = x - 0.97 * np.concatenate([x[:, :1], x[:, :-1]], 1)
        power = np.abs(np.fft.rfft(x * np.hamming(400), 512)) ** 2
        bands = np.log(np.maximum(power @ self.bands, 1.2e-7))
        bands = (bands - bands.mean(0)).astype(np.float32)
        v = self.net.run(None, {self.net.get_inputs()[0].name: bands[None]})[0][0]
        return v / np.linalg.norm(v)


class OnlyMe:
    """Lets only the voice of a recording through."""

    model = voice = None  # Loaded once, with the first recording.

    def __init__(self, recording):
        from voxlock.core import VoxLock, read_wav

        folder = Path(__file__).resolve().parents[1] / "voxlock"
        OnlyMe.model = OnlyMe.model or VoxLock(folder, threads=1)
        OnlyMe.voice = OnlyMe.voice or VoicePrint(folder / "voiceprint.onnx")
        audio, rate = read_wav(recording)
        if rate != 16000:
            raise ValueError("The voice recording must have 16 kHz.")
        self.stream = self.model.stream(audio[:, 0])
        # It takes the first voice it hears for the user's, so that has to be the user's. After others spoke it may no
        # longer let the user through, so it goes back to here. The quiet keeps it from expecting the user to go on
        # speaking: without it the first word of somebody else came through.
        self.stream.push(audio[:, 0])
        self.stream.push(np.random.default_rng(0).standard_normal(48000).astype(np.float32) * 5e-4)
        self.fresh = self.stream.h, self.stream.c
        blocks = audio[: len(audio) // 512 * 512, 0].reshape(-1, 512)
        loud = (blocks**2).mean(1)
        self.print = self.voice(blocks[loud > np.quantile(loud, 0.95) / 300].ravel())  # Without the pauses.
        self.alone = 0
        self.awake = 0
        self.silenced, self.spoken = [], []  # What was taken away: all of it, and only the speech in it.
        self.certain = False  # It was the user, so until the next pause everything comes through.
        self.before = deque(maxlen=8)
        self.out = b""

    def push(self, data, probability):
        """One block of the room in, the blocks of only the user out. probability: that anybody speaks in it."""
        self.awake = AWAKE if probability > 0.3 else self.awake - 1
        if self.awake <= 0:  # Nobody speaks: no work for the processor.
            self.before.append(data)
            self.refresh()
            self.certain = False
            self.silenced, self.spoken = [], []  # Else a later match would bring back what others said.
            return [SILENCE]
        room = b"".join(self.before) + data  # The start of a word is quieter than the detector notices.
        self.before.clear()
        if self.certain:
            return [data]
        mine = np.clip(self.stream.push(floats(room)), -1, 1)
        if np.mean(mine**2) > 1e-5:  # -50 dB
            self.alone = 0
            self.silenced, self.spoken = [], []
        else:
            self.alone += 1
            self.silenced = self.silenced[-BACK:] + [room]
            if probability > 0.5:
                self.spoken.append(data)
            if self.was_user(probability):
                self.certain = True
                back = b"".join(self.silenced)
                self.silenced, self.spoken, self.out = [], [], b""
                return [back[i : i + BLOCK] for i in range(0, len(back), BLOCK)]
        if self.alone >= REFRESH:
            self.refresh()
        self.out += (mine * 32767).astype("<i2").tobytes()
        blocks = [self.out[i : i + BLOCK] for i in range(0, len(self.out) - BLOCK + 1, BLOCK)]
        self.out = self.out[len(blocks) * BLOCK :]
        return blocks

    def was_user(self, probability):
        n = len(self.spoken)
        due = n % CHECK == 0 if probability > 0.5 else self.awake == AWAKE - 10 and n >= SHORTEST
        return due and n > 0 and self.voice(floats(b"".join(self.spoken[-3 * CHECK :]))) @ self.print > ALIKE

    def refresh(self):
        self.stream.h, self.stream.c = self.fresh
        self.alone = 0


if __name__ == "__main__":  # Self-check: what others said must not come back once the user is recognised.
    from types import SimpleNamespace

    me = OnlyMe.__new__(OnlyMe)
    me.stream = SimpleNamespace(h=0, c=0, push=lambda x: x * 0)  # Silences everybody.
    me.fresh, me.alone, me.awake, me.certain, me.out = (0, 0), 0, 0, False, b""
    me.silenced, me.spoken, me.before = [], [], deque(maxlen=8)
    me.print = np.ones(1)
    me.voice = lambda x: np.array([float(x[-1] > 0.2)])  # The user is the louder one.
    other, user = np.full(512, 3000, "<i2").tobytes(), np.full(512, 9000, "<i2").tobytes()
    say = lambda block, n, p=0.9: b"".join(b for _ in range(n) for b in me.push(block, p))
    assert not any(say(other, 200)) and not any(say(SILENCE, 40, 0))
    heard = say(user, 40)
    assert user in heard and other not in heard  # After a pause: nothing of the others.
    say(SILENCE, 40, 0)
    assert not any(say(other, 300))
    assert say(user, 40).count(other) <= BACK  # Without a pause: a few seconds at most.
    print("ok")
