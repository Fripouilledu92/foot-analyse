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


def main():
    teams = read(ROOT / "config" / "teams.json")
    if not teams:
        sys.exit("config/teams.json introuvable ou vide")
    if DIST.exists():
        shutil.rmtree(DIST)
    DIST.mkdir()
    for name in ("index.html", "style.css", "app.js"):
        shutil.copy(SITE / name, DIST / name)
    (DIST / "robots.txt").write_text("User-agent: *\nDisallow: /\n", encoding="utf-8")
    meta0 = read(DATA / "meta.json", {})
    stamp = meta0.get("updated_at") or "2026-07-01"
    season = str(int(stamp[:4]) if int(stamp[5:7]) >= 7 else int(stamp[:4]) - 1)
    for t in teams:
        src, out = DATA / t["slug"], DIST / "data" / t["slug"]
        for name in ("diagnosis", "events", "verdicts", "matches", "squad", "changes"):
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
        return {"form": {k: (facts.get("form_score") or {}).get(k) for k in ("value", "confidence")},
                "motivation": {k: nxt.get(k) for k in ("value", "confidence")},
                "next": {k: nxt.get(k) for k in ("opponent", "kickoff", "competition", "home")} if nxt else None,
                "last5": (facts.get("form_last5") or {}).get("sequence"),
                "standing": {k: table[k] for k in ("competition", "position", "teams", "points")} if table else None,
                "win_pct": ((facts.get("win_stats") or {}).get("overall") or {}).get("win_pct"),
                "breaking": len(facts.get("breaking") or []) + len(((nxt_file(t) or {}).get("facts") or {}).get("breaking") or [])}

    def nxt_file(t):
        files = [p for p in (read(f) for f in sorted((DATA / t["slug"] / "upcoming").glob("*.json"))) if p and not p.get("frozen")]
        return min(files, key=lambda p: p["kickoff"]) if files else None

    dump(DIST / "data" / "index.json", {
        "repo": os.environ.get("GITHUB_REPOSITORY"), "season": season,
        "teams": [{"slug": t["slug"], "name": t["name"], "fd_id": t.get("fd_id"), "summary": summary(t)} for t in teams],
        "meta": read(DATA / "meta.json", {})})
    size = sum(f.stat().st_size for f in DIST.rglob("*") if f.is_file())
    print(f"public/ prêt : {sum(1 for f in DIST.rglob('*') if f.is_file())} fichiers, {size // 1024} Ko")


if __name__ == "__main__":
    main()
