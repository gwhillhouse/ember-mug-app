#!/bin/bash
# Exercise the Mac build without installing it, launching Bluetooth or reading live history.
set -euo pipefail
cd "$(dirname "$0")/.."
python="${EMBER_MUG_PYTHON:-}"
if [[ -z "$python" ]]; then
    for candidate in "$PWD/.venv/bin/python" "$HOME/.local/pipx/venvs/python-ember-mug/bin/python" "$(command -v python3 || true)"; do
        if [[ -x "$candidate" ]]; then python="$candidate"; break; fi
    done
fi
[[ -x "$python" ]] || { echo "Set EMBER_MUG_PYTHON to an installed Python executable." >&2; exit 1; }
if [[ -d .git || -f .git ]]; then
    git diff --check HEAD
    if git ls-files -ci --exclude-standard | grep -q .; then
        echo "Review tracked files that match ignore rules before publishing." >&2
        git ls-files -ci --exclude-standard >&2
        exit 1
    fi
fi
stage="$(mktemp -d "${TMPDIR:-/tmp}/ember-check.XXXXXX")"
trap 'rm -rf "$stage"' EXIT
export HOME="$stage" EMBER_MUG_PYTHON="$python" PYTHONDONTWRITEBYTECODE=1
export CLANG_MODULE_CACHE_PATH="$stage/clang"
"$python" -m unittest
./build_app.sh
app="$HOME/Applications/Ember Mug.app"
codesign --verify --strict "$app"
icon="$(plutil -extract CFBundleIconFile raw "$app/Contents/Info.plist")"
[[ "$icon" == "Ember.icns" && -s "$app/Contents/Resources/$icon" ]]
version="$(plutil -extract CFBundleShortVersionString raw "$app/Contents/Info.plist")"
[[ "$("$python" ember_mug_app.py --version)" == "Ember Mug $version" ]]
"$app/Contents/MacOS/ember-launcher" --self-test
echo "Ember Mug $version passed release checks."
