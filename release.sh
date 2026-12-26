#!/bin/sh
# Builds, signs, packs, notarizes and checks a release of Cornet. Run it on the release Mac.
#
#   CORNET_SIGN_IDENTITY   "Developer ID Application: Name (TEAMID)"  (security find-identity -v -p codesigning)
#   CORNET_NOTARY_PROFILE  the profile made once with: xcrun notarytool store-credentials <name> ...
#   CORNET_BUNDLE_ID       the real bundle id (not com.example.cornet)
#   optional: CORNET_SPARKLE=1 with CORNET_FEED_URL and CORNET_SPARKLE_PUBKEY (docs/UPDATES.md)
#
#   ./release.sh --dry-run     print every step and the missing settings, change nothing
#   ./release.sh               the real thing
#   ./release.sh --skip-build  pack and notarize the app already in build/app/dist
set -e
SRC="$(cd "$(dirname "$0")" && pwd)"
DRY=""; SKIP=""
for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY=1 ;;
    --skip-build) SKIP=1 ;;
    *) echo "usage: release.sh [--dry-run] [--skip-build]" >&2; exit 2 ;;
  esac
done

VERSION="$(grep -m1 '^version' "$SRC/pyproject.toml" | sed -E 's/.*"([^"]+)".*/\1/')"
APP="$SRC/build/app/dist/Cornet.app"
OUT="$SRC/build/release"
DMG="$OUT/Cornet-$VERSION.dmg"

missing=""
case "$CORNET_SIGN_IDENTITY" in "Developer ID Application:"*) ;; *) missing="$missing\n  CORNET_SIGN_IDENTITY must be a \"Developer ID Application: ...\" certificate (is: '${CORNET_SIGN_IDENTITY:-unset}')" ;; esac
[ -n "$CORNET_NOTARY_PROFILE" ] || missing="$missing\n  CORNET_NOTARY_PROFILE is not set (create it with: xcrun notarytool store-credentials)"
case "${CORNET_BUNDLE_ID:-com.example.cornet}" in com.example.*) missing="$missing\n  CORNET_BUNDLE_ID is still the placeholder" ;; esac
if [ -n "$missing" ]; then
  printf "release: settings missing:$missing\n" >&2
  [ -n "$DRY" ] || { echo "release: nothing was done." >&2; exit 1; }
  echo "release: (dry run, continuing to show the steps)"
fi

run() { echo "+ $*"; [ -n "$DRY" ] || "$@"; }

# Submits a file to Apple and waits. The wait can end early (a dropped connection) while Apple is still working, so after it
# the submission is asked about by id until it reaches a final state: a lost connection must not read as a rejection.
notarize() {
  xcrun notarytool submit "$1" --keychain-profile "$CORNET_NOTARY_PROFILE" --wait > "$OUT/notary.txt" 2>&1 || true   # a dropped connection ends the wait with an error: the polling below finds out where Apple got to
  id="$(grep -m1 -E '^ *id:' "$OUT/notary.txt" | awk '{print $2}')"
  [ -n "$id" ] || { echo "release: the submission could not be made:" >&2; cat "$OUT/notary.txt" >&2; exit 1; }
  state=""
  for attempt in $(seq 1 60); do
    state="$(xcrun notarytool info "$id" --keychain-profile "$CORNET_NOTARY_PROFILE" 2>/dev/null | awk '/status:/{print $2; exit}')"
    case "$state" in
      Accepted) return 0 ;;
      Invalid|Rejected) break ;;
    esac
    sleep 20   # still In Progress, or the lookup failed for a moment
  done
  echo "release: notarization was not accepted (status: ${state:-unknown}). Apple's log:" >&2
  xcrun notarytool log "$id" --keychain-profile "$CORNET_NOTARY_PROFILE" >&2
  exit 1
}
step() { echo; echo "== $*"; }

if [ -z "$SKIP" ]; then
  step "1. build and sign (hardened runtime, secure timestamp)"
  echo "+ CORNET_RELEASE=1 ./build.sh"
  [ -n "$DRY" ] || CORNET_RELEASE=1 "$SRC/build.sh"
fi

step "2. check the app before spending a notarization on it"
run "$SRC/scripts/verify_app.sh" "$APP" --release

step "2b. notarize and staple the app itself, so it also opens offline once it is out of the disk image"
echo "+ ditto -c -k --keepParent $APP $OUT/Cornet-app.zip; xcrun notarytool submit ... --wait; xcrun stapler staple $APP"
if [ -z "$DRY" ]; then
  rm -rf "$OUT" && mkdir -p "$OUT"
  ditto -c -k --keepParent "$APP" "$OUT/Cornet-app.zip"
  notarize "$OUT/Cornet-app.zip"
  xcrun stapler staple "$APP"
  xcrun stapler validate "$APP"
  rm -f "$OUT/Cornet-app.zip"
fi

step "3. disk image with an Applications shortcut"
echo "+ stage $APP and an Applications symlink; hdiutil create -format UDZO $DMG"
if [ -z "$DRY" ]; then
  rm -rf "$OUT/stage" && mkdir -p "$OUT/stage"
  cp -R "$APP" "$OUT/stage/Cornet.app"
  ln -s /Applications "$OUT/stage/Applications"
  hdiutil create -quiet -volname "Cornet" -srcfolder "$OUT/stage" -ov -format UDZO "$DMG"
  rm -rf "$OUT/stage"
fi
run codesign --force --timestamp --sign "$CORNET_SIGN_IDENTITY" "$DMG"

step "4. notarize (Apple scans it; usually a few minutes)"
echo "+ xcrun notarytool submit $DMG --keychain-profile \$CORNET_NOTARY_PROFILE --wait"
if [ -z "$DRY" ]; then
  notarize "$DMG"
fi

step "5. staple the ticket so it opens offline"
run xcrun stapler staple "$DMG"
run xcrun stapler validate "$DMG"

step "6. final Gatekeeper check"
run spctl -a -t open --context context:primary-signature -vv "$DMG"

step "7. checksum and appcast entry"
if [ -z "$DRY" ]; then
  shasum -a 256 "$DMG" | tee "$DMG.sha256"
  echo "next: scripts/make_appcast.sh $DMG <download URL>   (docs/UPDATES.md)"
else
  echo "+ shasum -a 256 $DMG; scripts/make_appcast.sh $DMG <download URL>"
fi
echo; echo "release: done${DRY:+ (dry run: nothing was built or sent)}: $DMG"
