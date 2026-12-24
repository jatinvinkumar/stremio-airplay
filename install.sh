#!/bin/bash
# Builds Stremio AirPlay and puts it in ~/Applications, or in the folder you name: ./install.sh /some/folder
set -euo pipefail
cd "$(dirname "$0")"
DEST="${1:-$HOME/Applications}"
NAME="Stremio AirPlay.app"
stop() { echo "$1" >&2; exit 1; }

[ "$(uname)" = Darwin ] || stop "This app only works on a Mac."
[ "$(sw_vers -productVersion | cut -d. -f1)" -ge 14 ] || stop "This needs macOS 14 or newer."
xcode-select -p >/dev/null 2>&1 || stop "Apple's command line tools are missing. Run this, then try again:  xcode-select --install"
for t in ffmpeg ffprobe; do
  [ -x "/opt/homebrew/bin/$t" ] || [ -x "/usr/local/bin/$t" ] || stop "$t is missing. Run this, then try again:  brew install ffmpeg"
done

mkdir -p "$DEST"
DEST="$(cd "$DEST" && pwd)"
case "$(ps -axo command=)" in
  *"$DEST/$NAME/Contents/"*) stop "Stremio AirPlay is open. Quit it (⌘Q), then run this again." ;;
esac

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
new="$work/$NAME"
mkdir -p "$new/Contents/MacOS" "$new/Contents/Resources"
echo "Building..."
swiftc -O -swift-version 5 -target "$(uname -m)-apple-macosx14.0" app/App.swift -o "$new/Contents/MacOS/StremioAirPlay"
cp app/Info.plist "$new/Contents/"
cp app/server.py app/media.py app/captions.py app/index.html app/AppIcon.icns "$new/Contents/Resources/"
xattr -cr "$new"
codesign --force --sign - "$new" 2>/dev/null
codesign --verify --strict "$new"

[ ! -e "$DEST/$NAME" ] || mv "$DEST/$NAME" "$work/previous.app"
mv "$new" "$DEST/$NAME" || { [ ! -e "$work/previous.app" ] || mv "$work/previous.app" "$DEST/$NAME"; stop "Couldn't write to $DEST."; }
echo "Installed: $DEST/$NAME"
