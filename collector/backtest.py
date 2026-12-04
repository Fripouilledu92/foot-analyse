#!/usr/bin/env python3
"""Rejeu de la saison : ce que notre modèle aurait annoncé avant chaque match déjà joué, comparé au marché.

Pour chaque match terminé, le modèle n'utilise que les matchs joués avant lui. On mesure son erreur moyenne
(score de Brier : 0 = parfait, 0,667 = hasard) et celle des cotes de fermeture du marché sur les mêmes matchs.
Ce rejeu ne contient ni les absents, ni la forme, ni la motivation, ni le style : il juge le cœur du calcul.
Refait une fois par jour.
"""
import collect as c
import goalmodel as G
import matchstats as S

OUT = c.DATA / "_state" / "backtest.json"


def main():
    old = c.read(OUT, None)
    if old and old.get("date") == c.NOW.strftime("%Y-%m-%d") and old.get("version") == 1:
        return
    comps = {k: c.read(c.DATA / "_matches" / f"{k}.json", {"matches": []}) for k in S.LEAGUES}
    stats = {k: S.load(k) for k in comps}
    ids = {(code, m["home_id"], m["away_id"], m["utc_date"]): str(m["id"]) for code, v in comps.items() for m in v["matches"]}

    def run(weight, params):
        cc = {k: {"matches": G.with_xg(v["matches"], stats[k], weight)} for k, v in comps.items()}
        return G.backtest(cc, params)
    simple, _ = run(0, {"half_life": 0, "shrink": 5.0, "home_shrink": None, "rho": 0.0, "iters": 1})
    full, detail = run(G.XG_WEIGHT, G.PARAMS)
    ours = market = n = fav_o = fav_m = 0
    for code, h, a, brier, probs, res, d in detail:
        o = (stats[code].get(ids[(code, h, a, d)]) or {}).get("odds")
        if not o:
            continue
        raw = [1 / x for x in o]
        mk = [x / sum(raw) for x in raw]
        ours += brier
        market += sum((mk[k] - (k == res)) ** 2 for k in range(3))
        fav_o += max(range(3), key=lambda k: probs[k]) == res
        fav_m += max(range(3), key=lambda k: mk[k]) == res
        n += 1
    c.write(OUT, {"version": 1, "date": c.NOW.strftime("%Y-%m-%d"), "matches": full["matches"],
                  "simple_brier": round(simple["brier"], 4), "brier": round(full["brier"], 4),
                  "draw_predicted_pct": round(100 * full["draw_predicted"], 1), "draw_actual_pct": round(100 * full["draw_actual"], 1),
                  "versus_market": None if not n else {"matches": n, "ours": round(ours / n, 4), "market": round(market / n, 4),
                                                       "ours_favorite_pct": round(100 * fav_o / n, 1), "market_favorite_pct": round(100 * fav_m / n, 1)},
                  "note": "Cœur du calcul seulement, sans absents, forme, motivation ni style. Cotes : moyenne du marché à la fermeture."})
    print(f"rejeu de la saison : {full['matches']} matchs, erreur {round(full['brier'], 4)} (modèle simple {round(simple['brier'], 4)})"
          + (f", marché {round(market / n, 4)} sur {n} matchs" if n else ""))


if __name__ == "__main__":
    main()
