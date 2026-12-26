# Automatic updates (Sparkle)

Cornet updates itself with [Sparkle](https://sparkle-project.org) (MIT licence). The app checks a feed (`appcast.xml`) you host, downloads a signed disk image, verifies it twice (Sparkle's EdDSA signature, then the Apple code signature) and replaces itself.

What is already built: `scripts/fetch_sparkle.sh` (pinned, checksummed), `build.sh` embeds and signs `Sparkle.framework` when `CORNET_SPARKLE=1`, `app/updater.py` starts it (and the menu has "Check for Updates…"), `scripts/make_appcast.sh` writes the feed entry. What waits on you: somewhere to host the feed, the signing key, and the three lines in the app listed at the end.

## One-time setup
1. **Make the update signing key** (kept in this Mac's login Keychain; never commit it; back it up, because losing it means users must reinstall by hand):
   ```sh
   scripts/fetch_sparkle.sh
   vendor/sparkle/bin/generate_keys          # prints the PUBLIC key; the private one stays in the Keychain
   vendor/sparkle/bin/generate_keys -x sparkle_private.key   # export a backup, store it in a password manager, delete the file
   ```
2. **Pick the feed address** (HTTPS, any static host: GitHub Pages, a Cloud Storage bucket, S3): e.g. `https://fercervantesx.github.io/cornet-oss/appcast.xml`.
3. **Build with it:**
   ```sh
   export CORNET_SPARKLE=1
   export CORNET_FEED_URL=https://fercervantesx.github.io/cornet-oss/appcast.xml
   export CORNET_SPARKLE_PUBKEY=<the public key from step 1>
   ./release.sh
   ```
   The feed address and public key are stored in the app's Info.plist (`SUFeedURL`, `SUPublicEDKey`), so a build can only be updated from its own feed and only with updates signed by your key.

## Every release
1. Bump `version` in `pyproject.toml` (the build number comes from the clock, and must always grow).
2. `./release.sh` produces `build/release/Cornet-<version>.dmg`, notarized and stapled.
3. Make the feed entry (signs with the Keychain key):
   ```sh
   CORNET_SIGN_UPDATE=1 scripts/make_appcast.sh build/release/Cornet-<version>.dmg https://github.com/fercervantesx/cornet-oss/releases/download/v<version>/Cornet-<version>.dmg
   ```
4. Upload the DMG, then paste the printed `<item>` at the top of `appcast.xml` (inside `<channel>`). Skeleton:
   ```xml
   <?xml version="1.0" encoding="utf-8"?>
   <rss version="2.0" xmlns:sparkle="http://www.andymatuschak.org/xml-namespaces/sparkle">
     <channel>
       <title>Cornet updates</title>
       <!-- newest <item> first -->
     </channel>
   </rss>
   ```
5. Upload `appcast.xml` last, so no one sees an entry before its DMG exists. Test by running an older build and choosing "Check for Updates…".

## Notes
- Sparkle needs the app signed with the same Developer ID across versions. Changing the certificate or the EdDSA key breaks updates for installed copies.
- A critical fix can be forced with `<sparkle:criticalUpdate/>` in the item; a staged rollout with `<sparkle:phasedRolloutInterval>`.
- Sparkle's helper XPC services are signed by `build.sh` (inside-out). Cornet is not sandboxed, so no extra entitlements are needed.
