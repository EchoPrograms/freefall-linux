#!/bin/sh
# Builds the screen blackout helper (Hyprland). Usage: build.sh [output file]
set -eu
here=$(cd "$(dirname "$0")" && pwd)
out=${1:-$here/curtain}
xml=$(pkg-config --variable=pkgdatadir wayland-protocols)/staging/ext-idle-notify/ext-idle-notify-v1.xml
tmp=$(mktemp -d)
trap 'rm -rf "${tmp:?}"' EXIT
wayland-scanner client-header "$xml" "$tmp/idle.h"
wayland-scanner private-code "$xml" "$tmp/idle.c"
cc -Wall -O2 -I"$tmp" "$here/curtain.c" "$tmp/idle.c" -lwayland-client -o "$out"
