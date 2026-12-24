#!/usr/bin/env python3
"""Alerte par mail quand une source tombe ou revient.

À la fin de chaque collecte, on regarde l'âge de ce que chaque source a fourni. Une source est « en panne » quand
elle n'a rien donné de neuf depuis trop longtemps. Un mail part seulement quand l'état CHANGE (panne constatée sur
deux passages de suite, ou retour à la normale) : jamais un mail à chaque passage.

Le mail part de la boîte Gmail de l'utilisateur vers elle-même, avec un « mot de passe d'application » rangé dans les
secrets du dépôt (ALERT_EMAIL, GMAIL_APP_PASSWORD). Sans ces secrets, l'état est suivi mais aucun mail ne part.
"""
import os
import smtplib
import sys
from datetime import timedelta
from email.header import Header
from email.mime.text import MIMEText

import collect as c

TO = os.environ.get("ALERT_EMAIL", "")
PASSWORD = os.environ.get("GMAIL_APP_PASSWORD", "")
STATE = c.DATA / "_state" / "alerts.json"
SITE = "La Main Verte"


def fresh(path, key, hours):
    stamp = (c.read(path, {}) or {}).get(key)
    return bool(stamp) and c.parse(stamp) > c.NOW - timedelta(hours=hours)


def newest(pattern, key, pick=lambda d: [d]):
    best = ""
    for f in c.DATA.glob(pattern):
        for row in pick(c.read(f, {}) or {}):
            best = max(best, (row or {}).get(key) or "")
    return best


def checks():
    """État de chaque source : (nom, en marche ?, ce que sa panne coupe)."""
    meta = c.read(c.DATA / "meta.json", {}) or {}
    errors = " ".join(meta.get("errors") or []).lower()
    winamax = newest("*/odds.json", "seen_at", lambda d: [r for r in (d.get("matches") or {}).values() if r.get("bookmaker") == "Winamax"])
    analysed = newest("*/news_analysis.json", "analyzed_at", lambda d: list((d.get("items") or {}).values())[-40:])
    hours = lambda stamp: bool(stamp) and c.parse(stamp) > c.NOW
    return [
        ("Calendrier et résultats (football-data.org)", fresh(c.DATA / "_matches" / "PL.json", "fetched_at", 8), "calendrier, scores et classements des grands championnats"),
        ("API-Football", "suspendu" not in errors, "compositions officielles, liste officielle des absents, statistiques de joueurs"),
        ("Sportmonks", fresh(c.DATA / "_smdb" / "index.json", "updated_at", 4), "compositions, indisponibles et feuilles de match (Premier League, Bundesliga, Écosse)"),
        ("Winamax", bool(winamax) and c.parse(winamax) > c.NOW - timedelta(hours=30), "cotes Winamax (la moyenne du marché prend le relais) et matchs belges à venir"),
        ("Buts attendus (football-data.co.uk)", fresh(c.DATA / "_stats" / "PL.json", "fetched_at", 30), "buts attendus, tirs, moyenne des cotes"),
        ("Wikipédia", fresh(c.DATA / "_matches" / "EL.json", "fetched_at", 8), "Ligue Europa et Ligue Conférence"),
        ("Analyse de la presse par l'IA", bool(analysed) and c.parse(analysed) > c.NOW - timedelta(hours=8), "lecture des articles : blessures, déclarations, alertes"),
    ]


def send(subject, body):
    if not TO or not PASSWORD:
        print("alerte : secrets absents, aucun mail envoyé —", subject)
        return False
    msg = MIMEText(body, "plain", "utf-8")
    msg["Subject"], msg["From"], msg["To"] = Header(subject, "utf-8"), TO, TO
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as s:
            s.login(TO, PASSWORD)
            s.sendmail(TO, [TO], msg.as_string())
        print("alerte : mail envoyé —", subject)
        return True
    except Exception as e:   # une alerte qui échoue ne doit jamais faire échouer la collecte
        print(f"alerte : envoi impossible ({type(e).__name__})")
        return False


def main():
    if sys.argv[1:2] == ["--message"]:   # message libre (arrêt complet signalé par le serveur, essai)
        send(f"{SITE} : {sys.argv[2]}", " ".join(sys.argv[3:]) or sys.argv[2])
        return
    state = c.read(STATE, {"sources": {}})
    down, back = [], []
    for name, ok, cuts in checks():
        s = state["sources"].setdefault(name, {"ok": True, "strikes": 0, "since": None})
        if ok:
            if not s["ok"]:
                back.append((name, s.get("since")))
            s.update(ok=True, strikes=0, since=None)
        else:
            s["strikes"] += 1
            if s["ok"] and s["strikes"] >= 2:   # deux passages de suite : ce n'est pas un simple raté
                s.update(ok=False, since=c.iso(c.NOW))
                down.append((name, cuts))
    c.write(STATE, state)
    still = [n for n, s in state["sources"].items() if not s["ok"]]
    print("alerte : sources en panne —", ", ".join(still) or "aucune")
    if not down and not back:
        return
    lines = []
    if down:
        lines += ["SOURCES TOMBÉES", ""] + [f"- {n}\n  Ce que ça coupe : {cuts}." for n, cuts in down] + [""]
    if back:
        lines += ["SOURCES REVENUES", ""] + [f"- {n} (en panne depuis le {since[:16].replace('T', ' à ')} UTC)" for n, since in back] + [""]
    others = [n for n in still if n not in [d[0] for d in down]]
    if others:
        lines += ["Toujours en panne : " + ", ".join(others) + ".", ""]
    lines += ["Le reste du site continue de se mettre à jour. Les dernières valeurs connues restent affichées.",
              "Tu ne recevras pas d'autre mail tant que cet état ne change pas."]
    subject = (f"{len(down)} source(s) tombée(s)" if down else "") + (" et " if down and back else "") + (f"{len(back)} source(s) revenue(s)" if back else "")
    send(f"{SITE} : {subject}", "\n".join(lines))


if __name__ == "__main__":
    main()
