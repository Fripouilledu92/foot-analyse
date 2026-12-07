#!/usr/bin/env python3
"""Championnats de Belgique et de Turquie, que nos deux sources habituelles de calendrier ne couvrent pas.

  - Matchs joués, scores, buts attendus, tirs : fichier public de la saison sur football-data.co.uk.
  - Matchs à venir : ceux que Winamax propose déjà (date, heure, équipes), soit environ dix jours d'avance.
    Ce n'est donc pas un calendrier complet de la saison : seulement les prochains matchs.
  - Classement : calculé d'après les résultats.

Le tout est écrit au même format que les autres championnats, sous les codes BEL et TR1. Une équipe déjà suivie
(Club Bruges, Galatasaray, connus par la Ligue des champions) garde son identifiant ; les autres en reçoivent un, stable,
tiré de leur nom. Lu avec Obscura en mode normal, toutes les trois heures.
"""
import csv
import io
import os
import zlib
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import collect as c
import feeds
import odds

# Noms employés par Winamax -> noms du fichier de résultats
FRENCH = {"club bruges": "Club Brugge", "cercle bruges": "Cercle Brugge", "malines": "Mechelen", "courtrai": "Kortrijk", "la gantoise": "Gent",
          "gand": "Gent", "anvers": "Antwerp", "royal antwerp": "Antwerp", "louvain": "Oud-Heverlee Leuven", "oh louvain": "Oud-Heverlee Leuven",
          "saint trond": "St Truiden", "union saint gilloise": "St. Gilloise", "la louviere": "RAAL La Louviere", "raal la louviere": "RAAL La Louviere",
          "standard de liege": "Standard", "standard liege": "Standard", "zulte waregem": "Waregem", "sk beveren": "Beveren", "lommel": "Lommel SK",
          "sporting charleroi": "Charleroi", "krc genk": "Genk", "rsc anderlecht": "Anderlecht"}


# code, nom affiché, fichier football-data.co.uk, nom du championnat chez Winamax, décalage des identifiants, noms Winamax
LEAGUES = [("BEL", "Pro League (Belgique)", "B1", "Jupiler Pro League", 800000, FRENCH, "Belgique"),
           ("TR1", "Süper Lig (Turquie)", "T1", "Süper Lig", 6000000, {}, "Turquie")]
OFFSET = 800000


def team_id(name, followed):
    """Identifiant d'une équipe : celui d'une équipe suivie si c'est elle, sinon un identifiant stable tiré du nom."""
    for t in followed:
        if odds.likeness([t["name"]] + list(t.get("aliases", [])), name) >= 0.85 and "cercle" not in name.lower():
            return t["fd_id"]
    return OFFSET + zlib.crc32(name.encode("utf-8")) % 90000


def utc(day, clock):
    """Date et heure du fichier (heure de Londres) -> heure universelle."""
    local = datetime.strptime(f"{day} {clock or '15:00'}", "%d/%m/%Y %H:%M").replace(tzinfo=ZoneInfo("Europe/London"))
    return c.iso(local.astimezone(ZoneInfo("UTC")))


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def main():
    global CODE, NAME, FILE, TOURNAMENT, OFFSET, NAMES, LABEL
    if not os.path.exists(feeds.OBSCURA):
        print("Belgique, Turquie : navigateur Obscura absent, étape ignorée")
        return
    for CODE, NAME, FILE, TOURNAMENT, OFFSET, NAMES, LABEL in LEAGUES:
        one()


def one():
    path = c.DATA / "_matches" / f"{CODE}.json"
    old = c.read(path, None)
    if old and old.get("fetched_at", "") >= c.iso(c.NOW - timedelta(hours=3)):
        return
    season = (lambda y: f"{y % 100:02d}{(y + 1) % 100:02d}")(c.NOW.year if c.NOW.month >= 7 else c.NOW.year - 1)
    text, err = feeds.run([f"https://www.football-data.co.uk/mmz4281/{season}/{FILE}.csv", "--dump", "original", "--timeout", "25"], 50)
    if text is None:
        print(f"{LABEL} : résultats non lus ({err}), le dernier calendrier connu est conservé")
        return
    followed = [t for t in c.read(c.TEAMS_FILE, []) if CODE in t.get("competitions", [])]
    names, matches, stats = set(), [], {}
    for r in csv.DictReader(io.StringIO(text.lstrip("\\ufeff"))):
        try:
            hg, ag, when = int(r["FTHG"]), int(r["FTAG"]), utc(r["Date"], r.get("Time"))
        except (KeyError, ValueError, TypeError):
            continue
        h, a = r["HomeTeam"].strip(), r["AwayTeam"].strip()
        names |= {h, a}
        mid = OFFSET * 10 + zlib.crc32(f"{when[:10]}{h}{a}".encode("utf-8")) % 900000
        matches.append({"id": mid, "utc_date": when, "status": "FINISHED", "stage": "REGULAR_SEASON", "matchday": None,
                        "home_id": team_id(h, followed), "home": h, "away_id": team_id(a, followed), "away": a,
                        "home_goals": hg, "away_goals": ag, "ht_home": int(r["HTHG"]) if (r.get("HTHG") or "").isdigit() else None,
                        "ht_away": int(r["HTAG"]) if (r.get("HTAG") or "").isdigit() else None})
        o = [num(r.get("AvgCH") or r.get("AvgH")), num(r.get("AvgCD") or r.get("AvgD")), num(r.get("AvgCA") or r.get("AvgA"))]
        stats[str(mid)] = {"xg": [num(r.get("HxG")), num(r.get("AxG"))], "shots": [num(r.get("HS")), num(r.get("AS"))],
                           "on_target": [num(r.get("HST")), num(r.get("AST"))], "referee": r.get("Referee") or None,
                           "odds": o if all(x and x > 1 for x in o) else None}
    # Matchs à venir : ceux que Winamax propose pour ce championnat.
    offers, _ = odds.fetch()
    known = {(m["home"], m["away"], m["utc_date"][:10]) for m in matches}
    coming = 0

    def ours(label):
        k = odds.news.normalize(label)
        if k in NAMES:
            return NAMES[k]
        best = max(names, key=lambda n: odds.likeness([n], label), default=None)
        return best if best and odds.likeness([best], label) >= 0.75 else None
    if not offers:
        # Winamax illisible à ce passage : on garde les matchs à venir déjà connus plutôt que de les effacer.
        for m in (old or {}).get("matches", []):
            if m["status"] != "FINISHED" and m["utc_date"] > c.iso(c.NOW) and (m["home"], m["away"], m["utc_date"][:10]) not in known:
                matches.append(m)
                coming += 1
    for o in offers or []:
        if o.get("tournament") != TOURNAMENT:
            continue
        h, a = ours(o["home"]), ours(o["away"])
        when = c.iso(o["start"])
        if not h or not a or h == a or (h, a, when[:10]) in known:
            continue
        mid = OFFSET * 10 + zlib.crc32(f"{when[:10]}{h}{a}".encode("utf-8")) % 900000
        matches.append({"id": mid, "utc_date": when, "status": "TIMED", "stage": "REGULAR_SEASON", "matchday": None,
                        "home_id": team_id(h, followed), "home": h, "away_id": team_id(a, followed), "away": a,
                        "home_goals": None, "away_goals": None, "ht_home": None, "ht_away": None})
        coming += 1
    matches.sort(key=lambda m: m["utc_date"])
    c.write(path, {"source": "football-data.co.uk (résultats) et winamax.fr (matchs à venir proposés)", "competition": CODE,
                   # Si Winamax n'a rien renvoyé cette fois, on réessaie dès le passage suivant au lieu d'attendre trois heures.
                   "fetched_at": c.iso(c.NOW if offers else c.NOW - timedelta(hours=3)), "v": 2, "name": NAME, "matches": matches})
    c.write(c.DATA / "_stats" / f"{CODE}.json", {"source": "football-data.co.uk (fichier public de la saison)", "fetched_at": c.iso(c.NOW),
                                                "rows": len(stats), "matched": len(stats), "matches": stats})
    table = {}
    for m in matches:
        if m["status"] != "FINISHED":
            continue
        for tid, tname, gf, ga in ((m["home_id"], m["home"], m["home_goals"], m["away_goals"]), (m["away_id"], m["away"], m["away_goals"], m["home_goals"])):
            r = table.setdefault(tid, {"team_id": tid, "team": tname, "played": 0, "won": 0, "draw": 0, "lost": 0, "points": 0, "goals_for": 0, "goals_against": 0})
            r["played"] += 1; r["goals_for"] += gf; r["goals_against"] += ga
            r["won" if gf > ga else "draw" if gf == ga else "lost"] += 1
            r["points"] += 3 if gf > ga else 1 if gf == ga else 0
    ranked = sorted(table.values(), key=lambda r: (-r["points"], -(r["goals_for"] - r["goals_against"]), -r["goals_for"], r["team"]))
    for i, r in enumerate(ranked, 1):
        r["position"], r["goal_difference"] = i, r["goals_for"] - r["goals_against"]
    finished = len(matches) - coming
    c.write(c.DATA / "_standings" / f"{CODE}.json", {"source": "classement calculé d'après les résultats (football-data.co.uk)", "competition": CODE, "name": NAME,
                                                    "fetched_at": c.iso(c.NOW), "finished": finished, "matchday": None, "tables": [{"group": None, "table": ranked}]})
    if not (c.DATA / "_scorers" / f"{CODE}.json").exists():
        c.write(c.DATA / "_scorers" / f"{CODE}.json", {"source": "aucune source gratuite pour les buteurs de ce championnat", "competition": CODE, "scorers": []})
    print(f"{LABEL} : {finished} matchs joués, {coming} à venir, {len(ranked)} équipes ; équipes suivies : "
          + (", ".join(f"{n}={team_id(n, followed)}" for n in sorted(names) if team_id(n, followed) < OFFSET) or "aucune"))


if __name__ == "__main__":
    main()
