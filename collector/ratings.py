#!/usr/bin/env python3
"""Notes des 16 critères par joueur et par match, à partir des stats capturées.

Principe : pour chaque critère, on calcule un indicateur par 90 minutes, puis on
le situe parmi toutes les prestations connues au même poste (centile, 0 à 100).
50 = prestation médiane pour ce poste. Aucun barème inventé : la référence est
l'ensemble des matchs de la saison en cours stockés (équipe suivie, adversaires, autres matchs des mêmes compétitions).

Trois natures de valeur :
  fait        donnée publiée telle quelle (possession, note du fournisseur)
  mesure      statistique comptée, située par centile
  estimation  indicateur indirect (proxy) construit à partir de stats
Une donnée absente donne « N/A » avec sa raison. Rien n'est inventé.
"""
import bisect
import sys
from pathlib import Path

import collect as c

MIN_MINUTES = 20   # en dessous, un « par 90 minutes » ne veut rien dire
SHORT_MINUTES = 45  # en dessous, la confiance baisse d'un cran
MIN_PASSES = 10
MIN_REFERENCE = 50  # prestations de référence nécessaires au même poste
LEVELS = ["faible", "moyen", "élevé"]
POSITIONS = {"G": "gardien", "D": "défenseur", "M": "milieu", "F": "attaquant"}


def n(v):
    """Une case vide d'un joueur qui a joué vaut zéro."""
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def per90(total, s):
    return total * 90.0 / s["minutes"]


# Chaque indicateur reçoit les stats d'un joueur (s) et renvoie un nombre, ou None si non calculable.
def m_def_aggr(s):
    return per90(s["tackles"] + s["interceptions"] + s["blocks"] + s["fouls_committed"], s)


def m_off_aggr(s):
    return per90(s["shots"] + s["dribble_attempts"] + s["fouls_drawn"], s)


def m_vision(s):
    return per90(s["key_passes"] + 2 * s["assists"], s)


def m_pass_quality(s):
    return None if s["passes"] < MIN_PASSES else 100.0 * s["passes_ok"] / s["passes"]


def m_joga(s):
    if not s["dribble_attempts"]:
        return 0.0
    return per90(s["dribble_success"], s) * (0.5 + 0.5 * s["dribble_success"] / s["dribble_attempts"])


def m_envie(s):
    return per90(s["duels"] + s["interceptions"] + s["blocks"], s)


def m_shots(s):
    return per90(s["shots"], s)


def m_tackles(s):
    return per90(s["tackles"], s)


def m_off_position(s):
    return per90(s["shots_on"] + s["goals"] - 0.5 * s["offsides"], s)


def m_def_position(s):
    return per90(s["interceptions"] + s["blocks"] - s["dribbled_past"], s)


def m_keeper(s):
    # Les buts évités sont publiés pour l'équipe : on ne les attribue qu'au gardien qui a joué tout le match.
    return s["goals_prevented"] if s["minutes"] >= 85 else None


FIELD, ALL, KEEPER = "DMF", "GDMF", "G"
NA = "donnée indisponible dans les sources gratuites"
CRITERIA = [
    # id, nom, fonction, nature, confiance de base, postes concernés, définition
    (1, "Agressivité défensive", m_def_aggr, "estimation", "moyen", FIELD,
     "tacles + interceptions + tirs contrés + fautes commises, par 90 min"),
    (2, "Agressivité offensive", m_off_aggr, "estimation", "moyen", FIELD,
     "tirs + dribbles tentés + fautes subies, par 90 min"),
    (3, "Vision de jeu", m_vision, "estimation", "moyen", FIELD,
     "passes clés + 2 × passes décisives, par 90 min"),
    (4, "Qualité des passes", m_pass_quality, "mesure", "élevé", ALL,
     f"pourcentage de passes réussies (au moins {MIN_PASSES} passes)"),
    (5, "Joga bonito", m_joga, "estimation", "moyen", FIELD,
     "dribbles réussis par 90 min, pondérés par le taux de réussite"),
    (6, "Envie montrée", m_envie, "estimation", "faible", FIELD,
     "duels disputés + interceptions + tirs contrés, par 90 min (volume d'engagement)"),
    (7, "Ouvertures de jeu", None, None, None, FIELD,
     "demande les passes longues et progressives : " + NA),
    (8, "Tentatives de frappe", m_shots, "mesure", "élevé", FIELD, "tirs par 90 min"),
    (9, "Tacles", m_tackles, "mesure", "élevé", FIELD, "tacles par 90 min"),
    (10, "Placement offensif", m_off_position, "estimation", "faible", FIELD,
     "tirs cadrés + buts − 0,5 × hors-jeu, par 90 min (sans données de position)"),
    (11, "Placement défensif", m_def_position, "estimation", "faible", FIELD,
     "interceptions + tirs contrés − dribbles subis, par 90 min (sans données de position)"),
    (12, "Placement du gardien", m_keeper, "estimation", "faible", KEEPER,
     "buts évités selon le fournisseur (tirs subis comparés aux buts encaissés), match entier uniquement"),
    (13, "Envie du gardien", None, None, None, KEEPER,
     "demande les sorties et relances du gardien : " + NA),
    (14, "Motivation de l'entraîneur", None, None, None, ALL,
     "évaluée à partir des déclarations (étape 3), pas des stats de match"),
    (15, "Motivation de l'adjoint", None, None, None, ALL,
     "évaluée à partir des déclarations (étape 3), pas des stats de match"),
    (16, "Possession de l'équipe", None, "fait", "élevé", ALL,
     "possession de balle de l'équipe sur le match, en %"),
]

# Poids de chaque critère dans la note globale, selon le poste.
# La possession (16) est une donnée d'équipe : affichée, mais hors note individuelle.
WEIGHTS = {
    "G": {12: 3, 4: 1},
    "D": {1: 3, 9: 3, 11: 3, 4: 2, 6: 1.5, 2: 0.5, 3: 0.5, 5: 0.5, 8: 0.25, 10: 0.25},
    "M": {3: 3, 4: 3, 1: 1.5, 2: 1.5, 5: 1.5, 6: 1.5, 9: 1.5, 11: 1.5, 8: 1, 10: 1},
    "F": {2: 3, 8: 3, 10: 3, 3: 2, 5: 2, 6: 1.5, 4: 1, 1: 0.5, 9: 0.5, 11: 0.25},
}


def team_stat(match, team_id, name):
    for t in match.get("statistics", []):
        if t["team"]["id"] == team_id:
            for s in t["statistics"]:
                if s["type"] == name and s["value"] is not None:
                    try:
                        return float(str(s["value"]).rstrip("%"))
                    except ValueError:
                        return None
    return None


def performances(match):
    """Une ligne par joueur ayant joué, avec ses stats mises à plat."""
    for t in match.get("players", []):
        tid = t["team"]["id"]
        prevented = team_stat(match, tid, "goals_prevented")
        for p in t["players"]:
            st = p["statistics"][0]
            g = st["games"]
            minutes = n(g.get("minutes"))
            if g.get("position") not in POSITIONS or minutes <= 0:
                continue
            rating = g.get("rating")
            yield {
                "team_id": tid, "id": p["player"]["id"], "name": p["player"]["name"],
                "position": g["position"], "minutes": minutes,
                "provider_rating": float(rating) if rating else None,
                "shots": n(st["shots"]["total"]), "shots_on": n(st["shots"]["on"]),
                "goals": n(st["goals"]["total"]), "assists": n(st["goals"]["assists"]),
                "saves": n(st["goals"]["saves"]), "conceded": n(st["goals"]["conceded"]),
                "passes": n(st["passes"]["total"]), "passes_ok": n(st["passes"]["accuracy"]),
                "key_passes": n(st["passes"]["key"]),
                "tackles": n(st["tackles"]["total"]), "blocks": n(st["tackles"]["blocks"]),
                "interceptions": n(st["tackles"]["interceptions"]),
                "duels": n(st["duels"]["total"]),
                "dribble_attempts": n(st["dribbles"]["attempts"]),
                "dribble_success": n(st["dribbles"]["success"]),
                "dribbled_past": n(st["dribbles"]["past"]),
                "fouls_drawn": n(st["fouls"]["drawn"]), "fouls_committed": n(st["fouls"]["committed"]),
                "offsides": n(st.get("offsides")), "goals_prevented": prevented,
                "yellow": n(st["cards"]["yellow"]), "red": n(st["cards"]["red"]),
            }


def indicator(crit, s):
    cid, _, fn, _, _, positions, _ = crit
    if fn is None or s["position"] not in positions or s["minutes"] < MIN_MINUTES:
        return None
    return fn(s)


def lower(level, steps):
    return LEVELS[max(0, LEVELS.index(level) - steps)]


def rate(s, possession, reference):
    out = {}
    for crit in CRITERIA:
        cid, _, fn, kind, base, positions, definition = crit
        key = str(cid)
        if s["position"] not in positions:
            out[key] = {"value": None, "reason": "sans objet pour ce poste"}
        elif cid == 16:
            out[key] = ({"value": possession, "kind": "fait", "confidence": "élevé"}
                        if possession is not None else {"value": None, "reason": "possession non publiée"})
        elif fn is None:
            out[key] = {"value": None, "reason": definition}
        elif s["minutes"] < MIN_MINUTES:
            out[key] = {"value": None, "reason": f"moins de {MIN_MINUTES} minutes jouées"}
        else:
            raw = fn(s)
            ref = reference.get((cid, s["position"]), [])
            if raw is None:
                out[key] = {"value": None, "reason": "pas assez d'actions pour mesurer"}
            elif not ref:
                out[key] = {"value": None, "reason": "aucune prestation de référence à ce poste"}
            else:
                lo, hi = bisect.bisect_left(ref, raw), bisect.bisect_right(ref, raw)
                conf = lower(base, (s["minutes"] < SHORT_MINUTES) + (len(ref) < MIN_REFERENCE))
                out[key] = {"value": round(100.0 * (lo + hi) / 2 / len(ref)), "raw": round(raw, 2),
                            "kind": kind, "confidence": conf}
    weights = WEIGHTS[s["position"]]
    got = {k: w for k, w in weights.items() if out[str(k)]["value"] is not None}
    coverage = sum(got.values()) / sum(weights.values())
    if coverage < 0.5:
        overall = {"value": None, "reason": "trop de critères non mesurables sur ce match"}
    else:
        value = sum(out[str(k)]["value"] * w for k, w in got.items()) / sum(got.values())
        # La note globale mélange mesures et estimations : jamais au-dessus de « moyen ».
        conf = "moyen" if coverage >= 0.8 and s["minutes"] >= SHORT_MINUTES else "faible"
        overall = {"value": round(value), "kind": "estimation", "confidence": conf}
    return out, overall


def load_matches(team_dir):
    """Matchs de la SAISON EN COURS uniquement : ceux de l'équipe, plus les autres matchs des mêmes
    compétitions (dossier _reference), qui servent de base de comparaison par poste."""
    season = c.NOW.year if c.NOW.month >= 7 else c.NOW.year - 1
    files = sorted((team_dir / "match_stats").glob("*.json")) + sorted((c.DATA / "_reference").glob("*.json"))
    seen, matches = set(), []
    for m in (c.read(f, None) for f in files):
        if m and m.get("players") and m["league"].get("season") == season and m["fixture"]["id"] not in seen:
            seen.add(m["fixture"]["id"])
            matches.append(m)
    return sorted(matches, key=lambda m: m["fixture"]["date"])


_pool = {}


def team_desire(af_team_id, last=5, min_players=8):
    """Envie montrée sur le terrain (critère 6) pour N'IMPORTE quelle équipe dont des matchs de la saison
    sont en base : équipes suivies, adversaires déjà rencontrés, autres clubs des mêmes compétitions."""
    if not af_team_id:
        return None
    if not _pool:
        season = c.NOW.year if c.NOW.month >= 7 else c.NOW.year - 1
        files = sorted(c.DATA.glob("*/match_stats/*.json")) + sorted((c.DATA / "_reference").glob("*.json"))
        seen, matches = set(), []
        for m in (c.read(f, None) for f in files):
            if m and m.get("players") and m["league"].get("season") == season and m["fixture"]["id"] not in seen:
                seen.add(m["fixture"]["id"])
                matches.append(m)
        matches.sort(key=lambda m: m["fixture"]["date"])
        crit = next(x for x in CRITERIA if x[0] == 6)
        ref = {}
        for m in matches:
            for s_ in performances(m):
                v = indicator(crit, s_)
                if v is not None:
                    ref.setdefault(s_["position"], []).append(v)
        for r in ref.values():
            r.sort()
        _pool.update({"matches": matches, "ref": ref, "crit": crit})
    values = []
    mine = [m for m in _pool["matches"] if af_team_id in (m["teams"]["home"]["id"], m["teams"]["away"]["id"])][-last:]
    for m in mine:
        for s_ in performances(m):
            if s_["team_id"] != af_team_id:
                continue
            v, ref = indicator(_pool["crit"], s_), _pool["ref"].get(s_["position"], [])
            if v is not None and ref:
                lo, hi = bisect.bisect_left(ref, v), bisect.bisect_right(ref, v)
                values.append(100.0 * (lo + hi) / 2 / len(ref))
    return sum(values) / len(values) if len(values) >= min_players else None


def average(values):
    values = [v for v in values if v is not None]
    return round(sum(values) / len(values)) if values else None


def build(team, team_dir):
    matches = load_matches(team_dir)
    # Référence : toutes les prestations d'au moins MIN_MINUTES, les deux équipes confondues.
    reference = {}
    for m in matches:
        for s in performances(m):
            for crit in CRITERIA:
                v = indicator(crit, s)
                if v is not None:
                    reference.setdefault((crit[0], s["position"]), []).append(v)
    for ref in reference.values():
        ref.sort()

    out_matches, by_player = [], {}
    for m in matches:
        tid = team["af_id"]
        if tid not in (m["teams"]["home"]["id"], m["teams"]["away"]["id"]):
            continue  # match de référence : il nourrit la comparaison, pas la fiche de l'équipe
        home = m["teams"]["home"]["id"] == tid
        possession = team_stat(m, tid, "Ball Possession")
        season = m["league"]["season"]
        players = []
        for s in performances(m):
            if s["team_id"] != tid:
                continue
            criteria, overall = rate(s, possession, reference)
            row = {"id": s["id"], "name": s["name"], "position": s["position"],
                   "minutes": int(s["minutes"]), "provider_rating": s["provider_rating"],
                   "goals": int(s["goals"]), "assists": int(s["assists"]),
                   "yellow": int(s["yellow"]), "red": int(s["red"]),
                   "criteria": criteria, "overall": overall}
            players.append(row)
            by_player.setdefault((season, s["id"]), []).append(row)
        out_matches.append({
            "fixture_id": m["fixture"]["id"], "date": m["fixture"]["date"], "season": season,
            "league": m["league"]["name"], "round": m["league"].get("round"), "home": home,
            "opponent": m["teams"]["away" if home else "home"]["name"],
            "goals_for": m["goals"]["home" if home else "away"],
            "goals_against": m["goals"]["away" if home else "home"],
            "possession": possession, "expected_goals": team_stat(m, tid, "expected_goals"),
            "players": players,
        })

    seasons = {}
    for (season, pid), rows in by_player.items():
        last = rows[-5:]  # forme récente : les 5 derniers matchs joués
        positions = [r["position"] for r in rows]
        seasons.setdefault(str(season), []).append({
            "id": pid, "name": rows[-1]["name"],
            "position": max(set(positions), key=positions.count),
            "matches": len(rows), "minutes": sum(r["minutes"] for r in rows),
            "goals": sum(r["goals"] for r in rows), "assists": sum(r["assists"] for r in rows),
            "form_matches": len(last),
            "form_overall": average(r["overall"]["value"] for r in last),
            "form_provider_rating": (lambda v: round(sum(v) / len(v), 2) if v else None)(
                [r["provider_rating"] for r in last if r["provider_rating"] is not None]),
            "form_criteria": {str(cr[0]): average(r["criteria"][str(cr[0])]["value"] for r in last)
                              for cr in CRITERIA},
            "season_overall": average(r["overall"]["value"] for r in rows),
        })
    for rows in seasons.values():
        rows.sort(key=lambda p: -p["minutes"])

    return {
        "source": "api-football.com (stats de match) ; calcul maison",
        "method": {
            "scale": "0 à 100 : centile parmi les prestations au même poste ; 50 = médiane. "
                     "Critère 16 : possession en %.",
            "min_minutes": MIN_MINUTES,
            "criteria": [{"id": cid, "name": name, "kind": kind, "confidence": base,
                          "positions": [POSITIONS[p] for p in positions], "definition": definition}
                         for cid, name, _, kind, base, positions, definition in CRITERIA],
            "weights": {POSITIONS[p]: {str(k): w for k, w in w_.items()} for p, w_ in WEIGHTS.items()},
            "reference_size": {POSITIONS[p]: len(reference.get((4, p), [])) for p in POSITIONS},
        },
        "matches": out_matches,
        "players_by_season": seasons,
    }


def main():
    teams = c.read(c.TEAMS_FILE, None)
    if not teams:
        sys.exit(f"Liste d'équipes introuvable ou vide : {c.TEAMS_FILE}")
    for team in teams:
        if not team.get("af_id"):
            continue
        result = build(team, c.DATA / team["slug"])
        c.write(c.DATA / team["slug"] / "ratings.json", result)
        print(team["slug"], len(result["matches"]), "matchs notés,",
              "référence :", result["method"]["reference_size"])


if __name__ == "__main__":
    main()
