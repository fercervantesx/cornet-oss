#!/bin/sh
# Fetches the pinned three.js release (github.com/mrdoob/three.js, MIT) into vendor/three, which is git-ignored: the one-file
# build Cornet's page window (artifact.py) hands to a page that needs 3D. r160 is the last release that still ships it as a single
# script. The npm tarball is checked against the SHA-256 pinned below. To upgrade: change VERSION, re-pin the hash, re-test.
set -e
VERSION=0.160.0
SHA=1ee2f935c4f555814b388e87b5ef78a44856bd2e9d0feb88643a6e193fb42856
DEST="$(cd "$(dirname "$0")/.." && pwd)/vendor/three"

if [ -f "$DEST/three.min.js" ] && [ "$(cat "$DEST/VERSION" 2>/dev/null)" = "$VERSION" ]; then
  exit 0   # already fetched
fi

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
curl -fsSL -o "$WORK/three.tgz" "https://registry.npmjs.org/three/-/three-$VERSION.tgz"
actual="$(shasum -a 256 "$WORK/three.tgz" | cut -d' ' -f1)"
if [ "$actual" != "$SHA" ]; then
  echo "three.js: checksum mismatch (expected $SHA, got $actual)" >&2
  exit 1
fi
tar -xzf "$WORK/three.tgz" -C "$WORK"
rm -rf "$DEST" && mkdir -p "$DEST"
cp "$WORK/package/build/three.min.js" "$WORK/package/LICENSE" "$DEST/"
echo "$VERSION" > "$DEST/VERSION"
