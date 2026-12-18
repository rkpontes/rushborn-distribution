#!/bin/bash
set -euo pipefail

installer=$1
version_tag=$2
tag=macos-latest
asset=Rushborn-Launcher-macOS.zip
title='Rushborn macOS — Latest'
repo="$GITHUB_REPOSITORY"
api="repos/$repo/releases"
release_url="https://github.com/$repo/releases/tag/$version_tag"
download_url="https://github.com/$repo/releases/download/$tag/$asset"
work=$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/rushborn-macos-latest.XXXXXX")
trap 'rm -rf "$work"' EXIT

notes="Instalador macOS da versão [$version_tag]($release_url)."
# GitHub can assign an untagged-* name to drafts until publication.
release_id=$(gh api --paginate --slurp "$api?per_page=100" | jq -r \
  "(add // []) | (map(select(.tag_name == \"$tag\")) +
    map(select(.draft and .name == \"$title\" and (.tag_name | startswith(\"untagged-\")))))
    | first | .id // empty")
if [[ -z "$release_id" ]]; then
  release_id=$(gh api --method POST "$api" \
    -f "tag_name=$tag" -f "target_commitish=$GITHUB_SHA" -f "name=$title" -f "body=$notes" \
    -F draft=true -F prerelease=true -f make_latest=false --jq .id)
  test -n "$release_id"
fi

asset_id() {
  gh api --paginate "$api/$release_id/assets?per_page=100" \
    --jq ".[] | select(.name == \"$1\") | .id"
}

# Upload and verify the replacement before renaming the public asset.
candidate="Rushborn-Launcher-$version_tag.zip"
candidate_id=$(asset_id "$candidate")
if [[ -n "$candidate_id" ]]; then
  gh api --method DELETE "$api/assets/$candidate_id" --silent
fi
candidate_id=$(curl --fail-with-body --silent --show-error \
  --header "Authorization: Bearer $GH_TOKEN" --header 'Content-Type: application/zip' \
  --data-binary "@$installer" "https://uploads.github.com/$api/$release_id/assets?name=$candidate" \
  | jq -er .id)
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
gh api --method PATCH "$api/$release_id" \
  -f "tag_name=$tag" -f "target_commitish=$GITHUB_SHA" -f "body=$notes" \
  -F draft=false -F prerelease=true -f make_latest=false --silent

curl -fsSL --retry 5 --retry-all-errors "$download_url?version=$version_tag" -o "$work/published"
cmp "$installer" "$work/published"
if [[ -n "$backup_id" ]]; then
  gh api --method DELETE "$api/assets/$backup_id" --silent
fi
printf '[Baixar Rushborn-Launcher-macOS.zip](%s)\n' "$download_url" >> "$GITHUB_STEP_SUMMARY"
