#!/usr/bin/env bash
# Fails if a tracked file holds a personal home path, an e-mail address or a private key.
set -euo pipefail
cd "$(dirname "$0")/.."
bad=0
# report PATTERN ALLOWED WHAT
report() {
    local found
    found=$(git grep -nIoE -e "$1" | grep -vE -e "$2" || true)
    [ -z "$found" ] || { echo "$3:"; echo "$found"; bad=1; }
}
report '/home/[A-Za-z0-9_][A-Za-z0-9_.-]*' '^$' "home folder paths"
report '[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}' '@example\.com$|\.example$|noreply' "e-mail addresses"
report 'BEGIN [A-Z ]*PRIVATE KEY' '^$' "private keys"
[ $bad = 0 ] && echo "scan: ok"
exit $bad
