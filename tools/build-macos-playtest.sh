#!/bin/bash
set -euo pipefail

if [[ $# -gt 1 ]]; then
  echo "Usage: $0 [output.zip]" >&2
  exit 2
fi
if [[ "$(uname -s)" != Darwin ]]; then
  echo "The macOS playtest requires macOS with Xcode, Flutter and Godot export templates." >&2
  exit 1
fi

distribution=$(cd "$(dirname "$0")/.." && pwd)
workspace=$(dirname "$distribution")
game="$workspace/trinity-godot"
launcher="$workspace/trinity-launcher-flutter"
wire="$game/scripts/network/match_wire.gd"
output=${1:-"$game/build/macos/Rushborn-macOS-Teste.zip"}
godot=${GODOT:-$(command -v godot || command -v godot4 || true)}
godot=${godot:-/Applications/Godot.app/Contents/MacOS/Godot}
flutter=${FLUTTER:-flutter}

test -f "$wire"
test -f "$launcher/pubspec.yaml"
godot=$(command -v "$godot") || { echo "Set GODOT to the Godot executable." >&2; exit 1; }
flutter=$(command -v "$flutter") || { echo "Set FLUTTER to the Flutter executable." >&2; exit 1; }
mkdir -p "$(dirname "$output")"
output="$(cd "$(dirname "$output")" && pwd)/$(basename "$output")"

metadata=$(PYTHONPATH="$distribution/tools" python3 - "$distribution/servers.json" "$wire" <<'PY'
import sys
from urllib.parse import urlsplit
from publish import protocol, servers

server, = [item for item in servers(sys.argv[1]) if item["id"] == "br-test"]
endpoint = server.get("game_endpoint") or f'wss://{urlsplit(server["endpoint"]).netloc}/game'
print(endpoint, protocol(sys.argv[2]))
PY
)
read -r endpoint protocol <<< "$metadata"

if ! (cd "$launcher" && "$flutter" pub get --enforce-lockfile); then
  echo "Resolve the launcher dependencies with the Flutter version pinned in the publish workflow." >&2
  exit 1
fi

GODOT="$godot" RUSHBORN_PUBLIC_GAME_URL="$endpoint" make -C "$game" export-macos
archive="$game/build/macos/rushborn.zip"
validation=$(mktemp -d "${TMPDIR:-/tmp}/rushborn-macos-check.XXXXXX")
trap 'rm -rf "$validation"' EXIT
unzip -p "$archive" Rushborn.app/Contents/Resources/Rushborn.pck > "$validation/Rushborn.pck"
probe=$("$godot" --headless --main-pack "$validation/Rushborn.pck" \
  --script "$game/tools/validation/validate_exported_tunnel.gd")
printf '%s\n' "$probe"
if [[ "$probe" != *"Tunnel OK: $endpoint protocol=$protocol "* ]]; then
  echo "The exported game did not pass the handshake for $endpoint (protocol $protocol)." >&2
  exit 1
fi

(
  cd "$launcher"
  "$flutter" test --no-pub test/distribution_test.dart \
    --plain-name 'macOS playtest uses its installed protocol at startup and refresh'
  "$flutter" build macos --release --no-pub
)
launcher_app="$launcher/build/macos/Build/Products/Release/Rushborn Launcher.app"
bash "$distribution/tools/package-macos-playtest.sh" \
  "$launcher_app" "$archive" "$wire" "$(git -C "$game" rev-parse HEAD)" "$output"
printf 'Playtest ZIP: %s\n' "$output"
