#!/usr/bin/env python3
"""Feuilles de match détaillées de toute la saison, par Sportmonks (offre gratuite du compte de l'utilisateur).

Pour chaque match terminé des championnats inclus dans l'offre (Premier League, Bundesliga) :
  - la composition : titulaires, remplaçants, minutes jouées ;
  - les statistiques de chaque joueur : note, buts, passes décisives, passes clés, occasions créées, tirs, dribbles, arrêts ;
  - les joueurs indisponibles ce jour-là (blessés, suspendus), avec le motif et les dates.

Tout est rangé par équipe dans data/_smdb/, sous la même forme que la base des équipes observées. On sait donc,
dès août, quels matchs un joueur a manqués, s'il est titulaire habituel et combien d'occasions il crée.

Le jeton d'accès est lu dans la variable SPORTMONKS_TOKEN (secret du dépôt) : jamais dans le code.
Limite de l'offre : 180 appels par heure. On rattrape l'historique par tranches, un peu à chaque passage.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import timedelta

import collect as c
import odds as names
import teamdb

TOKEN = os.environ.get("SPORTMONKS_TOKEN", "")
BASE = "https://api.sportmonks.com/v3/football"
LEAGUES = {"PL": 8, "BL1": 82}          # nos codes -> identifiants Sportmonks (championnats de l'offre gratuite)
DB = c.DATA / "_smdb"
PER_RUN = int(os.environ.get("SM_PER_RUN", "45"))      # feuilles de match lues par passage
TIME_BUDGET = int(os.environ.get("SM_TIME_BUDGET", "150"))
DETAIL = "participants;scores;state;lineups.details.type;sidelined.sideline.player;sidelined.sideline.type"
KEEP = {"Minutes Played": "min", "Rating": "rating", "Goals": "goals", "Assists": "assists", "Key Passes": "key",
        "Chances Created": "chances", "Big Chances Created": "big_chances", "Shots Total": "shots", "Shots On Target": "on_target",
        "Successful Dribbles": "dribbles", "Saves": "saves", "Tackles": "tackles", "Interceptions": "interceptions"}


class Stop(Exception):
    pass


def get(path, **params):
    url = f"{BASE}{path}?" + urllib.parse.urlencode({"api_token": TOKEN, **params})
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "la-main-verte/1.0 (usage personnel)"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 429:
            raise Stop("limite horaire atteinte")
        raise Stop(f"HTTP {e.code}")
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
        raise Stop(type(e).__name__)


def season_start():
    y = c.NOW.year if c.NOW.month >= 7 else c.NOW.year - 1
    return f"{y}-07-15"


def list_fixtures(league):
    """Tous les matchs de la saison d'un championnat (identifiant, date, état), par fenêtres de 90 jours."""
    out, start = [], c.parse(season_start() + "T00:00:00Z")
    while start < c.NOW:
        end = min(start + timedelta(days=90), c.NOW + timedelta(days=1))
        page = 1
        while True:
            j = get(f"/fixtures/between/{start:%Y-%m-%d}/{end:%Y-%m-%d}", filters=f"fixtureLeagues:{league}", include="state", per_page=50, page=page)
            out += [{"id": f["id"], "date": f["starting_at"][:10], "done": (f.get("state") or {}).get("short_name") in ("FT", "AET", "FT_PEN")}
                    for f in j.get("data") or []]
            if not (j.get("pagination") or {}).get("has_more"):
                break
            page += 1
        start = end + timedelta(days=1)
    return out


def sheet(fx):
    """Une feuille de match Sportmonks -> une entrée par équipe, à notre format."""
    parts = {p["id"]: p for p in fx.get("participants") or []}
    goals = {s["participant_id"]: s["score"]["goals"] for s in fx.get("scores") or [] if s.get("description") == "CURRENT"}
    out = {}
    for tid, p in parts.items():
        opp = next((o for i, o in parts.items() if i != tid), {})
        players = {}
        for row in fx.get("lineups") or []:
            if row.get("team_id") != tid or not row.get("player_name"):
                continue
            stats = {}
            for d in row.get("details") or []:
                k = KEEP.get((d.get("type") or {}).get("name"))
                v = (d.get("data") or {}).get("value")
                if k and isinstance(v, (int, float)):
                    stats[k] = v
            key = teamdb.pkey(row["player_name"])
            if key:
                players[key] = {"name": row["player_name"], "started": row.get("type_id") == 11, "min": stats.get("min", 0),
                                "goals": stats.get("goals", 0), "assists": stats.get("assists", 0),
                                "key": stats.get("chances", stats.get("key", 0)),   # occasions créées
                                "shots": stats.get("shots", 0), "rating": stats.get("rating"),
                                **{k: stats[k] for k in ("big_chances", "on_target", "dribbles", "saves", "tackles", "interceptions") if k in stats}}
        out_list = []
        for s in fx.get("sidelined") or []:
            sl = s.get("sideline") or {}
            if sl.get("team_id", s.get("participant_id")) != tid and s.get("participant_id") != tid:
                continue
            nm = (sl.get("player") or {}).get("display_name") or (sl.get("player") or {}).get("name")
            if nm:
                out_list.append({"name": nm, "key": teamdb.pkey(nm), "reason": (sl.get("type") or {}).get("name") or sl.get("category"),
                                 "start": sl.get("start_date"), "end": sl.get("end_date")})
        if sum(p["min"] for p in players.values()) < 600:
            continue      # feuille incomplète
        out[tid] = {"name": p.get("name"), "home": (p.get("meta") or {}).get("location") == "home",
                    "entry": {"date": fx["starting_at"][:10], "opponent": opp.get("name"), "goals_for": goals.get(tid),
                              "goals_against": goals.get(opp.get("id")), "players": players, "sidelined": out_list}}
    return out


def link_teams(code, dbs):
    """Rattache chaque équipe Sportmonks à notre identifiant d'équipe (même championnat, noms ressemblants)."""
    comp = c.read(c.DATA / "_matches" / f"{code}.json", {"matches": []})
    ours = {}
    for m in comp["matches"]:
        ours[m["home_id"]], ours[m["away_id"]] = m["home"], m["away"]
    link = {}
    for sm_id, db in dbs.items():
        best = max(ours.items(), key=lambda kv: names.likeness([kv[1]], db.get("name") or ""), default=None)
        if best and names.likeness([best[1]], db.get("name") or "") >= 0.6:
            link[str(best[0])] = sm_id
    return link


def main():
    if not TOKEN:
        print("Sportmonks : jeton absent, étape ignorée")
        return
    started, state = time.monotonic(), c.read(DB / "state.json", {"done": {}, "listed": {}})
    index = c.read(DB / "index.json", {"teams": {}})
    read = 0
    try:
        for code, league in LEAGUES.items():
            listed = state["listed"].get(code)
            if not listed or c.parse(listed["at"]) < c.NOW - timedelta(hours=6):
                listed = state["listed"][code] = {"at": c.iso(c.NOW), "fixtures": list_fixtures(league)}
            todo = [f for f in listed["fixtures"] if f["done"] and str(f["id"]) not in state["done"]]
            todo.sort(key=lambda f: f["date"], reverse=True)          # les plus récents d'abord, puis on remonte la saison
            dbs = {}
            for f in todo:
                if read >= PER_RUN or time.monotonic() - started > TIME_BUDGET:
                    break
                fx = (get(f"/fixtures/{f['id']}", include=DETAIL).get("data")) or {}
                read += 1
                for tid, t in sheet(fx).items():
                    db = dbs.get(tid) or dbs.setdefault(tid, c.read(DB / f"{tid}.json", {"team_id": tid, "name": t["name"], "league": code, "matches": {}}))
                    db["matches"][str(f["id"])] = t["entry"]
                state["done"][str(f["id"])] = f["date"]
                time.sleep(0.25)
            for tid, db in dbs.items():
                c.write(DB / f"{tid}.json", db)
            every = {int(p.stem): c.read(p, {}) for p in DB.glob("*.json") if p.stem.isdigit()}
            index["teams"].update(link_teams(code, {k: v for k, v in every.items() if v.get("league") == code}))
    except Stop as e:
        print(f"Sportmonks : arrêt pour ce passage ({e}), reprise au suivant")
    c.write(DB / "state.json", state)
    left = sum(1 for code in LEAGUES for f in (state["listed"].get(code) or {}).get("fixtures", []) if f["done"] and str(f["id"]) not in state["done"])
    index.update({"updated_at": c.iso(c.NOW), "sheets": len(state["done"]), "remaining": left})
    c.write(DB / "index.json", index)
    print(f"Sportmonks : {read} feuille(s) de match lue(s), {len(state['done'])} en base, {left} restante(s) à rattraper")


def load(fd_team_id):
    """Base Sportmonks d'une équipe, à partir de NOTRE identifiant. None si l'équipe n'est pas couverte."""
    sm = (c.read(DB / "index.json", {}) or {}).get("teams", {}).get(str(fd_team_id))
    return c.read(DB / f"{sm}.json", None) if sm else None


if __name__ == "__main__":
    main()
