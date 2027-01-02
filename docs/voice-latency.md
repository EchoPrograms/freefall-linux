# From your last word to Freefall's first sound

Research and changes, 2 January 2027. No microphone or speaker was used.

## What was changed

**The voice reads whole phrases.** An answer is cut only at punctuation. After 15 words without any, it is cut before a word like
"that" or "and". Kokoro plans the melody for the whole phrase and then makes the sound in pieces, so the first is ready after
about 0.3 s. Before, five words without a melody of their own took about 0.45 s. The voices are the same.

**It waits through pauses.** The model still starts about 0.4 s after your last word. Nothing is said or done until you have been
quiet for about 1.4 s, or 2 s if the recogniser wrote no full stop (`SETTLE` and `DOUBT` in `gui/app.py`). If you go on before
that, or before the answer is heard, both halves become one request.

- "Stop" and answers to a yes-or-no question never wait. Nor do instant commands, like the lights or opening an app.
- Once a task has acted, new words go to it as before, because asking again would do things twice.
- A cough in that time starts the request again, which costs about a second and some tokens.

Median of six questions to Terra, ms after the last audible sound:

| | Before, two runs | Now, one run |
|---|---|---|
| First word of the answer | 1101 and 1478 | 1280 |
| Voice ready after the text | 448 and 358 | 293 |
| **First sound** | **1658 and 1987** | **1831** |

So it is about as fast as before, now with whole phrases and the wait. The model is the largest part, and varies most.

**Checked:** in 24 sentences by four voices, the recogniser understood the sound in pieces as well as the sound in one go. Every piece was
ready before the one in front of it had been played. Nobody has judged it by ear yet.

**Corrected since the research:** the smaller fp16 and int8 models are not worth it. Measured again, fp16 was no faster, and int8
changed the sound. Pocket TTS is no longer needed for the speed.

What follows is the research from before the change.

## Short answer, before the change

- **The odd inflection comes from `SpeechStream` in `gui/speak.py`.** While an answer streams in, it sends the first
  piece to the voice after five words, even in the middle of a phrase. The voice then speaks a fragment as if it were
  a whole utterance, with a hole after it.
- **Waiting for the whole sentence fixes that, but costs about 0.65 to 0.85 s** with the voice used now.
- **A voice that streams its sound wins it back.** Pocket TTS starts after about 0.1 s with the whole sentence known.
- **The model is the largest wait.** Haiku answered about 0.6 s sooner than Terra here, but more loosely.
- **Your pauses:** a pause of 0.6 s or more always ended the sentence in the test. Waiting longer before *speaking*,
  while thinking has already started, costs little or nothing.

## Where the time goes

Median of six spoken questions, in ms after the last audible sound. Made speech through the real listener, worker and
voice, without the screen. The microphone, sound device and playback buffer come on top.

| | Terra | Haiku |
|---|---|---|
| Words recognised | 397 | 397 |
| First word of the answer | 1101 | 525 |
| First five words (or earlier punctuation) there | 1198 | 596 |
| First sentence there | 1522 | 677 |
| **First sound now** | **1658** | **1021** |
| First sound, whole sentence, same voice | 2314 | 2023 |
| First sound, whole sentence, Pocket TTS (calculated) | 1618 | 773 |

- Six questions per model. A second Terra run was slower: first sound 1987 ms now, 2856 ms with the whole sentence. So the
  size of the steps is reliable, small differences are not.
- Medians are taken per row, so a column does not add up exactly.
- Haiku gains part of its lead by drafting during the pause, which Terra does not do. Its first sentences were also longer.
- Requests that need the screen are slower: 1.2 s to the first word alone, over 8 recorded Terra calls.
- The Pocket TTS row adds its measured 96 ms to the time the first sentence was complete. It was not run inside Freefall.

## The inflection problem

`SpeechStream.feed` cuts at `i >= (13 if self.prefix else 5)`. "The capital of Denmark is" goes off alone, then
"Copenhagen, which is also its largest city."

Same words, cut against whole, 8 sentences in 2 voices (medians):

| | Cut as now | Whole sentence |
|---|---|---|
| Silence at the cut | 235 ms | 45 ms |
| Length of the words before the cut | 13% longer | |

- The words before the cut were longer in 13 of 16 cases, and the pause clearly longer in 11 of 16.
- I expected a stronger fall of the pitch before the cut. **The measurement did not show that.** In 5 of 8 sentences
  the whole version fell further. The unnatural pause and the drawn-out words are what is proven.
- This was not a listening test.

| Fix | Melody | First sound, Terra | Verdict |
|---|---|---|---|
| A. Cut only at punctuation, never at a word count | Right | about +0.65 to 0.85 s | Safe, slow |
| B. A, with a smaller Kokoro (fp16 or int8) | Right | about +0.45 s (estimate) | Good first step |
| C. A, with Pocket TTS | Right | about the same as now | **Best, more work** |
| D. Keep the cut, shorten the silence | Still wrong | none | No |

**Smaller Kokoro.** A 3.9 s sentence took 893 ms with the installed model, 654 ms as fp16 and 611 ms as int8. More threads
did not help much. The q8f16 file crashed the runtime. The sound quality of the smaller ones was not judged.

**Pocket TTS.** First sound after 95 to 98 ms, and it makes sound about 3 to 4 times faster than it plays, on two
threads. What to know before choosing it:

- Its voices are different. The current ones would go.
- It has no documented speed setting, so the speed slider needs time-stretching.
- The Python version took 1.1 GB with PyTorch. Official standalone binaries without Python exist, and sherpa-onnx can
  run it; neither was tested here.
- The code is MIT, the weights CC BY 4.0. Each voice has its own licence, to be checked first.

Long first sentences need a limit under every fix: after about 15 words take the last comma, and only without one cut
between words.

## Waiting through your pauses

The installed listener got 15 real sentences with their longest pause set to a fixed length:

| Pause | 0.25 s | 0.4 s | 0.6 s | 0.8 s | 1.2 s |
|---|---|---|---|---|---|
| Sentence split in two | 0 of 15 | 10 of 15 | 15 of 15 | 15 of 15 | 15 of 15 |

Today Freefall waits longer (1.5 s) only if the words end in something like "the" or "and" (`unfinished` in
`gui/ahead.py`). That caught 1 of 45 pauses in real sentences. Otherwise, if you go on speaking, the first answer is cancelled
and the second half is asked as a new request. The first half is then only part of the conversation.

Ways to notice that you are not done:

| Signal | Notices a pause in real sentences | Waits needlessly at a real end | Cost |
|---|---|---|---|
| Word list, as now | 2% | 0% | none |
| **No full stop from the recogniser** | **69%** | **27%** (20% for short commands) | none |
| Smart Turn 3.2 at 0.5 | 30% | 18% | 45 ms, 9 MB |
| Smart Turn 3.2 at 0.9 | 55% | 40% | 45 ms, 9 MB |

- The real sentences are people reading books aloud (LibriSpeech, 45 for the first two rows, 60 for Smart Turn).
  Spontaneous speech will differ. The short commands were made by a voice model.
- Smart Turn's authors report 94% for English on their own data. It did much worse here. Its input was checked against
  the official code.
- No signal is good enough to rely on alone.

**Recommended:** separate thinking from speaking.

1. Start thinking after about 0.4 s of silence, as now.
2. Do not speak or act until there have been 1.2 s of silence, or 1.8 s if there is no full stop or the word list says so.
   These are starting values to tune with real use.
3. If you go on before that, cancel quietly and **join both halves** into one request.
4. "Stop", "cancel" and answers to a yes-or-no question skip the wait.

With Terra the first sound comes after about 1.6 s anyway, so the 1.2 s are free and only the longer wait adds about
0.2 s. With Haiku and Pocket TTS the sound could come after 0.8 s, and the wait would set the pace: about 0.4 s added. That
is the real limit: **an assistant that waits through a one-second pause cannot answer faster than one second.** Commands
that act on the screen or the lights would feel the wait most.

Cost: a cancelled start uses some tokens. That already happens today.

## Repeat the measurement

Run from `lab/` of an installed copy, with the computer otherwise idle. It uses a little quota.

    ../squashfs-root/python/bin/python3 -I voice_e2e.py            # Terra
    ../squashfs-root/python/bin/python3 -I voice_e2e.py --claude   # Haiku
    ../.venv/bin/python ../gui/test_voice.py                       # the voice alone

The scripts behind the older tables are in commit 57b9f1b.

## Sources

- [Smart Turn model](https://huggingface.co/pipecat-ai/smart-turn-v3) and [its published accuracy](https://www.daily.co/blog/announcing-smart-turn-v3-with-cpu-inference-in-just-12ms/)
- [Pocket TTS](https://github.com/kyutai-labs/pocket-tts) and [its weights](https://huggingface.co/kyutai/pocket-tts-without-voice-cloning)
- [Smaller Kokoro models](https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX)
- [Deepgram on cutting text for speech](https://developers.deepgram.com/docs/tts-text-chunking): sentence ends keep the melody natural
