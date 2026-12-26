#!/bin/sh
# Fetches the pinned Sparkle release (github.com/sparkle-project/Sparkle, MIT) into vendor/sparkle, which is
# git-ignored: Sparkle.framework for the app, and the tools that make update keys, signatures and the appcast.
# The archive is checked against the SHA-256 pinned below. To upgrade: change VERSION and SHA from the release page.
set -e
VERSION=2.10.1
SHA=1a856d2a9edb8e628de88121d7be04cf0e2167f8641650b78fca00b14244cf27
DEST="$(cd "$(dirname "$0")/.." && pwd)/vendor/sparkle"

if [ -d "$DEST/Sparkle.framework" ] && [ "$(cat "$DEST/VERSION" 2>/dev/null)" = "$VERSION" ]; then
  exit 0   # already fetched
fi
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
curl -fsSL "https://github.com/sparkle-project/Sparkle/releases/download/$VERSION/Sparkle-$VERSION.tar.xz" -o "$WORK/sparkle.tar.xz"
actual="$(shasum -a 256 "$WORK/sparkle.tar.xz" | cut -d' ' -f1)"
if [ "$actual" != "$SHA" ]; then
  echo "sparkle: checksum mismatch (expected $SHA, got $actual)" >&2
  exit 1
fi
mkdir "$WORK/x" && tar -xJf "$WORK/sparkle.tar.xz" -C "$WORK/x"
rm -rf "$DEST" && mkdir -p "$DEST"
cp -R "$WORK/x/Sparkle.framework" "$DEST/Sparkle.framework"
cp -R "$WORK/x/bin" "$DEST/bin"
cp "$WORK/x/LICENSE" "$DEST/LICENSE"
echo "$VERSION" > "$DEST/VERSION"
echo "sparkle $VERSION fetched into $DEST"
