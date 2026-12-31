#!/bin/bash
# Build "Ember Mug.app" — a menu-bar-only bundle that runs ember_mug_app.py
# with a Python that has rumps + python-ember-mug installed.
#
# The bundle's executable is a small native launcher (launcher/ember_launcher.c) that runs that Python *inside the
# app's own process*. macOS only shows its Bluetooth pairing dialog to a signed app bundle, so a bash launcher that
# starts a bare Python process can never pair the mug (see README, "Pairing on macOS"). Building it needs clang
# (Xcode Command Line Tools: `xcode-select --install`); the installer keeps the previous app if building or validation fails.
#
#   ./build_app.sh                # auto-detect Python (pipx venv, ./.venv, or python3)
#   EMBER_MUG_PYTHON=/path/to/python ./build_app.sh
#   ./build_app.sh --launch       # build, then open the app

set -e

APP_NAME="Ember Mug"
BUNDLE_ID="com.gwhillhouse.ember-mug"
DEST="$HOME/Applications/$APP_NAME.app"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
LOG_DIR="$HOME/Library/Logs/EmberMug"
PYTHON_BIN="${EMBER_MUG_PYTHON:-}"

echo "🫖 Building $APP_NAME.app"

# --- pick a Python that can actually run the app -----------------------------
candidates=(
    "$PYTHON_BIN"
    "$SCRIPT_DIR/.venv/bin/python"
    "$HOME/.local/pipx/venvs/python-ember-mug/bin/python"
    "$(command -v python3 || true)"
)
PYTHON_BIN=""
for candidate in "${candidates[@]}"; do
    [ -n "$candidate" ] && [ -x "$candidate" ] || continue
    if "$candidate" -c 'import sys, rumps, ember_mug, objc, WebKit; sys.exit(sys.version_info < (3, 11))' >/dev/null 2>&1; then
        PYTHON_BIN="$candidate"
        break
    fi
done

if [ -z "$PYTHON_BIN" ]; then
    echo "❌ No Python found with rumps + python-ember-mug installed."
    echo
    echo "   Easiest fix (creates ./.venv):"
    echo "     uv venv && uv pip install -r requirements.txt"
    echo
    echo "   Or point at one you already have:"
    echo "     EMBER_MUG_PYTHON=/path/to/python ./build_app.sh"
    exit 1
fi
echo "   Python: $PYTHON_BIN ($("$PYTHON_BIN" --version 2>&1))"

# --- bundle ------------------------------------------------------------------
VERSION="$(cd "$SCRIPT_DIR" && "$PYTHON_BIN" -B -c 'import settings; print(settings.__version__)')"
[[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "Invalid application version." >&2; exit 1; }
mkdir -p "$HOME/Applications"
stage="$(mktemp -d "$HOME/Applications/.ember-build.XXXXXX")"
APP_DIR="$stage/$APP_NAME.app"
cleanup() {
    if [[ -d "$stage/previous.app" ]]; then
        if [[ ! -e "$DEST" ]]; then mv "$stage/previous.app" "$DEST" || return; else return; fi
    fi
    rm -rf "$stage"
}
trap cleanup EXIT
mkdir -p "$APP_DIR/Contents/MacOS" "$APP_DIR/Contents/Resources" "$LOG_DIR"
cp "$SCRIPT_DIR/macos/Ember.icns" "$APP_DIR/Contents/Resources/"

cat > "$APP_DIR/Contents/Info.plist" <<PLISTEOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleExecutable</key>          <string>ember-launcher</string>
    <key>CFBundleIdentifier</key>          <string>$BUNDLE_ID</string>
    <key>CFBundleName</key>                <string>$APP_NAME</string>
    <key>CFBundleDisplayName</key>         <string>$APP_NAME</string>
    <key>CFBundlePackageType</key>         <string>APPL</string>
    <key>CFBundleShortVersionString</key>  <string>$VERSION</string>
    <key>CFBundleVersion</key>             <string>10</string>
    <key>CFBundleIconFile</key>            <string>Ember.icns</string>
    <key>LSMinimumSystemVersion</key>      <string>12.0</string>
    <key>LSUIElement</key>                 <false/>  <!-- registered as a regular app (macOS needs that for the pairing dialog); the app hides its Dock icon itself -->
    <key>NSHighResolutionCapable</key>     <true/>
    <key>NSBluetoothAlwaysUsageDescription</key>
    <string>Ember Mug connects to your mug over Bluetooth to show its temperature and battery.</string>
</dict>
</plist>
PLISTEOF

PYTHON_LIB="$("$PYTHON_BIN" - <<'PYLIB'
import ctypes, os, sysconfig
libdir = sysconfig.get_config_var("LIBDIR") or ""
version = sysconfig.get_python_version()
import sys
framework = os.path.join(sys.base_prefix, "Python")
for name in (sysconfig.get_config_var("LDLIBRARY"), f"libpython{version}.dylib", framework):
    if not name:
        continue
    path = os.path.join(libdir, name)
    if os.path.isfile(path):
        try:
            ctypes.CDLL(path).Py_BytesMain
        except (OSError, AttributeError):
            continue
        print(path)
        break
PYLIB
)"
if command -v clang >/dev/null 2>&1 && [ -f "$PYTHON_LIB" ] && \
   clang -O2 -o "$APP_DIR/Contents/MacOS/ember-launcher" "$SCRIPT_DIR/launcher/ember_launcher.c" \
       -DPYTHON_BIN="\"$PYTHON_BIN\"" -DPYTHON_LIB="\"$PYTHON_LIB\"" -DAPP_SCRIPT="\"$SCRIPT_DIR/ember_mug_app.py\"" \
       -DPROJECT_DIR="\"$SCRIPT_DIR\"" -DLOG_FILE="\"$LOG_DIR/launcher.log\""; then
    echo "   Compiled native launcher"
else
    echo "Native build failed. Use Xcode Command Line Tools and a shared-library Python." >&2
    exit 1
fi
codesign --force --sign - --identifier "$BUNDLE_ID" "$APP_DIR"
codesign --verify --strict "$APP_DIR"

verify_launcher() {
    local result
    result="$("$1/Contents/MacOS/ember-launcher" --self-test)" || return 1
    [[ "$result" == *"Ember $VERSION Python "* ]] || return 1
    echo "   Verified $result"
}
verify_launcher "$APP_DIR" || { echo "Native runtime check failed. Keeping existing app." >&2; exit 1; }
if [[ -e "$DEST" ]]; then
    if pgrep -f '[/]ember_mug_app.py|Ember Mug[.]app/Contents/MacOS/ember-launcher' >/dev/null; then
        echo "Quit Ember Mug before installing." >&2
        exit 1
    fi
    mv "$DEST" "$stage/previous.app"
fi
mv "$APP_DIR" "$DEST"
if ! codesign --verify --strict "$DEST" || ! verify_launcher "$DEST"; then
    mv "$DEST" "$APP_DIR"
    exit 1
fi
rm -rf "$stage/previous.app"
APP_DIR="$DEST"
echo "✅ Built: $APP_DIR"
echo "   Log:   $LOG_DIR/ember-mug.log"
echo
echo "Launch:  open \"$APP_DIR\""
echo "Login:   use 'Start at Login' in the app's menu"

if [ "$1" = "--launch" ]; then
    open "$APP_DIR"
    echo "🚀 Launched"
fi
