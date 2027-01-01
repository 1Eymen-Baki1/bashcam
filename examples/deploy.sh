#!/usr/bin/env bash
# A small deploy script with three bugs in it. It still exits 0 and says "Deployed".
# Safe to run: it only touches a temporary directory.

SITE=$(mktemp -d)
trap 'rm -rf "$SITE"' EXIT
API_TOKEN="tok_live_51Hx8Zq"

prepare() {
  mkdir -p "$SITE/build" "$SITE/releases"
  echo "v1.4.2" > "$SITE/VERSION"
  for page in index about pricing; do
    echo "<h1>$page</h1>" > "$SITE/build/$page.html"
  done
}

upload() {
  local target=$1 file
  for file in "$SITE"/build/*.html; do
    cp "$file" "$target/"
    uploaded=$((uploaded + 1))
  done
}

echo "Building site"
prepare

version=$(cat "$SITE/version.txt" 2>/dev/null)
release="$SITE/releases/$version"
mkdir -p "$release"

echo "Uploading"
uploaded=0
upload "$release"

grep -h "<title>" "$release"/*.html | sort > "$SITE/titles.txt"

echo "Removing the previous release"
previous_version=$(ls "$SITE/releases" | grep '^v' | tail -n 1)
rm -rf "$SITE/releases/$previous_version"

auth_header="Authorization: Bearer $API_TOKEN"
echo "Deployed $uploaded files"
