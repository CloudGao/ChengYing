#!/bin/sh
# No network submission unless the caller explicitly requests notarization.
set -eu
cd "$(dirname "$0")"
if [ "$(uname -s)" != Darwin ] || [ "$(uname -m)" != arm64 ]; then
    echo 'Requires an Apple Silicon Mac running macOS 14.4 or newer.' >&2
    exit 2
fi
if [ "$#" -gt 1 ]; then echo 'Expected at most one argument' >&2; exit 2; fi
case "${1:-}" in
  '') notarize=0 ;;
  --notarize)
    : "${CHENGYING_SIGN_IDENTITY:?Developer ID Application identity required}"
    : "${CHENGYING_NOTARY_PROFILE:?Keychain notary profile required}"
    notarize=1 ;;
  *) echo 'Usage: sh package-mac.sh [--notarize]' >&2; exit 2 ;;
esac
py="$PWD/.venv/bin/python"
"$py" -c 'import platform,sys; assert sys.version_info[:2]==(3,11) and platform.machine()=="arm64" and tuple(map(int,platform.mac_ver()[0].split(".")[:2]))>=(14,4)'
if [ -z "${CHENGYING_LIBMPV:-}" ]; then
    CHENGYING_LIBMPV="$(brew --prefix mpv)/lib/libmpv.2.dylib"
fi
export CHENGYING_LIBMPV PYINSTALLER_STRICT_BUNDLE_CODESIGN_ERROR=1
test -f "$CHENGYING_LIBMPV"
lipo "$CHENGYING_LIBMPV" -verify_arch arm64
"$py" assets.py --manifest-only
"$py" -m pip check
mkdir -p dist/macos
out=$(mktemp -d "$PWD/dist/macos/build.XXXXXXXX")
"$py" -m PyInstaller --clean --distpath "$out" --workpath "$out/work" ChengYing-mac.spec
app="$out/ChengYing.app"
dmg="$out/ChengYing.dmg"
check_app() {
    env -u DYLD_LIBRARY_PATH -u DYLD_FALLBACK_LIBRARY_PATH -u PYTHONPATH -u PYTHONHOME \
        PATH=/usr/bin:/bin:/usr/sbin:/sbin "$py" mac_bundle.py "$1"
}
check_app "$app"
submit() {
    xcrun notarytool submit "$1" --keychain-profile "$CHENGYING_NOTARY_PROFILE" --wait
    xcrun stapler staple "$2"
    xcrun stapler validate "$2"
}
if [ "$notarize" = 1 ]; then
    ditto -c -k --keepParent "$app" "$out/submission.zip"
    submit "$out/submission.zip" "$app"
    spctl --assess --type execute --verbose "$app"
fi
ditto -c -k --keepParent "$app" "$out/ChengYing.app.zip"
mkdir "$out/image"
ditto "$app" "$out/image/ChengYing.app"
ln -s /Applications "$out/image/Applications"
hdiutil create -srcfolder "$out/image" -volname ChengYing -format UDZO "$dmg"
if [ -n "${CHENGYING_SIGN_IDENTITY:-}" ]; then
    codesign --timestamp --sign "$CHENGYING_SIGN_IDENTITY" "$dmg"
    codesign --verify --strict "$dmg"
fi
if [ "$notarize" = 1 ]; then
    submit "$dmg" "$dmg"
    spctl --assess --type open --context context:primary-signature --verbose "$dmg"
fi
hdiutil verify "$dmg"
mkdir "$out/mounted"
hdiutil attach -nobrowse -readonly -mountpoint "$out/mounted" "$dmg"
trap 'hdiutil detach "$out/mounted"' EXIT
check_app "$out/mounted/ChengYing.app"
(cd "$out" && shasum -a 256 ChengYing.app.zip ChengYing.dmg > SHA256SUMS && shasum -a 256 -c SHA256SUMS)
echo "Build verified at $out"
