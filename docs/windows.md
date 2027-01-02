# Windows 11 x64 preview

Freefall runs its bar, speech recognition, voices, models, permissions, agents, notes and phone service inside a WSL 2 distribution. A Windows Python helper captures and operates the signed-in Windows desktop. No separate Linux desktop or compositor is needed. This preview requires WSLg, systemd user services and Windows interop. The helper tests run on a Windows CI runner. The combined bar and helper have been exercised under Wine with a virtual X11 display. A complete install on Windows hardware remains unverified.

## Install

1. Use an ordinary Windows account. Install 64-bit Python 3.12 with the Python launcher. In PowerShell, check that `py -3.12 --version` works.
2. Set up Ubuntu 24.04 under WSL 2. For a fresh installation, run `wsl --install -d Ubuntu-24.04` from an administrator terminal, restart if prompted and create your Linux user. Set the intended distribution as default with `wsl --set-default Ubuntu-24.04`. The launcher always uses the current default distribution.
3. Inside Ubuntu, install and sign in to Codex or Claude Code. Check that `command -v codex` or `command -v claude` prints the path to the Linux CLI. Make it available on the WSL login PATH. Test `systemctl --user show-environment`, `echo "$DISPLAY"` and `ls /mnt/wslg`. Use a regular Linux user with sudo access for package installation.
4. From PowerShell in a checkout on the Windows drive, run the following command. Setup installs packages using sudo in Ubuntu and downloads the same models used on Linux. Allow space for the Python environments, model downloads and cache.

       .\windows\install.ps1

5. Open **Freefall** from Start. Leave the minimized launcher running. It owns the Windows connection. Close the bar to finish, or stop the guide and phone services from WSL to end the companion session too.

To install with phone startup, use `.\windows\install.ps1 -Phone`. Install and sign in to Tailscale **inside the distribution** for phone and browser access. Pair with the distribution's Tailscale name using the [phone instructions](guide.md#on-the-phone). Use a distinct device name if the Windows host also runs Tailscale. The Android APK and browser protocol are unchanged. Paired clients can operate the unlocked Windows desktop. Windows sign-in and secure prompts require local interaction.

## First run and checks

- Begin with Dry run and typed input. Switch to Guide and ask for a label on a visible object. Verify that the overlay and captured monitor agree, particularly with mixed DPI. Then try Drive with an empty Notepad window. Check Stop and confirm that dictation only sends when asked.
- Allow desktop microphone access in Windows. WSLg routes capture and playback through PulseAudio. Test with headphones first. When PulseAudio with WebRTC and tunnel modules is installed in Ubuntu, Freefall starts a private echo canceller for the microphone and its own replies. If these modules cannot start, audio goes through WSLg directly. Check `$XDG_RUNTIME_DIR/freefall-guide/echo.log` in Ubuntu for filter startup errors. Verify mute, standby, wake, interruption, enrollment and speech speed on your own microphones.
- Keep the desired monitor focused at launch. Restart the bar after display changes. The helper uses Windows UI Automation, OCR, native input and the Windows clipboard. Open applications by their Start menu names, the default browser as "browser", and folders in your Windows home folder by name. An application that is already open comes to the front, unless Freefall goes on to type in it. You can teach Windows+E, Windows+I and single-letter or digit hotkeys registered on Desktop or Start menu shortcuts. The floating window command toggles maximize and restore.
- Shell commands run under Bash in WSL. Agent projects live under `~/Freefall` in that distribution. The folder button of an agent opens it in Explorer. Use WSL paths such as `/mnt/c/Users/...` for host files. The default agent drivers use T3 in the distribution or the direct Codex and Claude workers. WSL interop also lets reviewed Bash commands call Windows tools such as PowerShell.
- Existing WSL settings, memory and task data use the [Linux locations](architecture.md#user-data). A fresh distribution starts with its own profile. Use the Linux Alexa setup there. Keep provider sign-ins and phone pairing private. The desktop helper runs as the Windows user and accepts requests through the launcher's local pipes. Other processes running as the same WSL user can also access its private socket.
- For native FastFlowLM, install `flm.exe` on the Windows PATH before setup, download the Qwen model there and use WSL mirrored networking for Windows loopback access. For the optional d3:lite model, also set `Environment=FREEFALL_WINDOWS_D3=1` under `[Service]` using `systemctl --user edit freefall-guide`. Restart Freefall. These paths need validation on compatible AMD hardware. Local mode has no cloud fallback.
- Screen blanking needs a single identifiable built-in WMI panel and Windows capture exclusion. It draws a black window and leaves the session unlocked. It does not turn off the physical backlight or manage the ASUS keyboard light. Local input or a screen-on command restores it. Hardware brightness, desktop switching, media sessions, capture exclusion, lid behavior and remote sessions vary by device and OS policy. Test on a non-sensitive desktop. Never rely on the curtain as a lock.

## Keys and notifications

Setup adds **Freefall microphone** and **Stop Freefall** to Start. To always have a key that stops it, open the file location of the entry, then set **Shortcut key** in its properties. Updates keep the keys you set. Phone pairing codes appear as Windows notifications while the desktop is unlocked. Do Not Disturb hides them; `python3 ~/.local/opt/freefall/gui/phone.py pair` in Ubuntu prints a code instead.

## Use T3 Code installed on Windows

Run `.\windows\install.ps1 -WindowsT3` to opt in. Add `-Phone` to keep phone startup enabled. Start T3 Code on Windows and enable its command line. The installer looks for `%USERPROFILE%\.t3\bin\t3.exe` or `t3.exe` on PATH. This integration needs WSL mirrored networking, T3's local HTTP server and its runtime descriptor in `%USERPROFILE%\.t3\userdata\server-runtime.json`. No new network listener is opened by Freefall for T3.

New default agent folders now live in `%USERPROFILE%\Freefall`, also accessible through the Windows drive mount in WSL. Previous projects remain where they were. Freefall translates workspace paths, can adopt existing threads and uses the registered T3 link handler to open them. Direct workers still require their own WSL sign-ins when T3 is unavailable. Rerun setup without `-WindowsT3` to return to WSL-only T3 discovery. Finish active agents before switching installations.

## Troubleshooting and removal

Run `%LOCALAPPDATA%\Freefall\Freefall.cmd` in Command Prompt for launcher errors. In Ubuntu, inspect `journalctl --user -u freefall-guide -u freefall-phone -n 60`. For the microphone check `pactl info` and `pactl list short sources`. If a provider is missing, reinstall from a shell with the correct PATH. Freefall uses the account that installed it.

The launcher also accepts `toggle`, which opens Freefall or turns its microphone on and off, and `stop`, which closes both services. To stop both services, run `wsl --exec systemctl --user stop freefall-guide freefall-phone` in PowerShell. Rerun the installer to update. To remove the application, run `.\windows\uninstall.ps1` from the same checkout with the same WSL distribution selected. This keeps your settings, memory, notes, agent work, WSL distribution, Python and system packages. The Linux and Windows launchers share a single Freefall installation inside that distribution.

## Developer checks

Run `py -3.12 windows\test_host.py` with the Windows dependencies installed, or use the installed runtime at `%LOCALAPPDATA%\Freefall\runtime\Scripts\python.exe`. The offline Linux suite includes the Windows routing and gate-context test. Before a Windows release, repeat the guide scenarios on a clean PC with a live microphone, both provider CLIs, mixed displays, a paired phone and a real lock/unlock cycle. Check that no screen data or input crosses the lock boundary.
