#!/bin/bash
set -euo pipefail

inputs=$(cd "$1" && pwd)
output=$2
stage=$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/rushborn-installer.XXXXXX")
trap 'rm -rf "$stage"' EXIT

install_dir="$stage/Rushborn"
app="$install_dir/Rushborn.app"
contents="$app/Contents"
mkdir -p "$contents/MacOS" "$contents/Resources"
ditto -x -k "$inputs/Rushborn-Launcher-macOS-Update.zip" "$install_dir"
ui="$install_dir/launcher/Rushborn Launcher.app"
codesign --verify --deep --strict "$ui"
cp "$ui/Contents/Resources/AppIcon.icns" "$contents/Resources/"

for architecture in arm64 x86_64; do
  executable="$contents/MacOS/Rushborn-$architecture"
  install -m 755 "$inputs/Rushborn-$architecture" "$executable"
  [[ "$(lipo -archs "$executable")" == "$architecture" ]]
  codesign --force --sign - "$executable"
done

cat > "$contents/MacOS/Rushborn" <<'SH'
#!/bin/sh
exec "${0%/*}/Rushborn-$(/usr/bin/uname -m)" "$@"
SH
chmod 755 "$contents/MacOS/Rushborn"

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
codesign --verify --deep --strict "$app"
ditto -c -k --norsrc --keepParent "$install_dir" "$output"
unzip -tq "$output"
ditto -x -k "$output" "$stage/verify"
codesign --verify --deep --strict "$stage/verify/Rushborn/Rushborn.app"
codesign --verify --deep --strict --all-architectures \
  "$stage/verify/Rushborn/launcher/Rushborn Launcher.app"
