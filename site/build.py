#!/usr/bin/env python3
"""Assemble le site dans dist/ : les pages + une copie des données utiles.

Seules les données affichées sont copiées (pas les fichiers bruts de match).
"""
import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE, DATA, DIST = ROOT / "site", ROOT / "data", ROOT / "dist"


def read(path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def dump(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def main():
    teams = read(ROOT / "config" / "teams.json")
    if not teams:
        sys.exit("config/teams.json introuvable ou vide")
    if DIST.exists():
        shutil.rmtree(DIST)
    DIST.mkdir()
    for name in ("index.html", "style.css", "app.js"):
        shutil.copy(SITE / name, DIST / name)
    (DIST / "_headers").write_text("/*\n  X-Robots-Tag: noindex, nofollow\n  Cache-Control: no-cache\n", encoding="utf-8")
    (DIST / "robots.txt").write_text("User-agent: *\nDisallow: /\n", encoding="utf-8")
    for t in teams:
        src, out = DATA / t["slug"], DIST / "data" / t["slug"]
        for name in ("diagnosis", "ratings", "events", "verdicts", "matches"):
            obj = read(src / f"{name}.json")
            if obj is not None:
                dump(out / f"{name}.json", obj)
        upcoming = [p for p in (read(f) for f in sorted((src / "upcoming").glob("*.json"))) if p]
        dump(out / "upcoming.json", sorted(upcoming, key=lambda p: p["kickoff"]))
    def summary(t):
        facts = (read(DATA / t["slug"] / "diagnosis.json") or {}).get("facts") or {}
        nxt = facts.get("motivation_next") or {}
        table = next((s for s in (facts.get("standings") or {}).values() if s and s["teams"] <= 24), None)
        return {"form": {k: (facts.get("form_score") or {}).get(k) for k in ("value", "confidence")},
                "motivation": {k: nxt.get(k) for k in ("value", "confidence")},
                "next": {k: nxt.get(k) for k in ("opponent", "kickoff", "competition", "home")} if nxt else None,
                "last5": (facts.get("form_last5") or {}).get("sequence"),
                "standing": {k: table[k] for k in ("competition", "position", "teams", "points")} if table else None,
                "win_pct": ((facts.get("win_stats") or {}).get("overall") or {}).get("win_pct")}

    dump(DIST / "data" / "index.json", {
        "repo": os.environ.get("GITHUB_REPOSITORY"),
        "teams": [{"slug": t["slug"], "name": t["name"], "fd_id": t.get("fd_id"), "summary": summary(t)} for t in teams],
        "meta": read(DATA / "meta.json", {})})
    size = sum(f.stat().st_size for f in DIST.rglob("*") if f.is_file())
    print(f"dist/ prêt : {sum(1 for f in DIST.rglob('*') if f.is_file())} fichiers, {size // 1024} Ko")


if __name__ == "__main__":
    main()
