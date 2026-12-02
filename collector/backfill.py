#!/usr/bin/env python3
"""Récupère une saison passée d'une équipe (stats de match détaillées).

À lancer une seule fois par équipe : python collector/backfill.py como 2024
L'offre gratuite d'API-Football n'ouvre que les saisons 2022 à 2024.
Coût : 1 requête + 1 par match officiel (environ 40). Les matchs déjà
récupérés ne sont pas redemandés, donc on peut relancer sans risque.
"""
import sys

import collect as c


def main():
    if len(sys.argv) != 3:
        sys.exit("Usage : python collector/backfill.py <équipe> <saison>")
    slug, season = sys.argv[1], int(sys.argv[2])
    team = next((t for t in c.read(c.TEAMS_FILE, []) if t["slug"] == slug), None)
    if not team or not team.get("af_id"):
        sys.exit(f"Équipe inconnue ou sans identifiant API-Football : {slug}")
    out = c.DATA / slug / "history" / str(season)
    fixtures = c.af_get("/fixtures", team=team["af_id"], season=season)
    todo = [f for f in fixtures
            if f["fixture"]["status"]["short"] in c.FINISHED
            and "Friendl" not in f["league"]["name"]
            and not (out / f"{f['fixture']['id']}.json").exists()]
    print(f"{len(fixtures)} matchs dans la saison, {len(todo)} à récupérer")
    for f in todo:
        fid = f["fixture"]["id"]
        try:
            resp = c.af_get("/fixtures", id=fid)
        except RuntimeError as e:
            sys.exit(f"Arrêt au match {fid} : {e}")
        if not resp:
            continue
        f = resp[0]
        c.write(out / f"{fid}.json", {
            "source": "api-football.com", "captured_at": c.iso(c.NOW),
            "has_player_stats": bool(f.get("players")),
            "fixture": f["fixture"], "league": f["league"], "teams": f["teams"],
            "goals": f["goals"], "score": f["score"],
            "events": f.get("events", []), "lineups": f.get("lineups", []),
            "statistics": f.get("statistics", []), "players": f.get("players", []),
        })
        print("ok", fid, f["teams"]["home"]["name"], "-", f["teams"]["away"]["name"])


if __name__ == "__main__":
    main()
