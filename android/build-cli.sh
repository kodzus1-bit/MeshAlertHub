#!/usr/bin/env bash
# Build the app from standard Android SDK platform 35, build-tools 35.0.0, ECJ 3.39.
set -euo pipefail
cd "$(dirname "$0")"
: "${ANDROID_JAR:?Point ANDROID_JAR at the Android SDK platform 35/android.jar}"
: "${BUILD_TOOLS:?Point BUILD_TOOLS at SDK build-tools/35.0.0}"
: "${ECJ_JAR:?Point ECJ_JAR at ecj-3.39.0.jar}"
: "${SIGNING_KEYSTORE:?Path to a private APK signing keystore}"
: "${SIGNING_PASSWORD_FILE:?Path to a file containing its password}"
out="${OUT_DIR:-$PWD/build-manual}"
mkdir -p "$out"/{generated,classes,dex}
rm -f "$out"/{resources.zip,resources.apk,classes.jar,unaligned.apk,aligned.apk,MeshAlertHub-Android-v3.0.apk}
"$BUILD_TOOLS/aapt2" compile --dir app/src/main/res -o "$out/resources.zip"
"$BUILD_TOOLS/aapt2" link -I "$ANDROID_JAR" --manifest app/src/main/AndroidManifest.xml --java "$out/generated" --min-sdk-version 24 --target-sdk-version 34 --version-code 1 --version-name 3.0 -o "$out/resources.apk" "$out/resources.zip"
mapfile -t sources < <(find app/src/main/java "$out/generated" -name '*.java' -print)
java -jar "$ECJ_JAR" -encoding UTF-8 -source 1.8 -target 1.8 -bootclasspath "$ANDROID_JAR:$BUILD_TOOLS/core-lambda-stubs.jar" -classpath "$ANDROID_JAR:$BUILD_TOOLS/core-lambda-stubs.jar" -d "$out/classes" "${sources[@]}"
(cd "$out/classes"; zip -q -r "$out/classes.jar" .)
"$BUILD_TOOLS/d8" --lib "$ANDROID_JAR" --min-api 24 --output "$out/dex" "$out/classes.jar"
cp "$out/resources.apk" "$out/unaligned.apk"
(cd "$out/dex"; zip -q "$out/unaligned.apk" classes*.dex)
"$BUILD_TOOLS/zipalign" -f -P 16 4 "$out/unaligned.apk" "$out/aligned.apk"
"$BUILD_TOOLS/apksigner" sign --ks "$SIGNING_KEYSTORE" --ks-key-alias meshalerthub --ks-pass "file:$SIGNING_PASSWORD_FILE" --out "$out/MeshAlertHub-Android-v3.0.apk" --v1-signing-enabled true --v2-signing-enabled true --v3-signing-enabled true "$out/aligned.apk"
"$BUILD_TOOLS/apksigner" verify --verbose --print-certs "$out/MeshAlertHub-Android-v3.0.apk"
"$BUILD_TOOLS/zipalign" -c -P 16 4 "$out/MeshAlertHub-Android-v3.0.apk"
"$BUILD_TOOLS/aapt" dump badging "$out/MeshAlertHub-Android-v3.0.apk"
