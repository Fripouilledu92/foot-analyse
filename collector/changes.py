#!/usr/bin/env python3
"""Ce qui a changé depuis la collecte précédente, équipe par équipe.

À chaque passage, on photographie les chiffres clés d'une équipe (forme, motivation,
classement, probabilités des prochains matchs, événements confirmés, alertes) et on
les compare à la photo précédente. Chaque différence est notée « favorable »,
« défavorable » ou « neutre » pour l'équipe.

Règle simple pour le sens : une note ou une probabilité de victoire qui monte est
favorable ; une place au classement qui baisse en numéro est favorable ; un événement
confirmé suit son ton (positif, négatif). Rien n'est interprété au-delà.
"""
import sys

import collect as c

METHOD = 4         # version des formules de forme et de motivation : on ne compare que des notes calculées pareil
KEEP = 30          # nombre de séries de changements conservées
MIN_PROB = 0.5     # variation de probabilité (en points) à partir de laquelle on la signale


def snapshot(tdir):
    facts = (c.read(tdir / "diagnosis.json", {}) or {}).get("facts") or {}
    form, motiv = facts.get("form_score") or {}, facts.get("motivation_next") or {}
    snap = {
        "at": c.iso(c.NOW),
        "form": form.get("value"),
        "form_parts": {p["key"]: [p["label"], p["value"]] for p in form.get("components", [])},
        "motivation": motiv.get("value"), "motivation_opponent": motiv.get("opponent"),
        "standings": {code: [s["competition"], s["position"], s["points"]]
                      for code, s in (facts.get("standings") or {}).items() if s},
        "events": {a["cle"]: [a["resume"], a["ton"]] for a in facts.get("announcements", []) if a.get("confirme")},
        "matches": {}, "breaking": [],
    }
    for f in sorted((tdir / "upcoming").glob("*.json")):
        p = c.read(f, {})
        m = (p.get("facts") or {}).get("model") or {}
        if p.get("frozen") or not p.get("facts"):
            continue
        win = (m["home_win"] if p["home"] else m["away_win"]) if m.get("available") else None
        snap["matches"][p["key"]] = [p["opponent"], win]
        snap["breaking"] += [f"{b['title']} ({b['team']})" for b in p["facts"].get("breaking", []) if b.get("confirmed")]
    return snap


def match_numbers(p):
    """Les chiffres d'un match à venir qu'on veut pouvoir comparer d'un jour sur l'autre."""
    f = p.get("facts") or {}
    m, t, o = f.get("model") or {}, (f.get("team") or {}), (f.get("opponent") or {})
    tp, op, cmp_ = t.get("profile") or {}, o.get("profile") or {}, f.get("comparable") or {}
    g = lambda d, *ks: (lambda x: x)(__import__("functools").reduce(lambda a, k: (a or {}).get(k) if isinstance(a, dict) else None, ks, d))
    return {
        "probs": [m["home_win"] if p["home"] else m["away_win"], m["draw"], m["away_win"] if p["home"] else m["home_win"]] if m.get("available") else None,
        "form": [g(tp, "form_score", "value"), g(op, "form_score", "value")],
        "motivation": [g(tp, "motivation", "value"), g(op, "motivation", "value")],
        "cmp_form": [g(cmp_, "form", "team"), g(cmp_, "form", "opponent")],
        "cmp_motivation": [g(cmp_, "motivation", "team"), g(cmp_, "motivation", "opponent")],
        "win_pct": [g(tp, "win_stats", "overall", "win_pct"), g(op, "win_stats", "overall", "win_pct")],
        "ppg": [g(tp, "win_stats", "overall", "points_per_game"), g(op, "win_stats", "overall", "points_per_game")],
        "gf": [g(tp, "win_stats", "overall", "goals_for_per_game"), g(op, "win_stats", "overall", "goals_for_per_game")],
        "ga": [g(tp, "win_stats", "overall", "goals_against_per_game"), g(op, "win_stats", "overall", "goals_against_per_game")],
        "last5": [g(t, "form_last5", "points"), g(o, "form_last5", "points")],
    }


def day_row(tdir, new):
    facts = (c.read(tdir / "diagnosis.json", {}) or {}).get("facts") or {}
    motiv = facts.get("motivation_next") or {}
    matches = {}
    for f in sorted((tdir / "upcoming").glob("*.json")):
        p = c.read(f, {})
        if p.get("facts") and not p.get("frozen"):
            matches[p["key"]] = match_numbers(p)
    return {"method": METHOD, "date": c.NOW.strftime("%Y-%m-%d"), "form": new["form"], "motivation": new["motivation"],
            "form_parts": {k: v[1] for k, v in new["form_parts"].items()},
            "motivation_parts": {p["key"]: p["value"] for p in motiv.get("components", [])},
            "win_pct": ((facts.get("win_stats") or {}).get("overall") or {}).get("win_pct"),
            "matches": matches}


def item(scope, label, before, after, favorable, unit=""):
    return {"scope": scope, "label": label, "before": before, "after": after, "unit": unit,
            "favorable": favorable}


def diff(old, new):
    out = []
    up = lambda a, b: None if a == b else b > a
    if None not in (old.get("form"), new["form"]) and old["form"] != new["form"]:
        out.append(item("forme", "Note de forme globale", old["form"], new["form"], up(old["form"], new["form"]), "/100"))
    for key, (label, value) in new["form_parts"].items():
        prev = (old.get("form_parts") or {}).get(key, [None, None])[1]
        if None not in (prev, value) and prev != value:
            out.append(item("forme", label, prev, value, up(prev, value), "/100"))
    if (None not in (old.get("motivation"), new["motivation"]) and old["motivation"] != new["motivation"]
            and old.get("motivation_opponent") == new["motivation_opponent"]):
        out.append(item("match", f"Motivation contre {new['motivation_opponent']}", old["motivation"], new["motivation"],
                        up(old["motivation"], new["motivation"]), "/100"))
    for code, (name, pos, pts) in new["standings"].items():
        prev = (old.get("standings") or {}).get(code)
        if prev and prev[1] != pos:
            out.append(item("forme", f"Place en {name}", prev[1], pos, pos < prev[1], "e"))
        if prev and prev[2] != pts:
            out.append(item("forme", f"Points en {name}", prev[2], pts, pts > prev[2], " pts"))
    for key, (opp, win) in new["matches"].items():
        prev = (old.get("matches") or {}).get(key)
        if prev and None not in (prev[1], win) and abs(win - prev[1]) >= MIN_PROB:
            out.append(item("match", f"Probabilité de victoire contre {opp}", prev[1], win, win > prev[1], " %"))
        if not prev:
            out.append(item("match", f"Nouveau match suivi : {opp}", None, None if win is None else win, None, " %"))
    for key, (summary, tone) in new["events"].items():
        if key not in (old.get("events") or {}):
            out.append(item("info", "Nouvelle information confirmée", None, summary,
                            True if tone == "positif" else False if tone == "negatif" else None))
    for b in new["breaking"]:
        if b not in (old.get("breaking") or []):
            out.append(item("match", "Alerte de dernière minute", None, b, None))
    return out


def main():
    teams = c.read(c.TEAMS_FILE, None)
    if not teams:
        sys.exit(f"Liste d'équipes introuvable ou vide : {c.TEAMS_FILE}")
    for team in teams:
        tdir = c.DATA / team["slug"]
        if not (tdir / "diagnosis.json").exists():
            continue
        new, old = snapshot(tdir), c.read(tdir / "snapshot.json", None)
        log = c.read(tdir / "changes.json", {"entries": []})
        if old:
            items = diff(old, new)
            if items:
                log["entries"] = ([{"at": new["at"], "since": old["at"], "items": items}] + log["entries"])[:KEEP]
                print(f"{team['slug']} : {len(items)} changement(s) depuis {old['at']}")
            comparable = {k: v for k, v in old.items() if k != "at"} == {k: v for k, v in new.items() if k != "at"}
            if comparable:
                new["at"] = old["at"]  # rien n'a bougé : on garde la date de la dernière photo différente
        # Une ligne par jour (heure UTC) : la dernière valeur connue ce jour-là. Sert à comparer avec la veille.
        hist = c.read(tdir / "history.json", {"days": []})
        today = c.NOW.strftime("%Y-%m-%d")
        row = day_row(tdir, new)
        hist["days"] = ([d for d in hist["days"] if d["date"] != today] + [row])[-90:]
        c.write(tdir / "history.json", hist)
        c.write(tdir / "snapshot.json", new)
        c.write(tdir / "changes.json", {
            "note": "Favorable : une note ou une probabilité de victoire qui monte, une meilleure place, "
                    "une information confirmée au ton positif. Les autres changements sont neutres.",
            "entries": log["entries"]})


if __name__ == "__main__":
    main()
