#!/usr/bin/env bash
# Make the Firefox profile the tests start from: add-ons loaded, no first-run tabs.
set -eu
cd "$(dirname "$0")"
rm -rf profile; out=$(mktemp -d /tmp/lab-profile.XXXX); trap 'rm -rf "$out"' EXIT
LAB_OUT=$out ./enter.sh bash -c 'firefox about:blank >/dev/null 2>&1 & sleep 12; hyprctl -j clients | jq -r ".[].title"; pkill -TERM firefox; sleep 3
cd ~/.mozilla/firefox/lab; rm -rf sessionstore* lock .parentlock cache2 crashes datareporting; cp -R . ~/out/'
mkdir profile; cp -R "$out"/. profile/; du -sh profile
