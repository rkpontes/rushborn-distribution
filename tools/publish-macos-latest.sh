#!/bin/bash
set -euo pipefail

installer=$1
version_tag=$2
tag=macos-latest
asset=Rushborn-Launcher-macOS.zip
repo="$GITHUB_REPOSITORY"
api="repos/$repo/releases"
release_url="https://github.com/$repo/releases/tag/$version_tag"
download_url="https://github.com/$repo/releases/download/$tag/$asset"
work=$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/rushborn-macos-latest.XXXXXX")
trap 'rm -rf "$work"' EXIT

notes="Instalador macOS da versão [$version_tag]($release_url)."
find_release() {
  gh api --paginate "$api?per_page=100" \
    --jq ".[] | select(.tag_name == \"$tag\") | .id"
}

release_id=$(find_release)
if [[ -z "$release_id" ]]; then
  gh release create "$tag" --repo "$repo" --target "$GITHUB_SHA" \
    --draft --prerelease --latest=false --title 'Rushborn macOS — Latest' --notes "$notes"
  release_id=$(find_release)
  test -n "$release_id"
fi

asset_id() {
  gh api --paginate "$api/$release_id/assets?per_page=100" \
    --jq ".[] | select(.name == \"$1\") | .id"
}

# Upload and verify the replacement before renaming the public asset.
candidate="Rushborn-Launcher-$version_tag.zip"
cp "$installer" "$work/$candidate"
gh release upload "$tag" "$work/$candidate" --repo "$repo" --clobber
candidate_id=$(asset_id "$candidate")
test -n "$candidate_id"
gh api "$api/assets/$candidate_id" -H 'Accept: application/octet-stream' > "$work/candidate"
cmp "$installer" "$work/candidate"

backup=Rushborn-Launcher-macOS-previous.zip
current_id=$(asset_id "$asset")
backup_id=$(asset_id "$backup")
if [[ -n "$current_id" ]]; then
  if [[ -n "$backup_id" ]]; then
    gh api --method DELETE "$api/assets/$backup_id" --silent
  fi
  gh api --method PATCH "$api/assets/$current_id" -f "name=$backup" --silent
  backup_id=$current_id
fi
if ! gh api --method PATCH "$api/assets/$candidate_id" -f "name=$asset" --silent; then
  if [[ -n "$backup_id" ]]; then
    gh api --method PATCH "$api/assets/$backup_id" -f "name=$asset" --silent
  fi
  exit 1
fi
gh release edit "$tag" --repo "$repo" --draft=false --prerelease --latest=false --notes "$notes"

curl -fsSL --retry 5 --retry-all-errors "$download_url?version=$version_tag" -o "$work/published"
cmp "$installer" "$work/published"
if [[ -n "$backup_id" ]]; then
  gh api --method DELETE "$api/assets/$backup_id" --silent
fi
printf '[Baixar Rushborn-Launcher-macOS.zip](%s)\n' "$download_url" >> "$GITHUB_STEP_SUMMARY"
