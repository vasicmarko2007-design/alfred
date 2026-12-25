#!/bin/bash
# Installe la veille école d'Alfred : passage toutes les 15 minutes, lecture seule.
set -e
DEST="$HOME/Alfred/veille-ecole"
SRC="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "$DEST"
[ "$SRC" != "$DEST" ] && cp "$SRC/veille.py" "$SRC/config.exemple.json" "$DEST/"
[ -f "$DEST/config.json" ] || cp "$DEST/config.exemple.json" "$DEST/config.json"
PY="$(command -v python3)"
PLIST="$HOME/Library/LaunchAgents/com.alfred.veille-ecole.plist"
cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.alfred.veille-ecole</string>
  <key>ProgramArguments</key><array><string>$PY</string><string>$DEST/veille.py</string><string>run</string></array>
  <key>StartInterval</key><integer>900</integer>
  <key>RunAtLoad</key><true/>
  <key>StandardOutPath</key><string>$DEST/journal.log</string>
  <key>StandardErrorPath</key><string>$DEST/journal.log</string>
</dict></plist>
PL
launchctl bootout "gui/$(id -u)/com.alfred.veille-ecole" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "Veille école installée dans $DEST (toutes les 15 min)."
echo "Reste à remplir $DEST/config.json (liens d'agenda + nom du compte Mail)."
