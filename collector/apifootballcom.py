#!/usr/bin/env python3
"""Feuilles de match de toute la saison par APIfootball.com (compte de l'utilisateur, essai jusqu'au 2026-12-20).

À ne pas confondre avec API-Football (api-sports.io), autre société, dont le compte est suspendu.

Pour chaque match terminé des championnats que Sportmonks ne couvre pas (Liga, Serie A, Ligue 1, Pays-Bas, Portugal,
Belgique) et des trois coupes d'Europe : la composition (titulaires, remplaçants, minutes) et les statistiques de
chaque joueur (note, buts, passes décisives, passes clés, tirs, dribbles, arrêts).

Tout est rangé dans data/_smdb/, au même format que les feuilles Sportmonks : le reste du système (matchs manqués
par un joueur, titulaire habituel, occasions créées) s'en sert sans rien changer. Les données déjà relevées restent
après la fin de l'essai ; seuls les matchs suivants manqueront.

Près du coup d'envoi, la composition officielle des matchs du jour est relevée de la même façon.
La clé est lue dans la variable APIFOOTBALLCOM_KEY (secret du dépôt) : jamais dans le code.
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

KEY = os.environ.get("APIFOOTBALLCOM_KEY", "")
BASE = "https://apiv3.apifootball.com/"
# nos codes -> identifiants APIfootball. Premier League, Bundesliga et Écosse restent chez Sportmonks.
LEAGUES = {"PD": 302, "SA": 207, "FL1": 168, "DED": 244, "PPL": 266, "BEL": 63, "TR1": 322}
CUPS = {"CL": 3, "EL": 4, "ECL": 683}      # matchs ajoutés aux équipes déjà reconnues dans leur championnat
OFFSET = 5000000                           # identifiant d'équipe APIfootball décalé, pour ne se confondre avec aucun autre
DB = c.DATA / "_smdb"
STATE = c.DATA / "_apf" / "state.json"
CHUNK = 14                                  # jours par appel
PER_RUN = int(os.environ.get("APF_PER_RUN", "10"))
TIME_BUDGET = int(os.environ.get("APF_TIME_BUDGET", "150"))
STARTED = time.monotonic()


class Stop(Exception):
    pass


class Refused(Stop):
    """Compte refusé (essai terminé, paiement demandé, clé invalide) : à signaler, ce n'est pas « aucun match »."""


def get(**params):
    url = BASE + "?" + urllib.parse.urlencode({"APIkey": KEY, **params})
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "la-main-verte/1.0 (usage personnel)"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            j = json.loads(r.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
        raise Stop(f"{type(e).__name__}")
    if isinstance(j, dict):
        msg = str(j.get("message") or j)[:120]
        if any(w in msg.lower() for w in ("payment", "account", "apikey", "api key", "authentication", "subscri", "expired")):
            raise Refused(msg)          # ce service répond « 404 » même pour un refus de paiement
        if str(j.get("error")) == "404":      # aucun match sur la période
            return []
        raise Stop(msg)
    return j


def num(v, kind=int):
    try:
        return kind(v)
    except (TypeError, ValueError):
        return 0 if kind is int else None


def shots(m):
    """Tirs du match par équipe : dans la surface, hors surface, cadrés. Sert à estimer les buts attendus quand la source
    habituelle ne les donne pas (coupes d'Europe, matchs très récents). {} si absents."""
    out = {}
    for s in m.get("statistics") or []:
        k = {"Shots Inside Box": "in", "Shots Outside Box": "out", "Shots On Goal": "on"}.get(s.get("type"))
        if k and k not in out:
            try:
                out[k] = [int(s["home"]), int(s["away"])]
            except (KeyError, TypeError, ValueError):
                pass
    return out if len(out) == 3 else {}


def sheet(m):
    """Un match APIfootball -> une entrée par équipe, au format des feuilles Sportmonks. {} si la feuille est incomplète."""
    out = {}
    sh = shots(m)
    stats = m.get("player_stats") or {}
    for side, opp in (("home", "away"), ("away", "home")):
        players = {}
        for p in stats.get(side) or []:
            key = teamdb.pkey(p.get("player_name") or "")
            mins = num(p.get("player_minutes_played"))
            if not key or mins <= 0:
                continue
            players[key] = {"name": p["player_name"], "started": p.get("player_isSubst") == "False", "min": mins,
                            "goals": num(p.get("player_goals")), "assists": num(p.get("player_assists")),
                            "key": num(p.get("player_key_passes")), "shots": num(p.get("player_total_shots")),
                            "rating": num(p.get("player_rating"), float), "on_target": num(p.get("player_shots_on_goal")),
                            "dribbles": num(p.get("player_dribble_succ")), "saves": num(p.get("player_saves")),
                            "tackles": num(p.get("player_tackles")), "interceptions": num(p.get("player_interceptions"))}
        if sum(p["min"] for p in players.values()) < 600:
            return {}
        out[int(m[f"match_{side}team_id"])] = {
            "name": m[f"match_{side}team_name"],
            "entry": {"date": m["match_date"], "opponent": m[f"match_{opp}team_name"],
                      "goals_for": num(m.get(f"match_{side}team_score")), "goals_against": num(m.get(f"match_{opp}team_score")),
                      "players": players, "sidelined": []}}
        if sh:
            i, j = (0, 1) if side == "home" else (1, 0)
            out[int(m[f"match_{side}team_id"])]["entry"]["shots"] = {k: [v[i], v[j]] for k, v in sh.items()}   # [pour, contre]
    return out


def link(code, seen):
    """Rattache les équipes APIfootball d'un championnat à NOS identifiants (noms ressemblants, même championnat)."""
    comp = c.read(c.DATA / "_matches" / f"{code}.json", {"matches": []})
    ours = {}
    for m in comp["matches"]:
        ours[m["home_id"]], ours[m["away_id"]] = m["home"], m["away"]
    # Chaque équipe d'un côté va avec une seule de l'autre : on prend les paires les plus ressemblantes d'abord.
    # Les dernières équipes restantes d'un même championnat s'apparient même avec un nom abrégé (« Atl. Madrid »).
    pairs = sorted(((names.likeness([n], name), oid, apf_id) for oid, n in ours.items() for apf_id, name in seen.items()), reverse=True)
    out, used = {}, set()
    for score, oid, apf_id in pairs:
        if str(oid) in out or apf_id in used:
            continue
        left = min(len(ours) - len(out), len(seen) - len(used))
        if score >= 0.6 or (score >= 0.3 and left <= 3 and len(seen) >= len(ours) - 1):
            out[str(oid)] = OFFSET + apf_id
            used.add(apf_id)
    return out


def periods(now):
    """Tranches de 14 jours depuis le 1er août, la plus récente d'abord. Leurs dates sont fixes (comptées depuis le
    début de la saison, pas depuis aujourd'hui) : une tranche déjà lue garde le même nom et n'est pas relue."""
    a = c.parse(f"{now.year if now.month >= 7 else now.year - 1}-08-01T00:00:00Z")
    out = []
    while a <= now:
        out.append((a.strftime("%Y-%m-%d"), (a + timedelta(days=CHUNK - 1)).strftime("%Y-%m-%d")))
        a += timedelta(days=CHUNK)
    return out[::-1]


def lineups_today(index):
    """Composition officielle des matchs d'aujourd'hui et de demain, rangée avec celles de Sportmonks."""
    path = DB / "next.json"
    store = c.read(path, {"fixtures": {}, "fetched": {}})
    back = {v: int(k) for k, v in index.get("teams", {}).items()}
    rows = get(action="get_events", **{"from": c.NOW.strftime("%Y-%m-%d"), "to": (c.NOW + timedelta(days=1)).strftime("%Y-%m-%d")})
    kept = 0
    for m in rows:
        if num(m.get("league_id")) not in set(LEAGUES.values()) | set(CUPS.values()):
            continue
        sides = {}
        for side in ("home", "away"):
            lu = (m.get("lineup") or {}).get(side) or {}
            sides[side] = {"source": "apifootball.com", "fd_id": back.get(OFFSET + num(m[f"match_{side}team_id"])), "name": m[f"match_{side}team_name"],
                           "xi": [p["lineup_player"] for p in lu.get("starting_lineups") or []],
                           "bench": [p["lineup_player"] for p in lu.get("substitutes") or []],
                           "sidelined": [{"player": p["lineup_player"], "reason": "absent de la feuille (motif non précisé)"}
                                         for p in lu.get("missing_players") or [] if p.get("lineup_player")]}
        if not sides["home"]["fd_id"] and not sides["away"]["fd_id"]:
            continue
        kept += len(sides["home"]["xi"]) == 11 and len(sides["away"]["xi"]) == 11
        store["fixtures"][f"apf-{m['match_id']}"] = {"source": "apifootball.com", "date": m["match_date"],
                                                     "kickoff": None, "fetched_at": c.iso(c.NOW), **sides}
    c.write(path, store)
    return kept


def main():
    if not KEY:
        print("APIfootball : clé absente, étape ignorée")
        return
    state = c.read(STATE, {"done": {}, "teams": {}})
    state.setdefault("shots_since", "2026-12-07T13:00:00Z")   # date d'ajout des tirs : les tranches récentes lues avant sont relues
    index = c.read(DB / "index.json", {"teams": {}})
    dbs, calls, added = {}, 0, 0
    recent = c.NOW.strftime("%Y-%m-%d")

    def db_for(apf_id, name, code):
        tid = OFFSET + apf_id
        return dbs.get(tid) or dbs.setdefault(tid, c.read(DB / f"{tid}.json", {"team_id": tid, "name": name, "league": code,
                                                                              "source": "apifootball.com", "matches": {}}))
    try:
        # Les tranches récentes de toutes les compétitions d'abord, puis les plus anciennes.
        for k, code, league, (a, b) in sorted(((k, code, league, p) for code, league in {**LEAGUES, **CUPS}.items()
                                               for k, p in enumerate(periods(c.NOW))), key=lambda x: x[0]):
            if True:
                tag = f"{code}|{a}"
                # Les deux tranches les plus récentes (28 jours) sont relues toutes les 6 heures : nouveaux matchs et tirs
                # (une tranche lue avant l'ajout des tirs est relue une fois). Les autres, une seule fois.
                last = state["done"].get(tag)
                if last and (k > 1 or c.parse(last) > c.NOW - timedelta(hours=6)) and (k > 1 or state.get("shots_since", "") <= last):
                    continue
                if calls >= PER_RUN or time.monotonic() - STARTED > TIME_BUDGET:
                    raise Stop("budget du passage atteint")
                rows = get(action="get_events", league_id=league, withPlayerStats=1, **{"from": a, "to": b})
                calls += 1
                complete = True
                for m in rows:
                    if m.get("match_status") != "Finished":
                        complete = complete and m.get("match_date", recent) >= recent
                        continue
                    sides = sheet(m)
                    for apf_id, t in sides.items():
                        if code in LEAGUES:
                            state["teams"].setdefault(code, {})[str(apf_id)] = t["name"]
                        elif not any(str(apf_id) in v for v in state["teams"].values()):
                            continue          # coupe d'Europe : seulement les équipes de nos championnats
                        db_for(apf_id, t["name"], code)["matches"][f"apf-{m['match_id']}"] = t["entry"]
                        added += 1
                state["done"][tag] = c.iso(c.NOW)
                time.sleep(0.3)
    except Refused as e:
        state["refused"] = {"since": (state.get("refused") or {}).get("since") or c.iso(c.NOW), "message": str(e)}
        print(f"APIfootball : compte refusé ({e})")
    except Stop as e:
        print(f"APIfootball : arrêt pour ce passage ({e}), reprise au suivant")
    else:
        if calls:
            state.pop("refused", None)
    for tid, db in dbs.items():
        c.write(DB / f"{tid}.json", db)
    for code in LEAGUES:
        index["teams"].update(link(code, {int(k): v for k, v in state["teams"].get(code, {}).items()}))
    c.write(STATE, state)
    c.write(DB / "index.json", index)
    try:
        seen = lineups_today(index)
    except Refused as e:          # même sans tranche à relire, un compte refusé doit se voir
        state["refused"] = {"since": (state.get("refused") or {}).get("since") or c.iso(c.NOW), "message": str(e)}
        c.write(STATE, state)
        seen = f"non relues (compte refusé : {e})"
    except Stop as e:
        seen = f"non relues ({e})"
    total = len(periods(c.NOW)) * len({**LEAGUES, **CUPS})
    tags = {f"{code}|{a}" for code in {**LEAGUES, **CUPS} for a, _ in periods(c.NOW)}
    state["done"] = {k: v for k, v in state["done"].items() if k in tags}   # oublie les anciens noms de tranches
    print(f"APIfootball : {calls} appel(s), {added} feuille(s) d'équipe ajoutée(s), {len(state['done'])}/{total} tranches lues ; "
          f"compositions du jour : {seen}")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # cette source ne doit jamais bloquer la collecte
        print(f"APIfootball indisponible ({type(e).__name__} {e})")
        sys.exit(0)
