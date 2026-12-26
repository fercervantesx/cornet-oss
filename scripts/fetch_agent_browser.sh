#!/bin/sh
# Fetches the pinned agent-browser release (github.com/vercel-labs/agent-browser, Apache-2.0) into
# vendor/agent-browser, which is git-ignored. The file is checked against the SHA-256 pinned below, so a changed or
# tampered download is refused. To upgrade: change VERSION, re-pin the hash from the new release asset, and re-test.
# Only the arm64 macOS build is fetched: Cornet is built for Apple Silicon. The browser it drives is not bundled: Cornet uses the
# Google Chrome that is installed, or lets agent-browser download Chrome for Testing once.
set -e
VERSION=0.45.0
BIN_SHA=bdd665cddefcc61488e0ffe383d7aee33d47b7a6b5b36dc75ae10d1e827826f7
DEST="$(cd "$(dirname "$0")/.." && pwd)/vendor/agent-browser"

if [ -x "$DEST/agent-browser" ] && [ -s "$DEST/LICENSE" ] && [ "$(cat "$DEST/VERSION" 2>/dev/null)" = "$VERSION" ]; then
  exit 0   # already fetched
fi

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
curl -fsSL "https://github.com/vercel-labs/agent-browser/releases/download/v$VERSION/agent-browser-darwin-arm64" -o "$WORK/agent-browser"
actual="$(shasum -a 256 "$WORK/agent-browser" | cut -d' ' -f1)"
if [ "$actual" != "$BIN_SHA" ]; then
  echo "agent-browser: checksum mismatch" >&2
  echo "  expected $BIN_SHA" >&2
  echo "  got      $actual" >&2
  exit 1
fi

mkdir -p "$DEST"
cp "$WORK/agent-browser" "$DEST/agent-browser"
chmod +x "$DEST/agent-browser"
# The Apache-2.0 license text must travel with the binary; take it from the tag.
curl -fsSL "https://raw.githubusercontent.com/vercel-labs/agent-browser/v$VERSION/LICENSE" -o "$WORK/LICENSE"
grep -q "Apache License" "$WORK/LICENSE" && grep -q "Version 2.0" "$WORK/LICENSE" || { echo "agent-browser: the license text did not download correctly" >&2; exit 1; }
cp "$WORK/LICENSE" "$DEST/LICENSE"
echo "$VERSION" > "$DEST/VERSION"
echo "agent-browser $VERSION fetched and verified into $DEST"
