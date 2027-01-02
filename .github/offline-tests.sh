#!/usr/bin/env bash
# The tests that need no desktop, model or microphone, against an installed copy. Needs tesseract with English data.
# Run it with a throwaway HOME (CI does): it adds a pretend Firefox and a Downloads folder, which test_open expects.
set -euo pipefail
[ "${1:-}" = --throwaway-home ] || { echo "usage: HOME=\$(mktemp -d) ... offline-tests.sh --throwaway-home" >&2; exit 1; }

apps=$HOME/.local/share/applications
mkdir -p "$HOME/Downloads" "$apps"
[ -e "$apps/firefox.desktop" ] || printf '[Desktop Entry]\nType=Application\nName=Firefox\nExec=true\n' > "$apps/firefox.desktop"
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-$(mktemp -d)}

cd "$HOME/.local/opt/freefall/gui"
failed=()
for name in start settle local abilities alexa memory agents crew t3 gate recovery open claude_cli ahead dictate spend textmark picture name named standby compositor windows answer_place continue notepad transcript plugins homelab cyber_range hooks; do
    [ -f "test_$name.py" ] || continue
    echo "== $name"
    timeout 240 ../squashfs-root/python/bin/python3 -I "test_$name.py" || failed+=("$name")
done
# The phone service runs on the system Python and needs its cryptography package.
if /usr/bin/python3 -c 'import cryptography' 2> /dev/null; then
    echo "== phone"
    timeout 240 /usr/bin/python3 test_phone.py || failed+=(phone)
fi
[ ${#failed[@]} = 0 ] || { echo "FAILED: ${failed[*]}" >&2; exit 1; }
echo "all offline tests passed"
