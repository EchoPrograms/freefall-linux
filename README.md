# Freefall

Freefall runs on Linux (Hyprland and Sway) and has an [experimental Windows 11 port](docs/windows.md) using WSL 2. It sits in a small bar, listens, looks at the screen, and
clicks and types for you.

![The Freefall bar while it listens](docs/media/bar.png)

The recordings below are of the real program, at normal speed unless marked. The voice is synthetic, and the pages and names are made
up. The line under each one is what was said. Click a recording for the video.

## Use a web page

It closes the cookie notice, compares the prices and adds both mugs.

[![Adding two mugs to a cart](docs/media/shop.gif)](docs/media/shop.mp4)

## Change your mind

A correction changes what it just did.

[![Swapping a mug after a correction](docs/media/steer.gif)](docs/media/steer.mp4)

## Fill in a form

[![Filling in a registration form without submitting it](docs/media/form.gif)](docs/media/form.mp4)

## Check what is on the screen

It marks what it found, and says or writes the answer.

[![Circling a wrong line and total on an invoice](docs/media/invoice.gif)](docs/media/invoice.mp4)

## Ask before paying

It asks before it pays, submits or deletes for good. Answer by voice or click.

[![Asking for approval before placing an order](docs/media/buy.gif)](docs/media/buy.mp4)

## Send a message

[![Sending a chat message](docs/media/message.gif)](docs/media/message.mp4)

## Dictate

It writes while you talk, applies corrections, and sends when you say so.

[![Dictating and correcting a prompt](docs/media/dictate.gif)](docs/media/dictate.mp4)

## Draw

[![Drawing a lighthouse over the screen](docs/media/draw.gif)](docs/media/draw.mp4)

## Hand work to an agent

A Claude or Codex agent works in the background while you do something else.

[![An agent builds a tip calculator and opens it](docs/media/agent.gif)](docs/media/agent.mp4)

## Type instead

![Typing a question into the bar](docs/media/bar-typing.png)

## Also

- Remembers facts, wishes and new commands you teach it: "Remember that my notes are in Documents/notes."
- Opens programs with your own key bindings, moves between windows and workspaces, runs commands.
- Keeps drafts and notes on a [notepad](docs/guide.md#notepad), edits them as you talk, and pastes them where you say.
- Goes on with a task that failed or was stopped when you say "continue", and remembers the last half hour of talk.
- Can [listen only to you](docs/guide.md#only-listen-to-me): other voices are removed on your computer.
- Works from an Android phone, which becomes its microphone, speaker and screen, or a control pad for the desktop.
- Goes on [on the phone alone](docs/guide.md#without-the-computer) when the computer is away: answers, notes, memory, Alexa, and
  requests that run once the computer is back.
- Works in a browser too, and shows and controls the computer's screen from there.
- Hides in a small tab at the side of the screen.
- Has six voices, a speech speed setting and a name you can change.
- Switches between Codex, Claude and local models, from any OpenAI-compatible server (Ollama, LM Studio, llama.cpp, vLLM).
- Controls lights and plays music through Alexa.

The [guide](docs/guide.md) describes all of it.

## Install

On Windows, follow the [Windows setup and limitations](docs/windows.md). The commands below install the Linux desktop version.

You need Hyprland or Sway on x86_64, a microphone, and the [Codex CLI](https://github.com/openai/codex) or
[Claude Code](https://claude.com/claude-code) signed in to your own account.

    git clone https://github.com/EchoPrograms/freefall-linux.git
    cd freefall-linux
    ./install.sh

Or download the [latest release](https://github.com/EchoPrograms/freefall-linux/releases/latest), unpack it and run its
`install.sh`.

Speech is recognised on your computer. The text of what you say and screenshots go to the model you choose. Freefall
clicks and runs commands as you, and it can make mistakes. Read [installing and first start](docs/install.md) for tested
systems, settings, privacy and safety.

## More

[Guide](docs/guide.md) · [Architecture](docs/architecture.md) · [Development](docs/development.md) · [Contributing](CONTRIBUTING.md) ·
[Third-party parts and licences](THIRD_PARTY.md)

Built on [walidboulanouar/freefall](https://github.com/walidboulanouar/freefall) 0.3.2, with the input helper from
[colonelpanic8/freefall](https://github.com/colonelpanic8/freefall). Not affiliated with either.
