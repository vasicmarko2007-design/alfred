#!/bin/bash
# Construit Alfred.app dans ~/Applications puis l'ouvre.
set -e
cd "$(dirname "$0")"
APP="$HOME/Applications/Alfred.app"
BIN="$(mktemp -d)/Alfred"
# On compile d'abord : si ça échoue, l'app actuelle reste en place.
swiftc -O main.swift -o "$BIN" -framework Cocoa -framework WebKit
pkill -x Alfred 2>/dev/null && sleep 1 || true
mkdir -p "$HOME/Applications"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$BIN" "$APP/Contents/MacOS/Alfred"
cp Info.plist "$APP/Contents/Info.plist"
cp Alfred.icns "$APP/Contents/Resources/Alfred.icns"
codesign --force --deep -s - "$APP"
touch "$APP"
echo "OK: $APP"
open "$APP"
