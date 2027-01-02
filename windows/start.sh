#!/usr/bin/env bash
# Keep the interop session alive as long as the bar or companion needs it. toggle: also switch the microphone.
set -euo pipefail
umask 077
root=$HOME/.local/opt/freefall
host=$(cat "$root/windows-root")
cd "$root/gui"
export FREEFALL_WINDOWS=1
export PATH="$root/windows-bin:$PATH"
export PULSE_SERVER="${PULSE_SERVER:-unix:/mnt/wslg/PulseServer}"
export DISPLAY="${DISPLAY:-:0}"
systemctl --user import-environment DISPLAY PULSE_SERVER
mkdir -p "$XDG_RUNTIME_DIR/freefall-guide"
exec 9>"$XDG_RUNTIME_DIR/freefall-guide/launcher.lock"
open_bar() {
    systemctl --user start freefall-guide.service
    if [[ ${1:-} == toggle ]]; then
        systemctl --user kill --kill-whom=main --signal=USR1 freefall-guide.service
    fi
}
if ! flock -n 9; then
    open_bar "$@"
    exit
fi
# The Windows interop socket belongs to this launch. Keep it out of global systemd settings.
/usr/bin/python3 - "$root/windows-t3" "$XDG_RUNTIME_DIR/freefall-guide/windows.env" <<'PYTHON'
import json
import os
import sys
from pathlib import Path
config, target = map(Path, sys.argv[1:])
settings = config.read_text().splitlines() if config.is_file() else []
environment = {"WSL_INTEROP": os.environ["WSL_INTEROP"]} if os.environ.get("WSL_INTEROP") else {}
if settings:
    home, cli = settings
    environment.update(FREEFALL_T3_WINDOWS_HOME=home, FREEFALL_T3_WINDOWS_CLI=cli)
with target.open("w") as output:
    for name, value in environment.items():
        print(name + "=" + json.dumps(value, ensure_ascii=False), file=output)
PYTHON
/usr/bin/python3 winbridge.py serve "$host/runtime/Scripts/python.exe" "$(wslpath -w "$host/host.py")" 9>&- &
bridge=$!
cleanup() {
    systemctl --user stop freefall-guide.service freefall-phone.service || true
    kill "$bridge" 2>/dev/null || true
}
trap cleanup EXIT
for ((i=0; i<100; i++)); do
    kill -0 "$bridge"
    if /usr/bin/python3 -c 'import winbridge; winbridge.request("locked")' 2>/dev/null; then
        break
    fi
    sleep .1
done
/usr/bin/python3 -c 'import winbridge; print("Windows displays:", winbridge.request("query", which="monitors"))'
open_bar "$@"
if [[ $(cat "$root/windows-phone") == 1 ]]; then
    systemctl --user start freefall-phone.service
fi
while systemctl --user is-active --quiet freefall-guide.service freefall-phone.service; do
    kill -0 "$bridge"
    sleep 1
done
