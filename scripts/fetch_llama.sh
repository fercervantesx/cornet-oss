#!/bin/sh
# Fetches the pinned llama.cpp release (github.com/ggml-org/llama.cpp, MIT) into vendor/llama, which is git-ignored: the
# llama-server that runs a local model for Cornet, with only the libraries it loads. The download is checked against the
# SHA-256 pinned below. To upgrade: change BUILD, re-pin the hash, and re-test. Apple Silicon only.
set -e
BUILD=b12081
SHA=83d1eb4799c244d3bbcb7cef2f06443f3d3ace8119b38a24137feaa35d1d7b82
DEST="$(cd "$(dirname "$0")/.." && pwd)/vendor/llama"

if [ -x "$DEST/llama-server" ] && [ "$(cat "$DEST/VERSION" 2>/dev/null)" = "$BUILD" ]; then
  exit 0   # already fetched
fi

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
curl -fsSL -o "$WORK/llama.tgz" "https://github.com/ggml-org/llama.cpp/releases/download/$BUILD/llama-$BUILD-bin-macos-arm64.tar.gz"
actual="$(shasum -a 256 "$WORK/llama.tgz" | cut -d' ' -f1)"
if [ "$actual" != "$SHA" ]; then
  echo "llama.cpp: checksum mismatch (expected $SHA, got $actual)" >&2
  exit 1
fi
tar -xzf "$WORK/llama.tgz" -C "$WORK"
SRC="$WORK/llama-$BUILD"

rm -rf "$DEST" && mkdir -p "$DEST"
cp "$SRC/llama-server" "$DEST/"
for lib in libllama libllama-common libllama-server-impl libmtmd libggml libggml-base libggml-cpu libggml-blas libggml-metal libggml-rpc; do
  case "$lib" in
    libllama-server-impl) cp -L "$SRC/$lib.dylib" "$DEST/" ;;
    *) cp -L "$SRC/$lib.0.dylib" "$DEST/" ;;   # -L: the file the versioned link points to, under the name llama-server asks for
  esac
done
cp "$SRC/LICENSE" "$DEST/LICENSE"
echo "$BUILD" > "$DEST/VERSION"
echo "llama.cpp $BUILD fetched and verified into $DEST"
