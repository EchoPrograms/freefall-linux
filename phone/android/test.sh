#!/bin/bash
# The tests on the desktop JVM, then a fresh build and checks of the APK.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
sdk=${ANDROID_TOOLS_ROOT:-${FREEFALL_CACHE:-$HOME/.cache/freefall-linux}/android}
[ -e "$sdk/platform/android-36/android.jar" ] || { echo "no Android SDK in $sdk: run $here/sdk.sh" >&2; exit 1; }
tools=$sdk/tools/android-16
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

src=$here/src/app/freefall/phone
javac -encoding UTF-8 -d "$tmp" "$src"/{Json,Link,Gate,Store,Codex,Local,Alexa}.java "$here"/test/*.java
timeout 40 java -cp "$tmp" app.freefall.phone.LinkTest "$here/test/fake_laptop.py"
timeout 40 java -cp "$tmp" app.freefall.phone.GateTest
timeout 40 java -cp "$tmp" app.freefall.phone.StoreTest
timeout 60 java -cp "$tmp" app.freefall.phone.CodexTest
timeout 40 java -cp "$tmp" app.freefall.phone.AlexaTest "$here/test/alexa_reference.json"

"$here/build.sh" > "$tmp/build.log" 2>&1 || { cat "$tmp/build.log"; fail build; }
! grep -Ei 'missing|warning|error' "$tmp/build.log" || fail "the build printed warnings"
apk=$here/build/Freefall.apk
"$tools/aapt2" dump badging "$apk" > "$tmp/badging"
for want in "name='app.freefall.phone'" "application-label:'Freefall'" "minSdkVersion:'33'" "targetSdkVersion:'36'"; do
    grep -qF -- "$want" "$tmp/badging" || fail "badging lacks $want"
done
got=$(grep -o "^uses-permission: name='[^']*'" "$tmp/badging" | sed "s/.*\.//; s/'//" | sort | tr '\n' ' ')
[ "$got" = "ACCESS_NETWORK_STATE FOREGROUND_SERVICE FOREGROUND_SERVICE_MEDIA_PLAYBACK FOREGROUND_SERVICE_MICROPHONE INTERNET MODIFY_AUDIO_SETTINGS POST_NOTIFICATIONS RECEIVE_BOOT_COMPLETED RECORD_AUDIO USE_BIOMETRIC WAKE_LOCK " ] || fail "permissions: $got"
"$tools/apksigner" verify --verbose "$apk" | grep -E '^Verifies|v2 scheme|v3 scheme'
"$tools/zipalign" -c -P 16 4 "$apk" || fail alignment
echo "APK: ok"
