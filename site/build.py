#!/usr/bin/env python3
"""Assemble le site dans public/ : les pages + une copie des données utiles.

Seules les données affichées sont copiées (pas les fichiers bruts de match).
"""
import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE, DATA, DIST = ROOT / "site", ROOT / "data", ROOT / "public"


def read(path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def dump(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def _plus_days(iso, days):
    from datetime import datetime, timedelta
    try:
        return (datetime.fromisoformat(iso.replace("Z", "+00:00")) + timedelta(days=days)).strftime("%Y-%m-%d")
    except ValueError:
        return "9999-12-31"


def teamdb_summary():
    idx = (read(DATA / "_teamdb" / "index.json") or {}).get("teams") or {}
    firsts = [v["first"] for v in idx.values() if v.get("first")]
    return {"teams": len(idx), "sheets": sum(v["matches"] for v in idx.values()), "first": min(firsts)} if firsts else None


def strong(r):
    """Pour un match jugé : la plus forte probabilité de victoire annoncée, et si cette équipe a gagné."""
    side = "home_win" if r["predicted"]["home_win"] >= r["predicted"]["away_win"] else "away_win"
    return [r["predicted"][side], r["actual"] == side]


def market_record(scored):
    """Sur les matchs jugés où une cote était connue au gel : notre précision et celle du marché, sur les mêmes matchs."""
    both = [r for r in scored if r.get("market_brier") is not None]
    if not both:
        return None
    return {"matches": len(both), "ours": round(sum(r["brier"] for r in both) / len(both), 3),
            "market": round(sum(r["market_brier"] for r in both) / len(both), 3),
            "ours_favorite": sum(bool(r["favorite_correct"]) for r in both),
            "market_favorite": sum(bool(r["market_favorite_correct"]) for r in both)}


def same_match(kickoff, home, away):
    """Clé d'un match pour ne pas l'afficher deux fois : les identifiants des deux équipes quand on les a (les noms
    diffèrent d'une source à l'autre, « Marseille » et « Olympique de Marseille »), sinon le début des noms."""
    ids = [x.get("id") for x in (home, away)]
    return (kickoff[:10], tuple(sorted(ids))) if all(ids) else (kickoff, tuple(sorted(x["name"][:6] for x in (home, away))))


def main():
    teams = read(ROOT / "config" / "teams.json")
    if not teams:
        sys.exit("config/teams.json introuvable ou vide")
    if DIST.exists():
        shutil.rmtree(DIST)
    DIST.mkdir()
    import hashlib
    for name in ("style.css", "app.js", "icon.svg", "site.webmanifest"):
        shutil.copy(SITE / name, DIST / name)
    shutil.copytree(SITE / "icons", DIST / "icons")
    for name in ("favicon.ico", "apple-touch-icon.png"):   # les navigateurs les cherchent aussi à la racine
        shutil.copy(SITE / "icons" / name, DIST / name)
    tag = hashlib.sha1((SITE / "app.js").read_bytes() + (SITE / "style.css").read_bytes()).hexdigest()[:10]
    html = (SITE / "index.html").read_text(encoding="utf-8")
    html = html.replace('href="style.css"', f'href="style.css?v={tag}"').replace('src="app.js"', f'src="app.js?v={tag}"')
    (DIST / "index.html").write_text(html, encoding="utf-8")
    (DIST / "robots.txt").write_text("User-agent: *\nDisallow: /\n", encoding="utf-8")
    meta0 = read(DATA / "meta.json", {})
    stamp = meta0.get("updated_at") or "2026-07-01"
    season = str(int(stamp[:4]) if int(stamp[5:7]) >= 7 else int(stamp[:4]) - 1)
    for t in teams:
        src, out = DATA / t["slug"], DIST / "data" / t["slug"]
        for name in ("diagnosis", "events", "verdicts", "matches", "squad", "changes", "history"):
            obj = read(src / f"{name}.json")
            if obj is not None:
                dump(out / f"{name}.json", obj)
        # Notes : uniquement la saison en cours. Les saisons passées servent de référence au calcul, pas à l'affichage.
        ratings = read(src / "ratings.json")
        if ratings is not None:
            ratings["matches"] = [m for m in ratings["matches"] if str(m["season"]) == season]
            ratings["players_by_season"] = {season: ratings["players_by_season"].get(season, [])}
            dump(out / "ratings.json", ratings)
        upcoming = [p for p in (read(f) for f in sorted((src / "upcoming").glob("*.json"))) if p]
        dump(out / "upcoming.json", sorted(upcoming, key=lambda p: p["kickoff"]))
        # Tout ce dont une fiche d'équipe a besoin, en un seul fichier : une seule lecture au clic.
        bundle = {name: read(out / f"{name}.json") for name in
                  ("diagnosis", "upcoming", "ratings", "events", "verdicts", "matches", "squad", "changes", "history")}
        for e in (bundle["events"] or {}).get("events", []):
            e["sources"] = e["sources"][:4]
        dump(out / "all.json", bundle)
        for f in out.glob("*.json"):
            if f.name != "all.json":
                f.unlink()
    # Calendrier des coups d'envoi proches : il sert au déclencheur pour accélérer autour des matchs.
    kickoffs = set()
    for t in teams:
        for m in (read(DATA / t["slug"] / "matches.json") or {}).get("matches", []):
            kickoffs.add(m["utc_date"])
        for fx in (read(DATA / t["slug"] / "af_fixtures.json") or {}).values():
            kickoffs.add(fx["utc_date"])
    meta = read(DATA / "meta.json", {})
    now = meta.get("updated_at", "")
    dump(DIST / "data" / "schedule.json", {"kickoffs": sorted(k for k in kickoffs if now[:10] <= k[:10] <= _plus_days(now, 4))})

    def summary(t):
        facts = (read(DATA / t["slug"] / "diagnosis.json") or {}).get("facts") or {}
        nxt = facts.get("motivation_next") or {}
        table = next((s for s in (facts.get("standings") or {}).values() if s and s["teams"] <= 24), None)
        return {"form": {k: (facts.get("form_score") or {}).get(k) for k in ("value", "confidence", "before_last")},
                "motivation": {k: nxt.get(k) for k in ("value", "confidence")},
                "next": {k: nxt.get(k) for k in ("opponent", "kickoff", "competition", "home")} if nxt else None,
                "last5": (facts.get("form_last5") or {}).get("sequence"),
                "standing": {k: table[k] for k in ("competition", "position", "teams", "points")} if table else None,
                "win_pct": ((facts.get("win_stats") or {}).get("overall") or {}).get("win_pct"),
                "btts": (facts.get("win_stats") or {}).get("btts"),
                "prev": prev_day(t), "depth": depth(t, facts), "style": (facts.get("style") or {}).get("label"),
                "colors": (read(DATA / t["slug"] / "squad.json") or {}).get("colors"),
                "short": (read(DATA / t["slug"] / "squad.json") or {}).get("short"),
                "breaking": len(facts.get("breaking") or []) + len(((nxt_file(t) or {}).get("facts") or {}).get("breaking") or [])}

    def depth(t, facts):
        """Ce sur quoi repose vraiment l'analyse d'une équipe. Sert à dire franchement quand elle est encore mince."""
        played = ((facts.get("win_stats") or {}).get("overall") or {}).get("played") or 0
        analysed = len((read(DATA / t["slug"] / "news_analysis.json") or {}).get("items") or {})
        rated = len((read(DATA / t["slug"] / "ratings.json") or {}).get("matches") or [])
        sm = ((read(DATA / "_smdb" / "index.json") or {}).get("teams") or {}).get(str(t.get("fd_id")))
        sheets = len((read(DATA / "_smdb" / f"{sm}.json") or {}).get("matches") or {}) if sm else 0
        with_xg = (facts.get("quality") or {}).get("matches") or 0
        checks = [("résultats de la saison", played >= 8, f"{played} match(s) joué(s)"),
                  ("qualité des occasions (buts attendus)", with_xg >= 8, f"{with_xg} match(s) avec buts attendus et tirs"),
                  ("joueurs", max(rated, sheets) >= 3, f"{max(rated, sheets)} feuille(s) de match avec statistiques par joueur"),
                  ("presse", analysed >= 50, f"{analysed} article(s) analysé(s)")]
        ok = sum(c[1] for c in checks)
        return {"level": "complète" if ok == 4 else "partielle" if ok >= 2 else "en construction",
                "checks": [{"label": c[0], "ok": c[1], "detail": c[2]} for c in checks]}

    def prev_day(t):
        days = (read(DATA / t["slug"] / "history.json") or {}).get("days", [])
        y = next((d for d in reversed(days) if d["date"] < now[:10]), None)
        if not y:
            return None
        same = y.get("method") == days[-1].get("method")  # formule inchangée : les notes sont comparables
        return {"form": y.get("form") if same else None, "motivation": y.get("motivation") if same else None,
                "win_pct": y.get("win_pct"), "method_changed": not same}

    def nxt_file(t):
        files = [p for p in (read(f) for f in sorted((DATA / t["slug"] / "upcoming").glob("*.json"))) if p and not p.get("frozen")]
        return min(files, key=lambda p: p["kickoff"]) if files else None

    # Les prochains matchs, toutes équipes confondues, du plus proche au plus lointain.
    coming = {}
    for t in teams:
        tdir = DATA / t["slug"]
        for p in (read(f) for f in sorted((tdir / "upcoming").glob("*.json"))):
            if not p or p["kickoff"] < now:
                continue
            m = (p.get("facts") or {}).get("model") or {}
            home = {"id": t.get("fd_id"), "name": t["name"]} if p["home"] else {"id": p.get("opponent_fd_id"), "name": p["opponent"]}
            away = {"id": p.get("opponent_fd_id"), "name": p["opponent"]} if p["home"] else {"id": t.get("fd_id"), "name": t["name"]}
            entry = {"key": p["key"], "kickoff": p["kickoff"], "competition": p["competition"], "home": home, "away": away, "slug": t["slug"],
                     "frozen": bool(p.get("frozen")),
                     "probs": {"home": m["home_win"], "draw": m["draw"], "away": m["away_win"]} if m.get("available") else None,
                     "odds": ((p.get("facts") or {}).get("market") or {}).get("odds"),
                     "book": ((p.get("facts") or {}).get("market") or {}).get("bookmaker"),
                     # Les deux marquent, et la chance de chaque équipe de marquer (= l'autre ne garde pas sa cage inviolée).
                     "btts": {"both": m["both_score"], "home": round(100 - m["away_clean_sheet"], 1),
                              "away": round(100 - m["home_clean_sheet"], 1)} if m.get("available") else None}
            k = same_match(p["kickoff"], home, away)
            if k not in coming or (entry["probs"] and not coming[k]["probs"]):
                coming[k] = entry
        for m in (read(tdir / "matches.json") or {}).get("matches", []):
            if m["status"] in ("SCHEDULED", "TIMED") and m["utc_date"] >= now:
                k = same_match(m["utc_date"], m["home"], m["away"])
                coming.setdefault(k, {"key": f"fd-{m['fd_id']}", "kickoff": m["utc_date"], "competition": m["competition_name"], "home": m["home"],
                                      "away": m["away"], "slug": t["slug"], "frozen": False, "probs": None, "btts": None})
    horizon = _plus_days(now, 14)   # deux semaines de matchs : le calendrier et le filtre travaillent sur toute cette période
    upcoming15 = [e for e in sorted(coming.values(), key=lambda e: e["kickoff"]) if e["kickoff"][:10] <= horizon][:320]

    # Matchs passés dont l'analyse avait été figée, toutes équipes confondues.
    judged = {}
    for t in teams:
        for r in (read(DATA / t["slug"] / "verdicts.json") or {}).get("matches", []):
            k = (r["kickoff"], tuple(sorted((t["name"][:6], r["opponent"][:6]))))
            if k not in judged or (r.get("predicted") and not judged[k].get("predicted")):
                judged[k] = {**r, "slug": t["slug"], "team": t["name"], "team_fd_id": t.get("fd_id")}
    past = sorted(judged.values(), key=lambda r: r["kickoff"], reverse=True)
    scored = [r for r in past if r.get("predicted")]
    record = {"judged": len(scored), "favorite_correct": sum(bool(r["favorite_correct"]) for r in scored),
              "score_in_top5": sum(bool(r["score_in_top5"]) for r in scored),
              "mean_brier": round(sum(r["brier"] for r in scored) / len(scored), 3) if scored else None,
              "strong": [strong(r) for r in scored],
              "market": market_record(scored)}

    # Une source refusée par son fournisseur doit se voir sur le site, pas passer pour « aucun match ».
    published = read(DATA / "meta.json", {})
    refused = (read(DATA / "_apf" / "state.json", {}) or {}).get("refused")
    if refused:
        published["errors"] = (published.get("errors") or []) + [
            f"APIfootball.com refuse le compte depuis le {refused['since'][8:10]}/{refused['since'][5:7]} (essai terminé) : plus de nouvelles "
            "compositions ni statistiques par joueur de cette source. Ce qui a été relevé avant reste utilisé."]
    dump(DIST / "data" / "index.json", {
        "past": past[:20], "record": record,
        "next": upcoming15, "db": teamdb_summary(), "backtest": read(DATA / "_state" / "backtest.json"),
        "repo": os.environ.get("GITHUB_REPOSITORY"), "season": season,
        "teams": [{"slug": t["slug"], "name": t["name"], "fd_id": t.get("fd_id"), "summary": summary(t)} for t in teams],
        "meta": published})
    size = sum(f.stat().st_size for f in DIST.rglob("*") if f.is_file())
    print(f"public/ prêt : {sum(1 for f in DIST.rglob('*') if f.is_file())} fichiers, {size // 1024} Ko")


if __name__ == "__main__":
    main()
