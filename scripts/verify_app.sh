#!/bin/sh
# Checks a built Cornet.app the way a release needs it: signed in every part, hardened runtime, entitlements, the
# notices and the update-related keys in place. Exit status is non-zero if a hard check fails.
#   scripts/verify_app.sh path/to/Cornet.app [--release]     (--release also demands a Developer ID signature)
APP="$1"; MODE="$2"
[ -d "$APP" ] || { echo "usage: verify_app.sh path/to/Cornet.app [--release]" >&2; exit 2; }
fail=0
ok()   { echo "ok    $*"; }
bad()  { echo "FAIL  $*"; fail=1; }
warn() { echo "warn  $*"; }

if codesign --verify --deep --strict "$APP" 2>/tmp/verify_app.err; then ok "every part of the app is signed and sealed"; else bad "codesign: $(cat /tmp/verify_app.err)"; fi
INFO="$(codesign -dvv "$APP" 2>&1)"
echo "$INFO" | grep -q "flags=0x[0-9a-f]*(.*runtime" && ok "hardened runtime" || bad "hardened runtime is off (notarization refuses it)"
if echo "$INFO" | grep -q "Authority=Developer ID Application"; then ok "signed with a Developer ID Application certificate"
elif [ "$MODE" = "--release" ]; then bad "not signed with a Developer ID Application certificate"
else warn "development signature only (fine for testing, not for release)"; fi
if echo "$INFO" | grep -q "Timestamp="; then ok "secure timestamp"
elif [ "$MODE" = "--release" ]; then bad "no secure timestamp: build with CORNET_RELEASE=1"
else warn "no secure timestamp (CORNET_RELEASE=1 adds it)"; fi
ENT="$(codesign -d --entitlements - "$APP" 2>/dev/null)"
echo "$ENT" | grep -q "device.audio-input" && ok "microphone entitlement" || bad "microphone entitlement missing"
echo "$ENT" | grep -q "get-task-allow" && bad "get-task-allow present (a debug build cannot be notarized)" || ok "no get-task-allow"
# Data files the app reads at run time: a missing one only shows when a feature is used (read_page failed this way).
for f in trafilatura/settings.cfg three/three.min.js three/scene.js fonts; do
  find "$APP/Contents" -path "*$f" 2>/dev/null | grep -q . && ok "bundled: $f" || bad "missing from the bundle: $f"
done
PLIST="$APP/Contents/Info.plist"
ID="$(plutil -extract CFBundleIdentifier raw "$PLIST")"
case "$ID" in com.example.*) [ "$MODE" = "--release" ] && bad "placeholder bundle id $ID (set CORNET_BUNDLE_ID)" || warn "placeholder bundle id $ID" ;; *) ok "bundle id $ID" ;; esac
for key in CFBundleShortVersionString CFBundleVersion NSMicrophoneUsageDescription LSUIElement LSMinimumSystemVersion; do
  plutil -extract "$key" raw "$PLIST" >/dev/null 2>&1 && ok "Info.plist has $key" || bad "Info.plist lacks $key"
done
[ "$(plutil -extract CFBundleVersion raw "$PLIST")" != "1" ] && ok "build number set" || bad "build number is the default"
RES="$APP/Contents/Resources"; [ -d "$RES" ] || RES="$APP/Contents/MacOS"
find "$APP" -name THIRD_PARTY_NOTICES.txt | grep -q . && ok "third-party notices are inside" || bad "THIRD_PARTY_NOTICES.txt missing"
find "$APP" -name agent-desktop -type f | grep -q . && ok "agent-desktop is inside" || warn "agent-desktop is missing (the accessibility tool)"
if [ -d "$APP/Contents/Frameworks/Sparkle.framework" ]; then
  plutil -extract SUFeedURL raw "$PLIST" >/dev/null 2>&1 && plutil -extract SUPublicEDKey raw "$PLIST" >/dev/null 2>&1 \
    && ok "Sparkle is configured (feed address and public key)" || bad "Sparkle is embedded but SUFeedURL / SUPublicEDKey are missing"
else
  warn "no auto-update framework in this build"
fi
[ $fail -eq 0 ] && echo "verify: passed" || echo "verify: FAILED"
exit $fail
