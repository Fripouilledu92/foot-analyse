#!/usr/bin/env python3
"""Simulation de la fin de saison, pour mesurer le VRAI enjeu d'un match.

Principe : on rejoue des milliers de fois tous les matchs restants d'une compétition
(buts tirés au sort selon la force de chaque équipe, même modèle que les pronostics).
On obtient pour chaque équipe la probabilité d'atteindre chaque objectif : titre,
Ligue des champions, Europe, maintien.

L'enjeu d'un match pour une équipe est alors l'écart entre cette probabilité quand
elle gagne ce match et quand elle le perd. Une équipe qui a déjà 97 % de chances
d'être championne, qu'elle gagne ou non, a un enjeu faible : c'est le but recherché.

Le calcul est refait seulement quand un match de la compétition se termine.
Tout ceci est une estimation, pas un fait.
"""
import bisect
import math
import random

import collect as c

RUNS = 2500
SHRINK = 5
# Objectifs par type de compétition : (clé, libellé, condition sur le rang, poids de l'objectif)
LEAGUE = [("title", "Titre", lambda r, n: r == 1, 1.0),
          ("top4", "Ligue des champions (4 premiers)", lambda r, n: r <= 4, 0.9),
          ("top6", "Europe (6 premiers)", lambda r, n: r <= 6, 0.7),
          ("safe", "Maintien", lambda r, n: r <= n - 3, 1.0)]
EUROPE = [("top8", "Qualification directe (8 premiers)", lambda r, n: r <= 8, 1.0),
          ("top24", "Barrages (24 premiers)", lambda r, n: r <= 24, 1.0)]
KNOCKOUT = {"FINAL": 100, "SEMI_FINALS": 90, "QUARTER_FINALS": 78, "LAST_16": 65, "PLAYOFFS": 70,
            "LAST_32": 50, "LAST_64": 40}


def cdf(lmbda):
    out, acc = [], 0.0
    for k in range(9):
        acc += math.exp(-lmbda) * lmbda ** k / math.factorial(k)
        out.append(acc)
    return out


def simulate(code, comp):
    """Renvoie, par équipe : probabilité de chaque objectif, et la même probabilité selon l'issue de
    chacun de ses matchs restants (victoire, nul, défaite)."""
    done = [m for m in comp["matches"] if m["status"] == "FINISHED" and m["home_goals"] is not None]
    todo = [m for m in comp["matches"] if m["status"] != "FINISHED" and m["status"] not in ("CANCELLED",)
            and (m.get("stage") in (None, "REGULAR_SEASON", "LEAGUE_STAGE"))]
    league_done = [m for m in done if m.get("stage") in (None, "REGULAR_SEASON", "LEAGUE_STAGE")]
    if len(league_done) < 20 or not todo:
        return None
    avg_h = sum(m["home_goals"] for m in league_done) / len(league_done)
    avg_a = sum(m["away_goals"] for m in league_done) / len(league_done)
    avg = (avg_h + avg_a) / 2
    gf, ga, n, pts, gd = {}, {}, {}, {}, {}
    names = {}
    for m in league_done:
        for side, opp, f, a in (("home", "away", m["home_goals"], m["away_goals"]), ("away", "home", m["away_goals"], m["home_goals"])):
            t = m[side + "_id"]
            names[t] = m[side]
            gf[t] = gf.get(t, 0) + f
            ga[t] = ga.get(t, 0) + a
            n[t] = n.get(t, 0) + 1
            pts[t] = pts.get(t, 0) + (3 if f > a else 1 if f == a else 0)
            gd[t] = gd.get(t, 0) + f - a
    for m in todo:
        for side in ("home", "away"):
            names.setdefault(m[side + "_id"], m[side])
    teams = list(names)
    att = {t: (gf.get(t, 0) + SHRINK * avg) / (n.get(t, 0) + SHRINK) / avg for t in teams}
    dfn = {t: (ga.get(t, 0) + SHRINK * avg) / (n.get(t, 0) + SHRINK) / avg for t in teams}
    fixtures = [(m["id"], m["home_id"], m["away_id"], cdf(avg_h * att[m["home_id"]] * dfn[m["away_id"]]),
                 cdf(avg_a * att[m["away_id"]] * dfn[m["home_id"]])) for m in todo]
    goals = [EUROPE if len(teams) > 24 else LEAGUE][0]
    size = len(teams)
    total = {t: {g[0]: 0 for g in goals} for t in teams}
    cond = {}  # (équipe, match) -> issue -> [nombre de simulations, {objectif: réussites}]
    rng = random.Random(f"{code}-{len(done)}")  # même résultat tant qu'aucun match ne se termine
    for _ in range(RUNS):
        p, d, outcome = dict(pts), dict(gd), {}
        for fid, h, a, ch, ca in fixtures:
            x, y = bisect.bisect_left(ch, rng.random()), bisect.bisect_left(ca, rng.random())
            if x > y:
                p[h] = p.get(h, 0) + 3
            elif x < y:
                p[a] = p.get(a, 0) + 3
            else:
                p[h] = p.get(h, 0) + 1
                p[a] = p.get(a, 0) + 1
            d[h] = d.get(h, 0) + x - y
            d[a] = d.get(a, 0) + y - x
            outcome[(h, fid)] = "W" if x > y else "D" if x == y else "L"
            outcome[(a, fid)] = "W" if y > x else "D" if x == y else "L"
        order = sorted(teams, key=lambda t: (-p.get(t, 0), -d.get(t, 0), rng.random()))
        rank = {t: i + 1 for i, t in enumerate(order)}
        hit = {t: [g[0] for g in goals if g[2](rank[t], size)] for t in teams}
        for t in teams:
            for g in hit[t]:
                total[t][g] += 1
        for (t, fid), o in outcome.items():
            slot = cond.setdefault(f"{t}:{fid}", {}).setdefault(o, [0, {}])
            slot[0] += 1
            for g in hit[t]:
                slot[1][g] = slot[1].get(g, 0) + 1
    return {"competition": code, "runs": RUNS, "finished": len(done),
            "goals": [{"key": g[0], "label": g[1], "weight": g[3]} for g in goals],
            "teams": {str(t): {"name": names[t], **{g: round(100 * v / RUNS, 1) for g, v in total[t].items()}} for t in teams},
            "conditional": cond}


def load(code, comp):
    """Simulation en cache : recalculée seulement quand le nombre de matchs terminés change."""
    path = c.DATA / "_sim" / f"{code}.json"
    old = c.read(path, None)
    finished = sum(m["status"] == "FINISHED" for m in comp["matches"])
    if old and old.get("finished") == finished and old.get("version") == 1:
        return old
    sim = simulate(code, comp)
    if sim is None:
        return None
    sim["version"] = 1
    c.write(path, sim)
    return sim


def outlook(sim, team_id):
    """Probabilités de fin de saison d'une équipe, objectif par objectif."""
    if not sim or str(team_id) not in sim["teams"]:
        return None
    row = sim["teams"][str(team_id)]
    return [{"key": g["key"], "label": g["label"], "probability": row[g["key"]]} for g in sim["goals"]]


def stake(sim, team_id, match_id, stage=None):
    """Enjeu d'un match pour une équipe, de 0 à 100, avec son explication."""
    if stage in KNOCKOUT:
        return KNOCKOUT[stage], f"match à élimination directe ({stage.replace('_', ' ').lower()}) : une défaite met fin au parcours", None
    slot = (sim or {}).get("conditional", {}).get(f"{team_id}:{match_id}")
    if not slot or "W" not in slot or "L" not in slot or min(slot["W"][0], slot["L"][0]) < 60:
        return None, None, None
    best, detail = None, []
    for g in sim["goals"]:
        w = 100 * slot["W"][1].get(g["key"], 0) / slot["W"][0]
        lo = 100 * slot["L"][1].get(g["key"], 0) / slot["L"][0]
        swing = (w - lo) * g["weight"]
        detail.append({"label": g["label"], "if_win": round(w, 1), "if_loss": round(lo, 1), "swing": round(w - lo, 1)})
        if best is None or swing > best[0]:
            best = (swing, g["label"], w, lo)
    # 30 points d'écart pondéré sur l'objectif le plus sensible = enjeu maximal ; 0 = match sans effet sur la saison.
    value = max(10, min(100, round(10 + 90 * min(1.0, best[0] / 30))))
    raw = (f"objectif le plus en jeu : {best[1]} ; {round(best[2])} % de chances en cas de victoire, "
           f"{round(best[3])} % en cas de défaite, soit {round(best[2] - best[3])} points d'écart")
    return value, raw, detail
