#!/usr/bin/env bash
# Installs Freefall for the current user into ~/.local/opt/freefall. Safe to run again: that updates it.
set -euo pipefail

usage() {
    cat <<'HELP'
Usage: ./install.sh [--yes] [--phone]
  --yes    do not ask before installing system packages with sudo
  --phone  also start the service for the Android app (needs Tailscale)
Downloads are kept in $FREEFALL_CACHE (default ~/.cache/freefall-linux).
HELP
}
die() { echo "install.sh: $*" >&2; exit 1; }
note() { echo "NOTE: $*" >&2; }
say() { echo "== $*"; }

yes=0 phone=0
for arg in "$@"; do
    case $arg in
        --yes) yes=1 ;;
        --phone) phone=1 ;;
        --help | -h) usage; exit 0 ;;
        *) usage >&2; die "unknown option $arg" ;;
    esac
done

repo=$(cd "$(dirname "$0")" && pwd)
root=${HOME:?}/.local/opt/freefall
cache=${FREEFALL_CACHE:-$HOME/.cache/freefall-linux}
units=$HOME/.config/systemd/user
hub=$HOME/.cache/huggingface/hub/models--handy-computer--parakeet-unified-en-0.6b-gguf

[ "$(uname -s)" = Linux ] || die "only Linux is supported"
[ "$(uname -m)" = x86_64 ] || die "only x86_64 is supported"
[ "$(id -u)" != 0 ] || die "run this as your own user, not as root"
[ "$repo" != "$root" ] || die "run this from a copy of the repository, not from $root"
if [ "${FREEFALL_WINDOWS:-}" != 1 ] && [ -z "${HYPRLAND_INSTANCE_SIGNATURE:-}" ] && [ -z "${SWAYSOCK:-}" ]; then
    note "this is not a Hyprland or Sway session. Freefall only works in those two."
fi

# ---- system packages ----
if command -v pacman > /dev/null; then pm=1 install="pacman -S --needed" noask=--noconfirm
elif command -v apt-get > /dev/null; then pm=2 install="apt-get install" noask=-y
elif command -v dnf > /dev/null; then pm=3 install="dnf install" noask=-y
elif command -v zypper > /dev/null; then pm=4 install="zypper install" noask=-y
else pm=0 install="" noask=""
fi

has() { command -v "$1" > /dev/null 2>&1; }
libfile() { [ -n "$(find /usr/lib /usr/lib64 -name "$1" -print -quit 2> /dev/null)" ]; }
pygi() {
    /usr/bin/python3 -c '
import gi, cairo
for name, version in ("Gtk", "3.0"), ("GtkLayerShell", "0.1"), ("Atspi", "2.0"):
    gi.require_version(name, version)
gi.require_foreign("cairo")
from gi.repository import Atspi, Gtk, GtkLayerShell' > /dev/null 2>&1
}
# The bar draws SVG icons of the Adwaita theme, which a bare Sway does not bring.
svg() {
    /usr/bin/python3 -c '
from gi.repository import GdkPixbuf
raise SystemExit(not any(f.get_name() == "svg" for f in GdkPixbuf.Pixbuf.get_formats()))' > /dev/null 2>&1
}

missing=()
# need "check" "pacman names" "apt names" "dnf names" "zypper names"
need() {
    eval "$1" && return 0
    local names=("$1" "$2" "$3" "$4" "$5")
    # shellcheck disable=SC2206
    if [ "$pm" = 0 ]; then missing+=("$1"); else missing+=(${names[$pm]}); fi
}
check_required() {
    missing=()
    need pygi "python-gobject python-cairo gtk3 gtk-layer-shell at-spi2-core" \
        "python3-gi python3-gi-cairo python3-cairo gir1.2-gtk-3.0 gir1.2-gtklayershell-0.1 gir1.2-atspi-2.0 at-spi2-core" \
        "python3-gobject python3-cairo gtk3 gtk-layer-shell at-spi2-core" \
        "python3-gobject python3-gobject-Gdk python3-cairo python3-gobject-cairo typelib-1_0-Gtk-3_0 typelib-1_0-GtkLayerShell-0_1 typelib-1_0-Atspi-2_0 at-spi2-core"
    need svg librsvg librsvg2-common librsvg2 gdk-pixbuf-loader-rsvg
    need "[ -d /usr/share/icons/Adwaita ]" adwaita-icon-theme adwaita-icon-theme adwaita-icon-theme adwaita-icon-theme
    if [ "${FREEFALL_WINDOWS:-}" = 1 ]; then
        # Use the WSLg Pulse server. Do not replace an existing PipeWire installation.
        need "has pulseaudio || has pipewire-pulse" pulseaudio pulseaudio pulseaudio pulseaudio
    else
        need "has grim" grim grim grim grim
        need "has wl-copy" wl-clipboard wl-clipboard wl-clipboard wl-clipboard
        need "has wtype" wtype wtype wtype wtype
        need "has pw-cli" pipewire pipewire-bin pipewire-utils pipewire-tools
        need "libfile libpipewire-module-echo-cancel.so" pipewire libpipewire-0.3-modules pipewire pipewire-modules-0_3
        need "libfile libspa-aec-webrtc.so" pipewire libspa-0.2-modules pipewire pipewire-spa-plugins-0_2
        need "has pipewire-pulse || has pulseaudio" pipewire-pulse pipewire-pulse pipewire-pulseaudio pipewire-pulseaudio
    fi
    need "has pactl && has parec && has paplay" libpulse pulseaudio-utils pulseaudio-utils pulseaudio-utils
    need "has jq" jq jq jq jq
    need "has bwrap" bubblewrap bubblewrap bubblewrap bubblewrap
    need "has curl" curl curl curl curl
    need "has tar && has find && has diff && has grep" "tar findutils diffutils grep" "tar findutils diffutils grep" "tar findutils diffutils grep" "tar findutils diffutils grep"
    need "has notify-send" libnotify libnotify-bin libnotify libnotify-tools
    need "has xdg-open" xdg-utils xdg-utils xdg-utils xdg-utils
    need "has systemctl && has systemd-run" systemd systemd systemd systemd
    if [ "${FREEFALL_WINDOWS:-}" = 1 ]; then
        need "has tesseract" tesseract tesseract-ocr tesseract tesseract-ocr
        need "/usr/bin/python3 -c 'import PIL'" python-pillow python3-pil python3-pillow python3-Pillow
    fi
    if [ $phone = 1 ] || [ "${FREEFALL_WINDOWS:-}" = 1 ]; then
        need "/usr/bin/python3 -c 'import cryptography' 2> /dev/null" python-cryptography python3-cryptography python3-cryptography python3-cryptography
    fi
    # Once each. Without awk, which a minimal system may lack too.
    [ ${#missing[@]} = 0 ] || mapfile -t missing < <(printf '%s\n' "${missing[@]}" | sort -u)
}

say "Checking system packages"
check_required
if [ ${#missing[@]} -gt 0 ]; then
    echo "Missing: ${missing[*]}"
    [ "$pm" != 0 ] || die "unknown package manager. Install what the checks above name, then run this again."
    update=""
    [ "$pm" != 2 ] || update="sudo apt-get update && "
    command_line="${update}sudo $install ${missing[*]}"
    echo "Install with: $command_line"
    if [ "$yes" = 0 ]; then
        [ -t 0 ] || die "run that command (or ./install.sh --yes), then run this again"
        read -r -p "Run it now? [y/N] " answer
        [[ $answer == [yY]* ]] || die "nothing installed"
    fi
    [ "$pm" != 2 ] || sudo apt-get update
    # shellcheck disable=SC2086
    sudo $install $noask "${missing[@]}"
    check_required
    [ ${#missing[@]} = 0 ] || die "still missing: ${missing[*]}"
fi

# ---- downloads ----
mkdir -p "$cache" "$root/hypr" "$root/kokoro"
work=$(mktemp -d "$root/.install.XXXXXX")
trap 'rm -rf "${work:?}"' EXIT

checked() { [ -f "$1" ] && echo "$2  $1" | sha256sum --check --status; }

# fetch URL SHA256: puts the file in the cache and prints its path. An interrupted download goes on next time.
fetch() {
    local file=$cache/${1##*/}
    if ! checked "$file" "$2"; then
        if ! checked "$file.part" "$2"; then
            echo "Downloading ${1##*/}" >&2
            curl -fL --retry 3 --progress-bar -C - -o "$file.part" "$1" >&2 || die "download failed, run this again: $1"
            checked "$file.part" "$2" || { rm -f "${file:?}.part"; die "wrong checksum, run this again: $1"; }
        fi
        mv "$file.part" "$file"
    fi
    printf '%s\n' "$file"
}
# model DESTINATION URL SHA256. A hard link where possible, so a model is on the disk once.
model() {
    checked "$1" "$3" && return 0
    local file
    file=$(fetch "$2" "$3")
    mkdir -p "$(dirname "$1")"
    ln -f "$file" "$1" 2> /dev/null || cp "$file" "$1"
}

say "Downloading what is not there yet (about 1.3 GB the first time)"
if [ ! -d "$root/squashfs-root/python/lib/python3.12/site-packages/freefall-0.3.2.dist-info" ]; then
    image=$(fetch https://github.com/walidboulanouar/freefall/releases/download/v0.3.2/Freefall-linux-x86_64.AppImage \
        8b16a9a75384a7f87decb6bd7c90843ff0e05536f266dc9d13b446c7451266f9)
    cp "$image" "$work/Freefall.AppImage"
    chmod +x "$work/Freefall.AppImage"
    (cd "$work" && ./Freefall.AppImage --appimage-extract > /dev/null) # Needs no FUSE.
    rm -rf "${root:?}/squashfs-root"
    mv "$work/squashfs-root" "$root/squashfs-root"
fi
helper=$root/hypr/freefall-wayland
helper_sha=03b6470f237e5e97eb5b51e9a830d2dd45649cfe6c48199c65016ff985c97aeb
if [ "${FREEFALL_WINDOWS:-}" != 1 ] && ! checked "$helper" $helper_sha; then
    archive=$(fetch https://github.com/colonelpanic8/freefall/releases/download/v0.18.1/freefall-v0.18.1-linux-x86_64.tar.gz \
        2f8ec4bd355a15f3862c8526d48f82824f455c35d55176afc93875341db53f7f)
    tar -xzf "$archive" -C "$work" freefall-v0.18.1-linux-x86_64/freefall-wayland
    checked "$work/freefall-v0.18.1-linux-x86_64/freefall-wayland" $helper_sha || die "wrong input helper"
    install -m 755 "$work/freefall-v0.18.1-linux-x86_64/freefall-wayland" "$helper"
fi
model "$root/silero.gguf" \
    https://huggingface.co/handy-computer/silero-vad-v6.2-gguf/resolve/a9b2d61c20ae4ddf3644edb34969e8185a485448/silero-vad-v6.2-F32.gguf \
    0d871a800c420fdd5d1b17a3aea4296d1c39608f0ff4a9295eb76457eb1c88e6
kokoro=https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0
model "$root/kokoro/kokoro-v1.0.onnx" $kokoro/kokoro-v1.0.onnx 7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5
model "$root/kokoro/voices-v1.0.bin" $kokoro/voices-v1.0.bin bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d
if ! compgen -G "$hub/snapshots/*/parakeet-unified-en-0.6b-Q8_0.gguf" > /dev/null; then
    revision=843b1b175ace04f5a89d379c79e2518c0d065b25
    model "$hub/snapshots/$revision/parakeet-unified-en-0.6b-Q8_0.gguf" \
        https://huggingface.co/handy-computer/parakeet-unified-en-0.6b-gguf/resolve/$revision/parakeet-unified-en-0.6b-Q8_0.gguf \
        4b50b6dd862bf6e346929aaf4f5eaacec003bfa3f56462d6c874b41ef2f38795
fi

# Keeps your voice and removes the others, once you recorded yours.
model "$root/voxlock/enroll.onnx" \
    https://huggingface.co/arbazsiddiqui/voxlock/resolve/2413b292bc2c337bfc19a9802aaf3e011e68e9c4/onnx/v2/enroll.onnx \
    81f305c9b7a32f13d1401f53bb4c6301826a607c9e807e60912f36ef1b9fae29
model "$root/voxlock/chunk_int8.onnx" \
    https://huggingface.co/arbazsiddiqui/voxlock/resolve/2413b292bc2c337bfc19a9802aaf3e011e68e9c4/onnx/v2/chunk_int8.onnx \
    c50ffdc8d723fd4f91cb08889f3d0143491f95967b705f35c444a0b4afe88172
model "$root/voxlock/voiceprint.onnx" \
    https://huggingface.co/csukuangfj/speaker-embedding-models/resolve/7829dca2f727a909e19d85983779c16db91a8f98/wespeaker_en_voxceleb_resnet34_LM.onnx \
    ce2c5db3fb2c438f1d58de35577c951bc27ea0d41ef74968de4a480a1a59e39b

# ---- speech environment, on the Python 3.12 that comes with Freefall ----
say "Setting up the speech environment"
[ -x "$root/.venv/bin/pip" ] || {
    rm -rf "${root:?}/.venv"
    "$root/squashfs-root/python/bin/python3" -I -m venv "$root/.venv"
}
"$root/.venv/bin/python" -I -m pip install --quiet --disable-pip-version-check --cache-dir "$cache/pip" \
    transcribe_cpp==0.6.0 transcribe_cpp_native==0.6.0 kokoro_onnx==0.7.0 onnxruntime==1.32.0 numpy==2.5.5 \
    onnx==1.24.0 ml_dtypes==0.7.0 attrs==26.1.0 cloudpickle==3.1.3 dlinfo==2.0.0 espeakng_loader==0.2.4 flatbuffers==26.12.11 joblib==1.6.0 \
    packaging==26.4 phonemizer==3.6.0 protobuf==7.37.1 typing_extensions==4.16.0

# ---- program files ----
say "Installing into $root"
mkdir "$work/new"
cp -a "$repo/gui" "$repo/lab" "$repo/phone" "$repo/integrations" "$work/new/"
rm -rf "${work:?}/new/phone/android/build"
find "$work/new" -name __pycache__ -prune -exec rm -rf {} +
if [ "${FREEFALL_WINDOWS:-}" != 1 ] && has wayland-scanner && has cc && has pkg-config && pkg-config --exists wayland-protocols wayland-client; then
    "$repo/curtain/build.sh" "$work/new/gui/curtain" || note "the screen blackout helper did not build, everything else works"
fi
# An APK built in the installed folder stays.
[ ! -f "$root/phone/Freefall.apk" ] || cp "$root/phone/Freefall.apk" "$work/new/phone/"
differs() { ! diff -rq -x __pycache__ -x curtain -x Freefall.apk -x build "$work/new/$1" "$root/$1" > /dev/null 2>&1; }
backup=$root/backup-$(date +%Y%m%d-%H%M%S)
changed=0
if [ -d "$root/gui" ] && { differs gui || differs lab || differs phone || differs integrations; }; then
    changed=1
    mkdir "$backup"
    echo "The previous program files are in $backup"
fi
for dir in gui lab phone integrations; do
    if [ -e "$root/$dir" ]; then
        if [ $changed = 1 ]; then mv "$root/$dir" "$backup/"; else rm -rf "${root:?}/${dir:?}"; fi
    fi
    mv "$work/new/$dir" "$root/$dir"
done
install -m 644 "$repo"/voxlock/* "$root/voxlock/"

# ---- settings: only created, never changed ----
config=$HOME/.config/freefall/config.toml
if [ ! -e "$config" ]; then
    mkdir -p "$(dirname "$config")"
    chmod 700 "$(dirname "$config")"
    {
        echo 'provider = "chatgpt:gpt-6.1-terra"'
        if codex=$(command -v codex); then printf 'codex_bin = "%s"\n' "$codex"; fi
        echo 'decider = "local"'
    } > "$config"
fi

# ---- services, launcher, menu entry ----
mkdir -p "$units" "$HOME/.local/bin" "$HOME/.local/share/applications" "$HOME/.local/share/icons"
install -m 644 "$repo"/systemd/*.service "$units/"
# The services get the PATH of this shell, so that they find codex, claude and node wherever you keep them.
if [ "${FREEFALL_WINDOWS:-}" = 1 ]; then
    PATH="$root/windows-bin:$PATH"
fi
path=${PATH//\\/\\\\}
path=${path//\"/\\\"}
path=${path//%/%%}
for unit in freefall-guide freefall-phone; do
    mkdir -p "$units/$unit.service.d"
    printf '[Service]\nEnvironment="PATH=%s"\n' "$path" > "$units/$unit.service.d/path.conf"
done
cat > "$HOME/.local/bin/freefall-gui" <<'LAUNCH'
#!/bin/sh
# The service needs to know which desktop session it belongs to.
set --
for name in WAYLAND_DISPLAY HYPRLAND_INSTANCE_SIGNATURE SWAYSOCK XDG_CURRENT_DESKTOP TERMINAL; do
    eval "[ -z \"\${$name:-}\" ]" || set -- "$@" "$name"
done
[ $# = 0 ] || systemctl --user import-environment "$@"
if ! systemctl --user start freefall-guide.service; then
    notify-send Freefall 'The bar could not start. Check journalctl --user -u freefall-guide.'
    exit 1
fi
LAUNCH
chmod 755 "$HOME/.local/bin/freefall-gui"
install -m 644 "$repo/freefall.svg" "$HOME/.local/share/icons/freefall.svg"
cat > "$HOME/.local/share/applications/freefall.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Freefall
GenericName=Voice and computer control
Comment=Voice assistant for Hyprland and Sway
Exec="$HOME/.local/bin/freefall-gui"
Icon=$HOME/.local/share/icons/freefall.svg
Terminal=false
Categories=Utility;Accessibility;
Actions=Voice;Stop;

[Desktop Action Voice]
Name=Toggle continuous voice
Exec="$root/integrations/waybar.sh" toggle

[Desktop Action Stop]
Name=Close Freefall
Exec="$root/integrations/waybar.sh" cancel
DESKTOP

if systemctl --user daemon-reload 2> /dev/null; then
    if [ $phone = 1 ]; then
        systemctl --user import-environment WAYLAND_DISPLAY HYPRLAND_INSTANCE_SIGNATURE SWAYSOCK XDG_CURRENT_DESKTOP 2> /dev/null || true
        systemctl --user enable freefall-phone.service
        systemctl --user restart freefall-phone.service || note "the phone service did not start: journalctl --user -u freefall-phone"
    else
        systemctl --user try-restart freefall-phone.service || true
    fi
    if systemctl --user is-active --quiet freefall-guide.service; then
        note "Freefall is running. Close it and start it again to use the new version."
    fi
else
    note "no systemd user session here, so the services are copied but not loaded. After you log in to your desktop, run: systemctl --user daemon-reload"
    [ $phone = 0 ] || note "then: systemctl --user enable --now freefall-phone"
fi

# ---- what is left ----
optional=()
if ! has tesseract || ! grep -qx eng <<< "$(tesseract --list-langs 2> /dev/null)"; then optional+=("tesseract with English data: marks and clicks on text"); fi
if [ -n "${SWAYSOCK:-}" ] || has sway; then
    has swaylock || optional+=("swaylock: lock the screen")
    has swayidle || optional+=("swayidle: lock when idle or asked by loginctl")
fi
has wpctl || optional+=("wpctl (wireplumber): volume")
has playerctl || optional+=("playerctl: music and video")
has brightnessctl || optional+=("brightnessctl: screen brightness")
has tailscale || optional+=("tailscale: the phone app")
/usr/bin/python3 -c 'import cryptography' 2> /dev/null || optional+=("cryptography for /usr/bin/python3: the phone app (--phone installs it)")
if [ ${#optional[@]} -gt 0 ]; then
    echo
    echo "Optional programs that are not installed:"
    printf '  %s\n' "${optional[@]}"
fi
cat <<DONE

Freefall is installed.
1. Sign in to at least one model: 'codex login' (for the default model) and/or 'claude'.
2. Start it: 'Freefall' in your application menu, or ~/.local/bin/freefall-gui
3. Add a key that stops it, and if you use Waybar a button: see $root/integrations/README.md
DONE
has codex || note "codex is not installed. The bar uses Claude Code if you have it, or a local model server (click the model name)."
