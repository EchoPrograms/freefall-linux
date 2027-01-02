# Contributing

## Set up

Install on Hyprland or Sway with `./install.sh`. The code runs from `~/.local/opt/freefall`, so run the script again
after a change. [docs/development.md](docs/development.md) has the tests, [docs/architecture.md](docs/architecture.md)
the layout.

CI runs shellcheck, a Python compile, a scan for personal data, an install with the offline tests, and the Android build.
Run the tests that fit your change before you send it.

## Style

- Python with the standard library first. No new dependency for a few lines.
- Small changes that keep the structure that is there. A file starts with a docstring that says what it is for.
- Comments say why, not what. Lines up to about 120 characters.
- A new branch of logic gets a small check in the matching `test_*.py`.
- A new feature of the Android app also goes into the web app (`phone/web`).
- Anything that acts on the desktop goes through the safety gate.
- A new ability, spoken command, button or setting also goes into the prompt (`PROMPT` or `ABOUT` in `gui/agents.py`), or
  Freefall does not know that it has it.

## Adding a desktop

Everything that differs between compositors is meant to live in `gui/compositor.py`, which today knows Hyprland and Sway.
Hyprland from 0.55 can take Lua dispatchers and from 0.57 takes only those; older versions take the classic ones.

- `kind()` says which one runs.
- `command()` gives the program that does a window action (focus, close, workspace, move, fullscreen, float, cycle,
  screen power, start a program).
- `query()` answers monitors, windows, the active window, pointer position, key bindings and layers in the shape of
  Hyprland's JSON.
- `lockers()`, `lock()` and `clear_lock()` handle the screen lock.

A new desktop also needs screen capture (`grim` needs wlroots-style capture), virtual keyboard and pointer input
(`freefall-wayland` and `wtype`), and a layer-shell surface for the bar. GNOME lacks these protocols, so it needs other
ways for all three. Add cases to `test_compositor.py`, which
runs against fake programs. `lab/sway.sh` runs the desktop layer for real on a headless Sway in Docker.

## Help wanted

- KDE Plasma, GNOME, X11 and Windows.
- arm64.
- Other languages: recognition, voices, and the English word lists (`ahead.py`, `standby.py`, `permission.py`).
- Testing on more distributions and hardware.

## Issues and pull requests

Do not post passwords, keys, tokens, recordings, screenshots with private content, or files from `~/.config/freefall`.
Read logs before you paste them: they can hold what you said.

Contributions are under the MIT licence of this project.
