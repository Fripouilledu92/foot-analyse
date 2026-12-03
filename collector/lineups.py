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


# ---------- absents officiels (blessés, suspendus) et charge de minutes ----------

def pkey(name):
    """Clé de rapprochement entre les deux fournisseurs : nom de famille + initiale du prénom."""
    parts = news.normalize(name).split()
    return (parts[-1] + "|" + parts[0][0]) if parts else ""


def absences(tdir, m, team_af_id, scorers, opp_scorers, team_goals, opp_goals):
    """Absents annoncés par le fournisseur pour ce match, des deux côtés, avec leur poids offensif.

    Renvoie None si la liste n'est pas encore publiée (elle l'est la veille et le jour du match)."""
    fixtures = c.read(tdir / "af_fixtures.json", {})
    fid = m["key"][3:] if m["key"].startswith("af-") else next(
        (k for k, fx in fixtures.items() if fx["utc_date"][:10] == m["kickoff"][:10]), None)
    data = c.read(c.DATA / "_injuries" / f"{m['kickoff'][:10]}.json", None)
    if not fid or not data:
        return None
    items = [x for x in data["items"] if str(x["fixture"]) == str(fid)]

    def side(mine, scorers_, goals):
        weight = {pkey(s["player"]): s for s in (scorers_ or [])}
        agg = {}
        for s in scorers_ or []:
            a = agg.setdefault(pkey(s["player"]), {"goals": 0, "assists": 0})
            a["goals"] += s.get("goals") or 0
            a["assists"] += s.get("assists") or 0
        rows, penalty, share = [], 0.0, 0.0
        for x in items:
            if (x["team_id"] == team_af_id) != mine:
                continue
            g = agg.get(pkey(x["player"]), {"goals": 0, "assists": 0})
            out = x["type"] == "Missing Fixture"
            part = (g["goals"] / goals) if goals else 0
            # Un absent coûte 5 points, plus jusqu'à 40 selon la part des buts de l'équipe qu'il a marquée. Incertain : moitié.
            cost = (5 + 40 * part + 2 * min(g["assists"], 5)) * (1 if out else 0.5)
            penalty += cost
            if out:
                share += part
            rows.append({"player": x["player"], "status": "absent" if out else "incertain", "reason": x["reason"],
                         "goals": g["goals"], "assists": g["assists"], "key": g["goals"] + g["assists"] >= 3})
        rows.sort(key=lambda r: (r["status"] != "absent", -(r["goals"] + r["assists"])))
        return {"list": rows, "absent": sum(r["status"] == "absent" for r in rows),
                "doubtful": sum(r["status"] == "incertain" for r in rows),
                "availability": round(max(0, 100 - penalty)), "goal_share_missing_pct": round(100 * share, 1),
                "factor": round(max(MIN_FACTOR, 1 - 0.5 * share), 3)}
    return {"source": "api-football.com (liste officielle des absents)", "fetched_at": data["fetched_at"],
            "team": side(True, scorers, team_goals), "opponent": side(False, opp_scorers, opp_goals)}


def minutes_load(tdir, days=10):
    """Charge réelle : minutes jouées sur les derniers jours par les 11 joueurs les plus utilisés de la saison.

    Calculée sur les matchs de la saison capturés ; None tant qu'il y en a moins de deux."""
    season = c.NOW.year if c.NOW.month >= 7 else c.NOW.year - 1
    matches = [m for m in c.read(tdir / "ratings.json", {}).get("matches", []) if m["season"] == season]
    if len(matches) < 2:
        return None
    total, recent = {}, {}
    limit = c.iso(c.NOW - timedelta(days=days))
    for m in matches:
        for p in m["players"]:
            total[p["id"]] = total.get(p["id"], 0) + p["minutes"]
            if c.iso(c.parse(m["date"])) >= limit:
                recent[p["id"]] = recent.get(p["id"], 0) + p["minutes"]
    core = sorted(total, key=lambda k: -total[k])[:11]
    avg = sum(recent.get(k, 0) for k in core) / len(core)
    return {"value": round(max(20, min(100, 100 - (avg - 90) / 3))) if avg > 90 else 100, "minutes": round(avg), "days": days}
