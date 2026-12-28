#!/bin/sh
# Build the signed APK. Needs aapt, dalvik-exchange, zipalign, apksigner and android.jar (platform 23).
# Usage: build.sh KEYSTORE PASSFILE OUT.apk    (the key never goes in this repo)
set -eu
cd "$(dirname "$0")"
JAR=${ANDROID_JAR:-/usr/lib/android-sdk/platforms/android-23/android.jar}
T=$(mktemp -d)
mkdir "$T/classes"
javac -nowarn -source 8 -target 8 -bootclasspath "$JAR" -d "$T/classes" src/au/jedi/bettruth/*.java
dalvik-exchange --dex --min-sdk-version=24 --output="$T/classes.dex" "$T/classes"
aapt package -f -0 arsc -M AndroidManifest.xml -S res -I "$JAR" -F "$T/app.apk"
(cd "$T" && aapt add app.apk classes.dex >/dev/null)
zipalign -f -p 4 "$T/app.apk" "$T/aligned.apk"
apksigner sign --ks "$1" --ks-pass "file:$2" --out "$3" "$T/aligned.apk"
rm -rf "$T"
