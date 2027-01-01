#!/bin/bash
# Builds build/Freefall.apk. No Gradle, no network.
set -euo pipefail
VERSION_CODE=15
VERSION_NAME=1.14

here=$(cd "$(dirname "$0")" && pwd)
sdk=${ANDROID_TOOLS_ROOT:-${FREEFALL_CACHE:-$HOME/.cache/freefall-linux}/android}
[ -e "$sdk/platform/android-36/android.jar" ] || { echo "no Android SDK in $sdk: run $here/sdk.sh" >&2; exit 1; }
jar=$sdk/platform/android-36/android.jar
tools=$sdk/tools/android-16

# The signing key is made once and never replaced: updates must carry the same one.
keys=$HOME/.local/share/freefall-phone
if [ ! -e "$keys/release.p12" ]; then
    (
        umask 077
        mkdir -p "$keys"
        chmod 700 "$keys"
        head -c 32 /dev/urandom | base64 > "$keys/release.pass"
        keytool -genkeypair -keystore "$keys/new.p12" -storetype PKCS12 -storepass:file "$keys/release.pass" \
            -alias freefall -keyalg RSA -keysize 3072 -validity 20000 -dname CN=Freefall > /dev/null 2>&1
        mv -n "$keys/new.p12" "$keys/release.p12"
    )
fi

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir "$tmp/gen" "$tmp/classes" "$tmp/dex"

"$tools/aapt2" compile --dir "$here/res" -o "$tmp/res.zip"
"$tools/aapt2" link -o "$tmp/app.apk" -I "$jar" --manifest "$here/AndroidManifest.xml" --java "$tmp/gen" \
    --min-sdk-version 33 --target-sdk-version 36 --version-code $VERSION_CODE --version-name $VERSION_NAME "$tmp/res.zip"
# So that javac knows only what Android has, and not the desktop JDK, java.base is built from the SDK's core classes
# (what the Android Gradle plugin does).
core=$sdk/platform/android-36/core-for-system-modules.jar
mkdir "$tmp/base"
{
    echo 'module java.base {'
    unzip -Z1 "$core" | grep '\.class$' | sed 's|/[^/]*$||' | sort -u | tr / . | sed 's/.*/exports &;/'
    echo '}'
} > "$tmp/base/module-info.java"
javac --system none --patch-module "java.base=$core" -d "$tmp/base" "$tmp/base/module-info.java"
cp "$core" "$tmp/base/base.jar"
jar --update --file "$tmp/base/base.jar" -C "$tmp/base" module-info.class
# jlink wants its own version on the module.
jdk=$(javac -version 2>&1 | sed -n 's/^javac \([0-9]*\).*/\1/p')
jmod create --module-version "$jdk" --target-platform LINUX-OTHER --class-path "$tmp/base/base.jar" "$tmp/base/java.base.jmod"
jlink --module-path "$tmp/base/java.base.jmod" --add-modules java.base --disable-plugin system-modules --output "$tmp/system"
cp "$(dirname "$(readlink -f "$(command -v javac)")")/../lib/jrt-fs.jar" "$tmp/system/lib/"
javac -source 17 -target 17 --system "$tmp/system" -classpath "$jar:$tools/core-lambda-stubs.jar" \
    -XDstringConcat=inline -encoding UTF-8 -d "$tmp/classes" "$here"/src/app/freefall/phone/*.java "$tmp"/gen/app/freefall/phone/R.java
find "$tmp/classes" -name '*.class' -print0 | xargs -0 "$tools/d8" --release --min-api 33 --lib "$jar" --output "$tmp/dex"
(cd "$tmp/dex" && zip -q "$tmp/app.apk" classes.dex)
"$tools/zipalign" -P 16 4 "$tmp/app.apk" "$tmp/aligned.apk"
"$tools/apksigner" sign --ks "$keys/release.p12" --ks-pass "file:$keys/release.pass" \
    --v4-signing-enabled false --out "$tmp/signed.apk" "$tmp/aligned.apk"
"$tools/apksigner" verify "$tmp/signed.apk"
mkdir -p "$here/build"
cp "$tmp/signed.apk" "$here/build/Freefall.apk"
echo "$here/build/Freefall.apk"
