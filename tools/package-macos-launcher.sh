#!/bin/bash
set -euo pipefail

inputs=$(cd "$1" && pwd)
output=$2
script_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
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
  install -m 755 "$inputs/Rushborn-$architecture" "$contents/MacOS/Rushborn-$architecture"
done
executable="$contents/MacOS/Rushborn"
# Preserve each standalone Dart executable and its embedded AOT snapshot.
xcrun clang -arch arm64 -arch x86_64 -mmacosx-version-min=12.0 \
  "$script_dir/macos-bootstrap.c" -o "$executable"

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
for architecture in arm64 x86_64; do
  cmp "$inputs/Rushborn-$architecture" "$verified_app/Contents/MacOS/Rushborn-$architecture"
done

# Force a first-install error before any GUI starts. The log proves the
# packaged executable reached the Dart installer with the selected root.
probe_root="$stage/probe"
mkdir -p "$probe_root"
touch "$probe_root/downloads"
probe_exit=0
"$verified_app/Contents/MacOS/Rushborn" "--root=$probe_root" || probe_exit=$?
[[ "$probe_exit" == 1 ]]
grep -F 'bootstrap_failed' "$probe_root/logs/bootstrap.log"
