# Architecture

## Processes

    freefall-guide.service   gui/app.py        the bar, GTK on system Python
      |- gui/guide.py        bundled Python    model worker: desktop actions, safety gate, providers
      |- gui/listen.py       .venv             microphone to text (Silero, Parakeet)
      |- gui/speak.py        .venv             text to speech (Kokoro)
      |- pw-cli, parec, paplay                 private echo canceller, record, play
    freefall-crew            gui/crew.py       background agents and commands; outlives the bar
    freefall-curtain.service gui/curtain       blacks out a built-in screen (Hyprland)
    freefall-keyboard.service gui/curtain_keyboard.py  keeps an ASUS keyboard dark meanwhile
    freefall-phone.service   gui/phone.py      link to the Android app and the web app over Tailscale

The bar talks to its worker over stdin and stdout (JSON lines), to the crew over `$XDG_RUNTIME_DIR/freefall-guide/crew.sock`,
and to the phone daemon over `phone.sock` there.

## Files in gui/

| Area | Files |
| --- | --- |
| Bar | `app.py`, `overlay.py` (drawings, text), `tab.py` (the bar hidden), `padbox.py` (the notepad on screen), `details.py`, `panel.py` (agents), `captions.py`, `style.css` |
| Desktop | `compositor.py` (Hyprland and Sway), `desktop.py` (input), `access.py` (accessibility tree), `launch_app.py`, `screens.py` (capture), `lockscreen.py`, `laptop_screen.py` |
| Models | `guide.py`, `native.py` (Drive, on Freefall's session and brain), `claude_cli.py`, `local.py` (any OpenAI-compatible server), `local_models.py` (its address and models), `npu.py` (optional: runs FastFlowLM), `conversation.py`, `effort.py`, `fastvoice.py`, `spend.py`, `usage.py` |
| Speech | `listen.py`, `speak.py`, `standby.py`, `name.py`, `dictate.py`, `ahead.py` (act while you speak), `myvoice.py` and `onlyme.py` (only your voice) |
| Skills | `abilities.py`, `shortcuts.py`, `memory.py`, `transcript.py` (the conversation), `notepad.py`, `alexa.py`, `sketch.py`, `picture.py`, `textmark.py` (words on screen), `shell.py` (background commands) |
| Safety | `permission.py` (what asks first), with Freefall's gate |
| Plugins | `plugins.py` (host and sandbox, run by the crew), `plugin_menu.py` (in the bar), `plugins/` (those that come with it) |
| Agents | `crew.py`, `workers.py` (Codex, Claude Code), `t3.py` (T3 Code), `agents.py` (the commands the model gives), `hooks.py` (waiting for something) |
| Phone | `phone.py` (daemon), `remote.py` (inside the bar) |
| Phone without the computer | in `phone/android/src`: `Local.java` (the agent and its tools), `Codex.java` (sign-in and model), `Alexa.java`, `Voice.java` (Android's speech), `Store.java` (notes, memories, waiting requests), `Deliver.java` (hands them over with the app closed) |
| Web app | `web.py` (HTTPS and WebSocket), `control.py` (mouse and keyboard), `webapp.py` (the bar's menu) |

Each file starts with a short description of what it does.

## Around gui/

- `squashfs-root/`: Freefall 0.3.2 from its AppImage. Its `freefall` package gives the session, parser, providers and gate.
- `hypr/freefall-wayland`: virtual pointer and keyboard. `wtype` types text.
- `voxlock/`: keeps your voice and removes the others. The code is here, `install.sh` downloads its models.
- `.venv/`, `kokoro/`, `silero.gguf`, and Parakeet in the Hugging Face cache: speech.
- `phone/`: the Android app, the web app in `web/`, and [the protocol](../phone/PROTOCOL.md).
- `lab/`: a disposable desktop and the task suite.

## User data

`~/.config/freefall/` holds settings, memory and taught commands. `~/.local/state/freefall/` holds agent state, the
conversation, the notepad and, in `later.json`, which requests from the phone were started.
`~/Freefall/` holds what agents make. `~/.local/share/freefall-phone/` holds your app signing key.
