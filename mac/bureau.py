"""Actions « bureau » de l'interface d'Alfred, en plus des outils du pont.

Règle : rien n'envoie, ne paie ni ne supprime. Les messages s'ouvrent préremplis
et c'est Marko qui appuie sur Envoyer ; le rangement des téléchargements déplace
sans écraser et s'annule. Chaque action renvoie (texte, erreur, données pour l'écran).
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

HOME = Path(os.path.expanduser("~"))
ICI = Path(__file__).resolve().parent
JOURNAL = ICI / "rangements.json"
ICLOUD = HOME / "Library/Mobile Documents/com~apple~CloudDocs"

FAMILLES = {
    "Images": "jpg jpeg png gif webp heic svg tiff bmp avif",
    "Videos": "mp4 mov mkv avi webm m4v",
    "Audio": "mp3 wav m4a aac flac aiff",
    "Documents": "pdf doc docx txt md rtf pages odt epub",
    "Sheets": "xls xlsx csv numbers ods tsv",
    "Slides": "ppt pptx key odp",
    "Archives": "zip rar 7z tar gz tgz",
    "Installers": "dmg pkg",
    "Code": "html css js ts py json swift sh ipynb xml yaml yml",
}
EN_COURS = {".crdownload", ".part", ".download", ".partial"}


def _osa(script, *args, timeout=20):
    """AppleScript, arguments passés à part : le texte dicté n'est jamais du code."""
    p = subprocess.run(["osascript", "-e", script, *[str(a) for a in args]],
                       capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError((p.stderr or "failed").strip()[:300])
    return p.stdout.strip()


def _open(*cible):
    p = subprocess.run(["open", *cible], capture_output=True, text=True, timeout=20)
    if p.returncode != 0:
        raise RuntimeError(p.stderr.strip()[:200] or "could not open")


def _court(p):
    return str(p).replace(str(HOME), "~", 1)


# ---------- fenêtres ----------

_PLACER = '''on run argv
set nom to item 1 of argv
set x1 to (item 2 of argv) as integer
set y1 to (item 3 of argv) as integer
set x2 to (item 4 of argv) as integer
set y2 to (item 5 of argv) as integer
tell application nom to activate
delay 0.4
try
  tell application nom to set bounds of front window to {x1, y1, x2, y2}
on error
  tell application "System Events" to tell (first process whose frontmost is true)
    set position of front window to {x1, y1}
    set size of front window to {x2 - x1, y2 - y1}
  end tell
end try
end run'''


def windows(a):
    gauche, droite = (a.get("left") or "").strip(), (a.get("right") or "").strip()
    if not gauche and not droite:
        return "Which apps, sir? Give left and right.", True, None
    b = [int(v) for v in _osa('tell application "Finder" to get bounds of window of desktop').split(",")]
    haut, milieu, faits = b[1] + 38, (b[0] + b[2]) // 2, []
    zones = [(droite, (milieu, haut, b[2], b[3])), (gauche, (b[0], haut, milieu, b[3]))]
    if not (gauche and droite):
        zones = [z for z in zones if z[0]]
    for nom, z in zones:
        if nom:
            _osa(_PLACER, nom, *z)
            faits.append(nom)
    return "Placed: %s." % ", ".join(reversed(faits)), False, {"left": gauche, "right": droite}


# ---------- téléchargements ----------

def _famille(p):
    ext = p.suffix.lower().lstrip(".")
    return next((f for f, exts in FAMILLES.items() if ext in exts.split()), "Other")


def _libre(dest):
    if not dest.exists():
        return dest
    n = 2
    while True:
        d = dest.with_name("%s (%d)%s" % (dest.stem, n, dest.suffix))
        if not d.exists():
            return d
        n += 1


def tidy_downloads(a):
    src = HOME / "Downloads"
    if a.get("undo"):
        return _annuler()
    faits, compte = [], {}
    for p in sorted(src.iterdir()):
        if p.name.startswith(".") or p.is_symlink() or not p.is_file() or p.suffix.lower() in EN_COURS:
            continue
        f = _famille(p)
        (src / f).mkdir(exist_ok=True)
        d = _libre(src / f / p.name)
        os.rename(p, d)
        faits.append([str(p), str(d)])
        compte[f] = compte.get(f, 0) + 1
        JOURNAL.write_text(json.dumps(faits, ensure_ascii=False), encoding="utf-8")
    items = [{"label": k, "value": v} for k, v in sorted(compte.items(), key=lambda x: -x[1])]
    if not faits:
        return "Downloads is already tidy, sir.", False, {"count": 0, "items": []}
    return "%d files sorted into %d folders. Nothing deleted, and it can be undone." % (
        len(faits), len(items)), False, {"count": len(faits), "items": items}


def _annuler():
    if not JOURNAL.exists():
        return "There is nothing to undo.", False, None
    n = 0
    for avant, apres in json.loads(JOURNAL.read_text(encoding="utf-8")):
        if os.path.exists(apres):
            os.rename(apres, _libre(Path(avant)))
            n += 1
    JOURNAL.rename(JOURNAL.with_suffix(".annule.json"))
    return "%d files put back where they were." % n, False, {"count": n, "items": []}


# ---------- fichiers, vidéos, iPhone ----------

def _chercher(q, video=False):
    q = re.sub(r'["\\*]', "", q).strip()
    if video:
        req = 'kMDItemContentTypeTree == "public.movie"' + (' && kMDItemFSName == "*%s*"cd' % q if q else "")
        cmd = ["mdfind", "-onlyin", str(HOME), req]
    else:
        cmd = ["mdfind", "-onlyin", str(HOME), "-name", q]
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=20).stdout.splitlines()
    hits = [Path(h) for h in out if "/Library/" not in h and "/." not in h and "/node_modules/" not in h]
    hits = [h for h in hits if h.is_file()]
    return sorted(hits, key=lambda h: -h.stat().st_mtime)[:8]


def find_video(a):
    hits = _chercher(a.get("query") or "", video=True)
    items = [{"label": h.name, "detail": time.strftime("%d %b %Y", time.localtime(h.stat().st_mtime)),
              "value": "%d MB" % (h.stat().st_size / 1e6), "path": _court(h)} for h in hits]
    if not hits:
        return "No video by that name on the Mac.", False, {"items": []}
    if a.get("open"):
        app = (a.get("app") or "").strip()
        _open(*(["-a", app] if app else []), str(hits[0]))
    return "Videos, newest first:\n" + "\n".join("%(path)s (%(detail)s, %(value)s)" % i for i in items), False, {
        "items": items, "opened": bool(a.get("open"))}


def send_to_iphone(a):
    q = (a.get("file") or "").strip()
    if not q:
        return "Which file, sir?", True, None
    p = Path(os.path.expanduser(q)) if q.startswith(("/", "~")) else None
    if p is None:
        hits = _chercher(q)
        exact = [h for h in hits if h.name.lower() == q.lower()]
        if not hits:
            return "I cannot find « %s » on the Mac." % q, True, None
        if len(hits) > 1 and len(exact) != 1:
            return "Several files match; ask sir which one, then call again with its path:\n" + "\n".join(
                map(_court, hits)), False, None
        p = (exact or hits)[0]
    p = p.resolve()
    if HOME.resolve() not in p.parents or any(x.startswith(".") for x in p.relative_to(HOME.resolve()).parts):
        return "That file is outside sir's own folders.", True, None
    if not p.is_file():
        return "That file does not exist.", True, None
    if not ICLOUD.is_dir():
        return "iCloud Drive is not switched on on this Mac.", True, None
    d = ICLOUD / "Alfred"
    d.mkdir(exist_ok=True)
    shutil.copy2(p, _libre(d / p.name))
    return ("%s is copied to iCloud Drive, folder Alfred. It appears on the iPhone in the Files app once "
            "iCloud has synced." % p.name), False, {"file": p.name}


# ---------- messages préremplis ----------

def _numero(brut):
    n = re.sub(r"[^\d+]", "", brut)
    if n.startswith("00"):
        n = "+" + n[2:]
    if n.startswith("0"):
        n = "+33" + n[1:]
    return n.lstrip("+")


def whatsapp(a):
    qui, texte = (a.get("to") or "").strip(), (a.get("text") or "").strip()
    if not texte:
        return "What should the message say, sir?", True, None
    num, nom = "", qui
    if re.fullmatch(r"[\d\s+().-]{8,}", qui):
        num = _numero(qui)
    elif qui:
        out = _osa('''on run argv
set out to ""
tell application "Contacts"
  repeat with p in (every person whose name contains (item 1 of argv))
    repeat with ph in phones of p
      set out to out & (name of p) & tab & (value of ph) & linefeed
    end repeat
  end repeat
end tell
return out
end run''', qui)
        lignes = [l.split("\t") for l in out.splitlines() if "\t" in l]
        noms = sorted({l[0] for l in lignes})
        if len(noms) > 1:
            return "Several contacts match, ask sir which one: " + ", ".join(noms[:8]), False, None
        if lignes:
            nom, num = lignes[0][0], _numero(lignes[0][1])
    url = "whatsapp://send?" + ("phone=%s&" % num if num else "") + "text=" + urllib.parse.quote(texte)
    _open(url)
    fin = "" if num else " I found no number for that name, so sir must pick the chat."
    return ("WhatsApp is open with the message written. It is NOT sent: sir presses Send himself." + fin), False, {
        "to": nom, "text": texte}


def compose_email(a):
    q = {"view": "cm", "fs": "1", "to": a.get("to") or "", "su": a.get("subject") or "", "body": a.get("body") or ""}
    _open("https://mail.google.com/mail/?" + urllib.parse.urlencode(q))
    return "The email is written in Gmail. It is NOT sent: sir reviews it and presses Send.", False, {
        "to": q["to"], "subject": q["su"], "body": q["body"]}


# ---------- Spotify ----------

def _a_spotify():
    """Sans ce contrôle, macOS ouvre une fenêtre « Où se trouve Spotify ? » et tout se fige."""
    return any((d / "Spotify.app").is_dir() for d in (Path("/Applications"), HOME / "Applications"))


def spotify(a):
    act, q = (a.get("action") or "now").strip(), (a.get("query") or "").strip()
    if not _a_spotify():
        if q:
            _open("https://open.spotify.com/search/" + urllib.parse.quote(q))
            return "Spotify is not installed on this Mac, so the search is open in the browser.", False, None
        return "Spotify is not installed on this Mac.", False, None
    if act == "search" or (act == "play" and q):
        _open("spotify:search:" + urllib.parse.quote(q))
        return "Spotify is open on the search for « %s ». Sir picks the track." % q, False, None
    cmd = {"play": "play", "pause": "pause", "next": "next track", "previous": "previous track"}.get(act)
    if cmd:
        _osa('tell application "Spotify" to %s' % cmd)
        time.sleep(.5)
    elif act != "now":
        return "Unknown Spotify action.", True, None
    out = _osa('''if application "Spotify" is not running then return ""
tell application "Spotify"
  set t to current track
  return (name of t) & tab & (artist of t) & tab & (album of t) & tab & ((duration of t) as string) & tab & ((player position) as string) & tab & ((player state) as string) & tab & (artwork url of t)
end tell''')
    if not out:
        return "Spotify is not running.", False, None
    c = (out.split("\t") + [""] * 7)[:7]
    f = lambda s: float(s.replace(",", ".") or 0)  # noqa: E731
    d = {"title": c[0], "artist": c[1], "album": c[2], "duration": f(c[3]) / 1000, "position": f(c[4]),
         "playing": c[5] == "playing", "art": c[6] if c[6].startswith("https://") else ""}
    return "%s: %s by %s." % ("Playing" if d["playing"] else "Paused", c[0], c[1]), False, d


# ---------- marchés ----------

MARCHES = [("ES=F", "S&P 500", "ES", 2), ("NQ=F", "Nasdaq 100", "NQ", 2), ("CL=F", "Crude oil", "CL", 2)]
AUTRES = [("^VIX", "VIX", "VIX", 2), ("DX-Y.NYB", "Dollar index", "DXY", 2), ("^TNX", "US 10-year", "10Y", 2),
          ("GC=F", "Gold", "GC", 1), ("BTC-USD", "Bitcoin", "BTC", 0)]


def _bougies(sym):
    """Bougies journalières de Yahoo Finance (cours différés), les jours vides sont ignorés."""
    err = None
    for host in ("query1", "query2"):
        try:
            req = urllib.request.Request("https://%s.finance.yahoo.com/v8/finance/chart/%s?interval=1d&range=6mo"
                                         % (host, urllib.parse.quote(sym)), headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=8) as r:
                res = json.loads(r.read())["chart"]["result"][0]
            break
        except Exception as e:  # noqa: BLE001
            err = e
    else:
        raise RuntimeError("no price for %s (%s)" % (sym, err))
    q, dec, jours = res["indicators"]["quote"][0], res["meta"].get("gmtoffset") or 0, {}
    for t, o, h, l, c in zip(res["timestamp"], q["open"], q["high"], q["low"], q["close"]):
        if None not in (o, h, l, c):
            j = datetime.fromtimestamp(t + dec, timezone.utc).strftime("%Y-%m-%d")
            if j in jours:  # Yahoo répète parfois le jour en cours : on fusionne
                p = jours[j]
                o, h, l = p["open"], max(h, p["high"]), min(l, p["low"])
            jours[j] = {"time": j, "open": o, "high": h, "low": l, "close": c}
    b = [jours[k] for k in sorted(jours)]
    if len(b) < 2:
        raise RuntimeError("not enough prices for " + sym)
    return b


def _lecture(b, dec):
    """Constats calculés sur les bougies : rien n'est prédit ni inventé."""
    d, v = b[-1], b[-2]
    f = lambda x: format(x, ",.%df" % dec)  # noqa: E731
    out = []
    if d["close"] > v["high"]:
        out.append("Above the previous day's high (%s)." % f(v["high"]))
    elif d["close"] < v["low"]:
        out.append("Below the previous day's low (%s)." % f(v["low"]))
    elif d["high"] <= v["high"] and d["low"] >= v["low"]:
        out.append("Inside day, between %s and %s." % (f(v["low"]), f(v["high"])))
    else:
        out.append("Back inside the previous day's range.")
    if len(b) >= 20:
        m = sum(x["close"] for x in b[-20:]) / 20
        out.append("%s its 20-day average (%s)." % ("Above" if d["close"] >= m else "Below", f(m)))
        h, l = max(x["high"] for x in b[-20:]), min(x["low"] for x in b[-20:])
        out.append("20-day range %s to %s." % (f(l), f(h)))
    if len(b) >= 15:
        moy = sum(x["high"] - x["low"] for x in b[-15:-1]) / 14
        if moy:
            out.append("The day's range is %d%% of its usual size." % round((d["high"] - d["low"]) / moy * 100))
    return out


def market_recap(a):
    def un(m):
        sym, nom, court, dec = m
        try:
            b = _bougies(sym)
        except Exception:  # noqa: BLE001
            return None
        return {"symbol": court, "name": nom, "decimals": dec, "date": b[-1]["time"], "last": b[-1]["close"],
                "change": (b[-1]["close"] / b[-2]["close"] - 1) * 100, "candles": b, "notes": _lecture(b, dec)}
    with ThreadPoolExecutor(8) as ex:
        tout = list(ex.map(un, MARCHES + AUTRES))
    gros = [x for x in tout[:len(MARCHES)] if x]
    petits = [{k: v for k, v in x.items() if k not in ("candles", "notes")} for x in tout[len(MARCHES):] if x]
    if not gros:
        return "The price service is not answering, so there is no recap.", True, None
    n = lambda x: format(x["last"], ",.%df" % x["decimals"])  # noqa: E731
    t = "Daily prices from Yahoo Finance, delayed. Facts only, not advice.\n"
    t += "\n".join("%s, session of %s: %s (%+.2f%%). %s" % (x["name"], x["date"], n(x), x["change"], " ".join(x["notes"])) for x in gros)
    t += "\n" + "; ".join("%s %s (%+.2f%%, %s)" % (x["name"], n(x), x["change"], x["date"]) for x in petits)
    manque = [m[1] for m, x in zip(MARCHES + AUTRES, tout) if not x]
    return t + ("\nNo price for: " + ", ".join(manque) if manque else ""), False, {"markets": gros, "others": petits}


# ---------- musique de l'intro ----------

MUSIQUE = ICI / "musique"
_avant = {}


def intro_music(a):
    """Joue le passage choisi dans musique/intro.json avec Spotify, sinon le fichier local."""
    act = a.get("action") or "start"
    if act == "start":
        try:
            c = json.loads((MUSIQUE / "intro.json").read_text())
        except (OSError, ValueError):
            c = {}
        uri = str(c.get("spotify") or "")
        if re.fullmatch(r"spotify:track:[A-Za-z0-9]{22}", uri) and _a_spotify():
            try:
                v = _osa('''on run argv
tell application "Spotify"
  set v to sound volume
  set sound volume to 0
  play track (item 1 of argv)
  repeat 40 times
    delay 0.1
    if player state is playing and player position > 0 then exit repeat
  end repeat
  set player position to ((item 2 of argv) as integer)
  set sound volume to 40
  return v
end tell
end run''', uri, int(float(c.get("position") or 0)))
                _avant["volume"] = max(10, int(v or 60))
                return "Music on.", False, {"source": "spotify"}
            except Exception:  # noqa: BLE001
                pass  # Spotify absent ou refusé : on prend le fichier
        f = next((x for x in sorted(MUSIQUE.glob("intro.*")) if x.suffix in (".m4a", ".mp3", ".wav")), None)
        if f:
            return "Music on.", False, {"source": "file", "url": "musique/" + f.name}
        return "No intro music on this Mac.", True, None
    if "volume" in _avant:
        if act == "rise":
            _osa('tell application "Spotify" to set sound volume to 80')
        elif act == "stop":
            _osa('''on run argv
tell application "Spotify"
  repeat with i from 8 to 0 by -1
    set sound volume to i * 5
    delay 0.12
  end repeat
  pause
  set sound volume to ((item 1 of argv) as integer)
end tell
end run''', _avant.pop("volume"))
    return "Done.", False, None


def mute_mic(a):
    coupe = a.get("muted") is not False
    _osa("set volume input volume %d" % (0 if coupe else 75))
    return "The Mac's microphone is %s." % ("muted" if coupe else "back on"), False, {"muted": coupe}


TOOLS = {
    "market_recap": (market_recap, "no argument. Real daily charts and factual reading of ES, NQ and crude oil, plus VIX, dollar, 10-year, gold, bitcoin"),
    "intro_music": (intro_music, "action: start|rise|stop. Used by the intro itself"),
    "windows": (windows, "left, right: app names. Puts two apps side by side"),
    "mute_mic": (mute_mic, "muted: true|false. Mutes the Mac's microphone for every app (you will no longer hear sir)"),
    "tidy_downloads": (tidy_downloads, "undo?: true. Sorts the Downloads folder by type, nothing deleted; undo puts it back"),
    "find_video": (find_video, "query?, open?: true, app?: e.g. Final Cut Pro, After Effects. Finds videos by file name"),
    "send_to_iphone": (send_to_iphone, "file: name or path. Copies it to iCloud Drive for the iPhone"),
    "whatsapp": (whatsapp, "to: contact name or number, text. Opens WhatsApp with the message written, sir sends it"),
    "compose_email": (compose_email, "to, subject, body. Opens Gmail with the draft written, sir sends it"),
    "spotify": (spotify, "action: play|pause|next|previous|now|search, query?"),
}


def appeler(nom, args):
    if sys.platform != "darwin" and not os.environ.get("ALFRED_TEST"):
        return "This only works on the Mac.", True, None
    try:
        return TOOLS[nom][0](args)
    except subprocess.TimeoutExpired:
        return "The Mac did not answer in time. A permission window may be waiting on screen.", True, None
    except Exception as e:  # noqa: BLE001
        m = str(e)
        if "-1743" in m or "-25211" in m or "assistive" in m or "Operation not permitted" in m:
            return ("macOS is blocking this. Sir must allow Alfred in System Settings, Privacy & Security "
                    "(Automation, Accessibility or Files)."), True, None
        return "It failed: %s" % m[:200], True, None
