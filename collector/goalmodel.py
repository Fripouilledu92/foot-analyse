#!/usr/bin/env python3
"""Modèle de buts : la force de chaque équipe, puis les probabilités d'un match.

Quatre idées, chacune réglée sur les matchs déjà joués (voir backtest) :
  1. Force des adversaires : attaque et défense sont estimées ensemble, par approximations successives.
     Marquer 2 buts à la meilleure défense compte plus que 2 buts à la pire.
  2. Domicile et extérieur : chaque équipe a son propre avantage à domicile, ramené vers la moyenne
     quand elle a peu joué.
  3. Poids du temps : un match perd la moitié de son poids tous les HALF_LIFE jours.
  4. Petits scores : correction de Dixon et Coles (1997), qui redonne aux 0-0 et 1-1 la fréquence
     qu'un modèle de Poisson simple sous-estime.

Tout ceci reste une estimation.
"""
import math

# Réglages retenus après avoir rejoué 787 matchs de la saison (voir backtest). Verdict honnête de ce rejeu :
#  - la force des adversaires améliore un peu les prévisions : gardée ;
#  - le poids du temps et l'avantage du terrain par équipe n'apportent rien de mesurable à ce stade de la saison :
#    gardés à dose très faible, ils prendront du sens quand la saison sera plus longue ;
#  - la correction des petits scores n'améliore rien : le modèle annonçait déjà 22,5 % de nuls pour 22,5 % réels. Désactivée.
PARAMS = {"half_life": 365.0, "shrink": 5.0, "home_shrink": 40.0, "rho": 0.0, "iters": 12}
# Style de jeu : quand les deux équipes ont l'habitude des matchs serrés, le favori gagne moins souvent que prévu ;
# quand elles jouent des matchs tranchés, il gagne plus souvent. Effet mesuré sur 353 matchs, appliqué à dose modérée
# parce que sa force exacte n'est pas stable d'une moitié de saison à l'autre.
XG_WEIGHT = 0.5   # moitié buts réels, moitié buts attendus : le meilleur mélange sur 737 matchs rejoués
STYLE = {"center": 0.615, "kappa": 1.0, "draw": 0.05, "window": 12, "min": 5}
MAX_GOALS = 8


def days(a, b):
    """Jours entre deux dates ISO (a avant b)."""
    from datetime import date
    return (date.fromisoformat(b[:10]) - date.fromisoformat(a[:10])).days


def fit(done, as_of, p=PARAMS, old_weight=None):
    """Forces des équipes d'après les matchs terminés avant as_of.

    done : matchs {utc_date, home_id, away_id, home_goals, away_goals}.
    old_weight : fonction optionnelle (équipe, date) -> poids supplémentaire entre 0 et 1 (changement d'entraîneur)."""
    rows = []
    for m in done:
        if m["utc_date"][:10] >= as_of[:10]:
            continue
        w = 0.5 ** (days(m["utc_date"], as_of) / p["half_life"]) if p["half_life"] else 1.0
        # fh, fa : « buts de performance » (mélange de buts réels et de buts attendus), s'ils ont été préparés
        rows.append((m["home_id"], m["away_id"], m.get("fh", m["home_goals"]), m.get("fa", m["away_goals"]), w, m["utc_date"]))
    if len(rows) < 20:
        return None
    sw = sum(r[4] for r in rows)
    mu_h, mu_a = sum(r[2] * r[4] for r in rows) / sw, sum(r[3] * r[4] for r in rows) / sw
    mu = (mu_h + mu_a) / 2
    teams = {t for r in rows for t in r[:2]}
    att, dfn = {t: 1.0 for t in teams}, {t: 1.0 for t in teams}
    k = p["shrink"]
    for _ in range(p["iters"]):
        na, da, nd, dd = ({t: 0.0 for t in teams} for _ in range(4))
        for h, a, gh, ga, w, d in rows:
            wh = w * (old_weight(h, d) if old_weight else 1.0)
            wa = w * (old_weight(a, d) if old_weight else 1.0)
            na[h] += wh * gh; da[h] += wh * mu_h * dfn[a]
            nd[a] += wa * gh; dd[a] += wa * mu_h * att[h]
            na[a] += wa * ga; da[a] += wa * mu_a * dfn[h]
            nd[h] += wh * ga; dd[h] += wh * mu_a * att[a]
        # k « matchs moyens » fictifs calment les petits échantillons
        att = {t: (na[t] + k * mu) / (da[t] + k * mu) for t in teams}
        dfn = {t: (nd[t] + k * mu) / (dd[t] + k * mu) for t in teams}
        ma, md = sum(att.values()) / len(att), sum(dfn.values()) / len(dfn)
        att, dfn = {t: v / ma for t, v in att.items()}, {t: v / md for t, v in dfn.items()}
    # Avantage du terrain propre à chaque équipe : écart de différence de buts entre domicile et extérieur,
    # une fois retiré ce que la force des adversaires explique.
    hs = p["home_shrink"]
    res_h, res_a, n_h, n_a = ({t: 0.0 for t in teams} for _ in range(4))
    for h, a, gh, ga, w, d in rows:
        eh, ea = mu_h * att[h] * dfn[a], mu_a * att[a] * dfn[h]
        res_h[h] += w * ((gh - ga) - (eh - ea)); n_h[h] += w
        res_a[a] += w * ((ga - gh) - (ea - eh)); n_a[a] += w
    home = {}
    for t in teams:
        if hs is None:
            home[t] = 0.0
            continue
        extra = (res_h[t] / n_h[t] if n_h[t] else 0.0) - (res_a[t] / n_a[t] if n_a[t] else 0.0)   # buts d'écart, dom. moins ext.
        home[t] = extra / 2 * (min(n_h[t], n_a[t]) / (min(n_h[t], n_a[t]) + hs))
    played = {t: 0 for t in teams}
    for h, a, *_ in rows:
        played[h] += 1; played[a] += 1
    return {"mu_h": mu_h, "mu_a": mu_a, "att": att, "dfn": dfn, "home": home, "played": played, "matches": len(rows)}


def lambdas(f, home_id, away_id):
    """Buts attendus des deux équipes. None si l'une d'elles n'a aucun match."""
    if not f or home_id not in f["att"] or away_id not in f["att"]:
        return None
    lh, la = f["mu_h"] * f["att"][home_id] * f["dfn"][away_id], f["mu_a"] * f["att"][away_id] * f["dfn"][home_id]
    shift = f["home"].get(home_id, 0.0) / 2      # moitié en plus pour elle, moitié en moins pour l'adversaire
    return max(0.15, lh + shift), max(0.15, la - shift)


def poisson(l, k):
    return math.exp(-l) * l ** k / math.factorial(k)


def grid(lh, la, rho=None):
    """Probabilité de chaque score, avec la correction des petits scores."""
    rho = PARAMS["rho"] if rho is None else rho
    g = {(h, a): poisson(lh, h) * poisson(la, a) for h in range(MAX_GOALS + 1) for a in range(MAX_GOALS + 1)}
    if rho:
        g[(0, 0)] *= max(0.0, 1 - lh * la * rho)
        g[(0, 1)] *= max(0.0, 1 + lh * rho)
        g[(1, 0)] *= max(0.0, 1 + la * rho)
        g[(1, 1)] *= max(0.0, 1 - rho)
    total = sum(g.values())
    return {k: v / total for k, v in g.items()}


def outcome(g):
    return (sum(v for (h, a), v in g.items() if h > a), sum(v for (h, a), v in g.items() if h == a),
            sum(v for (h, a), v in g.items() if h < a))


def backtest(comps, p, min_before=40, temper=None):
    """Rejoue la saison : chaque match est prédit avec les seuls matchs joués avant lui.

    Renvoie l'erreur moyenne (Brier, plus bas = mieux), la perte logarithmique, la part de nuls prédite et réelle,
    et le détail par match (pour mesurer l'imprévisibilité de chaque équipe)."""
    tot = n = ll = pd = rd = 0.0
    detail = []
    for code, comp in comps.items():
        done = sorted((m for m in comp["matches"] if m["status"] == "FINISHED" and m["home_goals"] is not None),
                      key=lambda m: m["utc_date"])
        by_day, cache = {}, {}
        for i, m in enumerate(done):
            if i < min_before:
                continue
            day = m["utc_date"][:10]
            if day not in cache:
                cache[day] = fit(done[:i], m["utc_date"], p)
            lam = lambdas(cache[day], m["home_id"], m["away_id"])
            if not lam:
                continue
            ph, pdr, pa = outcome(grid(lam[0], lam[1], p["rho"]))
            if temper:
                ph, pdr, pa = temper(code, m, (ph, pdr, pa))
            res = 0 if m["home_goals"] > m["away_goals"] else 1 if m["home_goals"] == m["away_goals"] else 2
            probs = (ph, pdr, pa)
            b = sum((probs[k] - (k == res)) ** 2 for k in range(3))
            tot += b; n += 1; ll -= math.log(max(1e-9, probs[res])); pd += pdr; rd += res == 1
            detail.append((code, m["home_id"], m["away_id"], b, probs, res, m["utc_date"]))
    return {"brier": tot / n, "logloss": ll / n, "matches": int(n), "draw_predicted": pd / n, "draw_actual": rd / n}, detail


def style_of(results):
    """Style d'une équipe d'après ses derniers scores. results : [(buts pour, buts contre)] du plus ancien au plus récent.

    close : part des matchs finis sur un nul ou un seul but d'écart. goals : buts par match (les deux équipes)."""
    x = results[-STYLE["window"]:]
    if len(x) < STYLE["min"]:
        return None
    close = sum(abs(a - b) <= 1 for a, b in x) / len(x)
    goals = sum(a + b for a, b in x) / len(x)
    tight, clear, low, high = close >= 0.67, close <= 0.5, goals < 2.4, goals > 3.2
    label = ("Verrou" if tight and low else "Chaos" if tight and high else "Spectacle" if clear and high
             else "Contrôle" if clear else "Équilibré")
    text = {"Verrou": "peu de buts, des matchs qui se jouent à un détail", "Chaos": "beaucoup de buts et des matchs indécis jusqu'au bout",
            "Spectacle": "beaucoup de buts et des matchs qui basculent nettement", "Contrôle": "des matchs réglés nettement, dans un sens ou dans l'autre",
            "Équilibré": "ni fermé ni débridé"}[label]
    return {"label": label, "text": text, "close_pct": round(100 * close), "goals_per_match": round(goals, 2), "matches": len(x)}


def apply_style(probs, close_a, close_b):
    """Ajuste (domicile, nul, extérieur) selon le style des deux équipes. close_* : parts de matchs serrés (0 à 1)."""
    cl = (close_a + close_b) / 2
    gamma = math.exp(STYLE["kappa"] * (STYLE["center"] - cl))     # > 1 : on tranche davantage ; < 1 : on resserre
    p = [x ** gamma for x in probs]
    t = sum(p)
    p = [x / t for x in p]
    d = STYLE["draw"] * (cl - STYLE["center"])
    p = [max(0.01, p[0] - d / 2), max(0.01, p[1] + d), max(0.01, p[2] - d / 2)]
    t = sum(p)
    return [x / t for x in p], gamma


def with_xg(matches, stats, weight):
    """Prépare les « buts de performance » : (1 - weight) x buts réels + weight x buts attendus, quand les xG sont connus."""
    out = []
    for m in matches:
        x = (stats.get(str(m.get("id"))) or {}).get("xg")
        if weight and x and x[0] is not None and x[1] is not None and m.get("home_goals") is not None:
            m = {**m, "fh": (1 - weight) * m["home_goals"] + weight * x[0], "fa": (1 - weight) * m["away_goals"] + weight * x[1]}
        out.append(m)
    return out
