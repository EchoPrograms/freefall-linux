# Freefall for Linux

A voice assistant for the Linux desktop. A small floating bar listens to you, sees your screen, clicks and types for you,
hands bigger jobs to background agents, and remembers what you tell it. An Android app can be its microphone and screen
when you are away from the computer.

It builds on [walidboulanouar/freefall](https://github.com/walidboulanouar/freefall) 0.3.2. The input helper comes from
[colonelpanic8/freefall](https://github.com/colonelpanic8/freefall). This project is not affiliated with either.

## Status

Young software. It grew on one Hyprland laptop and was then made to install elsewhere. Expect rough edges.

| | |
| --- | --- |
| Hyprland | Supported. Where it was developed. |
| Sway | Supported, newer and less used. It cannot black out only the laptop screen. |
| GNOME, KDE, X11, Windows | Not supported yet. Help is welcome. |
| CPU | x86_64 only. |
| Installer | New and still being tested on Arch, Debian 13, Ubuntu 24.04 and Fedora. |
| Speech recognition | English. |

## What you need

- Linux with Hyprland or Sway, PipeWire and a systemd user session.
- A microphone.
- About 1.3 GB of downloads and 1.8 GB of disk, plus system packages.
- A model to think with, and your own account for it: the
  [Codex CLI](https://github.com/openai/codex) signed in to ChatGPT (the default model), or
  [Claude Code](https://claude.com/claude-code). Their limits and prices apply.
  A local model on an AMD NPU (FastFlowLM) is optional.

Speech is turned into text and back on your own computer.

## Install

    git clone https://github.com/EchoPrograms/freefall-linux.git
    cd freefall-linux
    ./install.sh

The script lists missing system packages and asks before it installs them with `sudo`. It puts the program in
`~/.local/opt/freefall`, adds a menu entry and systemd user units, and checks every download against a checksum.
Run it again after `git pull` to update. Your settings and models stay.

## First start

1. Sign in: `codex login`, or run `claude` once.
2. Start **Freefall** from your application menu, or run `~/.local/bin/freefall-gui`.
3. Add a key that stops it: [integrations/README.md](integrations/README.md). There is also a Waybar button there.
4. Click the microphone, wait for "Listening", and speak. Try "open my browser" or "what is on my screen?".

Start in **Guide** or **Dry run** mode (the mode button) if you want to see what it does before it controls anything.

If nothing happens: `journalctl --user -u freefall-guide -n 30`.

## Make it yours

Freefall fits itself to your system. Tell it, and it keeps it.

| Say or do | What happens | Kept in `~/.config/freefall/` |
| --- | --- | --- |
| "Remember that my notes are in Documents/notes" | A fact or wish, used in later sessions. "Forget ..." removes it. | `memory.json` |
| "My terminal is Alt plus T" | "Open terminal" presses your key. It must be a key that starts a program. | `launcher-keys.json` |
| "Remember: super plus x brings up my notes board" | A new command. | `abilities.json` |
| Open the arrow in the bar, type a name | The name that wakes it. | `guide-name` |
| "Change your voice", or right-click the speaker | Heart, Bella, Emma, Michael, Puck, George. | `guide-voice` |
| The speech speed slider under the arrow | Faster or slower speech. | `guide-speech-speed` |
| Click the model name | Switch between the models you have installed. | `guide-model` |
| "Can you go quicker?" | Codex fast mode (uses your plan faster). | `guide-fast` |

You can read and edit these files. `config.toml` there holds the Codex model and the path of `codex`.
The [guide](docs/guide.md) describes everything else, including lights through Alexa.

## Phone

The Android app talks to the Freefall on your computer over [Tailscale](https://tailscale.com). Put both devices on
your tailnet, then:

    ./install.sh --phone
    phone/android/sdk.sh      # fetches parts of Google's Android SDK and accepts its licence
    phone/android/build.sh    # needs a JDK (17 or newer), zip and unzip

Install `phone/android/build/Freefall.apk` on the phone (Android 13 or newer). No APK is published here: you build it
and sign it with your own key, made on the first build in `~/.local/share/freefall-phone`. **Back up that folder.**
Android only updates an app with one signed by the same key. See the [guide](docs/guide.md#on-the-phone).

## Privacy

| What | Goes to |
| --- | --- |
| Your voice | Nowhere. Recognised and spoken on your computer. |
| The text of what you say, screenshots while you speak or while it works, recent conversation, your memory | The model you chose: OpenAI (Codex) or Anthropic (Claude). Nobody with the local model. |
| Commands it wants to judge, and work you give to agents | Claude or Codex, also when the bar uses another model. |
| Orders for lights, if you set up Alexa | Amazon. |
| Phone audio and screen, if you use the app | Your own computer, through Tailscale. |
| Pictures you ask for by web address | That web server. |

There is no telemetry of its own. The programs it uses (Codex, Claude Code, Tailscale, FastFlowLM) have their own
terms and may report or check for updates. Screenshots are not cropped or blurred: close private windows, or click the
display button to switch screen sharing off.

## Safety

Freefall clicks and types as you, and runs commands as you. It asks before paying, sending, deleting for good,
passwords and similar. Those checks are guesses, not a sandbox. A model can misread you, and text on a web page can try
to steer it. Watch what it does, keep a stop key ready, and keep backups. You use it at your own risk (see
[LICENSE](LICENSE)).

## Uninstall

    ./uninstall.sh

It removes the program, its downloads and units, and asks before it deletes your settings and memory. System packages
stay.

## More

- [Guide](docs/guide.md): every feature
- [Architecture](docs/architecture.md): processes and files
- [Contributing](CONTRIBUTING.md) and [development](docs/development.md)
- [Third-party parts and licences](THIRD_PARTY.md)
