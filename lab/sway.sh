#!/usr/bin/env bash
# Try the desktop layer for real on a headless Sway in Docker. Nothing of this computer's session is touched.
# usage: lab/sway.sh [installed Freefall, for hypr/ and squashfs-root/] [folder for screenshots]
set -eu
if [ "${1:-}" != inside ]; then
    repo=$(cd "$(dirname "$0")/.." && pwd)
    heavy=${1:-$HOME/.local/opt/freefall}
    out=${2:-$repo/lab/results/sway}
    mkdir -p "$out"
    docker image inspect freefall-sway >/dev/null 2>&1 || docker build -t freefall-sway - < "$repo/lab/sway.Dockerfile"
    exec docker run --rm --init --network none -v "$heavy:/heavy:ro" -v "$repo/gui:/repo/gui:ro" -v "$repo/lab:/repo/lab:ro" \
        -v "$(cd "$out" && pwd):/out" freefall-sway timeout 150 bash /repo/lab/sway.sh inside
fi
app=/root/.local/opt/freefall
mkdir -p $app/.venv/bin /tmp/run
chmod 700 /tmp/run
cp -r /repo/gui $app/gui
ln -s /heavy/hypr /heavy/squashfs-root $app/
ln -s /usr/bin/python3 $app/.venv/bin/python  # No voice here; the bar only needs it to exist.
cat > /tmp/sway.conf <<'C'
output HEADLESS-1 resolution 1920x1200 position 0 0
default_border none
focus_follows_mouse no
set $mod Mod4
bindsym $mod+Return exec foot
C
export XDG_RUNTIME_DIR=/tmp/run XDG_SESSION_TYPE=wayland XDG_CURRENT_DESKTOP=sway LANG=C.UTF-8
WLR_BACKENDS=headless WLR_LIBINPUT_NO_DEVICES=1 WLR_RENDERER=pixman dbus-run-session -- sway -c /tmp/sway.conf >/out/sway.log 2>&1 &
for _ in $(seq 100); do
    sock=$(ls /tmp/run/sway-ipc.*.sock 2>/dev/null | head -n1) && [ -n "$sock" ] && [ -S /tmp/run/wayland-1 ] && break
    sleep 0.1
done
export SWAYSOCK=$sock WAYLAND_DISPLAY=wayland-1
$app/squashfs-root/python/bin/python3 -I /repo/lab/sway_probe.py
