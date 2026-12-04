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
LEAGUES = {"PL": 8, "BL1": 82, "SPL": 501}   # nos codes -> identifiants Sportmonks (championnats de l'offre gratuite)
# Championnats que notre source habituelle de calendrier ne couvre pas : le calendrier, les scores et le classement
# viennent alors de Sportmonks. Leurs équipes portent l'identifiant Sportmonks décalé de OFFSET, pour ne jamais se
# confondre avec un identifiant de l'autre source.
NATIVE = {"SPL": ("Premiership (Écosse)", 501)}
OFFSET = 900000
STATUS = {"FT": "FINISHED", "AET": "FINISHED", "FT_PEN": "FINISHED", "NS": "TIMED", "TBA": "SCHEDULED", "POSTP": "POSTPONED",
          "CANCL": "CANCELLED", "SUSP": "SUSPENDED", "ABAN": "CANCELLED", "AWARDED": "FINISHED", "WO": "FINISHED"}
DB = c.DATA / "_smdb"
PER_RUN = int(os.environ.get("SM_PER_RUN", "25"))      # feuilles de match lues par passage : la limite est de 180 appels par heure,
                                                       # et le calendrier doit toujours pouvoir passer avant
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


def calendar():
    """Calendrier, scores et classement des championnats que seule Sportmonks couvre, écrits à notre format."""
    for code, (name, league) in NATIVE.items():
        path = c.DATA / "_matches" / f"{code}.json"
        old = c.read(path, None)
        live = bool(old) and any(c.iso(c.NOW - timedelta(hours=3, minutes=30)) <= m["utc_date"] <= c.iso(c.NOW + timedelta(minutes=20))
                                 for m in old["matches"])
        if old and not live and old.get("fetched_at", "") >= c.iso(c.NOW - timedelta(hours=3)):
            continue
        rows, start = [], c.parse(season_start() + "T00:00:00Z")
        season_end = start + timedelta(days=330)
        while start < season_end:
            end = min(start + timedelta(days=90), season_end)
            page = 1
            while True:
                j = get(f"/fixtures/between/{start:%Y-%m-%d}/{end:%Y-%m-%d}", filters=f"fixtureLeagues:{league}",
                        include="participants;scores;state", per_page=50, page=page)
                rows += j.get("data") or []
                if not (j.get("pagination") or {}).get("has_more"):
                    break
                page += 1
            start = end + timedelta(days=1)
        matches = []
        for f in rows:
            side = {(p.get("meta") or {}).get("location"): p for p in f.get("participants") or []}
            if "home" not in side or "away" not in side:
                continue
            sc = {(x.get("description"), (x.get("score") or {}).get("participant")): (x.get("score") or {}).get("goals") for x in f.get("scores") or []}
            short = (f.get("state") or {}).get("short_name") or ""
            status = STATUS.get(short, "IN_PLAY" if short in ("1st", "2nd", "HT", "LIVE", "INPLAY_1ST_HALF", "INPLAY_2ND_HALF", "BREAK", "ET") else "TIMED")
            done = status == "FINISHED"
            matches.append({"id": f["id"], "utc_date": f["starting_at"].replace(" ", "T") + "Z", "status": status, "stage": "REGULAR_SEASON",
                            "matchday": None, "home_id": OFFSET + side["home"]["id"], "home": side["home"]["name"],
                            "away_id": OFFSET + side["away"]["id"], "away": side["away"]["name"],
                            "home_goals": sc.get(("CURRENT", "home")) if done else None, "away_goals": sc.get(("CURRENT", "away")) if done else None,
                            "ht_home": sc.get(("1ST_HALF", "home")) if done else None, "ht_away": sc.get(("1ST_HALF", "away")) if done else None})
        matches.sort(key=lambda m: m["utc_date"])
        c.write(path, {"source": "sportmonks.com", "competition": code, "fetched_at": c.iso(c.NOW), "v": 2, "name": name, "matches": matches})
        table = {}
        for m in matches:
            if m["status"] != "FINISHED" or m["home_goals"] is None:
                continue
            for tid, tname, gf, ga in ((m["home_id"], m["home"], m["home_goals"], m["away_goals"]), (m["away_id"], m["away"], m["away_goals"], m["home_goals"])):
                r = table.setdefault(tid, {"team_id": tid, "team": tname, "played": 0, "won": 0, "draw": 0, "lost": 0, "points": 0, "goals_for": 0, "goals_against": 0})
                r["played"] += 1; r["goals_for"] += gf; r["goals_against"] += ga
                r["won" if gf > ga else "draw" if gf == ga else "lost"] += 1
                r["points"] += 3 if gf > ga else 1 if gf == ga else 0
        ranked = sorted(table.values(), key=lambda r: (-r["points"], -(r["goals_for"] - r["goals_against"]), -r["goals_for"], r["team"]))
        for i, r in enumerate(ranked, 1):
            r["position"], r["goal_difference"] = i, r["goals_for"] - r["goals_against"]
        finished = sum(m["status"] == "FINISHED" for m in matches)
        c.write(c.DATA / "_standings" / f"{code}.json", {"source": "sportmonks.com (classement calculé d'après les résultats)", "competition": code, "name": name,
                                                        "fetched_at": c.iso(c.NOW), "finished": finished, "matchday": None,
                                                        "tables": [{"group": None, "table": ranked}]})
        print(f"Sportmonks : calendrier {code} à jour, {len(matches)} matchs dont {finished} terminés, {len(ranked)} équipes")


def upcoming(state, index):
    """Indisponibles et composition des matchs des deux prochains jours, dans les championnats couverts.

    Relu toutes les 3 heures, et à chaque passage dans les 100 minutes qui précèdent le coup d'envoi (la composition
    officielle paraît environ une heure avant). Rangé par match dans data/_smdb/next.json."""
    path = DB / "next.json"
    store = c.read(path, {"fixtures": {}, "fetched": {}})
    back = {v: int(k) for k, v in index.get("teams", {}).items()}       # équipe Sportmonks -> notre identifiant
    today, limit = c.NOW.strftime("%Y-%m-%d"), (c.NOW + timedelta(days=2)).strftime("%Y-%m-%d")
    read = 0
    for code in LEAGUES:
        for f in (state["listed"].get(code) or {}).get("fixtures", []):
            if f["done"] or not (today <= f["date"] <= limit):
                continue
            last, kick = store["fetched"].get(str(f["id"])), store["fixtures"].get(str(f["id"]), {}).get("kickoff")
            soon = bool(kick) and c.parse(kick) - timedelta(minutes=100) <= c.NOW <= c.parse(kick) + timedelta(minutes=10)
            if last and not soon and c.parse(last) > c.NOW - timedelta(hours=3):
                continue
            fx = get(f"/fixtures/{f['id']}", include="participants;state;lineups;sidelined.sideline.player;sidelined.sideline.type").get("data") or {}
            read += 1
            sides = {}
            for part in fx.get("participants") or []:
                tid = part["id"]
                fd = OFFSET + tid if code in NATIVE else back.get(tid)
                rows = [r for r in fx.get("lineups") or [] if r.get("team_id") == tid and r.get("player_name")]
                out = []
                for x in fx.get("sidelined") or []:
                    sl = x.get("sideline") or {}
                    if (sl.get("team_id") or x.get("participant_id")) != tid:
                        continue
                    nm = (sl.get("player") or {}).get("display_name") or (sl.get("player") or {}).get("name")
                    if nm:
                        out.append({"player": nm, "reason": (sl.get("type") or {}).get("name") or sl.get("category") or "motif non précisé",
                                    "since": sl.get("start_date"), "until": sl.get("end_date")})
                sides[(part.get("meta") or {}).get("location") or str(tid)] = {
                    "fd_id": fd, "name": part.get("name"), "sidelined": out,
                    "xi": [r["player_name"] for r in rows if r.get("type_id") == 11], "bench": [r["player_name"] for r in rows if r.get("type_id") == 12]}
            store["fixtures"][str(f["id"])] = {"league": code, "date": f["date"], "kickoff": (fx.get("starting_at") or "").replace(" ", "T") + "Z",
                                               "fetched_at": c.iso(c.NOW), **sides}
            store["fetched"][str(f["id"])] = c.iso(c.NOW)
    keep = {k for k, v in store["fixtures"].items() if v.get("date", "") >= (c.NOW - timedelta(days=1)).strftime("%Y-%m-%d")}
    store = {"fixtures": {k: v for k, v in store["fixtures"].items() if k in keep}, "fetched": {k: v for k, v in store["fetched"].items() if k in keep}}
    c.write(path, store)
    return read


def next_for(team_fd, opp_fd, home, kickoff):
    """Ce que Sportmonks sait du prochain match entre ces deux équipes : (notre côté, côté adverse, date de relevé)."""
    if not team_fd or not opp_fd or not kickoff:
        return None
    for fx in (c.read(DB / "next.json", {}) or {}).get("fixtures", {}).values():
        h, a = fx.get("home") or {}, fx.get("away") or {}
        if fx.get("date") == kickoff[:10] and {h.get("fd_id"), a.get("fd_id")} == {team_fd, opp_fd}:
            return (h, a, fx["fetched_at"]) if h.get("fd_id") == team_fd else (a, h, fx["fetched_at"])
    return None


def scorers():
    """Buteurs des championnats propres à Sportmonks, comptés dans les feuilles de match déjà lues."""
    for code in NATIVE:
        agg = {}
        for path in DB.glob("*.json"):
            if not path.stem.isdigit():
                continue
            db = c.read(path, {})
            if db.get("league") != code:
                continue
            for m in db["matches"].values():
                for pl in m["players"].values():
                    if not pl.get("min"):
                        continue
                    r = agg.setdefault((db["team_id"], pl["name"]), {"player": pl["name"], "team_id": OFFSET + db["team_id"], "team": db.get("name"),
                                                                     "goals": 0, "assists": 0, "played": 0})
                    r["goals"] += pl.get("goals") or 0; r["assists"] += pl.get("assists") or 0; r["played"] += 1
        rows = sorted((r for r in agg.values() if r["goals"] or r["assists"]), key=lambda r: -(r["goals"] * 2 + r["assists"]))[:120]
        c.write(c.DATA / "_scorers" / f"{code}.json", {"source": "sportmonks.com (comptés dans les feuilles de match lues)", "competition": code, "scorers": rows})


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
        # D'abord la liste des matchs de chaque championnat, puis les matchs à venir (indisponibles, composition) :
        # ils passent avant le rattrapage de l'historique, qui peut attendre.
        for code, league in LEAGUES.items():
            listed = state["listed"].get(code)
            if not listed or c.parse(listed["at"]) < c.NOW - timedelta(hours=6):
                state["listed"][code] = {"at": c.iso(c.NOW), "fixtures": list_fixtures(league)}
        seen = upcoming(state, index)
        print(f"Sportmonks : {seen} match(s) à venir relu(s) (indisponibles, composition)")
        for code, league in LEAGUES.items():
            listed = state["listed"][code]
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
            mine = {k: v for k, v in every.items() if v.get("league") == code}
            index["teams"].update({str(OFFSET + k): k for k in mine} if code in NATIVE else link_teams(code, mine))

    except Stop as e:
        print(f"Sportmonks : arrêt pour ce passage ({e}), reprise au suivant")
    c.write(DB / "state.json", state)
    left = sum(1 for code in LEAGUES for f in (state["listed"].get(code) or {}).get("fixtures", []) if f["done"] and str(f["id"]) not in state["done"])
    index.update({"updated_at": c.iso(c.NOW), "sheets": len(state["done"]), "remaining": left})
    c.write(DB / "index.json", index)
    scorers()
    print(f"Sportmonks : {read} feuille(s) de match lue(s), {len(state['done'])} en base, {left} restante(s) à rattraper")


def load(fd_team_id):
    """Base Sportmonks d'une équipe, à partir de NOTRE identifiant. None si l'équipe n'est pas couverte."""
    sm = (c.read(DB / "index.json", {}) or {}).get("teams", {}).get(str(fd_team_id))
    return c.read(DB / f"{sm}.json", None) if sm else None


if __name__ == "__main__":
    if sys.argv[1:] == ["calendar"]:
        if not TOKEN:
            print("Sportmonks : jeton absent, calendrier ignoré")
        else:
            try:
                calendar()
            except Stop as e:
                print(f"Sportmonks : calendrier non mis à jour ({e}), le dernier connu est conservé")
    else:
        main()
