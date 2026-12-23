#!/usr/bin/env python3
"""Notes de synthèse d'une équipe : forme globale, motivation, statistiques de victoire.

Ce sont des ESTIMATIONS construites à partir de faits (résultats, classement,
déclarations confirmées). Chaque note est livrée avec ses composantes, leur poids,
la valeur brute et la définition, pour qu'on puisse toujours voir d'où elle vient.

La motivation ne se mesure pas directement. La note ci-dessous additionne ce qui
la rend probable (enjeu au classement, série en cours, ton des déclarations,
fraîcheur). Sa confiance est donc toujours « faible ».
"""
import math
from datetime import timedelta

import collect as c
import news

POINTS = {"V": 3, "N": 1, "D": 0}


def clamp(v, lo=0, hi=100):
    return max(lo, min(hi, v))


def outcome(gf, ga):
    return "V" if gf > ga else "D" if gf < ga else "N"


def team_results(team_id, comps):
    """Matchs terminés d'une équipe, toutes compétitions couvertes, du plus ancien au plus récent."""
    out = []
    for code, comp in comps.items():
        for m in comp["matches"]:
            if m["status"] != "FINISHED" or m["home_goals"] is None or team_id not in (m["home_id"], m["away_id"]):
                continue
            home = m["home_id"] == team_id
            gf, ga = (m["home_goals"], m["away_goals"]) if home else (m["away_goals"], m["home_goals"])
            out.append({"id": m.get("id"), "date": m["utc_date"], "competition": code, "home": home,
                        "opponent": m["away"] if home else m["home"],
                        "opponent_id": m["away_id"] if home else m["home_id"],
                        "goals_for": gf, "goals_against": ga, "result": outcome(gf, ga),
                        "ht_for": m.get("ht_home") if home else m.get("ht_away"),
                        "ht_against": m.get("ht_away") if home else m.get("ht_home")})
    return sorted(out, key=lambda r: r["date"])


def league_average(comps):
    """Buts marqués par équipe et par match, sur l'ensemble des compétitions fournies."""
    goals = games = 0
    for comp in comps.values():
        for m in comp["matches"]:
            if m["status"] == "FINISHED" and m["home_goals"] is not None:
                goals += m["home_goals"] + m["away_goals"]
                games += 1
    return goals / (2 * games) if games else None


def record(rows):
    """Bilan chiffré d'une liste de matchs."""
    n = len(rows)
    if not n:
        return None
    w = sum(r["result"] == "V" for r in rows)
    d = sum(r["result"] == "N" for r in rows)
    gf, ga = sum(r["goals_for"] for r in rows), sum(r["goals_against"] for r in rows)
    pct = lambda k: round(100 * k / n, 1)
    return {"played": n, "won": w, "draw": d, "lost": n - w - d, "win_pct": pct(w), "unbeaten_pct": pct(w + d),
            "points_per_game": round((3 * w + d) / n, 2),
            "goals_for_per_game": round(gf / n, 2), "goals_against_per_game": round(ga / n, 2),
            "clean_sheet_pct": pct(sum(r["goals_against"] == 0 for r in rows)),
            "failed_to_score_pct": pct(sum(r["goals_for"] == 0 for r in rows)),
            "scored_2_plus_pct": pct(sum(r["goals_for"] >= 2 for r in rows))}


def streaks(rows):
    seq = [r["result"] for r in rows]
    if not seq:
        return None

    def run(ok):
        n = 0
        for s in reversed(seq):
            if not ok(s):
                break
            n += 1
        return n

    def longest(ok):
        best = cur = 0
        for s in seq:
            cur = cur + 1 if ok(s) else 0
            best = max(best, cur)
        return best
    return {"current_wins": run(lambda s: s == "V"), "current_unbeaten": run(lambda s: s != "D"),
            "current_winless": run(lambda s: s != "V"), "current_losses": run(lambda s: s == "D"),
            "longest_wins": longest(lambda s: s == "V"), "longest_unbeaten": longest(lambda s: s != "D")}


def btts(rows):
    """« Les deux marquent » sur une liste de matchs : combien de fois, et à quelle fréquence l'équipe marque et encaisse."""
    n = len(rows)
    if not n:
        return None
    both = sum(r["goals_for"] > 0 and r["goals_against"] > 0 for r in rows)
    scored = sum(r["goals_for"] > 0 for r in rows)
    conceded = sum(r["goals_against"] > 0 for r in rows)
    ht = [r for r in rows if r.get("ht_for") is not None]
    pct = lambda k, total=n: round(100 * k / total, 1)
    return {"played": n, "both": both, "both_pct": pct(both), "scored": scored, "scored_pct": pct(scored),
            "conceded": conceded, "conceded_pct": pct(conceded),
            "first_half_scored_pct": pct(sum(r["ht_for"] > 0 for r in ht), len(ht)) if ht else None}


def btts_stats(results):
    """Général, domicile, extérieur, 5 derniers (1 = les deux ont marqué), et le niveau d'avant le dernier match."""
    return {"overall": btts(results), "home": btts([r for r in results if r["home"]]),
            "away": btts([r for r in results if not r["home"]]),
            "last5": "".join("1" if r["goals_for"] and r["goals_against"] else "0" for r in results[-5:]),
            "before_last": (btts(results[:-1]) or {}).get("both_pct")}


def win_stats(results, ranks=None):
    """Statistiques de victoire : général, domicile, extérieur, par compétition, selon le niveau de l'adversaire."""
    if not results:
        return None
    out = {"overall": record(results), "home": record([r for r in results if r["home"]]),
           "away": record([r for r in results if not r["home"]]),
           "last5": record(results[-5:]), "last10": record(results[-10:]),
           "by_competition": {code: record([r for r in results if r["competition"] == code])
                              for code in sorted({r["competition"] for r in results})},
           "streaks": streaks(results), "btts": btts_stats(results)}
    if ranks:  # rang actuel de chaque adversaire dans le championnat
        half = len(ranks) / 2
        known = [r for r in results if r["opponent_id"] in ranks]
        out["vs_top_half"] = record([r for r in known if ranks[r["opponent_id"]] <= half])
        out["vs_bottom_half"] = record([r for r in known if ranks[r["opponent_id"]] > half])
    return out


def compose(parts, base_confidence):
    """Moyenne pondérée des composantes disponibles. Une composante N/A est sortie du calcul, pas comptée zéro."""
    got = [p for p in parts if p["value"] is not None]
    total = sum(p["weight"] for p in parts)
    covered = sum(p["weight"] for p in got)
    for p in parts:
        if p["value"] is not None:
            p["value"] = round(p["value"])
    if not got or covered / total < 0.5:
        return {"value": None, "reason": "trop peu de données pour calculer cette note", "components": parts}
    conf = base_confidence
    if covered / total < 0.85 and conf == "moyen":
        conf = "faible"
    return {"value": round(sum(p["value"] * p["weight"] for p in got) / covered), "kind": "estimation",
            "confidence": conf, "coverage_pct": round(100 * covered / total), "components": parts}


def part(key, label, weight, value, raw, definition):
    return {"key": key, "label": label, "weight": weight, "value": value, "raw": raw, "definition": definition}


def baselines(comps):
    """Repères de l'ensemble des compétitions suivies : points pris en étant mené ou en menant à la mi-temps."""
    behind, ahead = [], []
    for comp in comps.values():
        for m in comp["matches"]:
            if m["status"] != "FINISHED" or m.get("ht_home") is None or m["home_goals"] is None:
                continue
            for f, a, hf, ha in ((m["home_goals"], m["away_goals"], m["ht_home"], m["ht_away"]),
                                 (m["away_goals"], m["home_goals"], m["ht_away"], m["ht_home"])):
                pts = 3 if f > a else 1 if f == a else 0
                if hf < ha:
                    behind.append(pts)
                elif hf > ha:
                    ahead.append(pts)
    return {"behind": sum(behind) / len(behind) if behind else None, "ahead": sum(ahead) / len(ahead) if ahead else None}


def above(ratio, top):
    """Échelle pour « plus c'est haut, mieux c'est » : 50 à la moyenne (ratio 1), 100 au niveau des meilleurs (ratio top)."""
    return clamp(50 * ratio if ratio <= 1 else 50 + 50 * (ratio - 1) / (top - 1))


def below(ratio, top):
    """Échelle pour « plus c'est bas, mieux c'est » : 50 à la moyenne (ratio 1), 100 au niveau des meilleurs (ratio top)."""
    return clamp(50 + 50 * (1 - ratio) / (1 - top) if ratio <= 1 else 100 - 50 * ratio)


def toward(value, average, best):
    """50 à la moyenne, 100 au maximum possible, 0 à zéro."""
    return clamp(50 * value / average if value <= average else 50 + 50 * (value - average) / (best - average))


RECENT = 3          # la forme se juge sur les 3 derniers matchs : assez récent pour coller au moment présent
HOME_EDGE = 1.12    # à domicile on marque environ 12 % de plus qu'à l'extérieur (et on encaisse d'autant moins)


def match_reading(r, avg_goals):
    """Lecture d'un match au-delà du score. Renvoie un dict :
    expected_for / expected_against : buts qu'une équipe moyenne marquerait / encaisserait contre CET adversaire, à ce lieu ;
    made_for / made_against : buts « de performance », moitié buts réels, moitié buts attendus quand on les a ;
    result : 0 à 100, points pris corrigés par le niveau de l'adversaire ;
    chances : 0 à 100, occasions créées moins occasions concédées, comparées à ce qu'on attend contre cet adversaire (50 = normal)."""
    avg = avg_goals or 1.35
    side = HOME_EDGE if r["home"] else 1 / HOME_EDGE
    exp_for = avg * r.get("opp_dfn", 1.0) * side ** 0.5
    exp_against = avg * r.get("opp_att", 1.0) / side ** 0.5
    xg = r.get("xg_for") is not None
    made_for = 0.5 * r["goals_for"] + 0.5 * r["xg_for"] if xg else r["goals_for"]
    made_against = 0.5 * r["goals_against"] + 0.5 * r["xg_against"] if xg else r["goals_against"]
    strength = math.sqrt(r.get("opp_att", 1.0) / r.get("opp_dfn", 1.0))   # > 1 : adversaire plus fort que la moyenne
    result = clamp(100 * POINTS[r["result"]] / 3 + 25 * math.log(strength))
    cf, ca = (r["xg_for"], r["xg_against"]) if xg else (r["goals_for"], r["goals_against"])
    chances = clamp(50 + 25 * ((cf - exp_for) - (ca - exp_against)))
    return {"expected_for": exp_for, "expected_against": exp_against, "made_for": made_for, "made_against": made_against,
            "result": result, "chances": chances, "xg": xg, "strength": strength}


def strength_word(s):
    return "très fort" if s >= 1.35 else "fort" if s >= 1.12 else "faible" if s <= 0.8 else "très faible" if s <= 0.65 else "moyen"


def form_score(results, avg_goals, players=None, play=None, base=None, recent_matches=None, absent=None, load=None, _before=True):
    """Note de forme globale, 0 à 100, en cinq volets : résultats, efficacité, jeu, mental, physique.

    La forme se juge sur les 3 derniers matchs, sans s'arrêter au score : chaque match est relu avec les buts attendus
    (qualité des occasions) et le niveau de l'adversaire. Perdre 1-0 en ayant créé 3 buts attendus contre 0,1 reste un
    bon match offensif ; gagner contre un adversaire très faible compte moins que contre un très fort.
    play : note collective sur les 16 critères (moyenne des joueurs, 3 derniers matchs notés), ou None.
    base : repères de la compétition (voir baselines). recent_matches : matchs joués sur 14 jours."""
    last, prev = results[-RECENT:], results[-2 * RECENT:-RECENT]
    rl, rp = [match_reading(r, avg_goals) for r in last], [match_reading(r, avg_goals) for r in prev]
    r3, rs = record(last), record(results)
    mean = lambda xs: sum(xs) / len(xs)
    ht = [r for r in results if r.get("ht_for") is not None]
    behind = [POINTS[r["result"]] for r in ht if r["ht_for"] < r["ht_against"]]
    ahead = [POINTS[r["result"]] for r in ht if r["ht_for"] > r["ht_against"]]
    after_loss = [POINTS[b["result"]] for a, b in zip(results, results[1:]) if a["result"] == "D"]
    second = [(r["goals_for"] - r["ht_for"]) - (r["goals_against"] - r["ht_against"]) for r in ht]
    base = base or {}
    ok = lambda rows, k: len(rows) >= k
    perf = lambda rows: mean([0.5 * x["result"] + 0.5 * x["chances"] for x in rows])
    n_xg = sum(x["xg"] for x in rl)
    opp_txt = "" if not rl else " ; adversaires : " + ", ".join(f"{r['opponent']} ({strength_word(x['strength'])})" for r, x in zip(last, rl))
    xg_txt = "" if not rl else " ; ".join(
        f"{r['goals_for']}-{r['goals_against']} contre {r['opponent']}"
        + (f", buts attendus {r['xg_for']:.2f} à {r['xg_against']:.2f}{' (estimés d’après les tirs)' if r.get('xg_estimated') else ''}" if x["xg"] else ", buts attendus inconnus")
        for r, x in zip(last, rl))
    att_ratio = None if not rl else 0.6 * sum(x["made_for"] for x in rl) / sum(x["expected_for"] for x in rl) + (
        0.4 * rs["goals_for_per_game"] / avg_goals if avg_goals else 0.4)
    def_ratio = None if not rl else 0.6 * sum(x["made_against"] for x in rl) / sum(x["expected_against"] for x in rl) + (
        0.4 * rs["goals_against_per_game"] / avg_goals if avg_goals else 0.4)
    parts = [
        part("recent", "Résultats · 3 derniers matchs", 14, None if not rl else mean([x["result"] for x in rl]),
             None if not rl else f"{sum(POINTS[r['result']] for r in last)} pts sur {3 * len(last)}{opp_txt}",
             "points pris sur les 3 derniers matchs, rapportés au maximum, avec un bonus quand l'adversaire est fort et un malus "
             "quand il est faible (niveau tiré de ses buts marqués et encaissés dans son championnat, et du niveau de ce championnat)"),
        part("chances", "Occasions · 3 derniers matchs", 10, None if not rl else mean([x["chances"] for x in rl]),
             None if not rl else xg_txt,
             "occasions créées moins occasions concédées (buts attendus), comparées à ce qu'une équipe moyenne obtient contre les "
             "mêmes adversaires ; 50 = normal. Une défaite 1-0 avec 3 buts attendus contre 0,1 donne une note haute. "
             "Quand la source ne donne pas les buts attendus (coupes d'Europe, matchs très récents), ils sont estimés d'après les tirs "
             "(dans la surface et cadrés) ; sans tirs connus, on prend les buts réels" + ("" if n_xg == len(rl) else f" ({len(rl) - n_xg} match(s) concerné(s))")),
        part("season", "Résultats · saison (historique)", 8, None if not rs else 100 * rs["points_per_game"] / 3,
             None if not rs else f"{rs['points_per_game']} pt par match sur {rs['played']} matchs",
             "points par match depuis le début de la saison, rapportés à 3"),
        part("trend", "Dynamique · 3 derniers contre 3 d'avant", 6, None if len(rp) < RECENT else clamp(50 + 0.5 * (perf(rl) - perf(rp)) + 0.3 * (perf(rl) - 50)),
             None if len(rp) < RECENT else f"performance {round(perf(rl))}/100 sur les 3 derniers matchs, {round(perf(rp))}/100 sur les 3 d'avant",
             "évolution de la performance (résultat et occasions, corrigés par le niveau des adversaires) entre les 3 derniers matchs "
             "et les 3 précédents, relevée ou abaissée selon le niveau actuel ; 50 = stable à un niveau moyen"),
        part("attack", "Efficacité · attaque", 7, None if att_ratio is None else above(att_ratio, 1.75),
             None if att_ratio is None else f"{round(mean([x['made_for'] for x in rl]), 2)} but de performance par match sur les 3 derniers, "
                                           f"{round(mean([x['expected_for'] for x in rl]), 2)} attendu contre ces adversaires ; {rs['goals_for_per_game']} but par match sur la saison",
             "attaque des 3 derniers matchs (moitié buts réels, moitié buts attendus) comparée à ce qu'une équipe moyenne marque contre "
             "les mêmes adversaires, à 60 % ; buts de la saison à 40 %. 50 = la moyenne, 100 = 1,75 fois la moyenne"),
        part("defense", "Efficacité · défense", 7, None if def_ratio is None else below(def_ratio, 0.4),
             None if def_ratio is None else f"{round(mean([x['made_against'] for x in rl]), 2)} but de performance encaissé par match sur les 3 derniers, "
                                           f"{round(mean([x['expected_against'] for x in rl]), 2)} attendu contre ces adversaires ; {rs['goals_against_per_game']} encaissé par match sur la saison",
             "défense des 3 derniers matchs (moitié buts réels, moitié buts attendus concédés) comparée à ce qu'une équipe moyenne "
             "encaisse contre les mêmes adversaires, à 60 % ; saison à 40 %. 50 = la moyenne, 100 = 0,4 fois la moyenne"),
        part("play", "Jeu · 16 critères collectifs", 18, None if not play else play["value"],
             None if not play else f"moyenne des joueurs sur {play['matches']} match(s) noté(s) cette saison",
             "moyenne, pondérée par le temps de jeu, des notes des joueurs sur les 16 critères ; 50 = niveau médian. "
             "N/A tant qu'aucun match de la saison n'est noté"),
        part("comeback", "Mental · réaction quand l'équipe est menée", 5,
             None if not ok(behind, 2) or not base.get("behind") else clamp(50 * (sum(behind) / len(behind)) / base["behind"]),
             None if not ok(behind, 2) else f"{round(sum(behind) / len(behind), 2)} pt par match en étant menée à la mi-temps ({len(behind)} matchs), "
                                               f"moyenne des compétitions {round(base.get('behind') or 0, 2)}",
             "points pris dans les matchs où l'équipe perdait à la mi-temps ; 50 = la moyenne, 100 = le double"),
        part("hold", "Mental · solidité quand l'équipe mène", 5,
             None if not ok(ahead, 2) or not base.get("ahead") else toward(sum(ahead) / len(ahead), base["ahead"], 3),
             None if not ok(ahead, 2) else f"{round(sum(ahead) / len(ahead), 2)} pt par match en menant à la mi-temps ({len(ahead)} matchs), "
                                              f"moyenne {round(base.get('ahead') or 0, 2)}",
             "points pris dans les matchs où l'équipe menait à la mi-temps ; 50 = la moyenne, 100 = les gagner tous"),
        part("bounce", "Mental · rebond après une défaite", 5,
             None if not ok(after_loss, 2) else 100 * (sum(after_loss) / len(after_loss)) / 3,
             None if not ok(after_loss, 2) else f"{round(sum(after_loss) / len(after_loss), 2)} pt par match au match suivant une défaite ({len(after_loss)} fois)",
             "points pris au match qui suit une défaite, rapportés à 3"),
        part("stamina", "Physique · fin de match", 6,
             None if not ok(second, 5) else clamp(50 + 30 * sum(second) / len(second)),
             None if not ok(second, 5) else f"{round(sum(second) / len(second), 2)} but d'écart par match en seconde période",
             "écart de buts en seconde période, par match ; 50 = équilibre. Indice de fraîcheur en fin de match"),
        part("absent", "Physique · joueurs disponibles", 7, None if not absent else absent["availability"],
             None if not absent else f"{absent['absent']} absent(s) et {absent['doubtful']} incertain(s) annoncés ; "
                                     f"{absent['goal_share_missing_pct']} % des buts de l'équipe manquants",
             "liste officielle des blessés et suspendus pour le prochain match ; chaque absent retire des points selon "
             "ce qu'il change vraiment : sa part des buts, corrigée par les résultats de l'équipe sans lui et par les "
             "matchs qu'il a déjà manqués. N/A hors veille et jour de match"),
        part("minutes", "Physique · charge réelle des titulaires", 4, None if not load else load["value"],
             None if not load else f"{load['minutes']} minutes jouées en {load['days']} jours par les 11 joueurs les plus utilisés",
             "minutes réellement jouées par les titulaires sur 10 jours ; 100 jusqu'à un match complet, puis ça baisse. "
             "N/A tant que moins de deux matchs de la saison sont notés"),
        part("load", "Physique · charge de matchs", 2,
             None if recent_matches is None else {0: 100, 1: 100, 2: 100, 3: 80, 4: 60, 5: 40}.get(recent_matches, 25),
             None if recent_matches is None else f"{recent_matches} match(s) joué(s) sur les 14 derniers jours",
             "nombre de matchs sur 14 jours ; plus il y en a, plus la note baisse. Coupes nationales non comptées"),
    ]
    out = compose(parts, "moyen")
    if _before and len(results) > RECENT:
        # Même formule, sans le dernier match : montre ce que ce match a changé (comparaison toujours valable,
        # même le jour où la formule est réglée).
        b = form_score(results[:-1], avg_goals, players, play, base, recent_matches, absent, load, _before=False)
        out["before_last"] = {"value": b.get("value"), "match": f"{last[-1]['goals_for']}-{last[-1]['goals_against']} contre {last[-1]['opponent']}",
                              "date": last[-1]["date"]}
    return out


def tone_of_statements(events):
    """Ton des déclarations publiques confirmées. Renvoie (valeur, texte brut) ou (None, raison)."""
    if events is None:
        return None, "presse de cette équipe non suivie"
    # On retient les déclarations confirmées, ou relayées par au moins un média reconnu.
    said = [e for e in events if e["category"] == "declaration"
            and (e["confirmed"] or any(s.get("reliability") in ("officiel", "reconnu") for s in e.get("sources", [])))]
    if not said:
        return None, "aucune déclaration relayée par une source reconnue"
    pos = sum(e["tone"] == "positif" for e in said)
    neg = sum(e["tone"] == "negatif" for e in said)
    return 50 + 50 * (pos - neg) / len(said), f"{len(said)} déclaration(s) : {pos} positive(s), {neg} négative(s)"


def tone_weight(events):
    """Une seule déclaration compte déjà, mais pèse moins : le poids plein s'obtient à partir de trois."""
    n = sum(1 for e in (events or []) if e["category"] == "declaration"
            and (e["confirmed"] or any(s.get("reliability") in ("officiel", "reconnu") for s in e.get("sources", []))))
    return round(25 * min(1, n / 3)) if n else 25


def comparable(a, b, confidence="faible"):
    """Recalcule deux notes sur les seules composantes disponibles pour les DEUX équipes,
    avec les mêmes poids, pour que la comparaison se fasse à armes égales."""
    if not a or not b:
        return None
    pa = {p["key"]: p for p in a.get("components", [])}
    pb = {p["key"]: p for p in b.get("components", [])}
    keys = [k for k in pa if k in pb and pa[k]["value"] is not None and pb[k]["value"] is not None]
    if not keys:
        return None
    w = {k: min(pa[k]["weight"], pb[k]["weight"]) for k in keys}
    total = sum(w.values())
    if not total:
        return None
    return {"team": round(sum(pa[k]["value"] * w[k] for k in keys) / total),
            "opponent": round(sum(pb[k]["value"] * w[k] for k in keys) / total),
            "on": [pa[k]["label"] for k in keys],
            "left_out": [p["label"] for k, p in pa.items() if k not in keys] , "confidence": confidence}


def motivation(results, standing, knockout, events, rest, envie=None, stake=None, priority=None):
    """Motivation probable pour un match donné, 0 à 100. Toujours une estimation indirecte.

    stake : (valeur, explication) issue de la simulation de fin de saison (voir season.py).
    priority : (valeur, explication) selon les autres matchs proches dans le calendrier."""
    st = streaks(results) or {}
    stake_v, stake_raw = stake if stake else (None, None)
    if stake_v is None and knockout:
        stake_v, stake_raw = 70, "match à élimination directe, tour non précisé"
    if not results:
        momentum, momentum_raw = None, None
    elif st["current_wins"]:
        momentum, momentum_raw = clamp(50 + 12.5 * st["current_wins"]), f"{st['current_wins']} victoire(s) de suite"
    elif st["current_losses"]:
        # Après une défaite, la confiance baisse mais l'envie de réagir existe : on ne descend pas sous 35.
        momentum, momentum_raw = clamp(50 - 7.5 * st["current_losses"], 35), f"{st['current_losses']} défaite(s) de suite"
    else:
        momentum, momentum_raw = 50, "dernier match nul"
    tone, tone_raw = tone_of_statements(events)
    if rest is None:
        fresh, fresh_raw = None, "repos inconnu : calendrier complet de cette équipe non couvert"
    else:
        fresh = clamp({0: 10, 1: 15, 2: 30, 3: 50, 4: 65, 5: 80, 6: 90}.get(int(rest), 100))
        fresh_raw = f"{rest} jours depuis le match précédent connu"
    prio_v, prio_raw = priority if priority else (None, None)
    parts = [
        part("stake", "Enjeu réel du match", 35, stake_v, stake_raw,
             "écart entre les chances d'atteindre l'objectif de saison en cas de victoire et en cas de défaite, "
             "d'après une simulation de la fin de saison. Une équipe déjà assurée de son objectif a un enjeu faible"),
        part("priority", "Priorité dans le calendrier", 10, prio_v, prio_raw,
             "baisse si un match à plus fort enjeu est programmé dans les 4 jours : risque de rotation ou de gestion"),
        part("tone", "Ton des déclarations", tone_weight(events), tone, tone_raw,
             "ton des déclarations publiques sur 14 jours (source reconnue), jugé par IA sur les titres ; 50 = neutre. "
             "Poids plein à partir de 3 déclarations"),
        part("momentum", "Confiance", 12, momentum, momentum_raw,
             "série en cours : chaque victoire de suite ajoute, chaque défaite retire ; 50 = neutre"),
        part("freshness", "Fraîcheur", 10, fresh, fresh_raw,
             "jours de repos avant le match ; 100 à partir de 7 jours. Les matchs de coupe nationale ne sont pas comptés"),
        part("desire", "Envie montrée sur le terrain", 13, envie,
             None if envie is None else "moyenne du critère 6 des joueurs sur les derniers matchs notés",
             "critère 6 (volume de duels et d'engagement) ; N/A tant qu'aucun match de la saison n'est noté"),
    ]
    return compose(parts, "faible")


def rest_days(team_id, comps, kickoff):
    """Jours entre le match précédent connu (joué ou programmé) et ce match.

    Au-delà de 10 jours, on renvoie None : il manque très probablement des matchs
    d'une compétition non couverte, et le chiffre serait trompeur.
    """
    if not team_id or not kickoff:
        return None
    before = [m["utc_date"] for comp in comps.values() for m in comp["matches"]
              if team_id in (m["home_id"], m["away_id"]) and m["utc_date"] < kickoff
              and m["status"] not in ("POSTPONED", "CANCELLED", "SUSPENDED")]
    if not before:
        return None
    days = round((c.parse(kickoff) - c.parse(max(before))) / timedelta(days=1), 1)
    return days if days <= 10 else None


def head_to_head(team_id, opp_id, comps):
    """Confrontations directes déjà jouées cette saison."""
    return [r for r in team_results(team_id, comps) if r["opponent_id"] == opp_id]


def common_opponents(team_id, opp_id, comps, limit=8):
    """Résultats des deux équipes contre les mêmes adversaires, cette saison."""
    mine = {}
    for r in team_results(team_id, comps):
        mine.setdefault(r["opponent_id"], []).append(r)
    rows, pts_a, pts_b = [], [], []
    for r in team_results(opp_id, comps):
        if r["opponent_id"] in mine and r["opponent_id"] != team_id:
            for a in mine[r["opponent_id"]]:
                rows.append({"opponent": r["opponent"], "date": max(a["date"], r["date"]),
                             "team": {k: a[k] for k in ("home", "goals_for", "goals_against", "result")},
                             "opp": {k: r[k] for k in ("home", "goals_for", "goals_against", "result")}})
                pts_a.append(POINTS[a["result"]])
                pts_b.append(POINTS[r["result"]])
    if not rows:
        return None
    rows.sort(key=lambda x: x["date"], reverse=True)
    return {"count": len(rows), "team_points_per_game": round(sum(pts_a) / len(pts_a), 2),
            "opp_points_per_game": round(sum(pts_b) / len(pts_b), 2), "matches": rows[:limit]}


def desire(players):
    vals = [p["form_criteria"].get("6") for p in (players or []) if p.get("form_criteria", {}).get("6") is not None]
    return sum(vals) / len(vals) if len(vals) >= 8 else None


def normalize_name(name):
    return news.normalize(name)
