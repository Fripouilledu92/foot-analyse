#!/usr/bin/env python3
"""Statistiques de chaque match de la saison : buts attendus (xG), tirs, tirs cadrés, arbitre, cotes de fermeture.

Source : football-data.co.uk, qui publie gratuitement un fichier par championnat et par saison, fait pour être
téléchargé (son fichier de règles autorise les robots). Lu avec Obscura en mode normal, au plus deux fois par jour.

Les buts attendus (xG) mesurent la qualité des occasions : une équipe qui se crée beaucoup de belles occasions
sans marquer a un xG élevé. C'est plus stable que les buts, qui contiennent beaucoup de chance.

Chaque ligne du fichier est rattachée au match correspondant de notre calendrier (même championnat, même jour,
même score, noms ressemblants). Ce qui ne se rattache pas est simplement ignoré.
"""
import csv
import io
import os
from datetime import datetime, timedelta

import collect as c
import feeds
import odds as names

LEAGUES = {"PL": "E0", "ELC": "E1", "PD": "SP1", "BL1": "D1", "SA": "I1", "FL1": "F1", "DED": "N1", "PPL": "P1", "SPL": "SC0"}
REFRESH = timedelta(hours=12)
OUT = c.DATA / "_stats"


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def season_code():
    y = c.NOW.year if c.NOW.month >= 7 else c.NOW.year - 1
    return f"{y % 100:02d}{(y + 1) % 100:02d}"


def load(code):
    """Statistiques rattachées, par identifiant de match. {} si rien."""
    return (c.read(OUT / f"{code}.json", {}) or {}).get("matches", {})


def collect_league(code, file_code):
    path = OUT / f"{code}.json"
    old = c.read(path, None)
    if old and c.parse(old["fetched_at"]) > c.NOW - REFRESH:
        return None
    text, err = feeds.run([f"https://www.football-data.co.uk/mmz4281/{season_code()}/{file_code}.csv", "--dump", "original", "--timeout", "25"], 50)
    if text is None:
        return f"{code} non lu ({err})"
    rows = list(csv.DictReader(io.StringIO(text.lstrip("\\ufeff"))))
    comp = c.read(c.DATA / "_matches" / f"{code}.json", {"matches": []})
    done = [m for m in comp["matches"] if m["status"] == "FINISHED" and m["home_goals"] is not None]
    out, used = {}, set()
    for r in rows:
        try:
            day = datetime.strptime(r["Date"], "%d/%m/%Y").date()
            hg, ag = int(r["FTHG"]), int(r["FTAG"])
        except (KeyError, ValueError, TypeError):
            continue
        best = None
        for m in done:
            if m["id"] in used or m["home_goals"] != hg or m["away_goals"] != ag:
                continue
            if abs((datetime.fromisoformat(m["utc_date"][:10]).date() - day).days) > 1:
                continue
            a, b = names.likeness([m["home"]], r.get("HomeTeam", "")), names.likeness([m["away"]], r.get("AwayTeam", ""))
            if (min(a, b) >= 0.3 or max(a, b) >= 0.75) and (best is None or a + b > best[0]):
                best = (a + b, m)
        if not best:
            continue
        m = best[1]
        used.add(m["id"])
        o = [num(r.get("AvgCH") or r.get("AvgH")), num(r.get("AvgCD") or r.get("AvgD")), num(r.get("AvgCA") or r.get("AvgA"))]
        out[str(m["id"])] = {"xg": [num(r.get("HxG")), num(r.get("AxG"))], "shots": [num(r.get("HS")), num(r.get("AS"))],
                             "on_target": [num(r.get("HST")), num(r.get("AST"))], "referee": r.get("Referee") or None,
                             "odds": o if all(x and x > 1 for x in o) else None}
    c.write(path, {"source": "football-data.co.uk (fichier public de la saison)", "fetched_at": c.iso(c.NOW),
                   "rows": len(rows), "matched": len(out), "finished": len(done), "matches": out})
    return f"{code} : {len(out)} matchs rattachés sur {len(rows)} lignes ({len(done)} matchs terminés chez nous)"


def main():
    if not os.path.exists(feeds.OBSCURA):
        print("statistiques de match : navigateur Obscura absent, étape ignorée")
        return
    for code, file_code in LEAGUES.items():
        msg = collect_league(code, file_code)
        if msg:
            print("statistiques de match —", msg)


if __name__ == "__main__":
    main()
