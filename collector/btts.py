"""« Les deux marquent » : profil de jeu de chaque équipe (niveau et style) et correction du modèle de buts.

Réglé sur 16 000 matchs des saisons 2021-22 à 2025-26 (football-data.co.uk), chaque saison prédite avec les seules
précédentes. Verdict honnête : la correction réduit un peu l'erreur du modèle (surtout il sous-estimait les matchs entre
équipes dites fermées) ; le niveau et le style ajoutent très peu au simple recalage. Sur la saison en cours, le gain
n'est pas encore prouvé. Les chiffres sont dans config/btts_history.json.
"""
import json
import math
from pathlib import Path

import matchstats

HISTORY = json.loads((Path(__file__).resolve().parent.parent / "config" / "btts_history.json").read_text(encoding="utf-8"))
MIN_MATCHES = 6


def profile(team_id, code, matches):
    """Niveau (points par match) et style (attaque, défense : buts et tirs cadrés rapportés au championnat). None si trop tôt."""
    stats = matchstats.load(code)
    mine, goals, on = [], [], []
    for m in matches:
        if m["status"] != "FINISHED" or m["home_goals"] is None:
            continue
        shots = (stats.get(str(m.get("id"))) or {}).get("on_target") or [None, None]
        for tid, i in ((m["home_id"], 0), (m["away_id"], 1)):
            gf, ga = (m["home_goals"], m["away_goals"]) if i == 0 else (m["away_goals"], m["home_goals"])
            goals.append(gf)
            if shots[i] is not None:
                on.append(shots[i])
            if tid == team_id:
                mine.append((gf, ga, shots[i], shots[1 - i]))
    if len(mine) < MIN_MATCHES or not sum(goals):
        return None
    avg_goals, avg_on = sum(goals) / len(goals), (sum(on) / len(on) if on else None)

    def rate(goal_index, shot_index):
        g = sum(r[goal_index] for r in mine) / len(mine) / avg_goals
        s = [r[shot_index] for r in mine if r[shot_index] is not None]
        return (g + sum(s) / len(s) / avg_on) / 2 if s and avg_on else g

    att, dfn = rate(0, 2), rate(1, 3)
    ppg = sum(3 if f > a else 1 if f == a else 0 for f, a, _, _ in mine) / len(mine)
    tier = "grosse" if ppg >= 1.8 else "moyenne" if ppg >= 1.1 else "petite"
    # att > 1 : attaque plus dangereuse que la moyenne ; dfn > 1 : défense qui laisse plus que la moyenne.
    style = ("ouverte" if dfn >= 1 else "dominatrice") if att >= 1 else ("fragile" if dfn >= 1 else "fermée")
    return {"tier": tier, "style": style, "att": round(att, 3), "dfn": round(dfn, 3), "matches": len(mine)}


def adjust(both_pct, home, away):
    """Chance « les deux marquent » (en %) corrigée d'après les deux profils, et ce que l'affiche a donné par le passé."""
    tiers = sorted([home["tier"], away["tier"]])
    x = [min(home["att"], away["att"]), max(home["att"], away["att"]), min(home["dfn"], away["dfn"]), max(home["dfn"], away["dfn"]),
         *[float(tiers == sorted(t)) for t in (("grosse", "grosse"), ("grosse", "moyenne"), ("moyenne", "petite"), ("grosse", "petite"))]]
    w, mean, sd = HISTORY["weights"], HISTORY["mean"], HISTORY["sd"]
    p = min(0.99, max(0.01, both_pct / 100))
    z = w[0] + w[1] * math.log(p / (1 - p)) + sum(wi * (xi - m) / s for wi, xi, m, s in zip(w[2:], x, mean, sd))
    cell = HISTORY["cells"].get(" / ".join(sorted([f"{home['tier']} {home['style']}", f"{away['tier']} {away['style']}"])))
    return round(100 / (1 + math.exp(-z)), 1), {"matches": cell[0], "both_pct": cell[1]} if cell else None
