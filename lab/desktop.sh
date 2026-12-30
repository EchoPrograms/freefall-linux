#!/usr/bin/env bash
# Inside the sandbox: start a headless Hyprland, then run the given command.
set -eu
# Same size, layout and workspaces as the real desktop.
cat > ~/hypr.lua <<'C'
hl.monitor({ output = "", mode = "1920x1200@60", position = "0x0", scale = 1 })
hl.config({
    general = { gaps_in = 0, gaps_out = 0, border_size = 0, layout = "dwindle" },
    animations = { enabled = false },
    decoration = { blur = { enabled = false }, shadow = { enabled = false } },
    misc = { disable_hyprland_logo = true, disable_splash_rendering = true,
             focus_on_activate = false, disable_watchdog_warning = true },
    ecosystem = { no_update_news = true, no_donation_nag = true },
})
hl.bind("ALT + T", hl.dsp.exec_cmd("kitty"))
C
cat > ~/.zshrc <<'C'
PS1='%~ %# '
C
mkdir -p ~/.config/kitty ~/.mozilla/firefox/lab
export MOZ_LEGACY_PROFILES=1  # Use the lab profile, not a new one per install.
# A profile that is past every first-run page. profile.sh makes it.
[ -d ~/.local/opt/freefall/lab/profile ] && cp -R ~/.local/opt/freefall/lab/profile/. ~/.mozilla/firefox/lab/
echo 'confirm_os_window_close 0
update_check_interval 0' > ~/.config/kitty/kitty.conf
printf '[Default Applications]\nx-scheme-handler/http=firefox.desktop\nx-scheme-handler/https=firefox.desktop\ntext/html=firefox.desktop\ninode/directory=org.kde.dolphin.desktop\ntext/csv=libreoffice-calc.desktop\n' > ~/.config/mimeapps.list
printf '[Profile0]\nName=lab\nIsRelative=1\nPath=lab\nDefault=1\n[General]\nStartWithLastProfile=1\nVersion=2\n' > ~/.mozilla/firefox/profiles.ini
cat > ~/.mozilla/firefox/lab/user.js <<'C'
user_pref("browser.aboutwelcome.enabled", false);
user_pref("browser.shell.checkDefaultBrowser", false);
user_pref("datareporting.policy.dataSubmissionEnabled", false);
user_pref("toolkit.telemetry.reportingpolicy.firstRun", false);
user_pref("browser.startup.homepage_override.mstone", "ignore");
user_pref("termsofuse.bypassNotification", true);
user_pref("app.normandy.enabled", false);
user_pref("browser.sessionstore.interval", 1000);
user_pref("browser.tabs.warnOnClose", false);
C
# Hyprland needs a parent display, so a headless cage provides one.
host=~/.local/opt/freefall/lab/host/usr
WLR_BACKENDS=headless WLR_LIBINPUT_NO_DEVICES=1 LD_LIBRARY_PATH=$host/lib \
    "$host/bin/cage" -- env -u LD_LIBRARY_PATH HYPRLAND_NO_SD_VARS=1 Hyprland --config ~/hypr.lua > ~/hypr.log 2>&1 &
for _ in $(seq 100); do
    sig=$(ls "$XDG_RUNTIME_DIR/hypr" 2>/dev/null | head -n1) && [ -n "$sig" ] && [ -S "$XDG_RUNTIME_DIR/wayland-1" ] && break
    sleep 0.1
done
export HYPRLAND_INSTANCE_SIGNATURE=$sig WAYLAND_DISPLAY=wayland-1  # wayland-0 is cage.
for _ in $(seq 50); do hyprctl -j monitors 2>/dev/null | jq -e length >/dev/null 2>&1 && break; sleep 0.1; done
# The rule above can lose to the size of the host window.
hyprctl eval "hl.monitor({ output = '$(hyprctl -j monitors | jq -r '.[0].name')', mode = '1920x1200@60', position = '0x0', scale = 1 })" >/dev/null 2>&1 || true
# A real desk always has a mouse and keyboard. Without them, apps miss the
# first event of every virtual device Freefall creates.
tail -f /dev/null | ~/.local/opt/freefall/hypr/freefall-wayland --output "$(hyprctl -j monitors | jq -r '.[0].name')" >/dev/null 2>&1 &
sleep 0.2
hyprctl dismissnotify >/dev/null 2>&1 || true
"$@"
