#!/bin/bash
set -euo pipefail

inputs=$(cd "$1" && pwd)
output=$2
stage=$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/rushborn-installer.XXXXXX")
trap 'rm -rf "$stage"' EXIT

app="$stage/Rushborn.app"
contents="$app/Contents"
mkdir -p "$contents/MacOS" "$contents/Resources"
seed=Rushborn-Launcher-macOS-Update.zip
cp "$inputs/$seed" "$contents/Resources/"
ditto -x -k "$contents/Resources/$seed" "$stage/seed"
ui="$stage/seed/launcher/Rushborn Launcher.app"
codesign --verify --deep --strict --all-architectures "$ui"
cp "$ui/Contents/Resources/AppIcon.icns" "$contents/Resources/"

for architecture in arm64 x86_64; do
  [[ "$(lipo -archs "$inputs/Rushborn-$architecture")" == "$architecture" ]]
done
executable="$contents/MacOS/Rushborn"
lipo -create "$inputs/Rushborn-arm64" "$inputs/Rushborn-x86_64" -output "$executable"
chmod 755 "$executable"

cat > "$contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleDevelopmentRegion</key><string>en</string>
  <key>CFBundleExecutable</key><string>Rushborn</string>
  <key>CFBundleIconFile</key><string>AppIcon.icns</string>
  <key>CFBundleIdentifier</key><string>com.rushborn.bootstrap</string>
  <key>CFBundleInfoDictionaryVersion</key><string>6.0</string>
  <key>CFBundleName</key><string>Rushborn</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>LSUIElement</key><true/>
</dict>
</plist>
PLIST

plutil -lint "$contents/Info.plist"
codesign --force --sign - "$app"
codesign --verify --deep --strict --all-architectures "$app"
ditto -c -k --norsrc --keepParent "$app" "$output"
unzip -tq "$output"
ditto -x -k "$output" "$stage/verify"
verified_app="$stage/verify/Rushborn.app"
codesign --verify --deep --strict --all-architectures "$verified_app"
architectures=$(lipo -archs "$verified_app/Contents/MacOS/Rushborn")
[[ " $architectures " == *" arm64 "* && " $architectures " == *" x86_64 "* ]]
cmp "$inputs/$seed" "$verified_app/Contents/Resources/$seed"
