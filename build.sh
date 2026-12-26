#!/bin/sh
# Build Cornet.app with PyInstaller. Builds from a clean copy with its own venv so the
# result does not depend on whatever else is installed in the project environment.
set -e
SRC="$(cd "$(dirname "$0")" && pwd)"
BUILD="$SRC/build/app"
# A release build sets its own bundle id (CORNET_BUNDLE_ID); macOS keeps permissions per bundle id.
BUNDLE_ID="${CORNET_BUNDLE_ID:-com.example.cornet}"
# CORNET_SPARKLE=1 embeds the Sparkle updater (needs CORNET_FEED_URL and CORNET_SPARKLE_PUBKEY, see docs/UPDATES.md).
if [ -n "$CORNET_SPARKLE" ] && { [ -z "$CORNET_FEED_URL" ] || [ -z "$CORNET_SPARKLE_PUBKEY" ]; }; then
  echo "CORNET_SPARKLE=1 needs CORNET_FEED_URL and CORNET_SPARKLE_PUBKEY (see docs/UPDATES.md)" >&2
  exit 1
fi

rm -rf "$BUILD" && mkdir -p "$BUILD"
# The whole cornet package goes into the build folder, so a new module cannot be forgotten (that crashed three builds at
# launch). Tests and developer tools live outside src/ and stay out.
cp -R "$SRC/src/cornet" "$BUILD/cornet"
find "$BUILD/cornet" -name __pycache__ -type d -prune -exec rm -rf {} +
cp "$SRC/src/num2words.py" "$BUILD/"   # a top-level module on purpose: Misaki imports it by that name
cp "$SRC/src/cornet/__main__.py" "$BUILD/cornet_app.py"   # PyInstaller's entry script: the same as python -m cornet
if [ -n "$CORNET_RELEASE" ]; then
  # A release build never carries the developer-only features (live commands, the Developer tab).
  sed -i '' 's/^DEV_PROVIDERS = True/DEV_PROVIDERS = False/' "$BUILD/cornet/launch.py"
  grep -q '^DEV_PROVIDERS = False' "$BUILD/cornet/launch.py" || { echo "release build: DEV_PROVIDERS is not False" >&2; exit 1; }
fi
cp "$SRC/models.toml" "$BUILD/"
cp -R "$SRC/fonts" "$BUILD/fonts"   # Geist, with its license
cp -R "$SRC/skills" "$BUILD/skills"   # app skills (skills.py)
cp -R "$SRC/voice_samples" "$BUILD/voice_samples"   # short samples of each voice, played before it is chosen
# The accessibility tool (agent-desktop), fetched with a pinned checksum and carried inside the app.
"$SRC/scripts/fetch_agent_desktop.sh"
"$SRC/scripts/fetch_agent_browser.sh"
"$SRC/scripts/fetch_llama.sh"
"$SRC/scripts/fetch_three.sh"
cp -R "$SRC/vendor/agent-desktop" "$BUILD/agent-desktop"
cp -R "$SRC/vendor/agent-browser" "$BUILD/agent-browser"   # Cornet's own browser driver (Vercel Labs, Apache-2.0)
cp -R "$SRC/vendor/llama" "$BUILD/llama"   # llama.cpp engine for local models
cp -R "$SRC/vendor/three" "$BUILD/three"   # three.js, for the 3D pages Cornet shows
cp "$SRC/src/cornet/app/pages/scene.js" "$BUILD/three/scene.js"   # Cornet's own 3D helper, injected after three.js
cp "$SRC/src/cornet/app/pages/welcome_scene.js" "$BUILD/three/welcome_scene.js"   # the welcome window's little room

cd "$BUILD"
uv venv -q .venv --python /opt/homebrew/bin/python3
uv pip install -q --python .venv/bin/python 'strands-agents[gemini,anthropic]' mss pillow 'vtracer==1.0.0' pyobjc-framework-usernotifications sounddevice faster-whisper moonshine-voice sherpa-onnx onnxruntime 'mlx==0.32.4' 'mlx-metal==0.32.4' 'mlx-audio==0.6.7' 'misaki>=0.9' spacy 'https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl' pyinstaller pyobjc-core pyobjc-framework-cocoa pyobjc-framework-quartz pyobjc-framework-applicationservices pyobjc-framework-avfoundation hindsight-strands pyobjc-framework-servicemanagement pyobjc-framework-vision pyobjc-framework-webkit ddgs trafilatura websockets 'pyjwt[crypto]' 'qrcode[pil]' opentelemetry-exporter-otlp-proto-http openai cua-driver
# Third-party license texts travel with the app, and a copyleft license in the build stops it here (set -e).
.venv/bin/python "$SRC/scripts/make_notices.py" "$BUILD/THIRD_PARTY_NOTICES.txt"
.venv/bin/pyinstaller --noconfirm --windowed --icon "$SRC/icon/Cornet.icns" --name Cornet --osx-bundle-identifier "$BUNDLE_ID" \
  --collect-data botocore --collect-data boto3 --collect-data faster_whisper --collect-all moonshine_voice --collect-all sherpa_onnx --collect-all misaki --collect-all mlx --collect-all mlx_audio --collect-submodules transformers --collect-data transformers --collect-all tokenizers --collect-all sentencepiece --collect-all spacy --collect-all en_core_web_sm --add-data "voice_samples:voice_samples" --collect-data trafilatura --collect-data justext --collect-data courlan --collect-data htmldate --collect-all strands --collect-all mcp --collect-all cua_driver --add-data "models.toml:." --add-data "fonts:fonts" --add-data "skills:skills" --add-data "three:three" --add-data "agent-desktop:agent-desktop" --add-data "agent-browser:agent-browser" --add-data "llama:llama" --add-data "THIRD_PARTY_NOTICES.txt:." \
  --hidden-import google.genai.live --hidden-import websockets --hidden-import jwt cornet_app.py
# AppKit gives standard controls the macOS 26 look (Liquid Glass buttons, fields and fills) only to an app whose main executable says it
# was built with the macOS 26 SDK or later. PyInstaller writes the SDK of the Python library into that executable (Homebrew's: 15.4), to
# spare Tk apps a half-on dark mode; Cornet has no Tk, so the executable says the SDK of the installed Xcode instead (the minimum macOS stays).
EXE=dist/Cornet.app/Contents/MacOS/Cornet
SDK="$(xcrun --sdk macosx --show-sdk-version)"
MINOS="$(otool -l "$EXE" | awk '/LC_BUILD_VERSION/ {found = 1} found && $1 == "minos" {print $2; exit}')"
vtool -set-build-version macos "$MINOS" "$SDK" -replace -output "$EXE" "$EXE"   # signed again below, with the rest of the app
if [ "${SDK%%.*}" -lt 26 ] 2>/dev/null; then
  echo "warning: built with the macOS $SDK SDK: buttons and fields keep the old look (Xcode 26 or later is needed)" >&2
  if [ -n "$CORNET_RELEASE" ]; then exit 1; fi
fi
# The Cua Driver wheel carries a 54 MB command-line executable next to its library: Cornet loads only the library, so the executable goes.
find dist/Cornet.app -type f -name cua-driver -size +1M -path '*cua_driver*' -delete

# menu bar only, no Dock icon
plutil -insert LSUIElement -bool YES dist/Cornet.app/Contents/Info.plist
plutil -insert LSMinimumSystemVersion -string "13.0" dist/Cornet.app/Contents/Info.plist   # SMAppService (login item) needs macOS 13
plutil -insert NSMicrophoneUsageDescription -string "Cornet listens after you press the talk key." dist/Cornet.app/Contents/Info.plist

# Version numbers: the marketing version comes from pyproject.toml, the build number from the clock.
VERSION="$(grep -m1 '^version' "$SRC/pyproject.toml" | sed -E 's/.*"([^"]+)".*/\1/')"
plutil -replace CFBundleShortVersionString -string "$VERSION" dist/Cornet.app/Contents/Info.plist
plutil -replace CFBundleVersion -string "$(date +%y%m%d%H%M)" dist/Cornet.app/Contents/Info.plist

# The Sparkle updater (MIT), only in builds that ask for it. The feed address and the public half of the update
# signing key go into Info.plist; the private half never leaves the release machine's Keychain.
if [ -n "$CORNET_SPARKLE" ]; then
  "$SRC/scripts/fetch_sparkle.sh"
  mkdir -p dist/Cornet.app/Contents/Frameworks
  cp -R "$SRC/vendor/sparkle/Sparkle.framework" dist/Cornet.app/Contents/Frameworks/
  cp "$SRC/vendor/sparkle/LICENSE" dist/Cornet.app/Contents/Resources/SPARKLE_LICENSE.txt
  plutil -insert SUFeedURL -string "$CORNET_FEED_URL" dist/Cornet.app/Contents/Info.plist
  plutil -insert SUPublicEDKey -string "$CORNET_SPARKLE_PUBKEY" dist/Cornet.app/Contents/Info.plist
  plutil -insert SUEnableAutomaticChecks -bool YES dist/Cornet.app/Contents/Info.plist
fi

# Sign every binary inside the app, then the app, with the hardened runtime (required for notarization).
# The Info.plist edits above must happen before this: the plist is bound to the signature, or macOS never sees
# NSMicrophoneUsageDescription. A stable identity keeps macOS permission grants (microphone, Screen Recording,
# Accessibility) across rebuilds; ad-hoc signing ("-") changes every build and makes macOS forget them.
# CORNET_RELEASE=1 adds a secure timestamp (needs the network), which notarization also requires.
IDENTITY="${CORNET_SIGN_IDENTITY:--}"   # the name or hash of a code-signing certificate in your Keychain (README); "-" signs ad hoc
if [ "$IDENTITY" != "-" ] && ! security find-identity -v -p codesigning | grep -qF "$IDENTITY"; then
  echo "warning: signing identity $IDENTITY not found; using ad-hoc signing (permissions will reset on rebuild)"
  IDENTITY="-"
fi
if [ -n "$CORNET_RELEASE" ]; then STAMP="--timestamp"; else STAMP="--timestamp=none"; fi
# The hardened runtime (needed to notarize) makes llama-server refuse libraries that do not share its Team ID, which an ad-hoc signature has none of:
# without a certificate, local models would not start. Ad-hoc builds cannot be notarized anyway, so they go without it.
if [ "$IDENTITY" = "-" ]; then HARDENED=""; else HARDENED="--options runtime"; fi
# Inside-out: libraries and helper programs first, the app last. --deep is deliberately not used.
find dist/Cornet.app -type f ! -type l \( -name "*.so" -o -name "*.dylib" -o -perm -u+x \) | while read -r f; do
  if file "$f" | grep -q "Mach-O"; then
    codesign --force $HARDENED $STAMP --sign "$IDENTITY" "$f"
  fi
done
# Nested bundles next (Sparkle's helper app, XPC services and the framework), still before the app itself.
for nested in dist/Cornet.app/Contents/Frameworks/Sparkle.framework/Versions/B/Updater.app \
              dist/Cornet.app/Contents/Frameworks/Sparkle.framework/Versions/B/XPCServices/*.xpc \
              dist/Cornet.app/Contents/Frameworks/Sparkle.framework; do
  [ -e "$nested" ] && codesign --force $HARDENED $STAMP --sign "$IDENTITY" "$nested"
done
codesign --force $HARDENED $STAMP --entitlements "$SRC/entitlements.plist" --sign "$IDENTITY" dist/Cornet.app

echo "built: $BUILD/dist/Cornet.app"
