#!/usr/bin/env python3
"""Compositions officielles et alertes de dernière minute.

Une composition officielle est un FAIT (publiée environ une heure avant le match).
On la compare aux joueurs décisifs de l'équipe (buts et passes décisives) et, quand
la saison est assez notée, aux titulaires habituels. Si des cadres manquent, on
produit une alerte et on corrige l'estimation de buts du modèle.

La correction est volontairement simple et prudente : on retire à l'équipe la moitié
de la part de ses buts marquée par les absents, avec un plancher. C'est une
estimation, affichée avec le pronostic d'avant correction.
"""
from datetime import timedelta

import collect as c
import news

BREAKING_WINDOW = timedelta(hours=24)
BREAKING_CATEGORIES = ("blessure", "suspension", "discipline", "vie_du_groupe")
MIN_FACTOR = 0.6


def surname(name):
    parts = news.normalize(name).split()
    return parts[-1] if parts else ""


def key_players(scorers, limit=5):
    """Joueurs décisifs : les plus gros totaux buts + passes décisives, toutes compétitions couvertes."""
    agg = {}
    for s in scorers or []:
        p = agg.setdefault(s["player"], {"name": s["player"], "goals": 0, "assists": 0})
        p["goals"] += s.get("goals") or 0
        p["assists"] += s.get("assists") or 0
    ranked = sorted(agg.values(), key=lambda p: -(p["goals"] + p["assists"]))
    return [p for p in ranked if p["goals"] + p["assists"] >= 2][:limit]


def load(tdir, m):
    """Composition officielle capturée pour ce match, si elle existe."""
    fixtures = c.read(tdir / "af_fixtures.json", {})
    if m["key"].startswith("af-"):
        fid = m["key"][3:]
    else:
        fid = next((k for k, fx in fixtures.items() if fx["utc_date"][:10] == m["kickoff"][:10]), None)
    return c.read(tdir / "lineups" / f"{fid}.json", None) if fid else None


def check(lineup, af_team_id, is_team, scorers, team_goals, usual=None):
    """Analyse la composition d'une des deux équipes. usual : identifiants des titulaires habituels."""
    side = next((lu for lu in lineup.get("lineups", [])
                 if (lu["team"]["id"] == af_team_id) == is_team and lu.get("startXI")), None)
    if not side:
        return None
    xi = [p["player"] for p in side["startXI"]]
    bench = [p["player"] for p in side.get("substitutes", [])]
    xi_names, bench_names = {surname(p["name"]) for p in xi}, {surname(p["name"]) for p in bench}
    keys = []
    for k in key_players(scorers):
        s = surname(k["name"])
        keys.append({**k, "status": "titulaire" if s in xi_names else "remplaçant" if s in bench_names else "absent du groupe"})
    missing = [k for k in keys if k["status"] != "titulaire"]
    share = sum(k["goals"] for k in missing) / team_goals if team_goals else 0
    usual_in = None if not usual else sum(1 for p in xi if p["id"] in usual)
    level = None
    if keys and (keys[0]["status"] != "titulaire" or len(missing) >= 2) or (usual_in is not None and usual_in <= 5):
        level = "fort"
    elif missing or (usual_in is not None and usual_in <= 7):
        level = "moyen"
    name = side["team"]["name"]
    bits = []
    if missing:
        bits.append("pas titulaire" + ("s" if len(missing) > 1 else "") + " : "
                    + ", ".join(f"{k['name']} ({k['goals']} buts, {k['assists']} passes, {k['status']})" for k in missing))
    if usual_in is not None:
        bits.append(f"{usual_in} titulaires habituels sur 11")
    return {
        "team": name, "captured_at": lineup.get("captured_at"), "formation": side.get("formation"),
        "coach": (side.get("coach") or {}).get("name"), "starters": [p["name"] for p in xi],
        "key_players": keys, "missing_key": [k["name"] for k in missing],
        "usual_starters_in_xi": usual_in, "level": level,
        "goal_share_missing_pct": round(100 * share, 1),
        "factor": round(max(MIN_FACTOR, 1 - 0.5 * share), 3),
        "summary_fr": (f"{name} : " + " ; ".join(bits)) if bits else f"{name} : tous les joueurs décisifs sont titulaires",
        "source": "api-football.com (composition officielle)",
    }


def usual_starters(players, min_matches=3):
    """Les 11 joueurs les plus utilisés de la saison en cours, dès qu'assez de matchs sont notés."""
    rated = [p for p in players or [] if p.get("matches", 0) >= min_matches]
    if len(rated) < 11:
        return None
    return {p["id"] for p in sorted(rated, key=lambda p: -p["minutes"])[:11]}


def breaking(team_events, opp_events, team_lu, opp_lu, team_name, opp_name):
    """Alertes de dernière minute, les plus graves et les plus sûres d'abord."""
    limit = c.iso(c.NOW - BREAKING_WINDOW)
    out = []
    for lu in (team_lu, opp_lu):
        if lu and lu["level"]:
            out.append({"level": lu["level"], "kind": "composition", "team": lu["team"], "confirmed": True,
                        "title": "Composition officielle remaniée" if lu["level"] == "fort" else "Cadre absent du onze de départ",
                        "detail": lu["summary_fr"], "time": lu["captured_at"],
                        "effect": "L'estimation de buts de cette équipe a été corrigée." if lu["factor"] < 1 else
                                  "Aucune correction chiffrée : les absents n'ont pas marqué.",
                        "sources": [{"media": "API-Football", "reliability": "officiel", "link": None}]})
    for events, name in ((team_events, team_name), (opp_events, opp_name)):
        for e in events or []:
            if e["impact"] != "fort" or e["category"] not in BREAKING_CATEGORIES or e["first_date"] < limit:
                continue
            out.append({"level": "fort", "kind": "presse", "team": name, "confirmed": e["confirmed"],
                        "title": {"blessure": "Blessure, forfait ou retour", "suspension": "Suspension",
                                  "discipline": "Problème de discipline", "vie_du_groupe": "Problème interne"}[e["category"]],
                        "detail": e["summary_fr"], "time": e["first_date"], "key": e["key"],
                        "effect": "Information prise en compte dans l'analyse." if e["confirmed"] else
                                  "Non confirmée : affichée pour information, elle ne modifie ni l'analyse ni les probabilités.",
                        "sources": [{k: s.get(k) for k in ("media", "reliability", "link")} for s in e["sources"][:3]]})
    out.sort(key=lambda b: (not b["confirmed"], b["level"] != "fort", b["time"] or ""), reverse=False)
    return out
