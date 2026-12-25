import json, os, sys, tempfile, threading, unittest, urllib.request, urllib.error
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
os.environ["ALFRED_TEST"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bureau, serveur  # noqa: E401,E402


class Bureau(unittest.TestCase):
    def setUp(self):
        self.h = Path(tempfile.mkdtemp()).resolve()
        (self.h / "Downloads").mkdir()
        for k, v in {"HOME": self.h, "JOURNAL": self.h / "r.json", "ICLOUD": self.h / "icloud"}.items():
            p = mock.patch.object(bureau, k, v); p.start(); self.addCleanup(p.stop)

    def test_ranger_et_annuler(self):
        d = self.h / "Downloads"
        (d / "Images").mkdir(); (d / "Images/a.png").write_text("ancien")
        for n in ("a.png", "b.pdf", "c.xyz", ".cache", "film.mp4.crdownload"):
            (d / n).write_text(n)
        (d / "dossier").mkdir()
        t, err, data = bureau.appeler("tidy_downloads", {})
        self.assertFalse(err); self.assertEqual(data["count"], 3)
        self.assertEqual((d / "Images/a.png").read_text(), "ancien")
        self.assertEqual((d / "Images/a (2).png").read_text(), "a.png")
        self.assertTrue((d / "film.mp4.crdownload").exists() and (d / ".cache").exists() and (d / "dossier").is_dir())
        self.assertEqual(bureau.appeler("tidy_downloads", {"undo": True})[2]["count"], 3)
        self.assertEqual((d / "a.png").read_text(), "a.png"); self.assertTrue((d / "b.pdf").exists())

    def test_iphone(self):
        (self.h / "icloud").mkdir(); (self.h / "s.pdf").write_text("x"); (self.h / ".ssh").mkdir(); (self.h / ".ssh/id").write_text("k")
        self.assertFalse(bureau.appeler("send_to_iphone", {"file": str(self.h / "s.pdf")})[1])
        self.assertTrue((self.h / "icloud/Alfred/s.pdf").exists())
        self.assertTrue(bureau.appeler("send_to_iphone", {"file": str(self.h / ".ssh/id")})[1])
        self.assertTrue(bureau.appeler("send_to_iphone", {"file": "/etc/passwd"})[1])

    def test_whatsapp_prerempli(self):
        with mock.patch.object(bureau, "_open") as o, mock.patch.object(bureau, "_osa", return_value="Hugo B\t06 11 22 33 44"):
            t, err, d = bureau.appeler("whatsapp", {"to": "Hugo", "text": "J'arrive & vite"})
        self.assertEqual(o.call_args[0][0], "whatsapp://send?phone=33611223344&text=J%27arrive%20%26%20vite")
        self.assertIn("NOT sent", t)

    def test_permission_mac(self):
        with mock.patch.object(bureau, "_osa", side_effect=RuntimeError("not allowed assistive access")):
            self.assertIn("System Settings", bureau.appeler("windows", {"left": "Safari"})[0])

    def test_marches(self):
        import io
        n = 40; q = {k: [100 + i + d for i in range(n)] for k, d in (("open", 0), ("high", 2), ("low", -2), ("close", 1))}; q["open"][5] = None
        rep = {"chart": {"result": [{"meta": {"gmtoffset": 0}, "timestamp": [1790000000 + 86400 * i for i in range(n)], "indicators": {"quote": [q]}}]}}
        def url(r, timeout=0):
            if "VIX" in r.full_url: raise OSError("panne")
            return io.BytesIO(json.dumps(rep).encode())
        with mock.patch.object(bureau.urllib.request, "urlopen", side_effect=url):
            t, e, d = bureau.appeler("market_recap", {})
        self.assertFalse(e); self.assertEqual([m["symbol"] for m in d["markets"]], ["ES", "NQ", "CL"]); self.assertEqual(len(d["markets"][0]["candles"]), n - 1)
        self.assertAlmostEqual(d["markets"][0]["change"], 100 / 139); self.assertIn("No price for: VIX", t); self.assertIn("Above its 20-day average (130.50)", t)

    def test_musique(self):
        m = self.h / "musique"; m.mkdir(); p = mock.patch.object(bureau, "MUSIQUE", m); p.start(); self.addCleanup(p.stop)
        self.assertTrue(bureau.appeler("intro_music", {})[1])
        (m / "intro.m4a").write_text("x"); (m / "intro.json").write_text(json.dumps({"spotify": "spotify:track:" + "a" * 22, "position": 31}))
        with mock.patch.object(bureau, "_a_spotify", return_value=True), mock.patch.object(bureau, "_osa", return_value="55") as o:
            self.assertEqual(bureau.appeler("intro_music", {})[2], {"source": "spotify"}); self.assertEqual(o.call_args[0][1:], ("spotify:track:" + "a" * 22, 31))
            bureau.appeler("intro_music", {"action": "stop"}); self.assertEqual(o.call_args[0][1], 55)
        with mock.patch.object(bureau, "_a_spotify", return_value=False), mock.patch.object(bureau, "_osa", side_effect=AssertionError("ne doit pas appeler Spotify")):
            self.assertEqual(bureau.appeler("intro_music", {})[2], {"source": "file", "url": "musique/intro.m4a"})


class Pont(BaseHTTPRequestHandler):
    def do_POST(self):
        m = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        ok = self.headers["Authorization"] == "Bearer secret"
        r = {"tools": [{"name": "agenda", "inputSchema": {"properties": {"jours": {"type": "integer"}}}}]} if m["method"] == "tools/list" \
            else {"content": [{"type": "text", "text": "reçu " + m["params"]["name"]}], "isError": not ok}
        b = json.dumps({"result": r}).encode(); self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def log_message(self, *a): pass


class Serveur(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        d = Path(tempfile.mkdtemp()); (d / "alfred.html").write_text("page"); (d / "serveur.py").write_text("code"); (d / "j").write_text("secret\n")
        p = ThreadingHTTPServer(("127.0.0.1", 0), Pont); threading.Thread(target=p.serve_forever, daemon=True).start()
        s = ThreadingHTTPServer(("127.0.0.1", 0), partial(serveur.H, directory=str(d))); threading.Thread(target=s.serve_forever, daemon=True).start()
        serveur.PONT = "http://127.0.0.1:%d/mcp" % p.server_port; serveur.JETON = d / "j"; serveur.PORT = s.server_port

    def req(self, path, body=None, **h):
        r = urllib.request.Request("http://127.0.0.1:%d%s" % (serveur.PORT, path), data=json.dumps(body).encode() if body is not None else None, headers=h)
        try:
            with serveur._SANS_PROXY.open(r) as x: return x.status, x.read().decode()
        except urllib.error.HTTPError as e: return e.code, e.read().decode()

    def test_page_et_code_cache(self):
        self.assertEqual(self.req("/"), (200, "page")); self.assertEqual(self.req("/serveur.py")[0], 404); self.assertEqual(self.req("/j")[0], 404)
    def test_outils(self):
        t = json.loads(self.req("/api/tools")[1]); self.assertTrue(t["bridge"]); self.assertIn("agenda", [x["name"] for x in t["tools"]])
    def test_appel(self):
        r = json.loads(self.req("/api/call", {"tool": "agenda"}, **{"X-Alfred": "1"})[1]); self.assertEqual((r["text"], r["error"]), ("reçu agenda", False))
    def test_calendar_ferme(self):
        ferme = {"isError": True, "content": [{"type": "text", "text": "Erreur (-600)"}]}; ok = {"content": [{"type": "text", "text": "Agenda"}]}
        with mock.patch.object(serveur, "pont", side_effect=[ferme, ok]) as p, mock.patch.object(serveur.subprocess, "run") as o, mock.patch.object(serveur.time, "sleep"):
            r = serveur.executer("agenda", {})
        self.assertEqual((r["text"], r["error"], p.call_count, o.call_args[0][0][-1]), ("Agenda", False, 2, "Calendar"))
    def test_sites_tiers_refuses(self):
        b = {"tool": "agenda"}
        self.assertEqual(self.req("/api/call", b)[0], 403)
        self.assertEqual(self.req("/api/call", b, **{"X-Alfred": "1", "Origin": "https://evil.test"})[0], 403)
        self.assertEqual(self.req("/api/tools", **{"Host": "evil.test"})[0], 403)


if __name__ == "__main__":
    unittest.main()
