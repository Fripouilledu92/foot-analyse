#!/usr/bin/env python3
"""Collecte horaire : calendrier, résultats, classements (football-data.org)
et stats détaillées de chaque match (API-Football, fenêtre gratuite de 3 jours).

Aucune dépendance : Python standard uniquement.
Règle d'honnêteté : rien n'est inventé. Une donnée absente reste absente,
et un match non capturé à temps est marqué « missed ».
"""
import json
import unicodedata
import re
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("DATA_DIR", ROOT / "data"))
TEAMS_FILE = Path(os.environ.get("TEAMS_FILE", ROOT / "config" / "teams.json"))

FD = "https://api.football-data.org/v4"
AF = "https://v3.football.api-sports.io"
FD_KEY = os.environ.get("FOOTBALL_DATA_KEY", "")
AF_KEY = os.environ.get("API_FOOTBALL_KEY", "")

PAUSE = 6.5  # secondes entre deux appels : les deux services limitent à 10 par minute
FINISHED = {"FT", "AET", "PEN"}  # match terminé
DEAD = {"PST", "CANC", "ABD", "AWD", "WO"}  # reporté, annulé, arrêté : rien à capturer
MATCH_LENGTH = timedelta(minutes=105)
FD_TTL = timedelta(hours=3)
AF_SOFT, AF_HARD = 60, 96  # requêtes API-Football par jour. Les matchs de référence passent après la réserve (af_reserve)
OTHER_SOURCE = {"SPL", "BEL", "TR1", "EL", "ECL"}   # calendriers fournis par Sportmonks (Écosse) et par belgium.py (Belgique)
REF_PER_RUN = 6  # matchs de référence capturés par passage, au plus
LINEUP_BEFORE = timedelta(minutes=50)  # avant, la composition n'est presque jamais publiée : chaque essai coûte une requête
FINAL_AFTER = timedelta(hours=12)  # les stats sont parfois corrigées dans les heures qui suivent
REFRESH_DAY = timedelta(hours=12)

NOW = datetime.now(timezone.utc)
if os.environ.get("FAKE_NOW"):  # pour les tests uniquement : simuler une heure
    NOW = datetime.fromisoformat(os.environ["FAKE_NOW"].replace("Z", "+00:00"))
errors = []  # problèmes rencontrés pendant ce passage
calls = {"football_data": 0, "api_football": 0}
_last_call = {}


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def read(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def write(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(obj, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return False
    path.write_text(text, encoding="utf-8")
    return True


def fetch(service, url, headers):
    """Un appel JSON, avec pause entre appels et une seconde tentative si le service sature."""
    for attempt in (1, 2):
        wait = PAUSE - (time.time() - _last_call.get(service, 0))
        if wait > 0:
            time.sleep(wait)
        _last_call[service] = time.time()
        calls[service] += 1
        req = urllib.request.Request(url, headers={**headers, "User-Agent": "foot-analyse/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and attempt == 1:
                time.sleep(30)
                continue
            raise RuntimeError(f"HTTP {e.code} sur {url}")
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            if attempt == 1:
                time.sleep(10)
                continue
            raise RuntimeError(f"{type(e).__name__} sur {url}")


def fd_get(path):
    return fetch("football_data", FD + path, {"X-Auth-Token": FD_KEY})


def af_used(add=0):
    """Compteur du jour pour API-Football (100 requêtes gratuites par jour)."""
    path = DATA / "_state" / "af_budget.json"
    b = read(path, {})
    today = NOW.strftime("%Y-%m-%d")
    if b.get("date") != today:
        b = {"date": today, "calls": 0}
    if add:
        b["calls"] += add
        write(path, b)
    return b["calls"]


_AF_MEMO = {}


def af_get(path, **params):
    # Un match entre deux équipes suivies n'est demandé qu'une fois par passage, pas une fois par équipe.
    memo = (path, tuple(sorted(params.items()))) if path == "/fixtures" and "id" in params else None
    if memo in _AF_MEMO:
        return _AF_MEMO[memo]
    resp = _af_get(path, **params)
    if memo:
        _AF_MEMO[memo] = resp
    return resp


def af_reserve(index):
    """Requêtes à garder pour l'essentiel d'ici minuit : compositions et feuilles de match des équipes suivies,
    listes du jour et absents. Les matchs « de référence » (autres clubs) ne passent qu'avec ce qui reste."""
    today = NOW.strftime("%Y-%m-%d")
    pending = {fid for idx in index.values() for fid, fx in idx.items()
               if fx["utc_date"][:10] == today and not fx.get("final") and not (fx.get("captured_at") and fx.get("has_player_stats"))}
    late = {fid for idx in index.values() for fid, fx in idx.items()
            if fx["utc_date"][:10] < today and not fx.get("final") and not fx.get("missed")}
    return 3 * len(pending) + len(late) + 8


AF_DOWN = [None]   # motif si le fournisseur refuse le compte : on cesse alors de l'appeler pour ce passage


def _af_get(path, **params):
    if AF_DOWN[0]:
        raise RuntimeError(AF_DOWN[0])
    if af_used() >= AF_HARD:
        raise RuntimeError("quota API-Football du jour presque épuisé, appel reporté")
    af_used(1)
    url = AF + path + "?" + urllib.parse.urlencode(params)
    j = fetch("api_football", url, {"x-apisports-key": AF_KEY})
    if j.get("errors"):  # ce service répond 200 même en cas de refus
        if "suspended" in str(j["errors"]).lower():
            AF_DOWN[0] = "compte API-Football suspendu par le fournisseur : sa liste officielle d'absents n'est plus mise à jour. Compositions, absents et stats de joueurs viennent maintenant de Sportmonks, APIfootball.com et Sports Mole"
            raise RuntimeError(AF_DOWN[0])
        raise RuntimeError(f"API-Football {path} {params}: {j['errors']}")
    return j["response"]


# ---------- football-data.org : calendrier, résultats, classements ----------

def late_scores(comp):
    """Scores que football-data.org tarde à publier : match joué depuis plus de 3 heures mais encore « à venir » chez lui.

    Constaté le 2026-12-06 : son classement comptait déjà une journée de Liga que sa liste de matchs donnait sans score.
    Toutes les statistiques de l'équipe perdaient alors un match. On reprend le score des feuilles de match déjà
    relevées (APIfootball.com, Sportmonks), seulement si les feuilles des DEUX équipes donnent le même score.
    Renvoie le nombre de matchs complétés."""
    index = (read(DATA / "_smdb" / "index.json", {}) or {}).get("teams", {})
    limit, fixed, sheets = iso(NOW - timedelta(hours=3)), 0, {}

    def sheet(team_id, day):
        sm = index.get(str(team_id))
        if sm and sm not in sheets:
            sheets[sm] = (read(DATA / "_smdb" / f"{sm}.json", {}) or {}).get("matches", {})
        got = [x for x in sheets.get(sm, {}).values() if x["date"][:10] == day]
        return (got[0]["goals_for"], got[0]["goals_against"]) if len(got) == 1 else None
    for m in comp["matches"]:
        if m["status"] in ("FINISHED", "POSTPONED", "CANCELLED", "SUSPENDED", "AWARDED") or m["utc_date"] > limit:
            continue
        h, a = sheet(m["home_id"], m["utc_date"][:10]), sheet(m["away_id"], m["utc_date"][:10])
        if h and a and h == a[::-1]:
            m.update(status="FINISHED", home_goals=h[0], away_goals=h[1], score_source="feuilles de match (score pas encore publié par football-data.org)")
            fixed += 1
    return fixed


def collect_football_data(teams):
    """Une lecture par compétition (et non plus par équipe) : le coût ne grandit pas avec le nombre d'équipes.

    Calendrier et scores : relus à chaque passage seulement si un match de la compétition est en cours ou
    proche, sinon toutes les 3 heures. Classement et buteurs : toutes les 3 heures, ou dès qu'un match vient
    de se terminer.
    """
    season = NOW.year if NOW.month >= 7 else NOW.year - 1
    # Les championnats dont le calendrier vient d'une autre source (voir sportmonks.py) ne sont pas demandés ici.
    codes = sorted(({code for t in teams for code in t.get("competitions", [])} | {"CL"}) - OTHER_SOURCE)
    stale = iso(NOW - FD_TTL)
    for code in codes:
        path = DATA / "_matches" / f"{code}.json"
        old = read(path, None)
        live = bool(old) and any(iso(NOW - timedelta(hours=3, minutes=30)) <= m["utc_date"] <= iso(NOW + timedelta(minutes=20))
                                 for m in old["matches"])
        comp = old
        if not old or old.get("fetched_at", "") < stale or live or old.get("v") != 2:
            try:
                j = fd_get(f"/competitions/{code}/matches?season={season}")
                comp = {
                    "source": "football-data.org", "competition": code, "fetched_at": iso(NOW), "v": 2,
                    "name": (j.get("competition") or {}).get("name") or (old or {}).get("name") or code,
                    "matches": [{
                        "id": m["id"], "utc_date": m["utcDate"], "status": m["status"], "stage": m.get("stage"),
                        "matchday": m.get("matchday"),
                        "home_id": m["homeTeam"]["id"], "home": m["homeTeam"]["name"],
                        "away_id": m["awayTeam"]["id"], "away": m["awayTeam"]["name"],
                        "home_goals": m["score"]["fullTime"]["home"], "away_goals": m["score"]["fullTime"]["away"],
                        "ht_home": (m["score"].get("halfTime") or {}).get("home"),
                        "ht_away": (m["score"].get("halfTime") or {}).get("away"),
                    } for m in j.get("matches", []) if m["homeTeam"].get("id") and m["awayTeam"].get("id")]}
                write(path, comp)
            except RuntimeError as e:
                errors.append(f"matchs {code} : {e}")
        if not comp:
            continue
        if late_scores(comp):
            write(path, comp)
        finished = sum(m["status"] == "FINISHED" for m in comp["matches"])
        table_path = DATA / "_standings" / f"{code}.json"
        table = read(table_path, None)
        if table and table.get("fetched_at", "") >= stale and table.get("finished") == finished:
            continue
        try:
            j = fd_get(f"/competitions/{code}/standings")
            tables = [{"group": s.get("group"), "table": [{
                "position": r["position"], "team_id": r["team"]["id"], "team": r["team"]["name"],
                "played": r["playedGames"], "won": r["won"], "draw": r["draw"], "lost": r["lost"],
                "points": r["points"], "goals_for": r["goalsFor"], "goals_against": r["goalsAgainst"],
                "goal_difference": r["goalDifference"]} for r in s["table"]]}
                for s in j.get("standings", []) if s.get("type") == "TOTAL"]
            write(table_path, {"source": "football-data.org", "competition": code, "name": comp["name"],
                               "fetched_at": iso(NOW), "finished": finished,
                               "matchday": (j.get("season") or {}).get("currentMatchday"), "tables": tables})
            j = fd_get(f"/competitions/{code}/scorers?limit=100")
            write(DATA / "_scorers" / f"{code}.json", {
                "source": "football-data.org", "competition": code,
                "scorers": [{"player": x["player"]["name"], "team_id": x["team"]["id"], "team": x["team"]["name"],
                             "goals": x.get("goals"), "assists": x.get("assists"), "played": x.get("playedMatches")}
                            for x in j.get("scorers", [])]})
        except RuntimeError as e:
            errors.append(f"classement ou buteurs {code} : {e}")

    comps = {f.stem: read(f, {"matches": []}) for f in sorted((DATA / "_matches").glob("*.json"))}
    for t in teams:
        if not t.get("fd_id"):
            continue
        matches = [{
            "fd_id": m.get("id"), "utc_date": m["utc_date"], "status": m["status"],
            "competition": code, "competition_name": comp.get("name", code),
            "matchday": m.get("matchday"), "stage": m.get("stage"),
            "home": {"id": m["home_id"], "name": m["home"]}, "away": {"id": m["away_id"], "name": m["away"]},
            "score": {"home": m["home_goals"], "away": m["away_goals"]},
        } for code, comp in comps.items() for m in comp["matches"] if t["fd_id"] in (m["home_id"], m["away_id"])]
        matches.sort(key=lambda m: m["utc_date"])
        write(DATA / t["slug"] / "matches.json", {"source": "football-data.org", "season": season, "matches": matches})
        squad_path = DATA / t["slug"] / "squad.json"
        known = read(squad_path, {})
        if t.get("source") in ("sportmonks", "fdcouk"):
            if not known:   # pas d'effectif chez ces sources : on garde le strict nécessaire à l'affichage
                write(squad_path, {"source": t["source"], "fetched_on": NOW.strftime("%Y-%m-%d"), "coach": None,
                                   "colors": t.get("colors"), "short": t.get("short") or t["name"], "crest": None, "squad": []})
            continue
        if known.get("fetched_on") != NOW.strftime("%Y-%m-%d") or "colors" not in known:
            try:  # l'effectif change peu : une lecture par jour suffit
                sq = fd_get(f"/teams/{t['fd_id']}")
                write(squad_path, {
                    "source": "football-data.org", "fetched_on": NOW.strftime("%Y-%m-%d"),
                    "coach": (sq.get("coach") or {}).get("name"),
                    "colors": sq.get("clubColors"), "short": sq.get("shortName"), "crest": sq.get("crest"),
                    "squad": [{"id": p["id"], "name": p["name"], "position": p.get("position"),
                               "born": (p.get("dateOfBirth") or "")[:10] or None, "nationality": p.get("nationality")}
                              for p in sq.get("squad", [])]})
            except RuntimeError as e:
                errors.append(f"{t['slug']} effectif : {e}")


# ---------- API-Football : stats détaillées, fenêtre de 3 jours ----------

def collect_api_football(teams):
    by_af = {t["af_id"]: t for t in teams if t.get("af_id")}
    if not by_af:
        return
    try:  # on recale notre compteur sur celui du fournisseur (cet appel ne compte pas dans le quota)
        remote = fetch("api_football", AF + "/status", {"x-apisports-key": AF_KEY})["response"]["requests"]["current"]
        if remote > af_used():
            af_used(remote - af_used())
    except Exception:
        pass
    today = NOW.date()
    window = [str(today - timedelta(days=1)), str(today), str(today + timedelta(days=1))]

    # 1. Liste des matchs du jour, une fois par date (deux fois pour aujourd'hui et demain).
    days = read(DATA / "_state" / "af_days.json", {})
    if days.get("_v") != 2:  # changement de format : on relit les listes du jour
        days = {"_v": 2}
    pool = read(DATA / "_state" / "pool.json", {})
    ref_leagues = {tuple(x) for t in teams for x in t.get("ref_leagues", [])}
    index = {t["slug"]: read(DATA / t["slug"] / "af_fixtures.json", {}) for t in by_af.values()}
    for d in window:
        seen = days.get(d)
        fresh = seen and (d == window[0] or NOW - parse(seen) < REFRESH_DAY)
        known_teams = set(days.get("_teams", []))
        if fresh and set(by_af) <= known_teams:
            continue
        try:
            fixtures = af_get("/fixtures", date=d)
        except RuntimeError as e:
            if "do not have access to this date" in str(e):
                # Passage à cheval sur minuit : pour le fournisseur, « hier » est déjà sorti de la fenêtre gratuite. Sans gravité.
                print(f"REPORT liste du {d} : date sortie de la fenêtre gratuite du fournisseur")
                continue
            errors.append(f"liste du {d} : {e}")
            continue
        days[d] = iso(NOW)
        for f in fixtures:
            if (f["league"]["country"], f["league"]["name"]) in ref_leagues:  # base de comparaison de la saison
                px = pool.setdefault(str(f["fixture"]["id"]), {"tries": 0})
                px.update({"utc_date": iso(parse(f["fixture"]["date"]).astimezone(timezone.utc)),
                           "status": f["fixture"]["status"]["short"], "league": f["league"]["name"]})
            for side in ("home", "away"):
                t = by_af.get(f["teams"][side]["id"])
                if t:
                    upsert(index[t["slug"]], f)
    if not any(e.startswith("liste") for e in errors):
        days["_teams"] = sorted(by_af)
    for d in [k for k in days if k[:1] != "_" and k < window[0]]:
        del days[d]
    write(DATA / "_state" / "af_days.json", days)

    # 2. Capture de chaque match terminé, tant qu'il est dans la fenêtre.
    for t in by_af.values():
        idx = index[t["slug"]]
        for fid, fx in idx.items():
            if fx.get("final") or fx.get("missed") or fx["status"] in DEAD:
                continue
            kickoff = parse(fx["utc_date"])
            if fx["utc_date"][:10] not in window:
                if kickoff < NOW:  # sorti de la fenêtre gratuite
                    if fx.get("captured_at"):
                        fx["final"] = True
                    else:
                        fx["missed"] = True
                        if not AF_DOWN[0]:   # compte suspendu : déjà signalé une fois, inutile de le répéter match par match
                            errors.append(f"{t['slug']} : match {fid} non capturé à temps")
                continue
            if kickoff - LINEUP_BEFORE <= NOW < kickoff + timedelta(minutes=20) and not fx.get("lineup_at"):
                try:  # la composition officielle paraît environ une heure avant le match
                    resp = af_get("/fixtures", id=fid)
                    if resp and any(lu.get("startXI") for lu in resp[0].get("lineups", [])):
                        write(DATA / t["slug"] / "lineups" / f"{fid}.json", {
                            "source": "api-football.com", "captured_at": iso(NOW),
                            "teams": resp[0]["teams"], "lineups": resp[0]["lineups"]})
                        fx["lineup_at"] = iso(NOW)
                except RuntimeError as e:
                    errors.append(f"{t['slug']} composition {fid} : {e}")
            if NOW < kickoff + MATCH_LENGTH:
                continue
            if fx.get("captured_at") and NOW < kickoff + FINAL_AFTER:
                continue  # déjà capturé, on repassera une fois pour la version définitive
            try:
                resp = af_get("/fixtures", id=fid)
            except RuntimeError as e:
                errors.append(f"{t['slug']} match {fid} : {e}")
                continue
            if not resp:
                continue
            f = resp[0]
            upsert(idx, f)
            fx = idx[fid]
            if fx["status"] not in FINISHED:
                continue
            if not f.get("players") and NOW < kickoff + FINAL_AFTER:
                continue  # stats par joueur pas encore publiées : on réessaie dans une heure
            write(DATA / t["slug"] / "match_stats" / f"{fid}.json", {
                "source": "api-football.com", "captured_at": iso(NOW),
                "has_player_stats": bool(f.get("players")),
                "fixture": f["fixture"], "league": f["league"], "teams": f["teams"],
                "goals": f["goals"], "score": f["score"],
                "events": f.get("events", []), "lineups": f.get("lineups", []),
                "statistics": f.get("statistics", []), "players": f.get("players", []),
            })
            fx["captured_at"] = iso(NOW)
            fx["has_player_stats"] = bool(f.get("players"))
            fx["final"] = NOW >= kickoff + FINAL_AFTER
        write(DATA / t["slug"] / "af_fixtures.json", idx)
    # Absents officiels (blessés, suspendus, incertains) : un seul appel par date couvre tous les matchs.
    tracked = {str(fid) for idx in index.values() for fid in idx}
    for d in window[1:]:
        path = DATA / "_injuries" / f"{d}.json"
        old = read(path, None)
        today_ids = sorted(str(fid) for idx in index.values() for fid, fx in idx.items() if fx["utc_date"][:10] == d)
        # Relue toutes les 6 heures, ou tout de suite si un match suivi n'était pas encore connu lors du dernier relevé
        # (équipe ajoutée entre-temps) : sinon sa fiche afficherait « aucun absent » à tort.
        if old and parse(old["fetched_at"]) > NOW - timedelta(hours=6) and set(today_ids) <= set(old.get("covered", [])):
            continue
        try:
            resp = af_get("/injuries", date=d)
        except RuntimeError as e:
            errors.append(f"absents du {d} : {e}")
            continue
        write(path, {"source": "api-football.com", "fetched_at": iso(NOW), "covered": today_ids, "items": [
            {"fixture": x["fixture"]["id"], "team_id": x["team"]["id"], "team": x["team"]["name"],
             "player_id": x["player"]["id"], "player": x["player"]["name"],
             "type": x["player"].get("type"), "reason": x["player"].get("reason")}
            for x in resp if str(x["fixture"]["id"]) in tracked]})
    # Mémoire des absences : qui a manqué quel jour. Sert à mesurer ce que l'équipe fait réellement sans un joueur.
    hist_path = DATA / "_state" / "absences_history.json"
    hist = read(hist_path, {})
    for f in (DATA / "_injuries").glob("*.json"):
        for x in (read(f, {}) or {}).get("items", []):
            if x.get("type") != "Missing Fixture":
                continue
            parts = re.sub(r"[^a-z ]", "", unicodedata.normalize("NFKD", x["player"]).encode("ascii", "ignore").decode().lower()).split()
            if not parts:
                continue
            row = hist.setdefault(str(x["team_id"]), {}).setdefault(parts[-1] + "|" + parts[0][0], {"name": x["player"], "dates": []})
            if f.stem not in row["dates"]:
                row["dates"] = sorted(row["dates"] + [f.stem])
    write(hist_path, hist)
    for f in (DATA / "_injuries").glob("*.json"):
        if f.stem < window[0]:
            f.unlink()
    reserve = af_reserve(index)
    print(f"API-Football : {af_used()} requêtes utilisées aujourd'hui, {reserve} réservées aux équipes suivies d'ici minuit")
    collect_reference(pool, window, {fid for idx in index.values() for fid in idx}, reserve)


def collect_reference(pool, window, tracked, reserve=0):
    """Capture les autres matchs terminés des mêmes compétitions, pour comparer les joueurs
    à ceux de la saison en cours. Limité à quelques matchs par passage pour ménager le quota."""
    done = 0
    for fid, px in sorted(pool.items(), key=lambda kv: kv[1]["utc_date"]):
        if px.get("captured") or px.get("dropped") or fid in tracked:
            continue
        if px["utc_date"][:10] not in window or px["status"] in DEAD or px["tries"] >= 4:
            px["dropped"] = px["utc_date"][:10] < window[0] or px["status"] in DEAD or px["tries"] >= 4
            continue
        if NOW < parse(px["utc_date"]) + timedelta(minutes=150) or done >= REF_PER_RUN or af_used() + reserve >= AF_HARD - 2:
            continue
        done += 1
        px["tries"] += 1
        try:
            resp = af_get("/fixtures", id=fid)
        except RuntimeError as e:
            errors.append(f"référence {fid} : {e}")
            break
        f = resp[0] if resp else None
        if not f or f["fixture"]["status"]["short"] not in FINISHED or not f.get("players"):
            continue
        write(DATA / "_reference" / f"{fid}.json", {
            "source": "api-football.com", "captured_at": iso(NOW),
            "fixture": {"id": f["fixture"]["id"], "date": f["fixture"]["date"]},
            "league": {k: f["league"].get(k) for k in ("name", "country", "season", "round")},
            "teams": {s: {"id": f["teams"][s]["id"], "name": f["teams"][s]["name"]} for s in ("home", "away")},
            "goals": f["goals"],
            "statistics": [{"team": {"id": t["team"]["id"]}, "statistics": t["statistics"]} for t in f.get("statistics", [])],
            "players": [{"team": {"id": t["team"]["id"], "name": t["team"]["name"]},
                         "players": [{"player": {"id": p["player"]["id"], "name": p["player"]["name"]},
                                      "statistics": p["statistics"][:1]} for p in t["players"]]} for t in f["players"]]})
        px["captured"] = True
    for fid in [k for k, px in pool.items() if px["utc_date"][:10] < window[0]]:
        del pool[fid]
    write(DATA / "_state" / "pool.json", pool)


def upsert(idx, f):
    fid = str(f["fixture"]["id"])
    fx = idx.setdefault(fid, {})
    fx.update({
        "utc_date": iso(parse(f["fixture"]["date"]).astimezone(timezone.utc)),
        "status": f["fixture"]["status"]["short"],
        "league": f["league"]["name"], "country": f["league"]["country"],
        "round": f["league"].get("round"),
        "home": {"id": f["teams"]["home"]["id"], "name": f["teams"]["home"]["name"]},
        "away": {"id": f["teams"]["away"]["id"], "name": f["teams"]["away"]["name"]},
        "goals": f["goals"],
    })


def main():
    teams = read(TEAMS_FILE, None)
    if not teams:
        sys.exit(f"Liste d'équipes introuvable ou vide : {TEAMS_FILE}")
    for name, key, job in (("football_data", FD_KEY, collect_football_data),
                           ("api_football", AF_KEY, collect_api_football)):
        if not key:
            errors.append(f"clé manquante pour {name}")
            continue
        try:
            job(teams)
        except Exception as e:  # une source en panne ne doit pas bloquer l'autre
            errors.append(f"{name} : {type(e).__name__} {e}")
    write(DATA / "meta.json", {
        "updated_at": iso(NOW), "teams": [t["slug"] for t in teams],
        "calls": calls, "errors": ([AF_DOWN[0]] if AF_DOWN[0] else []) + [e for e in dict.fromkeys(errors) if not (AF_DOWN[0] and AF_DOWN[0] in e)],
    })
    # Un appel reporté faute de quota n'est pas une panne : il sera refait au passage suivant.
    soft = [e for e in errors if "quota API-Football" in e]
    errors[:] = [e for e in errors if e not in soft]
    for e in soft:
        print("REPORT", e)
    print(f"{iso(NOW)} appels={calls} erreurs={len(errors)}")
    for e in errors:
        print("ERREUR", e)
    # Une panne connue du fournisseur (compte suspendu) est signalée sur le site, mais ne met pas la collecte en échec.
    sys.exit(1 if [e for e in errors if not (AF_DOWN[0] and "suspend" in e.lower())] else 0)


if __name__ == "__main__":
    main()
