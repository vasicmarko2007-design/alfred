#!/usr/bin/env python3
"""Serveur local de l'interface d'Alfred (http://localhost:8790), Mac seulement.

Il sert la page et lui donne accès aux outils : ceux du pont (agenda, mails,
mémoire, rappels, musique...) et ceux de bureau.py. Il écoute sur 127.0.0.1,
garde le jeton du pont pour lui et refuse toute requête venue d'un autre site.
"""
import hmac
import json
import os
import re
import secrets
import subprocess
import sys
import time
import urllib.error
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
# Connexion signée : la page ne contient plus l'identifiant de l'agent. Le Mac
# demande à ElevenLabs un laissez-passer de 15 min avec la clé de Marko, qui ne
# quitte jamais le Mac. L'iPhone appairé passe par le tunnel avec sa clé d'appareil.
AGENT = os.environ.get("ALFRED_AGENT", "agent_1901ma63429wf8v98d8efv81hnqb")
DOSSIER = Path(os.environ.get("ALFRED_DOSSIER", Path.home() / ".alfred"))
CLE_API = DOSSIER / "elevenlabs.key"
CLE_IPHONE = DOSSIER / "cle-iphone"
TUNNEL_LOG = Path(os.environ.get("ALFRED_TUNNEL_LOG", ICI.parent / "tunnel.log"))
PAGE_IPHONE = os.environ.get("ALFRED_PAGE_IPHONE", "https://vasicmarko2007-design.github.io")
ELEVEN = os.environ.get("ALFRED_ELEVEN", "https://api.elevenlabs.io")
PONT_BASE = PONT.rsplit("/mcp", 1)[0]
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


def cle_iphone():
    if not CLE_IPHONE.exists():
        DOSSIER.mkdir(mode=0o700, exist_ok=True)
        CLE_IPHONE.write_text(secrets.token_urlsafe(32))
        os.chmod(CLE_IPHONE, 0o600)
    return CLE_IPHONE.read_text().strip()


def adresse_tunnel():
    fixe = DOSSIER / "adresse-fixe"  # Tailscale Funnel : ne change pas au redémarrage
    if fixe.exists() and fixe.read_text().strip():
        return fixe.read_text().strip()
    try:
        urls = re.findall(r"https://[a-z0-9-]+\.trycloudflare\.com", TUNNEL_LOG.read_text()[-200_000:])
        return urls[-1] if urls else None
    except OSError:
        return None


def laissez_passer():
    if not CLE_API.exists():
        return 503, {"error": "no_key", "text": "No ElevenLabs API key on the Mac yet (~/.alfred/elevenlabs.key)."}
    req = urllib.request.Request(
        ELEVEN + "/v1/convai/conversation/get-signed-url?agent_id=" + AGENT,
        headers={"xi-api-key": CLE_API.read_text().strip()})
    try:
        with _SANS_PROXY.open(req, timeout=15) as r:
            url = json.loads(r.read()).get("signed_url")
    except Exception as e:  # noqa: BLE001
        return 502, {"error": "eleven", "text": "ElevenLabs refused the pass (%s)." % str(e)[:80]}
    return (200, {"signedUrl": url}) if url else (502, {"error": "eleven", "text": "No pass returned."})


class H(SimpleHTTPRequestHandler):
    def _iphone(self):
        got = (self.headers.get("X-Alfred-Cle") or "").strip()
        return bool(got) and hmac.compare_digest(got, cle_iphone())

    def _cors(self):
        if self.headers.get("Origin") == PAGE_IPHONE:
            self.send_header("Access-Control-Allow-Origin", PAGE_IPHONE)
            self.send_header("Access-Control-Allow-Headers", "X-Alfred-Cle")
            self.send_header("Access-Control-Allow-Methods", "GET")
            self.send_header("Vary", "Origin")

    def _vers_pont(self):
        # Le tunnel arrive ici ; /mcp est relayé tel quel au pont, qui vérifie son propre jeton.
        n = int(self.headers.get("Content-Length") or 0)
        if n > 2_000_000:
            return self._json(413, {"error": "too large"})
        corps = self.rfile.read(n) if n else None
        garde = {"authorization", "content-type", "accept", "mcp-session-id", "mcp-protocol-version", "last-event-id"}
        entetes = {k: v for k, v in self.headers.items() if k.lower() in garde}
        req = urllib.request.Request(PONT_BASE + self.path, data=corps, method=self.command, headers=entetes)
        try:
            r = _SANS_PROXY.open(req, timeout=180)
        except urllib.error.HTTPError as e:
            r = e
        except Exception:  # noqa: BLE001
            return self._json(502, {"error": "bridge down"})
        data = r.read()
        self.send_response(r.status if hasattr(r, "status") else r.code)
        for k, v in r.headers.items():
            if k.lower() in {"content-type", "mcp-session-id", "www-authenticate"}:
                self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        super().end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _chez_nous(self):
        if any(self.headers.get(h) for h in ("Cf-Ray", "Cf-Connecting-Ip", "X-Forwarded-For", "Tailscale-Funnel-Request", "Tailscale-User-Login")):
            return False  # arrivé par le tunnel : jamais traité comme le Mac lui-même
        hotes = {"localhost:%d" % PORT, "127.0.0.1:%d" % PORT}
        origine = self.headers.get("Origin")
        return self.headers.get("Host") in hotes and (
            origine is None or origine in {"http://" + h for h in hotes})

    def _json(self, code, obj):
        d = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self._cors()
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
        chemin = self.path.split("?")[0]
        if chemin == "/mcp":
            return self._vers_pont()
        if chemin == "/api/session":
            if not (self._chez_nous() or self._iphone()):
                return self._json(403, {"error": "forbidden"})
            return self._json(*laissez_passer())
        if not self._chez_nous():
            return self._json(403, {"error": "forbidden"})
        if chemin == "/api/appairage":
            return self._json(200, {"url": adresse_tunnel(), "cle": cle_iphone()})
        if chemin == "/api/tools":
            return self._json(200, outils())
        if chemin == "/":
            self.path = "/alfred.html"
        elif Path(chemin).suffix.lower() not in PUBLICS or chemin.startswith("/rangements"):
            return self._json(404, {"error": "not found"})
        super().do_GET()

    def do_HEAD(self):
        self._json(405, {"error": "GET only"})

    def do_DELETE(self):
        if self.path.split("?")[0] == "/mcp":
            return self._vers_pont()
        self._json(404, {"error": "not found"})

    def do_POST(self):
        if self.path.split("?")[0] == "/mcp":
            return self._vers_pont()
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
