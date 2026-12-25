#!/usr/bin/env python3
"""Serveur local de l'interface d'Alfred (http://localhost:8790), Mac seulement.

Il sert la page et lui donne accès aux outils : ceux du pont (agenda, mails,
mémoire, rappels, musique...) et ceux de bureau.py. Il écoute sur 127.0.0.1,
garde le jeton du pont pour lui et refuse toute requête venue d'un autre site.
"""
import json
import os
import subprocess
import sys
import time
import urllib.request
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI))
import bureau  # noqa: E402

PORT = int(os.environ.get("ALFRED_PORT", "8790"))
PONT = os.environ.get("ALFRED_PONT", "http://127.0.0.1:8765/mcp")
JETON = Path(os.environ.get("ALFRED_JETON", ICI.parent / "pont-mindcorpus" / "jeton.txt"))
PUBLICS = {".html", ".json", ".png", ".jpg", ".svg", ".ico", ".wav", ".mp3", ".m4a"}
# Le pont renvoie ces outils à une adresse publique ; ici la page locale suffit.
_SANS_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def pont(methode, params=None, delai=130):
    corps = json.dumps({"jsonrpc": "2.0", "id": 1, "method": methode, "params": params or {}}).encode()
    req = urllib.request.Request(PONT, data=corps, headers={
        "Content-Type": "application/json", "Authorization": "Bearer " + JETON.read_text().strip()})
    with _SANS_PROXY.open(req, timeout=delai) as r:
        rep = json.loads(r.read())
    if "error" in rep:
        raise RuntimeError(rep["error"].get("message", "bridge error"))
    return rep["result"]


def outils():
    liste = [{"name": n, "doc": d} for n, (_, d) in bureau.TOOLS.items()]
    try:
        for t in pont("tools/list", delai=6)["tools"]:
            props = t.get("inputSchema", {}).get("properties", {})
            req = t.get("inputSchema", {}).get("required", [])
            sig = ", ".join(k + ("" if k in req else "?") + (
                ": " + "|".join(v["enum"]) if v.get("enum") else "") for k, v in props.items())
            liste.append({"name": t["name"], "doc": sig, "pont": True})
        ok = True
    except Exception:  # noqa: BLE001
        ok = False
    return {"ok": True, "bridge": ok, "tools": liste}


def executer(nom, args):
    if nom in bureau.TOOLS:
        texte, err, data = bureau.appeler(nom, args)
        return {"text": texte, "error": err, "data": data}
    try:
        r = pont("tools/call", {"name": nom, "arguments": args})
        if nom.startswith("agenda") and "(-600)" in json.dumps(r):  # Calendar fermé : rien n'a été fait
            subprocess.run(["open", "-g", "-j", "-a", "Calendar"], timeout=20)
            time.sleep(3)
            r = pont("tools/call", {"name": nom, "arguments": args})
    except Exception as e:  # noqa: BLE001
        return {"text": "The Mac's tool bridge did not answer (%s)." % str(e)[:120], "error": True, "data": None}
    c = r.get("content", [])
    image = next(({"type": x.get("mimeType", "image/jpeg"), "b64": x["data"]} for x in c if x.get("type") == "image"), None)
    return {"text": "\n".join(x.get("text", "") for x in c if x.get("type") == "text"),
            "error": bool(r.get("isError")), "data": None, "image": image}


class H(SimpleHTTPRequestHandler):
    def _chez_nous(self):
        hotes = {"localhost:%d" % PORT, "127.0.0.1:%d" % PORT}
        origine = self.headers.get("Origin")
        return self.headers.get("Host") in hotes and (
            origine is None or origine in {"http://" + h for h in hotes})

    def _json(self, code, obj):
        d = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(d)))
        self.end_headers()
        self.wfile.write(d)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        super().end_headers()

    def do_GET(self):
        if not self._chez_nous():
            return self._json(403, {"error": "forbidden"})
        chemin = self.path.split("?")[0]
        if chemin == "/api/tools":
            return self._json(200, outils())
        if chemin == "/":
            self.path = "/alfred.html"
        elif Path(chemin).suffix.lower() not in PUBLICS or chemin.startswith("/rangements"):
            return self._json(404, {"error": "not found"})
        super().do_GET()

    def do_HEAD(self):
        self._json(405, {"error": "GET only"})

    def do_POST(self):
        # L'en-tête X-Alfred oblige un site tiers à demander la permission (CORS), jamais accordée.
        if not self._chez_nous() or self.headers.get("X-Alfred") != "1":
            return self._json(403, {"error": "forbidden"})
        if self.path != "/api/call":
            return self._json(404, {"error": "not found"})
        n = int(self.headers.get("Content-Length") or 0)
        if n > 200_000:
            return self._json(413, {"error": "too large"})
        try:
            m = json.loads(self.rfile.read(n))
            nom, args = m["tool"], m.get("args") or {}
            if not isinstance(nom, str) or not isinstance(args, dict):
                raise ValueError
        except (ValueError, KeyError, TypeError):
            return self._json(400, {"error": "bad request"})
        self._json(200, executer(nom, args))

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", PORT), partial(H, directory=str(ICI))).serve_forever()
