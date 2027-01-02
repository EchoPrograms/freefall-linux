#!/usr/bin/env bash
# Run a command inside a disposable desktop. It sees the installed Freefall
# read-only, a throwaway home folder and a headless Hyprland. It cannot see
# your files, browser profile, session bus, display or input devices.
set -eu
lab=$(cd "$(dirname "$0")" && pwd)
root=$(dirname "$lab")
home=$(mktemp -d /tmp/freefall-lab.XXXXXX)
trap 'rm -rf "$home"' EXIT
mkdir -p "$home"/{.config/freefall,.local/bin,.local/share,.local/opt/freefall,.claude,.codex,out} "$home"/{Downloads,Documents,Pictures}
# Model sign-ins only, without the refresh tokens: a refresh in here would log you out.
jq 'del(.claudeAiOauth.refreshToken)' ~/.claude/.credentials.json > "$home/.claude/.credentials.json" 2>/dev/null || true
jq '.tokens.refresh_token = ""' ~/.codex/auth.json > "$home/.codex/auth.json" 2>/dev/null || true
chmod 600 "$home"/.claude/.credentials.json "$home"/.codex/auth.json
printf 'provider = "chatgpt:gpt-6.1-terra"\ncodex_bin = "%s"\ndecider = "local"\n' "$(command -v codex || echo codex)" > "$home/.config/freefall/config.toml"
echo "${LAB_PAM:-auth required pam_exec.so quiet /usr/bin/sleep 3600}" > "$home/pam"  # Else hyprlock tries again and again until it crashes.
mkdir -p "${LAB_OUT:=$lab/results}"
claude=$(readlink -f "$(command -v claude || echo ~/.local/bin/claude)")
render=$(ls /dev/dri/renderD* | head -n1)
run=/run/user/$(id -u)
exec 3>&1
bwrap --die-with-parent --unshare-pid --unshare-ipc --unshare-uts --new-session \
    --ro-bind /usr /usr --ro-bind /etc /etc --ro-bind "$home/pam" /etc/pam.d/hyprlock --ro-bind /opt /opt \
    --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/lib64 /lib64 --symlink usr/bin /sbin \
    --ro-bind /sys /sys --proc /proc --dev /dev --dev-bind "$render" "$render" \
    --ro-bind-try /run/systemd/resolve /run/systemd/resolve \
    --tmpfs /tmp --dir "$run" --chmod 0700 "$run" --tmpfs /dev/shm \
    --bind "$home" "$HOME" --ro-bind "$root" "$HOME/.local/opt/freefall" \
    --ro-bind-try "$claude" "$HOME/.local/bin/claude" \
    --bind "$LAB_OUT" "$HOME/out" --chdir "$HOME" \
    --clearenv --setenv HOME "$HOME" --setenv USER "$USER" --setenv LANG en_US.UTF-8 \
    --setenv PATH "$HOME/.local/bin:/usr/bin" --setenv XDG_RUNTIME_DIR "$run" \
    --setenv XDG_SESSION_TYPE wayland --setenv XDG_CURRENT_DESKTOP Hyprland \
    --setenv MOZ_ENABLE_WAYLAND 1 --setenv GTK_MODULES gail:atk-bridge --setenv GNOME_ACCESSIBILITY 1 --setenv ATSPI_DBUS_IMPLEMENTATION dbus-daemon \
    --setenv LAB_PORT "$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')" --setenv LAB_MODEL "${LAB_MODEL:-claude}" --setenv LAB_BROWSER "${LAB_BROWSER:-firefox}" \
    ${LAB_TRACE:+--setenv LAB_TRACE 1} \
    ${LAB_EFFORT:+--setenv LAB_EFFORT "$LAB_EFFORT"} ${LAB_FAST:+--setenv LAB_FAST "$LAB_FAST"} \
    ${LAB_LOCAL:+--dev-bind /dev/accel /dev/accel --ro-bind "$HOME/.config/flm" "$HOME/.config/flm" --setenv FREEFALL_LOCAL_MODEL "$LAB_LOCAL"} \
    dbus-run-session -- bash "$HOME/.local/opt/freefall/lab/desktop.sh" "$@"
