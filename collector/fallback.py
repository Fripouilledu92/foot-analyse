#!/usr/bin/env python3
"""Source de secours pour une équipe hors des championnats couverts gratuitement.

Exemple : un club de Serie B rencontré en coupe. On procède en deux temps :
  1. TheSportsDB (clé de test gratuite) dit dans quel championnat joue l'équipe ;
  2. la page Wikipédia de la saison de ce championnat contient le tableau de tous
     les résultats, d'où l'on tire le bilan de l'équipe et son classement.

Limites, toujours affichées : Wikipédia est tenue par des bénévoles et peut avoir
quelques jours de retard ; le tableau n'a pas de dates, donc pas de « 5 derniers
matchs » ; les retraits de points ne sont pas pris en compte.
Licence des données Wikipédia : CC BY-SA 4.0.
"""
import json
import re
import urllib.parse
import urllib.request
from datetime import timedelta

import collect as c
import news
import scores

UA = {"User-Agent": "foot-analyse/1.0 (usage personnel)"}
REFRESH = timedelta(hours=12)
GENERIC = {"ac", "fc", "us", "ss", "as", "bc", "cf", "calcio", "club", "football", "de"}
NATIONALITY = re.compile(r"^(Italian|English|Spanish|German|French|Dutch|Portuguese|Belgian|Scottish|Turkish|Greek|Swiss|Austrian|Danish)\s+", re.I)


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def tokens(name):
    return {t for t in news.normalize(name).split() if t not in GENERIC and not t.isdigit() and len(t) > 2}


def league_of(team_name):
    j = get("https://www.thesportsdb.com/api/v1/json/123/searchteams.php?t=" + urllib.parse.quote(team_name))
    for t in j.get("teams") or []:
        if t.get("strSport") == "Soccer" and tokens(t["strTeam"]) & tokens(team_name) and t.get("strLeague"):
            return t["strLeague"]
    return None


def season_page(league, year):
    label = f"{year}–{str(year + 1)[2:]}"
    name = NATIONALITY.sub("", league)
    q = urllib.parse.quote(f"{label} {name}")
    j = get(f"https://en.wikipedia.org/w/api.php?action=query&list=search&srsearch={q}&srlimit=5&format=json")
    titles = [r["title"] for r in j["query"]["search"]]
    exact = [t for t in titles if t.lower() == f"{label} {name}".lower()]
    starts = [t for t in titles if t.startswith(label) and tokens(name) <= tokens(t)]
    return (exact or starts or [None])[0]


def parse(wikitext):
    """Tableau des résultats : lignes « |match_DOM_EXT=2–1 », noms « |name_DOM=[[Club|Nom]] »."""
    names = {}
    for code, value in re.findall(r"\|\s*name_(\w+)\s*=\s*([^\n]+)", wikitext):
        link = re.search(r"\[\[([^\]]+)\]\]", value)
        names[code] = (link.group(1).split("|")[-1] if link else value).strip()
    matches = []
    for home, away, value in re.findall(r"\|\s*match_(\w+?)_(\w+?)\s*=\s*([^\n]*)", wikitext):
        score = re.search(r"(\d+)\s*[–-]\s*(\d+)", re.sub(r"\[\[[^|\]]*\|", "", value))
        if score and home in names and away in names:
            matches.append({"status": "FINISHED", "utc_date": "", "home_id": home, "home": names[home],
                            "away_id": away, "away": names[away],
                            "home_goals": int(score.group(1)), "away_goals": int(score.group(2))})
    updated = re.search(r"\|\s*update\s*=\s*([^\n|}]+)", wikitext)
    return names, matches, updated.group(1).strip() if updated else None


def build(team_name):
    year = c.NOW.year if c.NOW.month >= 7 else c.NOW.year - 1
    league = league_of(team_name)
    if not league:
        return {"available": False, "reason": "championnat de cette équipe introuvable"}
    page = season_page(league, year)
    if not page:
        return {"available": False, "reason": f"page de saison introuvable pour {league}"}
    j = get("https://en.wikipedia.org/w/api.php?action=parse&prop=wikitext&format=json&redirects=1&page=" + urllib.parse.quote(page))
    names, matches, updated = parse(j["parse"]["wikitext"]["*"])
    code = next((k for k, n in names.items() if tokens(n) & tokens(team_name)), None)
    if not code or not matches:
        return {"available": False, "reason": f"équipe ou résultats introuvables dans « {page} »"}
    comp = {"x": {"matches": matches}}
    table = []
    for k, n in names.items():
        r = scores.record(scores.team_results(k, comp))
        if r:
            pts = 3 * r["won"] + r["draw"]
            gf = round(r["goals_for_per_game"] * r["played"])
            ga = round(r["goals_against_per_game"] * r["played"])
            table.append((pts, gf - ga, gf, k, n, r, ga))
    table.sort(key=lambda x: (-x[0], -x[1], -x[2]))
    pos = next(i for i, row in enumerate(table, 1) if row[3] == code)
    pts, gd, gf, _, name, rec, ga = table[pos - 1]
    results = scores.team_results(code, comp)
    return {
        "available": True, "team": name, "league": NATIONALITY.sub("", league), "fetched_at": c.iso(c.NOW),
        "source": f"Wikipédia, page « {page} » (CC BY-SA 4.0)",
        "source_url": "https://en.wikipedia.org/wiki/" + urllib.parse.quote(page.replace(" ", "_")),
        "page_updated": updated, "matches_in_table": len(matches),
        "reliability": "moyenne : source collaborative, peut avoir quelques jours de retard ; retraits de points non comptés",
        "standing": {"competition": NATIONALITY.sub("", league), "teams": len(table), "matchday": None, "position": pos,
                     "played": rec["played"], "won": rec["won"], "draw": rec["draw"], "lost": rec["lost"], "points": pts,
                     "goals_for": gf, "goals_against": ga, "goal_difference": gd, "points_gap": {}},
        "win_stats": {"overall": rec, "home": scores.record([r for r in results if r["home"]]),
                      "away": scores.record([r for r in results if not r["home"]]),
                      "last5": None, "last10": None, "by_competition": {}, "streaks": None},
        "scores_list": [{"home": r["home"], "opponent": r["opponent"], "goals_for": r["goals_for"],
                         "goals_against": r["goals_against"], "result": r["result"]} for r in results],
    }


def load(team_name, opp_dir):
    """Renvoie les données de secours, rafraîchies au plus toutes les 12 heures."""
    path = opp_dir / "fallback.json"
    old = c.read(path, None)
    if old and c.parse(old["fetched_at"]) > c.NOW - REFRESH:
        return old
    try:
        new = build(team_name)
    except Exception as e:  # la source de secours ne doit jamais bloquer l'analyse
        print(f"source de secours indisponible pour {team_name} ({type(e).__name__} {e})")
        return old or {"available": False, "reason": "source de secours indisponible", "fetched_at": c.iso(c.NOW)}
    new.setdefault("fetched_at", c.iso(c.NOW))
    c.write(path, new)
    return new
