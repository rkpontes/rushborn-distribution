#!/bin/bash
set -euo pipefail
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
repo=rkpontes/rushborn-distribution
mode=${1:-check}
export GITHUB_REPOSITORY="$repo"
export ENGINE=4.7.2
export RUNNER_TEMP="${RUSHBORN_BUILD_DIR:-$HOME/Library/Caches/rushborn-distribution/macos}"
game=${RUSHBORN_GAME_DIR:-$root/../trinity-godot}
launcher=${RUSHBORN_LAUNCHER_DIR:-$root/../trinity-launcher-flutter}
mkdir -p "$RUNNER_TEMP"
RUNNER_TEMP=$(cd "$RUNNER_TEMP" && pwd)
export RUNNER_TEMP
check() {
  [[ "$(uname -s)" == Darwin && "$(uname -m)" == arm64 ]]
  for cmd in git gh flutter dart python3 make xcodebuild xcrun codesign lipo ditto unzip zip jq curl; do command -v "$cmd" >/dev/null; done
  xcodebuild -version
  gh auth status
  for dir in "$root" "$game" "$launcher"; do
    git -C "$dir" rev-parse HEAD
    [[ -z "$(git -C "$dir" status --porcelain)" ]] || { echo "Dirty checkout: $dir" >&2; return 1; }
  done
  export GODOT="${GODOT:-/Applications/Godot.app/Contents/MacOS/Godot}"
  [[ "$("$GODOT" --version)" == 4.7.2.stable* ]]
  test -s "$HOME/Library/Application Support/Godot/export_templates/4.7.2.stable/macos.zip"
}
build() {
  check
  export RUSHBORN_PUBLIC_GAME_URL="${RUSHBORN_PUBLIC_GAME_URL:-}"
  : "${RUSHBORN_NEWS_URL:?Set the production news URL}"
  export RUSHBORN_PUBLIC_GAME_URL
  NEWS_URL=$RUSHBORN_NEWS_URL
  rm -rf "$RUNNER_TEMP/stage" "$RUNNER_TEMP/inputs" "$RUNNER_TEMP/rushborn"
  rm -f "$RUNNER_TEMP/ready"
  cd "$game"
  GAME_COMMIT=$(git rev-parse HEAD)
  set -euo pipefail
  make export-macos
  zip=build/macos/rushborn.zip
  unzip -tq "$zip"
  ditto -x -k "$zip" "$RUNNER_TEMP/rushborn"
  app="$RUNNER_TEMP/rushborn/Rushborn.app"
  test -x "$app/Contents/MacOS/Rushborn"
  test -s "$app/Contents/Resources/Rushborn.pck"
  codesign --verify --deep --strict --all-architectures "$app"
  architectures=$(lipo -archs "$app/Contents/MacOS/Rushborn")
  [[ "$architectures" == arm64 ]]
  mv "$zip" "$RUNNER_TEMP/Rushborn-macOS.zip"
  cp scripts/network/match_wire.gd "$RUNNER_TEMP/match_wire.gd"
  cd "$launcher"
  COMMIT=$(git rev-parse HEAD)
  set -euo pipefail
  flutter pub get --enforce-lockfile
  flutter test
  flutter build macos --release --no-pub "--dart-define=RUSHBORN_COMMIT=$COMMIT" "--dart-define=RUSHBORN_NEWS_URL=$NEWS_URL"
  mkdir -p "$RUNNER_TEMP/stage/launcher"
  bundle="build/macos/Build/Products/Release/Rushborn Launcher.app"
  ditto "$bundle" "$RUNNER_TEMP/stage/launcher/Rushborn Launcher.app"
  bundle="$RUNNER_TEMP/stage/launcher/Rushborn Launcher.app"
  architectures=$(lipo -archs "$bundle/Contents/MacOS/Rushborn Launcher")
  [[ "$architectures" == arm64 ]]
  codesign --verify --deep --strict --all-architectures "$bundle"
  mkdir -p "$RUNNER_TEMP/inputs"
  cd "$RUNNER_TEMP/stage"
  zip -qry "$RUNNER_TEMP/inputs/Rushborn-Launcher-macOS-Update.zip" launcher
  set -euo pipefail
  bootstrap="$RUNNER_TEMP/inputs/Rushborn-arm64"
  cd "$launcher"
  dart compile exe bin/bootstrap.dart -o "$bootstrap"
  [[ "$(lipo -archs "$bootstrap")" == arm64 ]]
  probe_root=$(mktemp -d "$RUNNER_TEMP/bootstrap-probe.XXXXXX")
  probe_exit=0
  "$bootstrap" "--root=$probe_root" || probe_exit=$?
  [[ "$probe_exit" == 1 ]]
  grep -F 'launcher_missing' "$probe_root/logs/bootstrap.log"
  bash "$root/tools/package-macos-launcher.sh" "$RUNNER_TEMP/inputs" "$RUNNER_TEMP/inputs/Rushborn-Launcher-macOS.zip"
  printf '%s\n%s\n%s\n' "$GAME_COMMIT" "$COMMIT" "$(git -C "$root" rev-parse HEAD)" > "$RUNNER_TEMP/ready"
}
validate() {
  test -s "$RUNNER_TEMP/ready"
  for asset in "$RUNNER_TEMP/Rushborn-macOS.zip" "$RUNNER_TEMP/inputs/Rushborn-Launcher-macOS.zip" "$RUNNER_TEMP/inputs/Rushborn-Launcher-macOS-Update.zip"; do unzip -tq "$asset"; done
}
publish() {
  validate
  cd "$root"
  GAME_COMMIT=$(sed -n '1p' "$RUNNER_TEMP/ready")
  LAUNCHER_COMMIT=$(sed -n '2p' "$RUNNER_TEMP/ready")
  export GITHUB_SHA=$(sed -n '3p' "$RUNNER_TEMP/ready")
  [[ "$(git rev-parse HEAD)" == "$GITHUB_SHA" && -z "$(git status --porcelain)" ]]
  export GH_TOKEN="$(gh auth token)"
  export GITHUB_STEP_SUMMARY="$RUNNER_TEMP/summary.md"
  # Reserve a version above the current channel. Do not run hosted publishing concurrently.
  local previous release tag short_commit
  previous=$(gh api "repos/$repo/contents/manifest.json?ref=macos-feed" --jq .content | base64 -D | jq -er .release)
  release=$(python3 -c 'import sys; a,b,c=map(int,sys.argv[1].split(".")); print(f"{a}.{b}.{c+1}")' "$previous")
  tag="macos-local-$(date -u +%Y%m%d%H%M%S)"
  short_commit=${GAME_COMMIT:0:8}
  mkdir -p "$RUNNER_TEMP/package"
  cp "$RUNNER_TEMP/Rushborn-macOS.zip" "$RUNNER_TEMP/match_wire.gd" "$RUNNER_TEMP/inputs/"*.zip "$RUNNER_TEMP/package/"
  cd "$RUNNER_TEMP"
  python3 "$root/tools/publish.py" manifest --release "$release" --tag "$tag" --repository "$repo" --wire package/match_wire.gd --servers "$root/servers.json" --game package/Rushborn-macOS.zip --game-commit "$GAME_COMMIT" --launcher package/Rushborn-Launcher-macOS-Update.zip --launcher-commit "$LAUNCHER_COMMIT" --output package/manifest.json
  gh release create "$tag" --repo "$repo" --target "$GITHUB_SHA" --draft --prerelease --latest=false --title "Rushborn macOS ($short_commit)" --notes "Apple Silicon; assinatura ad hoc." package/*.zip package/manifest.json
  gh release edit "$tag" --repo "$repo" --draft=false --latest=false
  for asset in Rushborn-macOS.zip Rushborn-Launcher-macOS.zip Rushborn-Launcher-macOS-Update.zip manifest.json; do
    curl -fsSL --retry 5 "https://github.com/$repo/releases/download/$tag/$asset" -o published
    cmp "package/$asset" published
  done
  sha=$(gh api "repos/$repo/contents/manifest.json?ref=macos-feed" --jq .sha)
  current=$(gh api "repos/$repo/contents/manifest.json?ref=macos-feed" --jq .content | base64 -D | jq -er .release)
  [[ "$current" == "$previous" ]]
  base64 -i package/manifest.json | tr -d '\n' > manifest.base64
  gh api --method PUT "repos/$repo/contents/manifest.json" -f branch=macos-feed -f "sha=$sha" -f "message=Publish $tag" -F content=@manifest.base64 --silent
  bash "$root/tools/publish-macos-latest.sh" package/Rushborn-Launcher-macOS.zip "$tag"
}
case "$mode" in
  check) check ;;
  build) build ;;
  validate) validate ;;
  publish) publish ;;
  release) build; publish ;;
  *) echo "Usage: $0 {check|build|validate|publish|release}" >&2; exit 2 ;;
esac
