#!/bin/sh
# Fetches the pinned agent-desktop release (github.com/vercel-labs/agent-desktop, Apache-2.0) into
# vendor/agent-desktop, which is git-ignored. Every file is checked against the SHA-256 pinned below, so a changed or
# tampered download is refused. To upgrade: change VERSION, re-pin both hashes from the new package, and re-test.
# Only the arm64 macOS build is fetched: Cornet is built for Apple Silicon.
set -e
VERSION=1.0.2
BIN_SHA=bf0a3c9256512f2f57288d37ccd17d7f03665fccc53c2f74011a49b98e61ba59
HELPER_SHA=522829116cb006b5770c6a82b361f466a4775f794d6af4083e75231a2d6bb551
DEST="$(cd "$(dirname "$0")/.." && pwd)/vendor/agent-desktop"

if [ -x "$DEST/agent-desktop" ] && [ -s "$DEST/LICENSE" ] && [ "$(cat "$DEST/VERSION" 2>/dev/null)" = "$VERSION" ]; then
  exit 0   # already fetched
fi

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
# `npm pack` only downloads the tarball: it runs none of the package's install scripts.
(cd "$WORK" && npm pack "agent-desktop@$VERSION" --silent >/dev/null && tar -xzf "agent-desktop-$VERSION.tgz")
SRC="$WORK/package/bin"

check() {  # file, expected hash
  actual="$(shasum -a 256 "$1" | cut -d' ' -f1)"
  if [ "$actual" != "$2" ]; then
    echo "agent-desktop: checksum mismatch for $(basename "$1")" >&2
    echo "  expected $2" >&2
    echo "  got      $actual" >&2
    exit 1
  fi
}
check "$SRC/agent-desktop-darwin-arm64" "$BIN_SHA"
check "$SRC/agent-desktop-macos-helper-darwin-arm64" "$HELPER_SHA"

mkdir -p "$DEST"
cp "$SRC/agent-desktop-darwin-arm64" "$DEST/agent-desktop"
cp "$SRC/agent-desktop-macos-helper-darwin-arm64" "$DEST/agent-desktop-macos-helper"
chmod +x "$DEST/agent-desktop" "$DEST/agent-desktop-macos-helper"
# The Apache-2.0 license text must travel with the binary; the npm package does not include it, so take it from the tag.
curl -fsSL "https://raw.githubusercontent.com/vercel-labs/agent-desktop/v$VERSION/LICENSE" -o "$WORK/LICENSE"
grep -q "Apache License" "$WORK/LICENSE" && grep -q "Version 2.0" "$WORK/LICENSE" || { echo "agent-desktop: the license text did not download correctly" >&2; exit 1; }
cp "$WORK/LICENSE" "$DEST/LICENSE"
echo "$VERSION" > "$DEST/VERSION"
echo "agent-desktop $VERSION fetched and verified into $DEST"
