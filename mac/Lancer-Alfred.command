#!/bin/bash
# Lance l'interface Alfred sur http://localhost:8790 (le micro exige une adresse locale)
cd "$(dirname "$0")"
PORT=8790
if ! curl -s "http://localhost:$PORT/api/tools" | grep -q '"tools"'; then
  python3 serveur.py >/dev/null 2>&1 &
  sleep 1.5
fi
open "http://localhost:$PORT/alfred.html"
