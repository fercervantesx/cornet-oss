#!/bin/sh
# Prints the appcast.xml <item> for a built disk image, ready to paste into the feed (docs/UPDATES.md).
#   scripts/make_appcast.sh build/release/Cornet-0.1.0.dmg https://github.com/fercervantesx/cornet-oss/releases/download/v0.1.0/Cornet-0.1.0.dmg
# The version comes from the app inside the image. The EdDSA signature is a placeholder unless CORNET_SIGN_UPDATE=1,
# which signs with the private key in this Mac's Keychain (made once by vendor/sparkle/bin/generate_keys).
set -e
DMG="$1"; URL="${2:?usage: make_appcast.sh <dmg> <download url>}"
[ -f "$DMG" ] || { echo "usage: make_appcast.sh path/to/Cornet-x.y.z.dmg [download-url]" >&2; exit 2; }
SRC="$(cd "$(dirname "$0")/.." && pwd)"

MOUNT="$(mktemp -d)"
trap 'hdiutil detach -quiet "$MOUNT" >/dev/null 2>&1 || true; rmdir "$MOUNT" 2>/dev/null || true' EXIT
hdiutil attach -quiet -readonly -nobrowse -mountpoint "$MOUNT" "$DMG"
PLIST="$MOUNT/Cornet.app/Contents/Info.plist"
SHORT="$(plutil -extract CFBundleShortVersionString raw "$PLIST")"
BUILD="$(plutil -extract CFBundleVersion raw "$PLIST")"
MINOS="$(plutil -extract LSMinimumSystemVersion raw "$PLIST" 2>/dev/null || echo 13.0)"

LENGTH="$(stat -f%z "$DMG")"
SHA="$(shasum -a 256 "$DMG" | cut -d' ' -f1)"
if [ -n "$CORNET_SIGN_UPDATE" ]; then
  "$SRC/scripts/fetch_sparkle.sh" >/dev/null
  SIGNATURE="$("$SRC/vendor/sparkle/bin/sign_update" "$DMG" | sed -E 's/.*sparkle:edSignature="([^"]+)".*/\1/')"
else
  SIGNATURE="REPLACE_WITH_OUTPUT_OF_sign_update"
fi
cat <<XML
    <item>
      <title>Version $SHORT</title>
      <pubDate>$(LC_ALL=C date -u "+%a, %d %b %Y %H:%M:%S +0000")</pubDate>
      <sparkle:version>$BUILD</sparkle:version>
      <sparkle:shortVersionString>$SHORT</sparkle:shortVersionString>
      <sparkle:minimumSystemVersion>$MINOS</sparkle:minimumSystemVersion>
      <!-- sha256 $SHA -->
      <enclosure url="$URL" length="$LENGTH" type="application/x-apple-diskimage" sparkle:edSignature="$SIGNATURE"/>
    </item>
XML
