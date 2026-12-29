#!/bin/bash
# Fetches the two parts of Google's Android SDK that build.sh needs, without sdkmanager or Android Studio.
# By running this you accept Google's Android SDK licence: https://developer.android.com/studio/terms
set -euo pipefail
cache=${FREEFALL_CACHE:-${HOME:?}/.cache/freefall-linux}/android
sdk=${ANDROID_TOOLS_ROOT:-$cache}
url=https://dl.google.com/android/repository
mkdir -p "$cache/zip"

# get FILE SHA256 FOLDER_IN_ZIP DESTINATION
get() {
    local zip=$cache/zip/$1 dest=$4 tmp
    [ -e "$dest/.complete" ] && return 0
    [ ! -e "$dest" ] || { echo "sdk.sh: $dest exists and is not from this script, move it away" >&2; exit 1; }
    if ! echo "$2  $zip" | sha256sum --check --status 2> /dev/null; then
        curl -fL --retry 3 --progress-bar -o "$zip.part" "$url/$1"
        echo "$2  $zip.part" | sha256sum --check --status || { echo "sdk.sh: wrong checksum for $1" >&2; rm -f "${zip:?}.part"; exit 1; }
        mv "$zip.part" "$zip"
    fi
    mkdir -p "$(dirname "$dest")"
    tmp=$(mktemp -d "$(dirname "$dest")/.unzip.XXXXXX")
    unzip -q "$zip" -d "$tmp"
    mv "$tmp/$3" "$dest"
    rmdir "$tmp"
    touch "$dest/.complete"
}

get platform-36_r02.zip 37607369a28c5b640b3a7998868d45898ebcb777565a0e85f9acf36f29631d2e android-36 "$sdk/platform/android-36"
get build-tools_r36_linux.zip 5d9ac77fb6ff43d9da518a337b4fcf8f9097113df531d99ccefe80ef7ce8250b android-16 "$sdk/tools/android-16"
echo "Android SDK parts are in $sdk"
