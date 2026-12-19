#!/usr/bin/env python3
"""Veille école d'Alfred : Makersboard, Brightspace, Outlook emlyon.

Ce que fait le script, toutes les 15 minutes (via launchd) :
  1. lit les flux agenda (.ics) de Makersboard (planning) et Brightspace (échéances) ;
  2. lit les nouveaux mails de la boîte école dans l'app Mail du Mac (lecture seule) ;
  3. prévient Marko par une notification Mac quand : un cours bouge, est ajouté ou
     annulé ; un cours commence bientôt ; une échéance approche ; un mail école,
     Brightspace ou Makersboard arrive ;
  4. écrit un résumé dans ecole.json, que le pont MindCorpus peut donner à Alfred.

Rien n'est envoyé, supprimé ni modifié : lecture seule partout.
Python 3.9+ sans dépendance.

Usage :
  python3 veille.py run        un passage (ce que lance launchd)
  python3 veille.py resume     affiche le résumé JSON (pour un outil d'Alfred)
  python3 veille.py test       envoie une notification de test
  python3 veille.py reveil     affiche l'heure de réveil d'aujourd'hui et de demain
  python3 veille.py a-faire    liste les devoirs et contrôles pas encore faits
  python3 veille.py fait "essai finance"        marque comme fait (id ou morceau du titre)
  python3 veille.py pas-fait "essai finance"    annule un « fait » donné par erreur
  python3 veille.py ajouter "Contrôle de stats" "2027-01-12 10:00"   ajoute un devoir ou contrôle
"""
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.request
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.path.join(HERE, "config.json")
STATE = os.path.join(HERE, "etat.json")
ALERTS_LOG = os.path.join(HERE, "alertes.jsonl")
PARIS = ZoneInfo("Europe/Paris")

DEFAULTS = {
    "flux": [],                      # [{"nom": "Makersboard", "url": "...", "type": "cours"}, ...]
    "compte_mail": "",               # nom du compte école dans l'app Mail ("" = pas de mail)
    "mails_a_lire": 40,
    "rappel_cours_minutes": 45,
    "rappels_echeance_heures": [72, 24, 3],
    "nuit": [23, 7],                 # pas de notification entre 23 h et 7 h (gardées pour le matin)
    "sortie_resume": "~/Alfred/interface/ecole.json",
    "commande_alerte": "",           # option : commande lancée avec le texte de l'alerte en argument
    "rappel_quotidien": "18:00",     # heure du rappel quotidien des devoirs et contrôles pas encore faits
    "reveil_avant_minutes": 60,      # réveil = début du premier cours moins ce délai
    "sortie_reveil": "~/Alfred/veille-ecole/reveil.json",
}

DEADLINE_WORDS = re.compile(
    r"\b(due|échéance|echeance|rendu|à rendre|deadline|quiz|exam|examen|partiel|"
    r"dropbox|assignment|devoir|soumission|submission|contrôle|controle|midterm|final exam|ds)\b", re.I)
TEST_WORDS = re.compile(r"\b(contrôle|controle|exam|examen|partiel|quiz|midterm|final|ds|test)\b", re.I)
GRADE_WORDS = re.compile(r"\b(grade|note|notes|résultat|resultat|feedback|évaluation publiée|graded)\b", re.I)
URGENT_WORDS = re.compile(
    r"\b(urgent|annul|cancel|report|reschedul|changement de salle|room change|"
    r"rappel|reminder|absence|convocation)\w*", re.I)


# ---------------------------------------------------------------- utilitaires
def now():
    return datetime.now(timezone.utc)


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def load_config():
    cfg = dict(DEFAULTS)
    cfg.update(load_json(CONFIG, {}))
    return cfg


def fmt_when(dt):
    d = dt.astimezone(PARIS)
    today = now().astimezone(PARIS).date()
    if d.date() == today:
        day = "today"
    elif d.date() == today + timedelta(days=1):
        day = "tomorrow"
    else:
        day = d.strftime("%A %d %B")
    return f"{day} at {d.strftime('%H:%M')}"


class Lock:
    """Évite que launchd et une commande d'Alfred écrivent l'état en même temps."""
    def __enter__(self):
        self.f = open(STATE + ".lock", "w")
        fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *a):
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


# ---------------------------------------------------------------- liste « à faire »
def sync_tasks(state, upcoming, t):
    """Chaque devoir ou contrôle trouvé dans les agendas entre dans la liste à faire."""
    tasks = state.setdefault("taches", {})
    for eid, ev in upcoming.items():
        if not ev["echeance"]:
            continue
        task = tasks.get(eid)
        if ev["annule"]:
            tasks.pop(eid, None)
            continue
        if task is None:
            tasks[eid] = {"titre": ev["titre"], "echeance": ev["debut"], "source": ev["source"],
                          "fait": False, "fait_le": None}
        else:
            task["titre"], task["echeance"] = ev["titre"], ev["debut"]
    # on oublie ce qui est passé depuis plus de 2 jours
    limit = t - timedelta(days=2)
    for k in [k for k, v in tasks.items() if datetime.fromisoformat(v["echeance"]) < limit]:
        tasks.pop(k)


def pending_tasks(state, t=None):
    t = t or now()
    items = [dict(v, id=k) for k, v in state.get("taches", {}).items() if not v["fait"]]
    items.sort(key=lambda v: v["echeance"])
    for v in items:
        v["quand"] = fmt_when(datetime.fromisoformat(v["echeance"]))
        v["en_retard"] = datetime.fromisoformat(v["echeance"]) < t
    return items


def daily_reminder(cfg, state, alerts, t):
    hh, mm = map(int, cfg["rappel_quotidien"].split(":"))
    local = t.astimezone(PARIS)
    if (local.hour, local.minute) < (hh, mm):
        return
    items = pending_tasks(state, t)
    if not items:
        return
    tomorrow = local.date() + timedelta(days=1)
    for v in items:
        due = datetime.fromisoformat(v["echeance"]).astimezone(PARIS)
        if due.date() == tomorrow and TEST_WORDS.search(v["titre"]):
            notify(cfg, "Alfred · test tomorrow",
                   f"{v['titre']} is tomorrow at {due.strftime('%H:%M')}, sir. Shall we have a little recitation tonight?",
                   f"veille:{v['id']}", state, alerts)
    parts = [f"{v['titre']} ({'overdue' if v['en_retard'] else 'due ' + v['quand']})" for v in items[:4]]
    more = f", and {len(items) - 4} more" if len(items) > 4 else ""
    n = len(items)
    text = f"Still outstanding, sir ({n} item{'s' if n > 1 else ''}): " + "; ".join(parts) + more + "."
    notify(cfg, "Alfred · to do", text, f"quotidien:{local.date().isoformat()}", state, alerts)


def find_task(state, query):
    tasks = state.get("taches", {})
    if query in tasks:
        return [query]
    q = query.lower().strip()
    return [k for k, v in tasks.items() if q and q in v["titre"].lower()]


# ---------------------------------------------------------------- agenda .ics
def parse_ics_dt(value, params):
    value = value.strip()
    if "VALUE=DATE" in params or re.fullmatch(r"\d{8}", value):
        d = datetime.strptime(value[:8], "%Y%m%d")
        return d.replace(tzinfo=PARIS).astimezone(timezone.utc), True
    if value.endswith("Z"):
        return datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc), False
    tz = PARIS
    m = re.search(r"TZID=([^;:]+)", params)
    if m:
        try:
            tz = ZoneInfo(m.group(1).strip('"'))
        except Exception:
            tz = PARIS
    return datetime.strptime(value[:15], "%Y%m%dT%H%M%S").replace(tzinfo=tz).astimezone(timezone.utc), False


def unescape(text):
    return (text.replace("\\n", " ").replace("\\N", " ").replace("\\,", ",")
            .replace("\\;", ";").replace("\\\\", "\\").strip())


def parse_ics(text, source, kind):
    lines = []
    for raw in text.splitlines():
        if raw.startswith((" ", "\t")) and lines:
            lines[-1] += raw[1:]
        else:
            lines.append(raw)
    events, cur = [], None
    for line in lines:
        if line == "BEGIN:VEVENT":
            cur = {}
        elif line == "END:VEVENT" and cur is not None:
            if "start" in cur:
                summary = cur.get("summary", "(sans titre)")
                is_deadline = kind == "echeances" or bool(DEADLINE_WORDS.search(summary))
                uid = cur.get("uid") or hashlib.sha1(
                    (summary + cur["start"].isoformat()).encode()).hexdigest()
                rid = cur.get("recurrence_id", "")
                events.append({
                    "id": f"{source}:{uid}:{rid}",
                    "source": source,
                    "titre": summary,
                    "debut": cur["start"].isoformat(),
                    "fin": cur.get("end", cur["start"]).isoformat(),
                    "journee": cur.get("allday", False),
                    "lieu": cur.get("location", ""),
                    "echeance": is_deadline,
                    "annule": cur.get("status", "").upper() == "CANCELLED",
                })
            cur = None
        elif cur is not None and ":" in line:
            head, value = line.split(":", 1)
            name, _, params = head.partition(";")
            name = name.upper()
            if name == "DTSTART":
                cur["start"], cur["allday"] = parse_ics_dt(value, params)
            elif name == "DTEND":
                cur["end"], _ = parse_ics_dt(value, params)
            elif name == "SUMMARY":
                cur["summary"] = unescape(value)
            elif name == "LOCATION":
                cur["location"] = unescape(value)
            elif name == "UID":
                cur["uid"] = value.strip()
            elif name == "STATUS":
                cur["status"] = value.strip()
            elif name == "RECURRENCE-ID":
                cur["recurrence_id"] = value.strip()
    return events


def fetch_feed(feed):
    url = feed["url"].replace("webcal://", "https://", 1)
    req = urllib.request.Request(url, headers={"User-Agent": "alfred-veille/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", errors="replace")


# ---------------------------------------------------------------- app Mail (lecture seule)
MAIL_SCRIPT = r'''
on run argv
    set acctName to item 1 of argv
    set maxN to (item 2 of argv) as integer
    set sepF to (ASCII character 31)
    set sepR to (ASCII character 30)
    set out to ""
    tell application "Mail"
        set mb to missing value
        repeat with boxName in {"INBOX", "Inbox", "Boîte de réception"}
            try
                set mb to mailbox (contents of boxName) of account acctName
                exit repeat
            end try
        end repeat
        if mb is missing value then return "ERREUR: boite introuvable"
        set n to count of messages of mb
        if n > maxN then set n to maxN
        repeat with i from 1 to n
            set m to message i of mb
            set delta to ((date received of m) - (current date))
            set out to out & (message id of m) & sepF & (sender of m) & sepF & (subject of m) & sepF & (delta as string) & sepF & (read status of m as string) & sepR
        end repeat
    end tell
    return out
end run
'''


def read_mail(cfg):
    account = cfg.get("compte_mail")
    if not account or sys.platform != "darwin":
        return None
    res = subprocess.run(["osascript", "-e", MAIL_SCRIPT, account, str(cfg["mails_a_lire"])],
                         capture_output=True, text=True, timeout=120)
    if res.returncode != 0 or res.stdout.startswith("ERREUR"):
        raise RuntimeError((res.stderr or res.stdout).strip()[:300])
    t0 = now()
    mails = []
    for rec in res.stdout.strip().split("\x1e"):
        parts = rec.split("\x1f")
        if len(parts) != 5:
            continue
        mid, sender, subject, delta, is_read = parts
        try:
            received = t0 + timedelta(seconds=float(delta.replace(",", ".")))
        except ValueError:
            received = t0
        mails.append({"id": mid, "de": sender, "objet": subject,
                      "recu": received.isoformat(), "lu": is_read.strip() == "true"})
    return mails


def classify_mail(m):
    blob = f"{m['de']} {m['objet']}".lower()
    if "d2l" in blob or "brightspace" in blob:
        src = "Brightspace"
    elif "makersboard" in blob:
        src = "Makersboard"
    else:
        src = "Outlook"
    sender = re.sub(r"\s*<.*?>", "", m["de"]).strip().strip('"') or m["de"]
    if src == "Brightspace" and GRADE_WORDS.search(m["objet"]):
        # les notes sont un sujet sensible : on ne donne jamais le détail dans la notification
        return src, "A new grade or feedback has been posted on Brightspace, sir.", True
    urgent = bool(URGENT_WORDS.search(m["objet"]))
    text = f"{'Urgent, sir. ' if urgent else ''}New {src} message from {sender}: {m['objet']}"
    return src, text, False


# ---------------------------------------------------------------- alertes
def notify(cfg, title, text, key, state, alerts):
    if key in state["deja"]:
        return
    state["deja"][key] = now().isoformat()
    alerts.append({"quand": now().isoformat(), "titre": title, "texte": text})


def is_night(cfg):
    h = now().astimezone(PARIS).hour
    start, end = cfg["nuit"]
    if start == end:
        return False
    if start > end:
        return h >= start or h < end
    return start <= h < end


def deliver(cfg, alerts, state):
    pending = state.setdefault("en_attente", []) + alerts
    state["en_attente"] = []
    if not pending:
        return
    with open(ALERTS_LOG, "a", encoding="utf-8") as f:
        for a in alerts:
            f.write(json.dumps(a, ensure_ascii=False) + "\n")
    if is_night(cfg):
        state["en_attente"] = pending[-30:]
        return
    if len(pending) > 4:
        shown = pending[:3] + [{"titre": "Alfred",
                                "texte": f"…and {len(pending) - 3} more school updates, sir."}]
    else:
        shown = pending
    for a in shown:
        if sys.platform == "darwin":
            script = ('display notification (item 2 of argv) with title (item 1 of argv) '
                      'sound name "Glass"')
            subprocess.run(["osascript", "-e", f"on run argv\n{script}\nend run",
                            a["titre"], a["texte"]], capture_output=True, timeout=20)
        else:
            print(f"[NOTIF] {a['titre']} — {a['texte']}")
        if cfg.get("commande_alerte"):
            subprocess.run([os.path.expanduser(cfg["commande_alerte"]), a["texte"]],
                           capture_output=True, timeout=60)


# ---------------------------------------------------------------- passage
def run():
    cfg = load_config()
    state = load_json(STATE, {"evenements": {}, "mails_vus": [], "deja": {}, "erreurs": {}})
    state.setdefault("deja", {})
    state.setdefault("erreurs", {})
    first_run = not state.get("initialise")
    alerts, t = [], now()
    events = []

    # 1. agendas
    for feed in cfg["flux"]:
        name = feed.get("nom", "Agenda")
        try:
            got = parse_ics(fetch_feed(feed), name, feed.get("type", "cours"))
            before = sum(1 for ev in state["evenements"].values() if ev["source"] == name)
            if not got and before >= 2:
                raise RuntimeError("flux vide alors qu'il avait des événements (on ignore ce passage)")
            events += got
            state["erreurs"].pop(name, None)
        except Exception as e:  # on garde l'ancien instantané si le flux tombe
            state["erreurs"][name] = f"{t.isoformat()} {e}"
            events += [ev for ev in state["evenements"].values() if ev["source"] == name]

    horizon = t + timedelta(days=14)
    upcoming = {ev["id"]: ev for ev in events
                if t - timedelta(hours=1) <= datetime.fromisoformat(ev["debut"]) <= horizon}
    old = state.get("evenements", {})

    if not first_run:
        week = t + timedelta(days=7)
        for eid, ev in upcoming.items():
            start = datetime.fromisoformat(ev["debut"])
            prev = old.get(eid)
            if ev["annule"] and not (prev and prev["annule"]):
                notify(cfg, "Alfred · cancelled", f"{ev['titre']} ({fmt_when(start)}) has been cancelled, sir.",
                       f"annule:{eid}", state, alerts)
            elif prev and (prev["debut"] != ev["debut"] or prev["lieu"] != ev["lieu"]):
                what = f"now {fmt_when(start)}"
                if prev["lieu"] != ev["lieu"] and ev["lieu"]:
                    what += f", in {ev['lieu']}"
                h = hashlib.sha1((ev["debut"] + ev["lieu"]).encode()).hexdigest()[:8]
                notify(cfg, "Alfred · schedule change", f"{ev['titre']} has moved, sir: {what}.",
                       f"change:{eid}:{h}", state, alerts)
            elif not prev and start <= week:
                notify(cfg, "Alfred · new", f"New in your {ev['source']} calendar: {ev['titre']}, {fmt_when(start)}.",
                       f"nouveau:{eid}", state, alerts)
        for eid, prev in old.items():
            pstart = datetime.fromisoformat(prev["debut"])
            feed_ok = prev["source"] not in state["erreurs"]
            if eid not in upcoming and feed_ok and t < pstart <= week and not prev["annule"]:
                notify(cfg, "Alfred · removed", f"{prev['titre']} ({fmt_when(pstart)}) is no longer in your calendar, sir.",
                       f"retire:{eid}", state, alerts)

    # rappels
    for eid, ev in upcoming.items():
        if ev["annule"]:
            continue
        start = datetime.fromisoformat(ev["debut"])
        left = start - t
        if ev["echeance"]:
            if state.get("taches", {}).get(eid, {}).get("fait"):
                continue
            for h in sorted(cfg["rappels_echeance_heures"]):
                if timedelta(0) < left <= timedelta(hours=h):
                    notify(cfg, "Alfred · deadline", f"{ev['titre']} is due {fmt_when(start)}, sir.",
                           f"echeance:{eid}:{h}", state, alerts)
                    break
        elif not ev["journee"] and timedelta(0) < left <= timedelta(minutes=cfg["rappel_cours_minutes"]):
            where = f" in {ev['lieu']}" if ev["lieu"] else ""
            notify(cfg, "Alfred · class", f"{ev['titre']} starts at {start.astimezone(PARIS).strftime('%H:%M')}{where}, sir.",
                   f"cours:{eid}", state, alerts)

    state["evenements"] = upcoming
    sync_tasks(state, upcoming, t)
    daily_reminder(cfg, state, alerts, t)

    # 2. mails école
    mails = []
    try:
        mails = read_mail(cfg) or []
        state["erreurs"].pop("Mail", None)
    except Exception as e:
        state["erreurs"]["Mail"] = f"{t.isoformat()} {e}"
    seen = set(state.get("mails_vus", []))
    mail_baseline = not state.get("mails_initialises")   # 1re lecture d'un compte : pas d'alerte pour l'existant
    if mails:
        state["mails_initialises"] = True
    for m in mails:
        if m["id"] in seen:
            continue
        seen.add(m["id"])
        if first_run or mail_baseline or m["lu"]:
            continue
        src, text, _ = classify_mail(m)
        notify(cfg, f"Alfred · {src}", text, f"mail:{m['id']}", state, alerts)
    state["mails_vus"] = [m["id"] for m in mails] + [i for i in state.get("mails_vus", []) if i not in {m["id"] for m in mails}][:300]

    # 3. ménage, envoi, résumé
    cutoff = (t - timedelta(days=30)).isoformat()
    state["deja"] = {k: v for k, v in state["deja"].items() if v >= cutoff}
    state["initialise"] = True
    deliver(cfg, alerts, state)
    state["dernier_passage"] = t.isoformat()
    save_json(STATE, state)
    summary = build_summary(state, mails)
    out = os.path.expanduser(cfg["sortie_resume"])
    if os.path.isdir(os.path.dirname(out)):
        save_json(out, summary)
    # pour l'appel de réveil d'Alfred (fil du numéro de téléphone)
    save_json(os.path.expanduser(cfg["sortie_reveil"]),
              {"aujourdhui": summary["reveil_aujourdhui"], "demain": summary["reveil_demain"]})
    return summary


def build_summary(state, mails=None):
    t = now()
    today = t.astimezone(PARIS).date()
    evs = sorted(state.get("evenements", {}).values(), key=lambda e: e["debut"])

    def day_of(e):
        return datetime.fromisoformat(e["debut"]).astimezone(PARIS).date()

    def short(e):
        d = datetime.fromisoformat(e["debut"]).astimezone(PARIS)
        return {"titre": e["titre"], "quand": d.strftime("%a %d/%m %H:%M"), "lieu": e["lieu"],
                "source": e["source"], "annule": e["annule"]}

    unread = [m for m in (mails or []) if not m["lu"]]
    recent_alerts = []
    if os.path.exists(ALERTS_LOG):
        with open(ALERTS_LOG, encoding="utf-8") as f:
            recent_alerts = [json.loads(l) for l in f.readlines()[-15:]]
    def wake(day):
        first = [e for e in evs if day_of(e) == day and not e["echeance"]
                 and not e["annule"] and not e["journee"]]
        if not first:
            return {"date": day.isoformat(), "cours": False}
        e = first[0]
        start = datetime.fromisoformat(e["debut"]).astimezone(PARIS)
        alarm = start - timedelta(minutes=load_config()["reveil_avant_minutes"])
        return {"date": day.isoformat(), "cours": True, "premier_cours": e["titre"],
                "heure_cours": start.strftime("%H:%M"), "lieu": e["lieu"],
                "reveil": alarm.strftime("%H:%M"), "reveil_iso": alarm.isoformat()}

    return {
        "mis_a_jour": t.astimezone(PARIS).isoformat(timespec="minutes"),
        "reveil_aujourdhui": wake(today),
        "reveil_demain": wake(today + timedelta(days=1)),
        "cours_aujourdhui": [short(e) for e in evs if day_of(e) == today and not e["echeance"]],
        "cours_demain": [short(e) for e in evs if day_of(e) == today + timedelta(days=1) and not e["echeance"]],
        "echeances_7_jours": [short(e) for e in evs if e["echeance"] and day_of(e) <= today + timedelta(days=7)],
        "a_faire": [{"id": v["id"], "titre": v["titre"], "quand": v["quand"], "en_retard": v["en_retard"]}
                    for v in pending_tasks(state)],
        "mails_ecole_non_lus": len(unread),
        "derniers_mails_ecole": [{"de": m["de"], "objet": m["objet"], "recu": m["recu"][:16]} for m in unread[:10]],
        "dernieres_alertes": recent_alerts,
        "erreurs": state.get("erreurs", {}),
        "note_pour_alfred": ("Grades and school results are sensitive: ask 'Are you alone, sir?' before reading them out. "
                             "Remind sir of every item in a_faire until he says it is done; then mark it done."),
    }


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "run"
    if cmd == "run":
        with Lock():
            run()
    elif cmd == "resume":
        cfg = load_config()
        path = os.path.expanduser(cfg["sortie_resume"])
        print(json.dumps(load_json(path, build_summary(load_json(STATE, {}))), ensure_ascii=False, indent=2))
    elif cmd == "reveil":
        print(json.dumps(load_json(os.path.expanduser(load_config()["sortie_reveil"]), {}), ensure_ascii=False, indent=2))
    elif cmd == "a-faire":
        print(json.dumps(pending_tasks(load_json(STATE, {})), ensure_ascii=False, indent=2))
    elif cmd in ("fait", "pas-fait") and len(sys.argv) > 2:
        with Lock():
            state = load_json(STATE, {})
            hits = find_task(state, " ".join(sys.argv[2:]))
            if len(hits) == 1:
                task = state["taches"][hits[0]]
                task["fait"] = cmd == "fait"
                task["fait_le"] = now().isoformat() if task["fait"] else None
                save_json(STATE, state)
                print(json.dumps({"ok": True, "titre": task["titre"], "fait": task["fait"]}, ensure_ascii=False))
            else:
                print(json.dumps({"ok": False, "raison": "aucun" if not hits else "plusieurs",
                                  "candidats": [state["taches"][h]["titre"] for h in hits]}, ensure_ascii=False))
    elif cmd == "ajouter" and len(sys.argv) > 3:
        with Lock():
            state = load_json(STATE, {})
            when = datetime.strptime(sys.argv[3][:16], "%Y-%m-%d %H:%M" if len(sys.argv[3]) > 10 else "%Y-%m-%d")
            if len(sys.argv[3]) <= 10:
                when = when.replace(hour=23, minute=59)
            when = when.replace(tzinfo=PARIS).astimezone(timezone.utc)
            key = "manuel:" + hashlib.sha1((sys.argv[2] + when.isoformat()).encode()).hexdigest()[:10]
            state.setdefault("taches", {})[key] = {"titre": sys.argv[2], "echeance": when.isoformat(),
                                                   "source": "Alfred", "fait": False, "fait_le": None}
            save_json(STATE, state)
            print(json.dumps({"ok": True, "id": key, "titre": sys.argv[2]}, ensure_ascii=False))
    elif cmd == "test":
        deliver(load_config(), [{"quand": now().isoformat(), "titre": "Alfred",
                                 "texte": "School watch is on duty, sir."}], {"en_attente": []})
    else:
        print(__doc__)
