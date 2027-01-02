#!/usr/bin/env bash
# Removes what install.sh made. Settings and memory are kept unless you say otherwise.
set -euo pipefail

yes=0
case ${1:-} in
    "") ;;
    --yes) yes=1 ;;
    --help | -h) echo "Usage: ./uninstall.sh [--yes]   --yes: do not ask, keep settings and memory"; exit 0 ;;
    *) echo "uninstall.sh: unknown option $1" >&2; exit 1 ;;
esac
[ "$(id -u)" != 0 ] || { echo "uninstall.sh: run this as your own user" >&2; exit 1; }

home=${HOME:?}
root=$home/.local/opt/freefall
cache=${FREEFALL_CACHE:-$home/.cache/freefall-linux}
units=$home/.config/systemd/user
hub=$home/.cache/huggingface/hub/models--handy-computer--parakeet-unified-en-0.6b-gguf
snapshot=$hub/snapshots/843b1b175ace04f5a89d379c79e2518c0d065b25

systemctl --user disable --now freefall-phone.service > /dev/null 2>&1 || true
for unit in freefall-guide freefall-curtain freefall-crew; do
    systemctl --user stop "$unit.service" > /dev/null 2>&1 || true
done
for unit in freefall-guide freefall-curtain freefall-keyboard freefall-phone; do
    rm -f "${units:?}/${unit:?}.service" "${units:?}/${unit:?}.service.d/path.conf"
    rm -f "${units:?}/${unit:?}.service.d/windows.conf"
    rmdir "$units/$unit.service.d" 2> /dev/null || true
done
systemctl --user daemon-reload > /dev/null 2>&1 || true
rm -f "${home:?}/.local/bin/freefall-gui" "${home:?}/.local/share/applications/freefall.desktop" "${home:?}/.local/share/icons/freefall.svg"

rm -f "${home:?}/.local/bin/freefall-windows"
for name in windows-bin windows-phone windows-root windows-t3 gui lab phone integrations voxlock squashfs-root .venv hypr/freefall-wayland hypr/wtype silero.gguf \
    kokoro/kokoro-v1.0.onnx kokoro/plan.onnx kokoro/sound.onnx kokoro/voices-v1.0.bin; do
    rm -rf "${root:?}/${name:?}"
done
rm -rf "${root:?}"/backup-* "${root:?}"/.install.*
rmdir "$root/hypr" "$root/kokoro" "$root" 2> /dev/null || true
[ ! -d "$root" ] || echo "Kept $root: it holds files that install.sh did not make."

rm -f "${snapshot:?}/parakeet-unified-en-0.6b-Q8_0.gguf"
rmdir "$snapshot" "$hub/snapshots" "$hub" 2> /dev/null || true
for name in Freefall-linux-x86_64.AppImage freefall-v0.18.1-linux-x86_64.tar.gz silero-vad-v6.2-F32.gguf \
    parakeet-unified-en-0.6b-Q8_0.gguf kokoro-v1.0.onnx voices-v1.0.bin \
    enroll.onnx chunk_int8.onnx wespeaker_en_voxceleb_resnet34_LM.onnx; do
    rm -f "${cache:?}/${name:?}" "${cache:?}/${name:?}.part"
done
rm -rf "${cache:?}/pip" "${cache:?}/android"
rmdir "$cache" 2> /dev/null || true

settings=("${home:?}/.config/freefall" "${home:?}/.local/state/freefall")
if [ -e "${settings[0]}" ] || [ -e "${settings[1]}" ]; then
    answer=n
    if [ $yes = 0 ] && [ -t 0 ]; then
        read -r -p "Also delete settings and memory (${settings[*]})? [y/N] " answer
    fi
    if [[ $answer == [yY]* ]]; then
        rm -rf "${home:?}/.config/freefall" "${home:?}/.local/state/freefall"
    else
        echo "Kept your settings and memory: ${settings[*]}"
    fi
fi
[ ! -e "$home/.local/share/freefall-phone" ] || echo "Kept your app signing key: $home/.local/share/freefall-phone"
echo "Freefall is removed. System packages stay installed."
