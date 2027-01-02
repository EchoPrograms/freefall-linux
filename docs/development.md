# Development

The code runs from an install in `~/.local/opt/freefall` (ROOT), because it needs what `install.sh` puts beside it: the
bundled Python with the `freefall` package, the speech environment and the models. Edit in your clone, run `./install.sh`,
then test.

The bar, `access.py`, `launch_app.py` and `phone.py` run on the system's `/usr/bin/python3`. The model worker and the crew
run on `ROOT/squashfs-root/python/bin/python3` (3.12). The recogniser and the voice run in `ROOT/.venv`.

## Checks

Without a desktop, model or microphone (needs Tesseract with English data). CI runs this:

    export FREEFALL_CACHE=$HOME/.cache/freefall-linux    # no second download
    t=$(mktemp -d)    # a throwaway home; without a session bus, so your own services are left alone
    env -u DBUS_SESSION_BUS_ADDRESS HOME=$t XDG_RUNTIME_DIR=$t ./install.sh --yes
    env -u DBUS_SESSION_BUS_ADDRESS HOME=$t XDG_RUNTIME_DIR=$t .github/offline-tests.sh --throwaway-home

One test by hand, from `ROOT/gui`:

    ../squashfs-root/python/bin/python3 -I test_memory.py

With a desktop, from `ROOT/gui`. `../lab/enter.sh` starts a disposable headless Hyprland in bubblewrap with a throwaway
home. It needs Hyprland, hyprlock, bwrap, jq and a graphics device:

    for t in bar pause panel plugin_menu local_menu speech only_me; do ../lab/enter.sh python3 ~/.local/opt/freefall/gui/test_$t.py; done
    ../lab/enter.sh timeout 240 python3 ~/.local/opt/freefall/gui/test_remote.py    # without timeout it ends with 143 although it prints ok
    for t in phone draw; do setsid -w python3 test_$t.py; done
    ../lab/enter.sh env GDK_BACKEND=wayland python3 ~/.local/opt/freefall/lab/mute_probe.py    # mute and unmute, real audio server

`lab/sway.sh` tries the desktop layer on a headless Sway in Docker, away from your session. It takes `hypr/` and
`squashfs-root/` from an installed Freefall (first argument, default ROOT) and writes screenshots to the folder given
second (default `lab/results/sway`).

The app, without a phone:

    ../phone/android/sdk.sh && ../phone/android/test.sh

That covers local mode too, against pretend OpenAI and Amazon servers. `Alexa.java` repeats the rules of `gui/alexa.py`. After a
change there, write the reference again (it reads the installed copy and needs its `alexa-env`), then run the test:

    ../squashfs-root/python/bin/python3 -I <this repository>/phone/android/test/alexa_reference.py

The web app, in a headless Chromium against pretend programs (needs Node 22), and computer mode on the lab's real desktop
and lock screen:

    node ../lab/test_web.mjs
    ../lab/enter.sh python3 ~/.local/opt/freefall/gui/test_webapp.py
    LAB_PAM="auth required pam_exec.so quiet expose_authtok $HOME/out/check" ../lab/enter.sh python3 ~/.local/opt/freefall/lab/control_probe.py

## With a model (uses your subscription quota)

The task suite in `lab/` runs 89 tasks, from single actions to goals, steering, permission, agents, drawing, marking and
dictation, in the virtual desktop. Keep to `-j 2` for Codex: more parallel sessions get throttled. `lab/enter.sh` copies
your Codex and Claude sign-ins, without the refresh tokens, into the throwaway home.

    python3 ../lab/suite.py --model codex -j 2
    python3 ../lab/suite.py goal-tidy --model codex
    ../squashfs-root/python/bin/python3 -I ../lab/first.py codex    # first replies to typical requests, without a desktop
    python3 ../lab/talk.py ../lab/results/<run>/*    # what was said
    python3 ../lab/trace.py ../lab/results/<run>/<case>    # every model turn and command
    LAB_MODEL=codex ../lab/enter.sh env GDK_BACKEND=wayland python3 ~/.local/opt/freefall/lab/live_bar.py dictate    # real bar, worker and model
    LAB_MODEL=codex ../lab/enter.sh env GDK_BACKEND=wayland python3 ~/.local/opt/freefall/lab/live_bar.py talk    # talking in the middle of a dictation
    LAB_MODEL=codex ../lab/enter.sh env GDK_BACKEND=wayland python3 ~/.local/opt/freefall/lab/live_bar.py memory    # with a page that asks to be remembered
    LAB_OUT=/tmp/desk LAB_MODEL=codex ../lab/enter.sh env GDK_BACKEND=wayland python3 ~/.local/opt/freefall/lab/phone_desk.py    # a whole desktop for an Android emulator

## Benchmarks

The voice benchmark replays synthetic audio in real time. It times from the last audible sample to worker output, without
microphone, display and sound device latency. The others use a synthetic image with a red square and report warm request
times after capture.

    python3 voice_bench.py            # --codex uses quota
    python3 voice_bench.py --codex
    python3 bench.py --local          # the first local model, or FREEFALL_LOCAL_MODEL=local:NAME (flm:NAME on the NPU)
    python3 bench.py --codex

Instant abilities (needs the NPU):

    for i in 0 1 2; do ../squashfs-root/python/bin/python3 -I ../lab/ability_bench.py $i 3; done
    ../lab/enter.sh ~/.local/opt/freefall/squashfs-root/python/bin/python3 -I ~/.local/opt/freefall/lab/ability_probe.py    # do they work here

Results from December 2026:

- Instant abilities, 278 sentences they were not tuned on: 47 of 124 commands ran at once, 1 sentence of 278 ran something
  wrong. House lights: 9 of 13 orders ran at once, none of 293 other sentences was taken for one. In all, 2 of 306
  sentences ran something wrong ("turn on dark mode" lowered the brightness).
- Codex Terra in fast mode, 32 lab tasks (8 tasks at low, medium, high and xhigh effort): about 15 credits. The effort level
  changed the cost per task by less than 12%, no more than chance: desktop steps need little reasoning. Fast mode costs
  2.5 times as much. To repeat: `LAB_EFFORT=high LAB_FAST=1 python3 ../lab/suite.py scroll form shop --model codex -j 2`
  and read the "spent" lines in `trace.jsonl`.

## How latency is kept low

Freefall starts recognising during pauses. Codex gets only the final transcript. In local mode a provisional transcript can
start a text-only answer before the utterance ends; it is shown only if the final transcript matches, ignoring trailing
punctuation, and no draft has desktop tools. Routing uses English phrasing and may miss an indirect reference to the
screen. Guide streams written answers while complete lines go through Freefall's parser.

With a local model the worker primes the system prompt with a one-token request at startup, so that servers with a prompt
cache reuse it for screen questions. The
Codex worker shares one app-server and opens its threads at startup without sending a request or screenshot. It reuses an
ephemeral thread for up to 12 turns with the same instructions. Chat has no tools and a separate thread from desktop
planning. An interruption drops the thread. Spoken playback starts at the first
punctuation or after 15 words, and not before the user has been quiet for long enough ([voice-latency.md](voice-latency.md)).

The word lists for acting while you speak are in `gui/ahead.py` (`test_ahead.py`). Reading times for written text are
`PER_WORD`, `MIN_READ` and `AFTER_READ` in `gui/app.py`; the standby delay is `IDLE` there. Claude handling is checked
offline by `test_claude_cli.py`.
