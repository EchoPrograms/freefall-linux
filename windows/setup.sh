#!/usr/bin/env bash
# Invoked by install.ps1 in the Windows checkout.
set -euo pipefail
cd "$(dirname "$0")/.."
root=$HOME/.local/opt/freefall
host=$(wslpath -u "$1")
export FREEFALL_WINDOWS=1
export PATH="$HOME/.local/bin:$PATH"
bash install.sh --yes
mkdir -p "$root/windows-bin"
for tool in grim wl-copy wl-paste wtype freefall-wayland playerctl wpctl brightnessctl notify-send xdg-open; do
    ln -sfn ../gui/winbridge.py "$root/windows-bin/$tool"
done
chmod +x "$root/gui/winbridge.py"
if command -v flm.exe >/dev/null && ! command -v flm >/dev/null; then
    ln -sfn ../gui/winbridge.py "$root/windows-bin/flm"
fi
printf '%s\n' "$host" > "$root/windows-root"
printf '%s\n' "$2" > "$root/windows-phone"
if [[ ${4:--} != - ]]; then
    printf '%s\n' "$(wslpath -u "$3")" "$(wslpath -u "$4")" > "$root/windows-t3"
else
    : > "$root/windows-t3"
fi
install -m 755 windows/start.sh "$HOME/.local/bin/freefall-windows"
for service in guide phone; do
    cat > "$HOME/.config/systemd/user/freefall-$service.service.d/windows.conf" <<'UNIT'
[Service]
Environment=FREEFALL_WINDOWS=1
EnvironmentFile=-%t/freefall-guide/windows.env
Environment=GDK_BACKEND=x11
TimeoutStartSec=30s
UNIT
done
systemctl --user daemon-reload
