#!/bin/bash
# Package a clean checkout of the release tag using the packaging files beside this script.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
src="$(cd "$1" && pwd)"
out="$PWD/dist"
version="$(cd "$src" && python -B -c 'import settings; print(settings.__version__)')"
[[ "v$version" == "$2" ]] || { echo "The tag and app version differ."; exit 1; }
case "$(uname -m)" in
    arm64) platform=Apple-Silicon ;;
    x86_64) platform=Intel ;;
    *) exit 1 ;;
esac
[[ "$platform" = "$3" ]] || { echo "Unexpected runner architecture."; exit 1; }
mkdir -p "$out"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cd "$work"
python -m PyInstaller --noconfirm --windowed --onedir --name "Ember Mug" \
    --osx-bundle-identifier com.gwhillhouse.ember-mug --paths "$src" \
    --copy-metadata python-ember-mug --copy-metadata bleak --copy-metadata rumps \
    --collect-submodules bleak.backends.corebluetooth --hidden-import CoreBluetooth \
    --icon "$here/Ember.icns" --hidden-import WebKit "$here/entry.py"

mkdir image
mv "dist/Ember Mug.app" image/
app="$work/image/Ember Mug.app"
plist="$app/Contents/Info.plist"
python - "$plist" "$version" <<'PY'
import pathlib, plistlib, sys
path = pathlib.Path(sys.argv[1])
info = plistlib.loads(path.read_bytes())
info.update(CFBundleShortVersionString=sys.argv[2], CFBundleVersion=sys.argv[2],
            NSHighResolutionCapable=True, LSUIElement=False,
            NSBluetoothAlwaysUsageDescription="Ember Mug connects to your mug to read its temperature and battery.")
path.write_bytes(plistlib.dumps(info))
PY
codesign --force --sign - --identifier com.gwhillhouse.ember-mug "$app"
codesign --verify --strict --deep "$app"
ln -s /Applications image/Applications
cp "$here/Install.txt" image/
cp "$src/LICENSE" image/License.txt
dmg="$out/Ember-Mug-$platform.dmg"
hdiutil create -quiet -volname "Ember Mug $version" -srcfolder image -format UDZO "$dmg"
hdiutil verify "$dmg"

# Exercise the actual download from a read-only mount, with an empty user profile.
mkdir mounted home
hdiutil attach -readonly -nobrowse -mountpoint "$work/mounted" "$dmg"
trap 'hdiutil detach "$work/mounted" && rm -rf "$work"' EXIT
mounted="$work/mounted/Ember Mug.app"
exe="$mounted/Contents/MacOS/Ember Mug"
codesign --verify --deep --strict "$mounted"
icon="$(plutil -extract CFBundleIconFile raw "$mounted/Contents/Info.plist")"
[[ "$icon" == "Ember.icns" && -s "$mounted/Contents/Resources/$icon" ]]
lipo "$exe" -verify_arch "$(uname -m)"
export HOME="$work/home"
unset PYTHONPATH PYTHONHOME
"$exe" --self-test
[[ "$("$exe" --version)" == "Ember Mug $version" ]]
"$exe" --list-mugs
[[ ! -e "$HOME/Library/Application Support/EmberMug/config.json" ]]
echo "Verified Ember Mug $version for $platform"
