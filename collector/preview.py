#!/usr/bin/env python3
"""Diagnostic de l'équipe et analyse de ses prochains matchs.

Trois natures d'information, toujours séparées :
  faits         classement, résultats, buteurs, événements sourcés
  estimation    probabilités issues d'un modèle de Poisson (buts marqués et encaissés)
  opinion       texte rédigé par IA à partir des seuls faits et estimations fournis

RÈGLE DE GEL : l'analyse d'un match n'est plus modifiée à partir de 30 minutes avant
le coup d'envoi. Le fichier reste tel quel, et l'historique du dépôt en garde la date.
Après le match, le pronostic figé est comparé au résultat dans verdicts.json.
"""
import hashlib
import json
import math
import time
import os
import sys
from datetime import timedelta

import analyze
import collect as c
import btts
import goalmodel
import matchstats
import ratings
import fallback
import lineups
import sportsmole
import news
import scores
import season as sim_season

FREEZE = timedelta(minutes=30)
HORIZON = timedelta(days=14)
MAX_UPCOMING = 3
EVENT_WINDOW = timedelta(days=14)
SHRINK = 5            # matchs fictifs « moyens » ajoutés à chaque équipe pour calmer les petits échantillons
MAX_GOALS = 8
K_FORM, K_MOTIV, MAX_SHIFT = 0.20, 0.15, 0.15   # poids de la forme et de la motivation dans les probabilités
REWRITE_AFTER = timedelta(hours=2)   # délai minimal entre deux rédactions IA d'un même texte
GENERIC = {"ac", "fc", "us", "ss", "as", "bc", "cf", "cfc", "ssc", "acf", "calcio", "club", "football",
           "1907", "1909", "1913", "de", "real"}

TEXT = {"type": "STRING"}
PREVIEW_SCHEMA = {"type": "OBJECT", "properties": {
    "enjeux_fr": TEXT, "rapport_de_force_fr": TEXT, "adversaire_fr": TEXT,
    "joueurs_cles": {"type": "ARRAY", "items": TEXT}, "scenario_fr": TEXT, "conclusion_fr": TEXT,
    "confiance": {"type": "STRING", "enum": ["faible", "moyen", "élevé"]},
    "pourquoi_confiance_fr": TEXT,
}, "required": ["enjeux_fr", "rapport_de_force_fr", "adversaire_fr", "joueurs_cles", "scenario_fr",
                "conclusion_fr", "confiance", "pourquoi_confiance_fr"]}
DIAG_SCHEMA = {"type": "OBJECT", "properties": {
    "forme_fr": TEXT, "points_forts_fr": TEXT, "points_faibles_fr": TEXT, "contexte_fr": TEXT,
    "conclusion_fr": TEXT, "confiance": {"type": "STRING", "enum": ["faible", "moyen", "élevé"]},
}, "required": ["forme_fr", "points_forts_fr", "points_faibles_fr", "contexte_fr", "conclusion_fr", "confiance"]}

RULES = """Règles absolues :
- Utilise UNIQUEMENT les données JSON ci-dessous. N'ajoute aucun joueur, chiffre, blessure ou déclaration qui n'y figure pas.
- Si une donnée vaut null ou est absente, écris « N/A » et baisse la confiance.
- Les événements avec "confirme": false ne doivent RIEN changer à ton analyse : tu peux les citer comme non confirmés, sans en tirer de conclusion.
- Les probabilités viennent d'un modèle statistique simple : présente-les comme des estimations, jamais comme des certitudes.
- Français simple, phrases courtes, 2 à 4 phrases par champ. Pas de conseil de pari.
"""


# ---------- petites fonctions ----------

def tokens(name):
    return {t for t in news.normalize(name).split() if t not in GENERIC and len(t) > 2}


def same_team(a, b):
    return bool(tokens(a) & tokens(b))


def outcome(gf, ga):
    return "V" if gf > ga else "D" if gf < ga else "N"


def form(results, n=5):
    last = results[-n:]
    if not last:
        return None
    return {"matches": len(last), "sequence": "".join(r["result"] for r in last),
            "points": sum({"V": 3, "N": 1, "D": 0}[r["result"]] for r in last),
            "goals_for": sum(r["goals_for"] for r in last), "goals_against": sum(r["goals_against"] for r in last),
            "detail": [{k: r[k] for k in ("date", "competition", "home", "opponent", "goals_for",
                                          "goals_against", "result")} for r in last]}


def standing(code, team_id, standings):
    comp = standings.get(code)
    if not comp or not comp["tables"]:
        return None
    table = comp["tables"][0]["table"]
    row = next((r for r in table if r["team_id"] == team_id), None)
    if not row:
        return None

    def gap(pos):
        other = next((r for r in table if r["position"] == pos), None)
        return None if not other else row["points"] - other["points"]
    marks = ({"1er": 1, "4e (dernière place en Ligue des champions)": 4, "6e (Europe)": 6,
              "18e (premier relégable)": 18} if len(table) <= 24 else
             {"8e (qualification directe)": 8, "24e (dernier barragiste)": 24, "25e (premier éliminé)": 25})
    return {"competition": comp["name"], "teams": len(table), "matchday": comp.get("matchday"),
            **{k: row[k] for k in ("position", "played", "won", "draw", "lost", "points", "goals_for",
                                   "goals_against", "goal_difference")},
            "points_gap": {label: gap(pos) for label, pos in marks.items()}}


def poisson(lmbda, k):
    return math.exp(-lmbda) * lmbda ** k / math.factorial(k)


# Niveau relatif des championnats, Premier League = 1. Estimation de départ, d'après les résultats européens des
# dernières saisons (classement UEFA des pays) : ce sont des ordres de grandeur, pas des mesures. Un club moyen de
# Primeira Liga marque moins et encaisse plus face à un club moyen de Premier League que face à ses adversaires habituels.
LEVEL = {"PL": 1.00, "PD": 0.92, "SA": 0.92, "BL1": 0.90, "FL1": 0.86, "BSA": 0.72, "DED": 0.70, "ELC": 0.70, "PPL": 0.68, "BEL": 0.66, "TR1": 0.66, "SPL": 0.60}
EURO_PRIOR = 6   # nombre de matchs européens à partir duquel ils pèsent autant que le championnat


def market_for(tdir, m, estimate):
    """Cotes Winamax de ce match, probabilités implicites (marge retirée) et écart avec notre estimation."""
    rows = c.read(tdir / "odds.json", {}).get("matches", {})
    row = rows.get(m["kickoff"]) or next((v for k, v in rows.items() if k[:10] == m["kickoff"][:10]), None)
    if not row:
        return None
    out = {k: row.get(k) for k in ("bookmaker", "odds", "implied", "margin_pct", "seen_at", "open", "previous", "stale")}
    if estimate.get("available"):
        ours = {"home": estimate["home_win"], "draw": estimate["draw"], "away": estimate["away_win"]}
        out["model"] = ours
        out["gap"] = {k: round(ours[k] - row["implied"][k], 1) for k in ours}   # positif : nous y croyons plus que le marché
    return out


_EVERY = {}


def domestic(team_id, comps=None):
    """Championnat national d'une équipe et ses forces dans ce championnat (attaque, défense, relatives à la moyenne).

    On regarde TOUS les championnats suivis, pas seulement ceux de l'équipe analysée : l'adversaire européen vient d'ailleurs."""
    if not _EVERY:
        _EVERY.update({f.stem: c.read(f, {"matches": []}) for f in sorted((c.DATA / "_matches").glob("*.json"))})
    comps = _EVERY
    best = None
    for code in LEVEL:
        done = [m for m in (comps.get(code) or {}).get("matches", []) if m["status"] == "FINISHED" and m["home_goals"] is not None]
        mine = [m for m in done if team_id in (m["home_id"], m["away_id"])]
        if len(done) >= 20 and mine and (best is None or len(mine) > best[4]):
            avg = sum(m["home_goals"] + m["away_goals"] for m in done) / len(done) / 2
            gf = sum(m["home_goals"] if m["home_id"] == team_id else m["away_goals"] for m in mine)
            ga = sum(m["away_goals"] if m["home_id"] == team_id else m["home_goals"] for m in mine)
            n = len(mine)
            best = (code, LEVEL[code], (gf + SHRINK * avg) / (n + SHRINK) / avg, (ga + SHRINK * avg) / (n + SHRINK) / avg, n)
    return best


OTHER_LEVEL = 0.66   # championnat non suivi (Belgique, Pays-Bas, etc.) : pris au niveau des plus modestes de la liste


def level_of(team_id, comps):
    d = domestic(team_id, comps)
    return d[1] if d else OTHER_LEVEL


def quality(team_id, scorers=None):
    """Qualité des occasions, efficacité devant le but, gardien et défense, dépendance aux buteurs.

    Buts attendus (xG) : somme de la qualité des occasions. Marquer plus que ses xG = réussite (ou chance) devant le but ;
    encaisser moins que les xG subis = gardien et défense qui sauvent des buts. Calculé sur le championnat national."""
    d = domestic(team_id)
    if not d:
        return None
    code = d[0]
    stats = matchstats.load(code)
    rows = []
    for m in _EVERY[code]["matches"]:
        x = stats.get(str(m.get("id")))
        if not x or x["xg"][0] is None or team_id not in (m["home_id"], m["away_id"]) or m["home_goals"] is None:
            continue
        h = m["home_id"] == team_id
        g = lambda pair: (pair[0], pair[1]) if h else (pair[1], pair[0])
        rows.append({"gf": g((m["home_goals"], m["away_goals"]))[0], "ga": g((m["home_goals"], m["away_goals"]))[1],
                     "xgf": g(x["xg"])[0], "xga": g(x["xg"])[1], "sf": g(x["shots"])[0] or 0, "sa": g(x["shots"])[1] or 0,
                     "tf": g(x["on_target"])[0] or 0, "ta": g(x["on_target"])[1] or 0})
    out = {"competition": code, "matches": len(rows)}
    if len(rows) >= 4:
        n = len(rows)
        tot = lambda k: sum(r[k] for r in rows)
        out.update({"xg_for": round(tot("xgf") / n, 2), "xg_against": round(tot("xga") / n, 2),
                    "goals_for": round(tot("gf") / n, 2), "goals_against": round(tot("ga") / n, 2),
                    "shots_for": round(tot("sf") / n, 1), "shots_against": round(tot("sa") / n, 1),
                    "on_target_for": round(tot("tf") / n, 1), "on_target_against": round(tot("ta") / n, 1),
                    "finishing": round(tot("gf") - tot("xgf"), 1),        # positif : marque plus que ses occasions ne le laissent attendre
                    "goals_prevented": round(tot("xga") - tot("ga"), 1),  # positif : gardien et défense sauvent des buts
                    "save_pct": round(100 * (1 - tot("ga") / tot("ta")), 1) if tot("ta") else None})
    agg = {}
    for sc in scorers or []:
        agg[sc["player"]] = agg.get(sc["player"], 0) + (sc.get("goals") or 0)
    goals = sorted(agg.items(), key=lambda kv: -kv[1])
    total = sum(v for _, v in goals)
    if total >= 8:
        out["depth"] = {"top_scorer": goals[0][0], "top1_pct": round(100 * goals[0][1] / total), "top3_pct": round(100 * sum(v for _, v in goals[:3]) / total),
                        "scorers": sum(1 for _, v in goals if v), "note": "sur les buteurs connus du classement des buteurs"}
    return out


_FITS = {}


def fitted(code, comp):
    """Forces des équipes d'une compétition, calculées une fois par passage (buts et buts attendus mélangés)."""
    if code not in _FITS:
        done = [m for m in comp["matches"] if m["status"] == "FINISHED" and m["home_goals"] is not None]
        stats = matchstats.load(code)
        coach = CTX.get("coach_changes") or {}
        old = (lambda t, d: 0.5 if t in coach and d[:10] < coach[t] else 1.0) if coach else None   # avant un changement d'entraîneur : demi-poids
        _FITS[code] = (goalmodel.fit(goalmodel.with_xg(done, stats, goalmodel.XG_WEIGHT), c.iso(c.NOW), old_weight=old),
                       sum(1 for m in done if (stats.get(str(m["id"])) or {}).get("xg")), len(done))
    return _FITS[code]


def team_scores(team_id):
    """Scores d'une équipe, toutes compétitions suivies, du plus ancien au plus récent : sert à décrire son style."""
    domestic(team_id)   # charge toutes les compétitions
    rows = []
    for comp in _EVERY.values():
        for m in comp["matches"]:
            if m["status"] == "FINISHED" and m["home_goals"] is not None and team_id in (m["home_id"], m["away_id"]):
                rows.append((m["utc_date"], (m["home_goals"], m["away_goals"]) if m["home_id"] == team_id else (m["away_goals"], m["home_goals"])))
    return [r[1] for r in sorted(rows)]


def model(code, home_id, away_id, comps, f_home=1.0, f_away=1.0):
    """Probabilités à 90 minutes : forces des deux équipes (adversaires pris en compte, buts attendus, domicile propre),
    niveau des championnats en Europe, puis style de jeu des deux équipes."""
    comp = comps.get(code)
    fit, with_xg, n_done = fitted(code, comp) if comp else (None, 0, 0)
    if not fit:
        return {"available": False, "reason": "trop peu de matchs joués dans cette compétition pour estimer"}
    if home_id not in fit["att"] or away_id not in fit["att"]:
        return {"available": False, "reason": "une des deux équipes n'a aucun match dans cette compétition"}
    done = [m for m in comp["matches"] if m["status"] == "FINISHED" and m["home_goals"] is not None]
    avg_home, avg_away = fit["mu_h"], fit["mu_a"]
    att_h, def_h, n_h = fit["att"][home_id], fit["dfn"][home_id], fit["played"][home_id]
    att_a, def_a, n_a = fit["att"][away_id], fit["dfn"][away_id], fit["played"][away_id]
    # Compétition entre clubs de championnats différents (Ligue des champions) : quelques matchs européens ne
    # suffisent pas à situer une équipe. On y ajoute sa force en championnat, ramenée au niveau de ce championnat.
    levels = None
    if code not in LEVEL:
        ids = {t for m in done for t in (m["home_id"], m["away_id"])}
        dom = {t: d for t in ids if (d := domestic(t, comps))}
        if home_id in dom and away_id in dom and len(dom) >= 8:
            norm_a = sum(d[2] * d[1] for d in dom.values()) / len(dom)   # moyenne du plateau, pour rester centré sur 1
            norm_d = sum(d[3] / d[1] for d in dom.values()) / len(dom)

            def blend(tid, att, dfn, n):
                c_, lv, a_dom, d_dom, n_dom = dom[tid]
                w = n / (n + EURO_PRIOR)
                return (w * att + (1 - w) * a_dom * lv / norm_a, w * dfn + (1 - w) * d_dom / lv / norm_d,
                        {"league": c_, "level": lv, "domestic_matches": n_dom, "european_weight_pct": round(100 * w)})
            att_h, def_h, lh_info = blend(home_id, att_h, def_h, n_h)
            att_a, def_a, la_info = blend(away_id, att_a, def_a, n_a)
            levels = {"home": lh_info, "away": la_info}
    shift = fit["home"].get(home_id, 0.0) / 2    # avantage du terrain propre à l'équipe qui reçoit
    lh = max(0.15, avg_home * att_h * def_a + shift) * f_home
    la = max(0.15, avg_away * att_a * def_h - shift) * f_away
    grid = goalmodel.grid(lh, la)
    pct = lambda cond: round(100 * sum(v for (h, a), v in grid.items() if cond(h, a)), 1)
    probs = [pct(lambda h, a: h > a) / 100, pct(lambda h, a: h == a) / 100, pct(lambda h, a: h < a) / 100]
    # Touche de style : deux équipes habituées aux matchs serrés rendent le résultat plus incertain ;
    # deux équipes aux matchs tranchés rendent le favori plus sûr.
    sh, sa = goalmodel.style_of(team_scores(home_id)), goalmodel.style_of(team_scores(away_id))
    style = None
    if sh and sa:
        new, gamma = goalmodel.apply_style(probs, sh["close_pct"] / 100, sa["close_pct"] / 100)
        style = {"home": sh, "away": sa, "before": {"home_win": round(100 * probs[0], 1), "draw": round(100 * probs[1], 1), "away_win": round(100 * probs[2], 1)},
                 "effect": "résultat plus incertain" if gamma < 0.97 else "favori renforcé" if gamma > 1.03 else "presque neutre"}
        probs = new
    # « Les deux marquent » : profils des deux équipes, seulement pour un match de leur championnat (là où la
    # correction a été réglée).
    both, matchup = pct(lambda h, a: h > 0 and a > 0), None
    if code in LEVEL:
        ph, pa = btts.profile(home_id, code, comp["matches"]), btts.profile(away_id, code, comp["matches"])
        if ph and pa:
            raw = both
            both, past = btts.adjust(raw, ph, pa)
            matchup = {"home": ph, "away": pa, "past": past, "model_pct": raw}
    return {
        "available": True, "kind": "estimation",
        "method": "modèle de buts tenant compte de la force des adversaires, des buts attendus (qualité des occasions), "
                  "de l'avantage du terrain et du style de jeu des deux équipes.",
        "confidence": "moyen" if min(n_h, n_a) >= 10 else "faible",
        "matches_used": {"home": n_h, "away": n_a}, "levels": levels, "style": style,
        "xg_coverage": {"matches": n_done, "with_xg": with_xg},
        "expected_goals": {"home": round(lh, 2), "away": round(la, 2)},
        "home_win": round(100 * probs[0], 1), "draw": round(100 * probs[1], 1), "away_win": round(100 - round(100 * probs[0], 1) - round(100 * probs[1], 1), 1),
        "over_2_5": pct(lambda h, a: h + a > 2), "both_score": both, "matchup": matchup,
        "home_clean_sheet": pct(lambda h, a: a == 0), "away_clean_sheet": pct(lambda h, a: h == 0),
        "likely_scores": [{"home": h, "away": a, "probability": round(100 * v, 1)}
                          for (h, a), v in sorted(grid.items(), key=lambda kv: -kv[1])[:5]],
        # Grille des scores de 0-0 à 4-4 (lignes : buts à domicile, colonnes : buts à l'extérieur), en %.
        "score_grid": [[round(100 * grid[(h, a)], 1) for a in range(5)] for h in range(5)],
    }


def ranks(standings, comps):
    """Rang actuel de chaque équipe dans le championnat (compétition de 24 équipes au plus)."""
    for code in comps:
        tables = standings.get(code, {}).get("tables") or []
        if tables and 0 < len(tables[0]["table"]) <= 24:
            return {r["team_id"]: r["position"] for r in tables[0]["table"]}
    return None


STARTED = time.monotonic()
OPP_PRESS_BUDGET = int(os.environ.get("OPP_PRESS_BUDGET", "150"))   # secondes par passage pour la presse des adversaires
CTX = {"sims": {}, "base": None}  # simulations de fin de saison et repères, calculés une fois par passage


def stake_for(team_id, m):
    """Enjeu réel du match pour une équipe : (valeur, explication), ou None si non calculable."""
    if m.get("code"):
        try:
            mid = int(m["key"][3:])
        except ValueError:
            return None
        v, raw, _ = sim_season.stake(CTX["sims"].get(m["code"]), team_id, mid, m["round"] if is_knockout(m) else None)
        return (v, raw) if v is not None else None
    r = (m.get("round") or "").lower()
    for word, key in (("semi", "SEMI_FINALS"), ("quarter", "QUARTER_FINALS"), ("16", "LAST_16"), ("32", "LAST_32"), ("final", "FINAL")):
        if word in r:
            return sim_season.KNOCKOUT[key], f"match à élimination directe ({m['round']}) : une défaite met fin au parcours"
    return None


def priority_for(m, todo, stakes):
    """Ce match passe-t-il après un autre, plus important, dans les 4 jours ?"""
    mine = stakes.get(m["key"])
    if not mine:
        return None
    near = [(stakes[o["key"]][0], o) for o in todo if o["key"] != m["key"] and stakes.get(o["key"])
            and abs(c.parse(o["kickoff"]) - c.parse(m["kickoff"])) <= timedelta(days=4)]
    bigger = [x for x in near if x[0] > mine[0]]
    if not bigger:
        return 100, "aucun match à plus fort enjeu dans les 4 jours"
    top = max(bigger, key=lambda x: x[0])
    return max(30, 100 - (top[0] - mine[0])), f"match à plus fort enjeu tout proche : {top[1]['opponent']} ({top[1]['competition']})"


def team_play(tdir, af_id):
    """Note collective sur les 16 critères : moyenne des joueurs, pondérée par le temps de jeu, 3 derniers matchs notés."""
    season = c.NOW.year if c.NOW.month >= 7 else c.NOW.year - 1
    matches = [m for m in c.read(tdir / "ratings.json", {}).get("matches", []) if m["season"] == season][-scores.RECENT:]
    num = den = 0
    for m in matches:
        for p in m["players"]:
            if p["overall"].get("value") is not None:
                num += p["overall"]["value"] * p["minutes"]
                den += p["minutes"]
    return {"value": num / den, "matches": len(matches)} if den else None


_DOM = {}
_SHOTS = {}
# Buts attendus estimés d'après les tirs, quand la source habituelle n'en donne pas (coupes d'Europe, matchs très récents).
# Coefficients ajustés le 2026-12-07 sur 653 matchs où l'on a les deux : environ 60 % de la variation expliquée,
# écart typique 0,44 but par équipe et par match. Les tirs hors surface n'apportaient rien de plus.
XG_PER_SHOT_IN_BOX, XG_PER_SHOT_ON_TARGET = 0.106, 0.128


def shots_of(team_id):
    """Tirs par date de match pour une équipe (feuilles APIfootball rangées dans data/_smdb)."""
    if team_id not in _SHOTS:
        tid = (c.read(c.DATA / "_smdb" / "index.json", {}).get("teams") or {}).get(str(team_id))
        db = c.read(c.DATA / "_smdb" / f"{tid}.json", {}) if tid else {}
        _SHOTS[team_id] = {e["date"]: e["shots"] for e in (db.get("matches") or {}).values() if e.get("shots")}
    return _SHOTS[team_id]


def xg_from_shots(team_id, opp_id, date):
    """(buts attendus pour, contre) estimés d'après les tirs du match, ou None."""
    day = date[:10]
    near = [day, (c.parse(date) - timedelta(days=1)).strftime("%Y-%m-%d"), (c.parse(date) + timedelta(days=1)).strftime("%Y-%m-%d")]
    for t, flip in ((team_id, False), (opp_id, True)):
        sh = next((shots_of(t)[d] for d in near if d in shots_of(t)), None) if t else None
        if sh:
            est = [round(XG_PER_SHOT_IN_BOX * sh["in"][i] + XG_PER_SHOT_ON_TARGET * sh["on"][i], 2) for i in (0, 1)]
            return (est[1], est[0]) if flip else (est[0], est[1])
    return None


def enrich(team_id, results):
    """Ajoute à chaque match ce qu'il faut pour juger la forme au-delà du score : buts attendus (qualité des
    occasions, quand la source les donne) et niveau de l'adversaire (attaque et défense dans son championnat,
    corrigées par le niveau de ce championnat). Modifie et renvoie la liste."""
    dom = lambda t: _DOM[t] if t in _DOM else _DOM.setdefault(t, domestic(t))
    mine = dom(team_id)
    my_level = mine[1] if mine else OTHER_LEVEL
    for r in results:
        if "opp_att" in r:
            continue
        stats = matchstats.load(r["competition"]) if r["competition"] in LEVEL else {}
        x = (stats.get(str(r.get("id"))) or {}).get("xg") or [None, None]
        if None not in x:
            r["xg_for"], r["xg_against"] = (x[0], x[1]) if r["home"] else (x[1], x[0])
        elif (est := xg_from_shots(team_id, r.get("opponent_id"), r["date"])):
            r["xg_for"], r["xg_against"] = est
            r["xg_estimated"] = True
        d = dom(r["opponent_id"]) if r.get("opponent_id") else None
        lvl = (d[1] if d else OTHER_LEVEL) / my_level         # > 1 : adversaire d'un championnat plus relevé
        r["opp_att"] = round((d[2] if d else 1.0) * lvl, 3)    # buts qu'il marque, rapportés à la moyenne
        r["opp_dfn"] = round((d[3] if d else 1.0) / lvl, 3)    # buts qu'il encaisse, rapportés à la moyenne
        r["opp_known"] = bool(d)
    return results


def recent_count(results, days=14):
    limit = c.iso(c.NOW - timedelta(days=days))
    return sum(1 for r in results if r["date"] >= limit)


def rest_and_trip(team_id, comps, kickoff):
    """Jours de repos avant ce match, diminués de 1,5 si le match précédent était un déplacement européen
    à moins de 4,5 jours (voyage, retour tardif). Renvoie (repos compté, repos réel, déplacement ?)."""
    rest = scores.rest_days(team_id, comps, kickoff)
    if rest is None or not kickoff:
        return rest, rest, False
    domestic(team_id)
    prev = max((m for comp_code, comp in _EVERY.items() for m in [dict(x, _code=comp_code) for x in comp["matches"]]
                if team_id in (m["home_id"], m["away_id"]) and m["utc_date"] < kickoff
                and m["status"] not in ("POSTPONED", "CANCELLED", "SUSPENDED")), key=lambda m: m["utc_date"], default=None)
    trip = bool(prev and prev["_code"] not in LEVEL and prev["away_id"] == team_id and rest <= 4.5)
    return (max(0.5, rest - 1.5) if trip else rest), rest, trip


def note_trip(motiv, real, trip):
    """Précise dans le détail de la fraîcheur qu'un déplacement européen a été compté."""
    if trip:
        for comp_ in motiv.get("components", []):
            if comp_["key"] == "freshness":
                comp_["raw"] = f"{real} jours de repos réels, comptés comme {max(0.5, real - 1.5)} : déplacement européen à l'extérieur juste avant"
    return motiv


def profile(team_id, results, comps, standings, stand, knockout, events, kickoff, players=None, af_id=None,
            stake=None, priority=None, play=None, absent=None, load=None):
    """Forme globale, motivation pour ce match et statistiques de victoire d'une équipe."""
    rest, real_rest, trip = rest_and_trip(team_id, comps, kickoff)
    envie = scores.desire(players)
    if envie is None:  # équipe non suivie : on utilise ses matchs de la saison présents en base, s'il y en a
        envie = ratings.team_desire(af_id)
    return {"form_score": scores.form_score(enrich(team_id, results), scores.league_average(comps), players, play, CTX["base"],
                                            recent_count(results), absent, load),
            "motivation": note_trip(scores.motivation(results, stand, knockout, events, rest, envie, stake, priority), real_rest, trip),
            "win_stats": scores.win_stats(results, ranks(standings, comps)),
            "rest_days": real_rest, "european_trip": trip}


def is_knockout(m):
    return m["code"] is None or m["round"] not in (None, "REGULAR_SEASON", "LEAGUE_STAGE")


def recent_events(tdir, impacts=("fort", "moyen")):
    limit = c.iso(c.NOW - EVENT_WINDOW)
    return [e for e in c.read(tdir / "events.json", {"events": []})["events"]
            if e["last_date"] >= limit and e["impact"] in impacts]


def brief(e):
    return {"cle": e["key"], "categorie": e["category"], "personnes": e["persons"], "resume": e["summary_fr"],
            "ton": e["tone"], "impact": e["impact"], "confirme": e["confirmed"], "fiabilite": e["reliability"],
            "date": e["last_date"][:10], "nb_sources": e["source_count"]}


def digest(obj):
    return hashlib.sha1(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]


def narrate(previous, facts, key, prompt, schema, urgent=False, cap="élevé", allowed=None):
    """Rédige le texte IA seulement si les faits ont changé, et pas plus souvent que REWRITE_AFTER."""
    old = (previous or {}).get("narrative")
    if old and not old.get("available"):
        old = None
    h = digest(key)
    if old and old.get("facts_hash") == h:
        return old
    if old and not urgent and c.parse(old["generated_at"]) > c.NOW - REWRITE_AFTER:
        return old
    if not analyze.KEY:
        return old or {"available": False, "reason": "clé IA absente"}
    try:
        text, used = analyze.ask(prompt + "\n\nDonnées :\n" + json.dumps(facts, ensure_ascii=False), schema)
    except (analyze.QuotaError, RuntimeError) as e:
        print(f"texte IA non produit ({e})")
        return old or {"available": False, "reason": "IA indisponible à ce passage"}
    levels = ["faible", "moyen", "élevé"]
    if levels.index(text["confiance"]) > levels.index(cap):  # l'IA ne peut pas être plus sûre que les données
        text["confiance_note"] = (f"L'IA proposait « {text['confiance']} » ; ramené à « {cap} » "
                                  "car les données disponibles ne permettent pas davantage.")
        text["confiance"] = cap
    if allowed is not None:  # joueurs clés : uniquement des joueurs présents dans les données
        ok = {news.normalize(n) for n in allowed}
        text["joueurs_cles"] = [n for n in text.get("joueurs_cles", []) if news.normalize(n) in ok]
    return {"available": True, "kind": "opinion rédigée par IA à partir des faits ci-dessus",
            "model": used, "generated_at": c.iso(c.NOW), "facts_hash": h, **text}


def save(path, content):
    """N'écrit (et ne change l'heure de mise à jour) que si le contenu a réellement changé."""
    old = c.read(path, None)
    if old and {k: v for k, v in old.items() if k != "updated_at"} == content:
        return
    c.write(path, {**content, "updated_at": c.iso(c.NOW)})


# ---------- diagnostic de l'équipe ----------

def coach_name(tdir, af_id):
    """Entraîneur actuel : d'abord la dernière feuille de match de la saison, sinon l'effectif officiel."""
    for f in reversed(sorted((tdir / "match_stats").glob("*.json"))):
        for lu in c.read(f, {}).get("lineups", []):
            if lu["team"]["id"] == af_id and (lu.get("coach") or {}).get("name"):
                return lu["coach"]["name"], True
    return c.read(tdir / "squad.json", {}).get("coach"), False


def coach_motivation(events_all, coach):
    if not coach:
        return {"value": None, "reason": "entraîneur non identifié dans les données"}
    surname = news.normalize(coach).split()[-1]
    said = [e for e in events_all if e["category"] == "declaration" and e["confirmed"]
            and any(surname in news.normalize(p).split() for p in e["persons"])]
    if len(said) < 3:
        return {"value": None, "reason": f"moins de 3 déclarations confirmées de {coach} sur 14 jours"}
    pos = sum(e["tone"] == "positif" for e in said)
    neg = sum(e["tone"] == "negatif" for e in said)
    return {"value": round(50 + 50 * (pos - neg) / len(said)), "kind": "estimation", "confidence": "faible",
            "definition": "ton des déclarations publiques confirmées sur 14 jours (50 = neutre), jugé par IA sur les titres",
            "declarations": len(said), "positives": pos, "negatives": neg}


def diagnose(team, tdir, comps, standings, results, next_match=None, extra=None):
    extra = extra or {}
    limit = c.iso(c.NOW - EVENT_WINDOW)
    events_all = [e for e in c.read(tdir / "events.json", {"events": []})["events"] if e["last_date"] >= limit]
    strong = [e for e in events_all if e["impact"] in ("fort", "moyen")]
    ratings = c.read(tdir / "ratings.json", {})
    season = str(c.NOW.year if c.NOW.month >= 7 else c.NOW.year - 1)
    players = ratings.get("players_by_season", {}).get(season, [])
    coach, coach_current = coach_name(tdir, team.get("af_id"))
    scorers = []
    for code in comps:
        for s in c.read(c.DATA / "_scorers" / f"{code}.json", {"scorers": []})["scorers"]:
            if s["team_id"] == team["fd_id"]:
                scorers.append({**{k: s[k] for k in ("player", "goals", "assists", "played")}, "competition": code})
    nxt = None
    if next_match:
        stand = standing(next_match["code"], team["fd_id"], standings) if next_match["code"] else None
        nxt = {"opponent": next_match["opponent"], "kickoff": next_match["kickoff"],
               "competition": next_match["competition"], "home": next_match["home"],
               **scores.motivation(results, stand, is_knockout(next_match), events_all,
                                   rest_and_trip(team["fd_id"], comps, next_match["kickoff"])[0], scores.desire(players),
                                   extra.get("stake"), extra.get("priority"))}
    facts = {
        "team": team["name"],
        "breaking": lineups.breaking([e for e in events_all if e["impact"] == "fort"], None, None, None, team["name"], ""),
        "form_score": scores.form_score(enrich(team["fd_id"], results), scores.league_average(comps), players, extra.get("play"),
                                        CTX["base"], recent_count(results)),
        "season_outlook": {code: {"competition": comps[code].get("name", code),
                                  "goals": sim_season.outlook(CTX["sims"].get(code), team["fd_id"])}
                           for code in comps if sim_season.outlook(CTX["sims"].get(code), team["fd_id"])},
        "motivation_next": nxt,
        "win_stats": scores.win_stats(results, ranks(standings, comps)),
        "standings": {code: standing(code, team["fd_id"], standings) for code in comps},
        "form_last5": form(results),
        "form_home_last5": form([r for r in results if r["home"]]),
        "form_away_last5": form([r for r in results if not r["home"]]),
        "season_record": {"played": len(results), "sequence": "".join(r["result"] for r in results),
                          "goals_for": sum(r["goals_for"] for r in results),
                          "goals_against": sum(r["goals_against"] for r in results)},
        "scorers": sorted(scorers, key=lambda s: -s["goals"]),
        "quality": quality(team["fd_id"], scorers),
        "style": goalmodel.style_of(team_scores(team["fd_id"])),
        "players_in_form": ([{k: p[k] for k in ("name", "position", "form_matches", "form_overall",
                                                "form_provider_rating", "goals", "assists")}
                             for p in sorted(players, key=lambda p: -(p["form_overall"] or 0))[:8]]
                            if players else None),
        "players_note": None if players else "aucun match de la saison en cours n'a encore été noté",
        "absences": [brief(e) for e in events_all if e["category"] in ("blessure", "suspension")],
        "internal_issues": [brief(e) for e in strong if e["category"] in ("discipline", "vie_du_groupe")],
        "contracts": [brief(e) for e in strong if e["category"] == "contrat_transfert"],
        "staff": {"coach": coach,
                  "coach_source": None if not coach else ("dernière feuille de match" if coach_current else "effectif officiel"),
                  "criterion_14_coach_motivation": coach_motivation(events_all, coach),
                  "criterion_15_assistant_motivation": {
                      "value": None, "reason": "aucune déclaration publique de l'adjoint dans la presse suivie"}},
        # Impact des annonces : chaque annonce notable et ce qu'elle a changé, ou non.
        "announcements": [{**brief(e), "decision": (
            "prise en compte dans l'analyse" if e["confirmed"] else
            "non confirmée : n'a rien modifié"), "pourquoi": e["why_fr"],
            "sources": [{k: s[k] for k in ("media", "reliability", "published_at", "link")} for s in e["sources"][:4]]}
            for e in strong],
        "minor_announcements": sum(e["impact"] == "faible" for e in events_all),
    }
    key = {"standings": facts["standings"], "form": (facts["form_last5"] or {}).get("sequence"),
           "events": sorted((e["key"], e["confirmed"], e["impact"]) for e in strong),
           "players": facts["players_in_form"], "form": facts["form_score"].get("value"),
           "motivation": (nxt or {}).get("value")}
    path = tdir / "diagnosis.json"
    narrative = narrate(c.read(path, None), facts, key,
                        f"Tu es analyste football. Rédige le diagnostic actuel de {team['name']}.\n" + RULES,
                        DIAG_SCHEMA, cap="élevé" if players else "moyen")
    save(path, {"team": team["name"], "sources": "football-data.org, api-football.com, presse (voir chaque annonce)",
                "facts": facts, "narrative": narrative})


# ---------- matchs à venir ----------

def upcoming_matches(team, tdir):
    out = []
    for m in c.read(tdir / "matches.json", {"matches": []})["matches"]:
        if m["status"] in ("SCHEDULED", "TIMED"):
            home = m["home"]["id"] == team["fd_id"]
            opp = m["away"] if home else m["home"]
            out.append({"key": f"fd-{m['fd_id']}", "kickoff": m["utc_date"], "code": m["competition"],
                        "competition": m["competition_name"], "round": m.get("stage"), "home": home,
                        "opponent": opp["name"], "opponent_fd_id": opp["id"]})
    fd_days = {m["utc_date"][:10] for m in c.read(tdir / "matches.json", {"matches": []})["matches"]}
    for fid, fx in c.read(tdir / "af_fixtures.json", {}).items():
        if fx["status"] not in ("NS", "TBD"):
            continue
        if fx["utc_date"][:10] in fd_days:
            continue  # déjà connu par football-data.org
        home = fx["home"]["id"] == team.get("af_id")
        out.append({"key": f"af-{fid}", "kickoff": fx["utc_date"], "code": None, "competition": fx["league"],
                    "round": fx.get("round"), "home": home,
                    "opponent": (fx["away"] if home else fx["home"])["name"], "opponent_fd_id": None})
    out.sort(key=lambda m: m["kickoff"])
    return [m for m in out if c.parse(m["kickoff"]) <= c.NOW + HORIZON][:MAX_UPCOMING]


def find_domestic(name, standings, own_code):
    """Retrouve un adversaire de coupe dans le championnat couvert, par son nom."""
    for code, comp in standings.items():
        if code != own_code:
            continue
        for t in comp["tables"]:
            for r in t["table"]:
                if same_team(r["team"], name):
                    return r["team_id"]
    return None


def preview(team, tdir, m, comps, standings, results, first, players=None, extra=None):
    extra = extra or {}
    path = tdir / "upcoming" / f"{m['key']}.json"
    old = c.read(path, None)
    kickoff = c.parse(m["kickoff"])
    freeze_at = kickoff - FREEZE
    if old and old.get("frozen"):
        return
    if c.NOW >= freeze_at:
        if old:  # on fige la dernière version produite avant l'heure limite, sans y toucher
            old["frozen"], old["frozen_at"] = True, c.iso(freeze_at)
            c.write(path, old)
        else:
            c.write(path, {"key": m["key"], "kickoff": m["kickoff"], "competition": m["competition"],
                           "opponent": m["opponent"], "home": m["home"], "frozen": True,
                           "frozen_at": c.iso(freeze_at), "updated_at": None,
                           "note": "Aucune analyse n'avait été produite avant l'heure du gel."})
        return

    def size(code):
        tables = standings.get(code, {}).get("tables") or [{"table": []}]
        return len(tables[0]["table"])
    domestic = next((code for code in comps if 0 < size(code) <= 24), None)
    code, opp_id, cup = m["code"], m["opponent_fd_id"], False
    if code is None:  # coupe nationale : on se rabat sur le championnat si l'adversaire y joue
        cup, code = True, domestic
        opp_id = find_domestic(m["opponent"], standings, domestic) if domestic else None
    # L'adversaire est jugé sur TOUS ses matchs connus (son championnat compris), pas seulement sur les compétitions
    # qu'il partage avec l'équipe analysée : sinon un adversaire européen n'était vu que sur ses matchs de coupe d'Europe.
    if not _EVERY:
        _EVERY.update({f.stem: c.read(f, {"matches": []}) for f in sorted((c.DATA / "_matches").glob("*.json"))})
    opp_own = {k: v for k, v in _EVERY.items()
               if opp_id and any(opp_id in (x["home_id"], x["away_id"]) for x in v["matches"])} or comps
    opp_results = scores.team_results(opp_id, opp_own) if opp_id else []
    if opp_id and code:
        home_id, away_id = (team["fd_id"], opp_id) if m["home"] else (opp_id, team["fd_id"])
        estimate = model(code, home_id, away_id, comps)
        if estimate["available"] and cup:
            estimate["confidence"] = "faible"
            estimate["method"] += " Match de coupe estimé d'après le championnat : indication seulement."
    else:
        estimate = {"available": False,
                    "reason": "adversaire absent des compétitions couvertes par les données gratuites"}

    opp_dir = c.DATA / "_opponents" / news.normalize(m["opponent"]).replace(" ", "-")
    # La presse de l'adversaire n'est suivie que pour le prochain match, et seulement tant que le temps alloué
    # à ce passage n'est pas écoulé : avec beaucoup d'équipes, cette étape devenait la plus longue de la collecte.
    if first and time.monotonic() - STARTED < OPP_PRESS_BUDGET:
        pseudo = {"slug": str(opp_dir.relative_to(c.DATA)), "name": m["opponent"],
                  "news_query": f'"{m["opponent"]}"'}
        try:
            news.collect_team(pseudo, c.read(c.TEAMS_FILE.parent / "sources.json", {}))
            if analyze.KEY:
                analyze.analyze_team(pseudo, [], max_calls=2)
        except Exception as e:
            print(f"presse adversaire non mise à jour ({type(e).__name__} {e})")
    scorers = sorted(({"player": x["player"], "goals": x["goals"], "assists": x["assists"], "played": x.get("played"), "competition": code_}
                      for code_ in comps
                      for x in c.read(c.DATA / "_scorers" / f"{code_}.json", {"scorers": []})["scorers"]
                      if x["team_id"] == team["fd_id"]), key=lambda x: -(x["goals"] or 0))
    opp_scorers = sorted(({"player": x["player"], "goals": x["goals"], "assists": x["assists"], "played": x.get("played"), "competition": code_}
                          for code_ in opp_own
                          for x in c.read(c.DATA / "_scorers" / f"{code_}.json", {"scorers": []})["scorers"]
                          if opp_id and x["team_id"] == opp_id), key=lambda x: -(x["goals"] or 0))
    # Absents officiels (blessés, suspendus), publiés la veille et le jour du match.
    missing = lineups.absences(tdir, m, team.get("af_id"), scorers, opp_scorers, results, opp_results,
                               fd_ids=(team["fd_id"], opp_id))
    # Composition officielle : un fait, qui peut corriger l'estimation.
    lu = lineups.load(tdir, m) or lineups.from_sportmonks(m, team.get("af_id"), (team["fd_id"], opp_id))
    af_team = team.get("af_id") or -2
    team_lu = opp_lu = None
    if lu:
        usual = None if str(lu.get("source", "")).startswith(("sportmonks", "apifootball")) else lineups.usual_starters(players)   # identifiants différents
        team_lu = lineups.check(lu, af_team, True, scorers, sum(r["goals_for"] for r in results), usual)
        opp_lu = lineups.check(lu, af_team, False, opp_scorers, sum(r["goals_for"] for r in opp_results))
    f_team, f_opp = (team_lu or {}).get("factor", 1.0), (opp_lu or {}).get("factor", 1.0)
    d_team = d_opp = 1.0
    why = "composition officielle : buts attendus réduits de la moitié de la part des buts marquée par les cadres non titulaires"
    if not lu and missing:  # avant la composition, la liste officielle des absents corrige déjà l'estimation
        f_team, f_opp = missing["team"]["factor"], missing["opponent"]["factor"]
        d_team, d_opp = missing["team"]["factor_defense"], missing["opponent"]["factor_defense"]
        why = ("liste officielle des absents : chaque absent pèse selon sa part des buts, corrigée par ce que l'équipe "
               "fait réellement sans lui et par les matchs qu'il a déjà manqués")
    # Les buts d'une équipe dépendent de son attaque (ses absents) et de la défense d'en face (les absents adverses).
    g_team, g_opp = round(f_team * d_opp, 3), round(f_opp * d_team, 3)
    if estimate["available"] and (abs(g_team - 1) >= 0.005 or abs(g_opp - 1) >= 0.005):
        before = {k: estimate[k] for k in ("home_win", "draw", "away_win")}
        fh, fa = (g_team, g_opp) if m["home"] else (g_opp, g_team)
        hid, aid = (team["fd_id"], opp_id) if m["home"] else (opp_id, team["fd_id"])
        estimate = {**model(code, hid, aid, comps, fh, fa), "confidence": "faible",
                    "adjustment": {"before": before, "factor_home": fh, "factor_away": fa,
                                   "reason": why}}
    opp_events = recent_events(opp_dir) if (opp_dir / "events.json").exists() else None
    own_events = recent_events(tdir)

    # Adversaire hors des championnats couverts : on va chercher son bilan dans la source de secours.
    fb = fallback.load(m["opponent"], opp_dir) if not opp_id else None
    knockout = is_knockout(m)
    team_stand = standing(m["code"], team["fd_id"], standings) if m["code"] else None
    opp_stand = standing(code, opp_id, standings) if (opp_id and code) else None
    # Identifiant de l'adversaire chez le second fournisseur, connu dès que le match entre dans sa fenêtre de 3 jours.
    opp_af = next(((fx["away"] if fx["home"]["id"] == team.get("af_id") else fx["home"])["id"]
                   for fx in c.read(tdir / "af_fixtures.json", {}).values() if fx["utc_date"][:10] == m["kickoff"][:10]), None)
    team_prof = profile(team["fd_id"], results, comps, standings, team_stand, knockout,
                        recent_events(tdir, ("fort", "moyen", "faible")), m["kickoff"], players,
                        stake=extra.get("stake"), priority=extra.get("priority"), play=extra.get("play"),
                        absent=(missing or {}).get("team"), load=extra.get("load"))
    opp_prof = profile(opp_id, opp_results, opp_own, standings, None if cup else opp_stand, knockout,
                       recent_events(opp_dir, ("fort", "moyen", "faible")) if (opp_dir / "events.json").exists() else None,
                       m["kickoff"], af_id=opp_af, stake=stake_for(opp_id, m),
                       absent=(missing or {}).get("opponent")) if opp_id else None
    alerts = lineups.breaking(recent_events(tdir, ("fort",)),
                              recent_events(opp_dir, ("fort",)) if (opp_dir / "events.json").exists() else None,
                              team_lu, opp_lu, team["name"], m["opponent"])
    if fb and fb.get("available"):
        opp_stand = fb["standing"]
        opp_prof = {"form_score": {"value": None, "components": [],
                                   "reason": "la source de secours ne donne pas la date des matchs : forme récente non calculable"},
                    "motivation": scores.motivation([], None, knockout, recent_events(opp_dir, ("fort", "moyen", "faible"))
                                                    if (opp_dir / "events.json").exists() else None, None,
                                                    stake=stake_for(None, m)),
                    "win_stats": fb["win_stats"], "rest_days": None}
    fair = {"form": scores.comparable((team_prof or {}).get("form_score"), (opp_prof or {}).get("form_score"), "moyen"),
            "motivation": scores.comparable((team_prof or {}).get("motivation"), (opp_prof or {}).get("motivation"))}
    # Forme et motivation entrent dans le calcul. On part du modèle de buts, puis on déplace les buts attendus
    # selon l'écart de forme et de motivation entre les deux équipes, mesuré sur les mêmes critères des deux côtés.
    # L'effet est volontairement borné (15 % au plus) tant que la vérification n'a pas montré ce qu'il vaut.
    if estimate["available"] and opp_id and code:
        gap = lambda x: None if not x else (x["team"] - x["opponent"]) / 100
        d_form, d_motiv = gap(fair["form"]), gap(fair["motivation"])
        # Une forme se gagne contre les adversaires de son championnat : 80 en bas de Serie A ne vaut pas 75 en tête de
        # Premier League. Entre deux championnats différents, chaque forme est ramenée au niveau de son championnat.
        lv_t, lv_o = level_of(team["fd_id"], comps), level_of(opp_id, comps)
        level_note = None
        if d_form is not None and lv_t and lv_o and lv_t != lv_o:
            raw = round(100 * d_form)
            d_form = (fair["form"]["team"] * lv_t - fair["form"]["opponent"] * lv_o) / 100
            level_note = (f"championnats de niveaux différents (coefficients {lv_t} et {lv_o}) : l'écart de forme brut de "
                          f"{raw:+d} devient {round(100 * d_form):+d} une fois chaque forme ramenée au niveau de son championnat")
        if d_form is not None or d_motiv is not None:
            shift = max(-MAX_SHIFT, min(MAX_SHIFT, K_FORM * (d_form or 0) + K_MOTIV * (d_motiv or 0)))
            ct, co = math.exp(shift), math.exp(-shift)
            hid, aid = (team["fd_id"], opp_id) if m["home"] else (opp_id, team["fd_id"])
            pure = model(code, hid, aid, comps)
            fh, fa = (f_team * ct, f_opp * co) if m["home"] else (f_opp * co, f_team * ct)
            full = model(code, hid, aid, comps, fh, fa)
            full.update({
                "confidence": estimate["confidence"], "adjustment": estimate.get("adjustment"),
                "method": "modèle de buts (marqués et encaissés, avantage du terrain), corrigé par les absents officiels "
                          "ou la composition, puis par l'écart de forme et de motivation entre les deux équipes. "
                          "L'enjeu du match est compris dans la motivation.",
                "base": {k: pure[k] for k in ("home_win", "draw", "away_win")},
                "context": {"form_gap": None if d_form is None else round(100 * d_form),
                            "motivation_gap": None if d_motiv is None else round(100 * d_motiv),
                            "goal_shift_pct": round(100 * (ct - 1), 1), "level_note": level_note,
                            "explanation": "buts attendus déplacés selon l'écart de forme (poids 0,20) et de motivation "
                                           "(poids 0,15), dans la limite de 15 %"}})
            # Le chemin du calcul, étape par étape, pour l'afficher simplement.
            bare = lambda x: (x.get("style") or {}).get("before") or {k: x[k] for k in ("home_win", "draw", "away_win")}
            steps = [{"label": "Résultats et occasions de la saison",
                      "detail": "buts marqués et encaissés, qualité des occasions, force des adversaires, avantage du terrain", **bare(pure)}]
            if estimate.get("adjustment"):
                n_abs = ((missing or {}).get("team") or {}).get("absent", 0) + ((missing or {}).get("opponent") or {}).get("absent", 0)
                steps.append({"label": "Absents et composition",
                              "detail": "composition officielle" if lu else f"{n_abs} joueur(s) absent(s) annoncé(s), pesés selon ce qu'ils changent vraiment", **bare(estimate)})
            fg, mg = (None if d_form is None else round(100 * d_form)), (None if d_motiv is None else round(100 * d_motiv))
            who = lambda g: "égalité" if not g else f"avantage {team['name'] if g > 0 else m['opponent']} ({abs(g)} pts)"
            steps.append({"label": "Forme et motivation",
                          "detail": f"forme : {'N/A' if fg is None else who(fg)} ; motivation et enjeu : {'N/A' if mg is None else who(mg)}", **bare(full)})
            if full.get("style"):
                st = full["style"]
                steps.append({"label": "Style de jeu des deux équipes",
                              "detail": f"{st['home']['label']} contre {st['away']['label']} : {st['effect']}",
                              **{k: full[k] for k in ("home_win", "draw", "away_win")}})
            full["steps"] = steps
            if full["adjustment"] is None:
                del full["adjustment"]
            estimate = full
    for who, name in (("team", team["name"]), ("opponent", m["opponent"])):
        for r in ((missing or {}).get(who) or {}).get("list", []):
            if r["key"] and r["status"] == "absent":
                alerts.insert(0, {"level": "fort", "kind": "absent", "team": name, "confirmed": True,
                                  "title": f"{r['player']} forfait", "time": missing["fetched_at"],
                                  "detail": f"{r['player']} ({r['goals']} buts, {r['assists']} passes décisives) est annoncé absent : {r['reason']}.",
                                  "effect": "L'estimation de buts de cette équipe a été corrigée.",
                                  "sources": [{"media": "API-Football", "reliability": "officiel", "link": None}]})
    facts = {
        "market": market_for(tdir, m, estimate),
        "absences": missing,
        "comparable": fair,
        "breaking": alerts,
        "lineup": {"team": team_lu, "opponent": opp_lu} if lu else None,
        "probable": None if lu else sportsmole.probable(tdir.name, m["kickoff"][:10]),
        "head_to_head": scores.head_to_head(team["fd_id"], opp_id, comps) if opp_id else None,
        "common_opponents": scores.common_opponents(team["fd_id"], opp_id, comps) if opp_id else None,
        "match": {"competition": m["competition"], "round": m["round"], "kickoff": m["kickoff"],
                  "home_team": team["name"] if m["home"] else m["opponent"],
                  "away_team": m["opponent"] if m["home"] else team["name"],
                  "knockout": knockout},
        "team": {"name": team["name"], "standing": team_stand, "profile": team_prof,
                 "form_last5": form(results),
                 "form_venue_last5": form([r for r in results if r["home"] == m["home"]]),
                 "scorers": scorers, "quality": quality(team["fd_id"], scorers), "events": [brief(e) for e in own_events]},
        "opponent": {"name": m["opponent"],
                     "standing": opp_stand, "profile": opp_prof,
                     "form_last5": form(opp_results) if opp_id else None,
                     "form_venue_last5": form([r for r in opp_results if r["home"] != m["home"]]) if opp_id else None,
                     "scorers": opp_scorers, "quality": quality(opp_id, opp_scorers) if opp_id else None,
                     "fallback": None if not fb else {k: fb.get(k) for k in (
                         "available", "reason", "league", "source", "source_url", "page_updated",
                         "matches_in_table", "reliability", "scores_list")},
                     "events": None if opp_events is None else [brief(e) for e in opp_events],
                     "events_note": None if opp_events is not None else
                     "presse de l'adversaire suivie seulement pour le prochain match"},
        "model": estimate,
    }
    key = {"model": {k: v for k, v in estimate.items() if k != "score_grid"}, "team": (facts["team"]["standing"], (facts["team"]["form_last5"] or {}).get("sequence")),
           "opp": (facts["opponent"]["standing"], (facts["opponent"]["form_last5"] or {}).get("sequence")),
           "events": sorted((e["key"], e["confirmed"], e["impact"]) for e in own_events + (opp_events or [])),
           "scores": [(x or {}).get(k, {}).get("value") for x in (team_prof, opp_prof) for k in ("form_score", "motivation")],
           "breaking": sorted((b["kind"], b["team"], b["title"], b["confirmed"]) for b in alerts)}
    narrative = narrate(old, facts, key,
                        f"Tu es analyste football. Rédige l'analyse d'avant-match de {team['name']} "
                        f"contre {m['opponent']}. Champs : enjeux pour les deux équipes, rapport de force, "
                        "points clés sur l'adversaire, joueurs clés (uniquement des noms présents dans les données), "
                        "scénario probable, conclusion avec niveau de confiance et sa justification. Appuie-toi sur les profils "
                        "(note de forme, motivation et leurs composantes, statistiques de victoire), les confrontations "
                        "directes et les adversaires communs quand ils sont fournis. Pour comparer forme et motivation des deux "
                        "équipes, utilise le champ comparable (mêmes composantes des deux côtés), pas les notes complètes. S'il y a des alertes de dernière minute "
                        "(champ breaking) ou une composition officielle (champ lineup), commence la conclusion par elles.\n" + RULES,
                        PREVIEW_SCHEMA, urgent=bool(alerts) or freeze_at - c.NOW <= REWRITE_AFTER,
                        cap=estimate["confidence"] if estimate["available"] else "faible",
                        allowed=[x["player"] for x in scorers + opp_scorers])
    save(path, {"key": m["key"], "kickoff": m["kickoff"], "competition": m["competition"], "round": m["round"],
                "opponent_fd_id": opp_id,
                "opponent": m["opponent"], "home": m["home"], "frozen": False, "freeze_at": c.iso(freeze_at),
                "facts": facts, "narrative": narrative})


# ---------- vérification après coup ----------

def verdicts(team, tdir):
    scores = {f"fd-{m['fd_id']}": (m["score"] or {}) for m in c.read(tdir / "matches.json", {"matches": []})["matches"]
              if m["status"] == "FINISHED"}
    for fid, fx in c.read(tdir / "af_fixtures.json", {}).items():
        if fx["status"] in c.FINISHED:
            scores[f"af-{fid}"] = fx["goals"]
    rows = []
    fd_days = {m["utc_date"][:10] for m in c.read(tdir / "matches.json", {"matches": []})["matches"]}
    for f in sorted((tdir / "upcoming").glob("*.json")):
        p = c.read(f, {})
        if not p.get("facts") and str(p.get("key", "")).startswith("af-") and p.get("kickoff", "")[:10] in fd_days:
            f.unlink()  # doublon créé pendant le match : la vraie fiche est celle de football-data.org
            continue
        s = scores.get(p.get("key"))
        if not p.get("frozen") or not s or s.get("home") is None:
            continue
        est = (p.get("facts") or {}).get("model") or {}
        row = {"key": p["key"], "kickoff": p["kickoff"], "competition": p["competition"], "opponent": p["opponent"],
               "home": p["home"], "frozen_at": p["frozen_at"], "score": {"home": s["home"], "away": s["away"]},
               "opponent_fd_id": p.get("opponent_fd_id"), "had_analysis": bool(p.get("facts"))}
        actual = "home_win" if s["home"] > s["away"] else "away_win" if s["home"] < s["away"] else "draw"
        row["actual"] = actual
        if est.get("available"):
            probs = {k: est[k] / 100 for k in ("home_win", "draw", "away_win")}
            favorite = max(probs, key=probs.get)
            if est.get("base"):
                bp = {k: est["base"][k] / 100 for k in probs}
                row["base_predicted"] = est["base"]
                row["base_brier"] = round(sum((bp[k] - (k == actual)) ** 2 for k in bp), 3)
                row["base_favorite_correct"] = max(bp, key=bp.get) == actual
            mk = ((p.get("facts") or {}).get("market") or {}).get("implied")
            if mk:   # ce que le marché annonçait au moment du gel : pour voir si nous faisons mieux ou moins bien que lui
                mp = {"home_win": mk["home"] / 100, "draw": mk["draw"] / 100, "away_win": mk["away"] / 100}
                row["market_predicted"] = {k: round(100 * v, 1) for k, v in mp.items()}
                row["market_brier"] = round(sum((mp[k] - (k == actual)) ** 2 for k in mp), 3)
                row["market_favorite_correct"] = max(mp, key=mp.get) == actual
            row.update({"predicted": {k: est[k] for k in probs}, "favorite": favorite,
                        "favorite_correct": favorite == actual,
                        "score_in_top5": any(x["home"] == s["home"] and x["away"] == s["away"]
                                             for x in est["likely_scores"]),
                        "brier": round(sum((probs[k] - (k == actual)) ** 2 for k in probs), 3)})
        else:
            row["predicted"] = None
        rows.append(row)
    rows.sort(key=lambda r: r["kickoff"])
    judged = [r for r in rows if r.get("predicted")]
    c.write(tdir / "verdicts.json", {
        "note": "Comparaison des pronostics figés avec les résultats à 90 minutes. "
                "Brier : 0 = parfait, 0,667 = pronostic au hasard, 2 = pire possible.",
        "summary": {"judged": len(judged),
                    "favorite_correct": sum(r["favorite_correct"] for r in judged),
                    "mean_brier": round(sum(r["brier"] for r in judged) / len(judged), 3) if judged else None,
                    "with_base": sum(1 for r in judged if "base_brier" in r),
                    "mean_base_brier": (lambda b: round(sum(b) / len(b), 3) if b else None)(
                        [r["base_brier"] for r in judged if "base_brier" in r]),
                    "mean_brier_same_matches": (lambda b: round(sum(b) / len(b), 3) if b else None)(
                        [r["brier"] for r in judged if "base_brier" in r])},
        "matches": rows})


def main():
    teams = c.read(c.TEAMS_FILE, None)
    if not teams:
        sys.exit(f"Liste d'équipes introuvable ou vide : {c.TEAMS_FILE}")
    comps = {f.stem: c.read(f, {"matches": []}) for f in sorted((c.DATA / "_matches").glob("*.json"))}
    standings = {f.stem: c.read(f, {"tables": []}) for f in sorted((c.DATA / "_standings").glob("*.json"))}
    CTX["base"] = scores.baselines(comps)
    for code, comp in comps.items():  # simulation de fin de saison, recalculée seulement après un match terminé
        try:
            CTX["sims"][code] = sim_season.load(code, comp)
        except Exception as e:
            print(f"simulation {code} indisponible ({type(e).__name__} {e})")
    # Changement d'entraîneur : on garde la trace du nom relevé. Les matchs joués avant un changement comptent moitié moins.
    CTX["coach_changes"] = {}
    for team in teams:
        tdir_ = c.DATA / team["slug"]
        name = (c.read(tdir_ / "squad.json", {}) or {}).get("coach")
        hist = c.read(tdir_ / "coach.json", {"history": []})
        if name and (not hist["history"] or hist["history"][-1]["name"] != name):
            hist["history"].append({"name": name, "seen": c.NOW.strftime("%Y-%m-%d"), "first": not hist["history"]})
            c.write(tdir_ / "coach.json", hist)
        last = hist["history"][-1] if hist["history"] else None
        if last and not last.get("first") and last["seen"] >= c.iso(c.NOW - timedelta(days=120))[:10]:
            CTX["coach_changes"][team["fd_id"]] = last["seen"]
            print(f"{team['slug']} : nouvel entraîneur ({last['name']}) relevé le {last['seen']}, matchs d'avant comptés moitié moins")
    for team in teams:
        if not team.get("fd_id"):
            continue
        tdir = c.DATA / team["slug"]
        own = {code: comp for code, comp in comps.items()
               if any(team["fd_id"] in (m["home_id"], m["away_id"]) for m in comp["matches"])}
        results = scores.team_results(team["fd_id"], own)
        todo = upcoming_matches(team, tdir)
        coming = [m for m in todo if c.parse(m["kickoff"]) > c.NOW]
        stakes = {m["key"]: stake_for(team["fd_id"], m) for m in todo}
        play = team_play(tdir, team.get("af_id"))
        load = lineups.minutes_load(tdir)
        extras = {m["key"]: {"stake": stakes[m["key"]], "priority": priority_for(m, todo, stakes), "play": play, "load": load}
                  for m in todo}
        diagnose(team, tdir, own, standings, results, coming[0] if coming else None,
                 extras[coming[0]["key"]] if coming else {"play": play})
        season = str(c.NOW.year if c.NOW.month >= 7 else c.NOW.year - 1)
        players = c.read(tdir / "ratings.json", {}).get("players_by_season", {}).get(season, [])
        first = True
        for m in todo:
            before = c.NOW < c.parse(m["kickoff"]) - FREEZE
            soon = c.parse(m["kickoff"]) - c.NOW <= timedelta(hours=48)  # presse de l'adversaire : seulement à l'approche du match
            preview(team, tdir, m, own, standings, results, first and before and soon, players, extras[m["key"]])
            first = first and not before
        verdicts(team, tdir)
        print(f"{team['slug']} : diagnostic à jour, {len(todo)} match(s) à venir")


if __name__ == "__main__":
    main()
