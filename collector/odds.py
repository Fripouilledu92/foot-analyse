#!/usr/bin/env python3
"""Cotes Winamax des matchs à venir des équipes suivies.

Deux voies pour obtenir les cotes « 1 N 2 » de Winamax :
- la page football du site, lue avec le navigateur Obscura en mode normal et dans le respect des règles pour les
  robots (elle répond depuis la France, mais renvoie une page vide au serveur GitHub) ;
- sinon The Odds API (clé gratuite ODDS_API_KEY, 500 crédits par mois), qui reprend les cotes de Winamax France.
  Un championnat coûte 1 crédit : il n'est relu que s'il a un match suivi dans les 12 jours, une fois par jour
  (deux fois quand un match approche).

Une cote n'est PAS une probabilité : le bookmaker y ajoute sa marge. On retire donc cette
marge pour obtenir ce que le marché « pense » (probabilité implicite), qu'on peut comparer
à notre propre estimation. On garde aussi la première cote vue et la précédente, pour
montrer dans quel sens le marché bouge.

Seuls les matchs des équipes suivies sont conservés. Ces chiffres sont une information,
jamais un conseil de pari.
"""
import difflib
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

import collect as c
import feeds
import news

URL = "https://www.winamax.fr/paris-sportifs/sports/1"
DROP = {"fc", "cf", "ac", "as", "ss", "ssc", "us", "sc", "afc", "club", "de", "calcio", "balompie", "the", "football"}
# Noms français usuels que la ressemblance d'écriture ne suffit pas à rapprocher.
FRENCH = {"internazionale milano": "inter milan", "sporting clube de portugal": "sporting cp", "bayern munchen": "bayern munich",
          "sl benfica": "benfica", "olympique lyonnais": "lyon", "wolverhampton wanderers": "wolverhampton",
          "club atletico de madrid": "atletico madrid", "paris saint germain": "paris sg", "stade brestois 29": "brest",
          "brighton hove albion": "brighton", "mechelen": "malines", "kortrijk": "courtrai", "gent": "gand", "antwerp": "anvers",
          "st gilloise": "union saint gilloise", "st truiden": "saint trond", "oud heverlee leuven": "louvain", "standard": "standard de liege",
          "cercle brugge": "cercle bruges", "club brugge": "club bruges", "club brugge kv": "club bruges", "real betis balompie": "betis seville", "stade rennais fc 1901": "rennes",
          "sport lisboa e benfica": "benfica", "sporting clube de braga": "braga", "1 fsv mainz 05": "mayence", "olympique de marseille": "marseille", "bayer 04 leverkusen": "leverkusen", "borussia monchengladbach": "monchengladbach"}


def simple(name):
    n = news.normalize(name)
    n = FRENCH.get(n, n)
    return " ".join(t for t in n.split() if t not in DROP and not t.isdigit()) or n


def likeness(names, other):
    """Ressemblance entre une équipe (plusieurs noms possibles) et un nom Winamax, de 0 à 1."""
    b, best = simple(other), 0.0
    for name in names:
        a = simple(name)
        if not a or not b:
            continue
        if a == b:
            return 1.0
        if set(a.split()) <= set(b.split()) or set(b.split()) <= set(a.split()):
            best = max(best, 0.9)
        best = max(best, difflib.SequenceMatcher(None, a, b).ratio())
    return best


def fetch():
    html, err = feeds.run([URL, "--dump", "original", "--timeout", "25"], 50)
    if html is None:
        return None, err
    try:
        start = html.index("{", html.index("PRELOADED_STATE"))
        state, _ = json.JSONDecoder().raw_decode(html[start:])
    except (ValueError, json.JSONDecodeError) as e:
        return None, f"page illisible ({type(e).__name__})"
    out = []
    for m in state.get("matches", {}).values():
        bet = state.get("bets", {}).get(str(m.get("mainBetId")))
        if m.get("sportId") != 1 or m.get("status") != "PREMATCH" or not bet or bet.get("template") != "3way" or len(bet.get("outcomes", [])) != 3:
            continue
        odds = [state.get("odds", {}).get(str(o)) for o in bet["outcomes"]]
        if not all(isinstance(o, (int, float)) and o > 1 for o in odds) or not m.get("matchStart"):
            continue
        out.append({"home": m.get("competitor1Name") or "", "away": m.get("competitor2Name") or "",
                    "start": datetime.fromtimestamp(m["matchStart"], timezone.utc), "odds": odds,
                    "tournament": (state.get("tournaments", {}).get(str(m.get("tournamentId"))) or {}).get("tournamentName")})
    if not out:
        # Page lue mais sans aucun match : Winamax ne sert pas son offre à tous les serveurs (accès limité selon le pays).
        # On le traite comme une lecture manquée : les dernières cotes connues sont conservées.
        return None, "page sans aucun match, accès probablement restreint depuis ce serveur"
    return out, None


MARKET = "Moyenne du marché"
API = "https://api.the-odds-api.com/v4/sports/{}/odds/?"
SPORTS = {"Premier League": "soccer_epl", "Championship": "soccer_efl_champ", "Ligue 1": "soccer_france_ligue_one",
          "Serie A": "soccer_italy_serie_a", "Bundesliga": "soccer_germany_bundesliga", "Primera Division": "soccer_spain_la_liga",
          "Primeira Liga": "soccer_portugal_primeira_liga", "Eredivisie": "soccer_netherlands_eredivisie",
          "Premiership (Écosse)": "soccer_spl", "Pro League (Belgique)": "soccer_belgium_first_div",
          "Süper Lig (Turquie)": "soccer_turkey_super_league", "UEFA Champions League": "soccer_uefa_champs_league",
          "Ligue Europa": "soccer_uefa_europa_league"}


def wanted_sports(teams):
    """Championnats ayant un match suivi dans les 12 jours, avec l'heure du plus proche."""
    out = {}
    for t in teams:
        for m in c.read(c.DATA / t["slug"] / "matches.json", {"matches": []})["matches"]:
            sport = SPORTS.get(m.get("competition_name"))
            if sport and m["status"] in ("SCHEDULED", "TIMED") and c.iso(c.NOW) <= m["utc_date"] <= c.iso(c.NOW + timedelta(days=12)):
                out[sport] = min(out.get(sport, m["utc_date"]), m["utc_date"])
    return out


def fetch_api(teams):
    """Cotes Winamax France via The Odds API, gardées en mémoire entre deux passages pour ménager le quota."""
    key = os.environ.get("ODDS_API_KEY", "")
    path = c.DATA / "_state" / "oddsapi.json"
    state = c.read(path, {"sports": {}})
    wanted = wanted_sports(teams)
    errors = []
    for sport, kickoff in sorted(wanted.items(), key=lambda x: x[1]) if key else []:
        entry = state["sports"].get(sport, {})
        every = timedelta(hours=12 if c.parse(kickoff) - c.NOW <= timedelta(hours=36) else 24)
        if entry.get("fetched_at") and c.parse(entry["fetched_at"]) > c.NOW - every:
            continue
        if entry.get("tried_at") and c.parse(entry["tried_at"]) > c.NOW - timedelta(hours=6):
            continue   # échec récent : on ne réessaie pas à chaque passage
        query = urllib.parse.urlencode({"apiKey": key, "bookmakers": "winamax_fr", "markets": "h2h", "oddsFormat": "decimal"})
        try:
            with urllib.request.urlopen(API.format(sport) + query, timeout=30) as r:
                events, left = json.load(r), r.headers.get("x-requests-remaining")
        except (urllib.error.URLError, OSError, ValueError) as e:   # ne jamais écrire l'adresse : elle contient la clé
            entry["tried_at"] = c.iso(c.NOW)
            state["sports"][sport] = entry
            errors.append(f"{sport} : {getattr(e, 'code', type(e).__name__)}")
            continue
        rows = []
        for ev in events:
            for book in ev.get("bookmakers", []):
                for market in book.get("markets", []):
                    price = {o["name"]: o["price"] for o in market.get("outcomes", [])}
                    odds = [price.get(ev["home_team"]), price.get("Draw"), price.get(ev["away_team"])]
                    if market.get("key") == "h2h" and all(isinstance(o, (int, float)) and o > 1 for o in odds):
                        rows.append({"home": ev["home_team"], "away": ev["away_team"], "start": ev["commence_time"],
                                     "odds": odds, "tournament": ev.get("sport_title")})
        state["sports"][sport] = {"fetched_at": c.iso(c.NOW), "rows": rows}
        if left is not None:
            state["remaining"] = int(float(left))
    if key:
        c.write(path, state)
    if errors:
        print("cotes The Odds API : échecs", ", ".join(errors))
    out = []
    for sport, entry in state["sports"].items():
        if entry.get("fetched_at") and c.parse(entry["fetched_at"]) > c.NOW - timedelta(hours=48):
            out += [{**r, "start": c.parse(r["start"]), "seen": entry["fetched_at"]} for r in entry.get("rows", [])]
    return out, state.get("remaining")


def fetch_market():
    """Cotes moyennes du marché pour les matchs à venir (fichier public de football-data.co.uk, mis à jour deux fois par
    semaine). Sert de secours quand Winamax ne répond pas à notre serveur. Relu au plus toutes les 6 heures."""
    import csv
    import io
    from zoneinfo import ZoneInfo
    cache = c.DATA / "_state" / "market_odds.json"
    old = c.read(cache, None)
    if old and c.parse(old["fetched_at"]) > c.NOW - timedelta(hours=6):
        rows = old["rows"]
    else:
        text, err = feeds.run(["https://www.football-data.co.uk/fixtures.csv", "--dump", "original", "--timeout", "25"], 50)
        if text is None:
            rows = (old or {}).get("rows", [])
        else:
            rows = []
            for r in csv.DictReader(io.StringIO(text.lstrip("\ufeff"))):
                try:
                    o = [float(r.get("AvgH") or 0), float(r.get("AvgD") or 0), float(r.get("AvgA") or 0)]
                    when = datetime.strptime(f"{r['Date']} {r.get('Time') or '15:00'}", "%d/%m/%Y %H:%M").replace(tzinfo=ZoneInfo("Europe/London"))
                except (KeyError, ValueError, TypeError):
                    continue
                if all(x > 1 for x in o):
                    rows.append({"home": r["HomeTeam"].strip(), "away": r["AwayTeam"].strip(), "start": c.iso(when.astimezone(timezone.utc)),
                                 "odds": o, "tournament": r.get("Div")})
            c.write(cache, {"fetched_at": c.iso(c.NOW), "rows": rows})
    return [{**r, "start": c.parse(r["start"])} for r in rows]


def implied(odds):
    """Probabilités implicites, marge du bookmaker retirée, et cette marge en pourcentage."""
    raw = [1 / o for o in odds]
    total = sum(raw)
    return [round(100 * r / total, 1) for r in raw], round(100 * (total - 1), 1)


def main():
    if not os.path.exists(feeds.OBSCURA):
        print("cotes : navigateur Obscura absent, étape ignorée")
        return
    offers, err = fetch()
    market = fetch_market()
    if offers is None:
        print(f"cotes Winamax non lues ({err}) : secours sur la moyenne du marché ({len(market)} matchs), sinon dernières cotes connues")
        offers = []
    teams = c.read(c.TEAMS_FILE, [])
    api, left = fetch_api(teams) if not offers else ([], None)
    found = wanted = 0
    for t in teams:
        tdir = c.DATA / t["slug"]
        mine = [t["name"], t["slug"].replace("-", " ")] + list(t.get("aliases", []))
        old = c.read(tdir / "odds.json", {}).get("matches", {})
        keep = {}
        for m in c.read(tdir / "matches.json", {"matches": []})["matches"]:
            if m["status"] not in ("SCHEDULED", "TIMED") or not (c.iso(c.NOW) <= m["utc_date"] <= c.iso(c.NOW + timedelta(days=12))):
                continue
            wanted += 1
            kickoff = c.parse(m["utc_date"])
            home = m["home"]["id"] == t["fd_id"]
            opp = [(m["away"] if home else m["home"])["name"]]
            def pick(pool, low, high):
                found = None
                for o in pool:
                    if abs((o["start"] - kickoff).total_seconds()) > 3 * 3600:   # une rencontre peut être décalée de quelques heures
                        continue
                    a, b = likeness(mine if home else opp, o["home"]), likeness(opp if home else mine, o["away"])
                    score = min(a, b) + 0.2 * max(a, b)
                    if (min(a, b) >= low and max(a, b) >= high) and (found is None or score > found[0]):
                        found = (score, o)
                return found
            best, book = pick(offers, 0.55, 0.75) or pick(api, 0.55, 0.75), "Winamax"
            if not best:   # secours : moyenne du marché. Les noms y sont abrégés, mais la date et l'heure cadrent déjà le match.
                best, book = pick(market, 0.3, 0.6), MARKET
            prev = old.get(m["utc_date"])
            if not best:
                if prev:   # plus proposé (ou pas reconnu) : on garde la dernière cote connue, avec sa date
                    keep[m["utc_date"]] = {**prev, "stale": True}
                continue
            o = best[1]
            probs, margin = implied(o["odds"])
            if prev and prev.get("bookmaker") not in (None, book):
                prev = {k: v for k, v in prev.items() if k not in ("open", "previous")}   # autre source : l'historique des cotes ne se compare pas
            row = {"bookmaker": book, "label": f"{o['home']} – {o['away']}", "tournament": o["tournament"],
                   "odds": {"home": o["odds"][0], "draw": o["odds"][1], "away": o["odds"][2]},
                   "implied": {"home": probs[0], "draw": probs[1], "away": probs[2]}, "margin_pct": margin,
                   "seen_at": o.get("seen") or c.iso(c.NOW),   # heure réelle de lecture de la cote
                   "open": (prev or {}).get("open") or {"odds": {"home": o["odds"][0], "draw": o["odds"][1], "away": o["odds"][2]}, "at": o.get("seen") or c.iso(c.NOW)}}
            if prev and prev.get("odds") != row["odds"]:
                row["previous"] = {"odds": prev["odds"], "at": prev.get("seen_at")}
            elif prev and prev.get("previous"):
                row["previous"] = prev["previous"]
            keep[m["utc_date"]] = row
            found += 1
        c.write(tdir / "odds.json", {"source": "winamax.fr (page publique), ou moyenne du marché de football-data.co.uk en secours", "fetched_at": c.iso(c.NOW),
                                     "note": "Probabilité implicite = inverse de la cote, marge du bookmaker retirée. Information, pas un conseil de pari.",
                                     "matches": keep})
    print(f"cotes : {len(offers)} matchs lus chez Winamax, {len(api)} via The Odds API (crédits restants : {left}), {len(market)} dans la moyenne du marché, {found} rattachés sur {wanted} matchs à venir des équipes suivies")


if __name__ == "__main__":
    main()
