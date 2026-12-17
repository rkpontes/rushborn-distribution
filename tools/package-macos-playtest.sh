#!/bin/bash
set -euo pipefail

if [[ $# != 5 ]]; then
  echo "Usage: $0 <launcher.app> <game.zip> <match_wire.gd> <client-revision> <output.zip>" >&2
  exit 2
fi

launcher_source=$1
game=$2
wire=$3
revision=$4
output=$5
[[ "$revision" =~ ^[a-f0-9]{7,40}$ ]]
root=$(cd "$(dirname "$0")/.." && pwd)
stage=$(mktemp -d "$(dirname "$output")/.rushborn-playtest.XXXXXX")
trap 'rm -rf "$stage"' EXIT

bundle="$stage/Rushborn macOS Teste"
mkdir -p "$bundle/game" "$bundle/data" "$bundle/config"
ditto "$launcher_source" "$bundle/Rushborn Launcher.app"
ditto -x -k "$game" "$bundle/game"

PYTHONPATH="$root/tools" python3 - "$game" "$wire" "$revision" "$bundle" "$root/servers.json" <<'PY'
import hashlib
import json
from pathlib import Path
import sys
from publish import protocol, servers

archive, wire, revision, bundle, servers_file = sys.argv[1:]
bundle = Path(bundle)
game_dir = bundle / "game"
digest = hashlib.sha256()
with Path(archive).open("rb") as stream:
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(chunk)
files = {path.relative_to(game_dir).as_posix(): path.stat().st_size
         for path in sorted((game_dir / "Rushborn.app").rglob("*")) if path.is_file()}
metadata = {"release": f"Teste {revision[:8]}", "sha256": digest.hexdigest(), "files": files}
server, = [item for item in servers(servers_file) if item["id"] == "br-test"]
playtest = {"protocol": protocol(wire), "game_sha256": metadata["sha256"], "servers": [server]}
(bundle / "data/game.json").write_text(json.dumps(metadata) + "\n")
(bundle / "config/playtest.json").write_text(json.dumps(playtest, ensure_ascii=False) + "\n")
PY

ditto -c -k --norsrc --keepParent "$bundle" "$stage/playtest.zip"
unzip -tq "$stage/playtest.zip"
ditto -x -k "$stage/playtest.zip" "$stage/verify"
verified="$stage/verify/Rushborn macOS Teste"
for app in "$verified/Rushborn Launcher.app" "$verified/game/Rushborn.app"; do
  executable="$app/Contents/MacOS/$(basename "$app" .app)"
  architectures=$(lipo -archs "$executable")
  [[ " $architectures " == *" arm64 "* && " $architectures " == *" x86_64 "* ]]
  codesign --verify --deep --strict --all-architectures "$app"
done
mv -f "$stage/playtest.zip" "$output"
