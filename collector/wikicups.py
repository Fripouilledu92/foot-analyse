#!/usr/bin/env python3
"""Ligue Europa et Ligue Conférence, que nos sources de calendrier ne couvrent pas.

Source : les pages de saison de Wikipédia (phase de ligue), qui listent chaque match avec sa date, son heure et son
score. Wikipédia est tenue par des bénévoles : un score peut arriver avec quelques heures de retard. Licence CC BY-SA 4.0.

Écrit au même format que les autres compétitions, sous les codes EL et ECL. Une équipe déjà connue ailleurs
(championnat, Ligue des champions) garde son identifiant ; les autres en reçoivent un, stable, tiré de leur nom.
Relu toutes les trois heures, et à chaque passage les soirs de match. Les tours à élimination directe ne sont pas
encore lus : ils sont sur d'autres pages, à ajouter quand la phase de ligue sera finie.
"""
import re
import urllib.parse
import zlib
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import collect as c
import fallback
import odds

CUPS = {"EL": ("Ligue Europa", "UEFA Europa League league phase"), "ECL": ("Ligue Conférence", "UEFA Conference League league phase")}
OFFSET = 700000


def clean(text):
    """Nom d'équipe lisible à partir du texte wiki : liens, drapeaux et notes retirés."""
    text = re.sub(r"<ref.*?(</ref>|/>)", "", text, flags=re.S)
    text = re.sub(r"\{\{[^{}]*\}\}", "", text)
    text = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", text)
    return re.sub(r"\s+", " ", text.replace("&nbsp;", " ")).strip(" '")


def same_team(names, other):
    """Même club ? Plus strict que pour les cotes : ici une erreur donnerait à une équipe les matchs d'une autre.
    Égalité des noms une fois nettoyés, ou un seul mot d'écart (« Celta Vigo » et « RC Celta Vigo »), ou orthographe très proche."""
    import difflib
    b = odds.simple(other)
    for n in names:
        a = odds.simple(n)
        if not a or not b:
            continue
        if a == b:
            return True
        ta, tb = set(a.split()), set(b.split())
        if (ta <= tb or tb <= ta) and abs(len(ta) - len(tb)) <= 1 and min(len(ta), len(tb)) >= 1 and max(len(ta), len(tb)) <= 3 and len(min(a, b, key=len)) >= 5:
            return True
        if difflib.SequenceMatcher(None, a, b).ratio() >= 0.92:
            return True
    return False


def known_ids():
    """Noms et identifiants de toutes les équipes déjà connues : équipes suivies d'abord, puis celles des autres compétitions."""
    out = []
    for t in c.read(c.TEAMS_FILE, []):
        if t.get("fd_id"):
            out.append((t["fd_id"], [t["name"]] + list(t.get("aliases", []))))
    seen = {i for i, _ in out}
    for f in sorted((c.DATA / "_matches").glob("*.json")):
        if f.stem in CUPS:
            continue
        for m in c.read(f, {"matches": []})["matches"]:
            for side in ("home", "away"):
                if m[side + "_id"] not in seen:
                    seen.add(m[side + "_id"])
                    out.append((m[side + "_id"], [m[side]]))
    return out


def main():
    year = c.NOW.year if c.NOW.month >= 7 else c.NOW.year - 1
    label = f"{year}–{str(year + 1)[2:]}"
    directory, cache = None, {}

    def team_id(name):
        nonlocal directory
        if name not in cache:
            directory = directory or known_ids()
            hit = next((row for row in directory if same_team(row[1], name)), None)
            cache[name] = hit[0] if hit else OFFSET + zlib.crc32(name.encode("utf-8")) % 90000
        return cache[name]
    for code, (name, title) in CUPS.items():
        path = c.DATA / "_matches" / f"{code}.json"
        old = c.read(path, None)
        live = bool(old) and any(c.iso(c.NOW - timedelta(hours=4)) <= m["utc_date"] <= c.iso(c.NOW + timedelta(minutes=30)) for m in old["matches"])
        if old and not live and old.get("fetched_at", "") >= c.iso(c.NOW - timedelta(hours=3)):
            continue
        try:
            j = fallback.get("https://en.wikipedia.org/w/api.php?action=parse&prop=wikitext&format=json&redirects=1&page="
                             + urllib.parse.quote(f"{label} {title}"))
            text = j["parse"]["wikitext"]["*"]
        except Exception as e:   # la page peut manquer ou Wikipédia ne pas répondre : on garde le dernier calendrier connu
            print(f"{name} : page non lue ({type(e).__name__}), dernier calendrier conservé")
            continue
        matches = []
        for box in re.split(r"\{\{#invoke:Football box\|main", text)[1:]:
            field = lambda k: (re.search(rf"\|\s*{k}\s*=\s*(.*?)(?=\n\|\s*\w+\s*=|\n\}}\}})", box, re.S) or [None, ""])[1].strip()
            d = re.search(r"Start date\|(\d{4})\|(\d{1,2})\|(\d{1,2})", field("date"))
            t = re.search(r"(\d{1,2}):(\d{2})", field("time"))
            home, away = clean(field("team1")), clean(field("team2"))
            if not d or not home or not away:
                continue
            local = datetime(int(d[1]), int(d[2]), int(d[3]), int(t[1]) if t else 21, int(t[2]) if t else 0, tzinfo=ZoneInfo("Europe/Paris"))
            when = c.iso(local.astimezone(ZoneInfo("UTC")))
            sc = re.search(r"(\d+)\s*[–-]\s*(\d+)", clean(field("score")))
            done = bool(sc)
            matches.append({"id": OFFSET * 10 + zlib.crc32(f"{code}{when[:10]}{home}{away}".encode("utf-8")) % 900000, "utc_date": when,
                            "status": "FINISHED" if done else ("TIMED" if when > c.iso(c.NOW - timedelta(hours=3)) else "IN_PLAY"),
                            "stage": "LEAGUE_STAGE", "matchday": None, "home_id": team_id(home), "home": home, "away_id": team_id(away), "away": away,
                            "home_goals": int(sc[1]) if done else None, "away_goals": int(sc[2]) if done else None, "ht_home": None, "ht_away": None})
        if len(matches) < 20:
            print(f"{name} : page lue mais trop peu de matchs reconnus ({len(matches)}), dernier calendrier conservé")
            continue
        # Un match dont l'heure est passée depuis plus de 3 heures sans score sur la page : résultat pas encore saisi par les bénévoles.
        for m in matches:
            if m["status"] == "IN_PLAY" and m["utc_date"] < c.iso(c.NOW - timedelta(hours=3)):
                m["status"] = "TIMED" if m["utc_date"] > c.iso(c.NOW) else "FINISHED_UNKNOWN"
        matches = [m for m in matches if m["status"] != "FINISHED_UNKNOWN"]
        matches.sort(key=lambda m: m["utc_date"])
        c.write(path, {"source": "Wikipédia (page de saison, CC BY-SA 4.0)", "competition": code, "fetched_at": c.iso(c.NOW), "v": 2, "name": name, "matches": matches})
        table = {}
        for m in matches:
            if m["status"] != "FINISHED":
                continue
            for tid, tname, gf, ga in ((m["home_id"], m["home"], m["home_goals"], m["away_goals"]), (m["away_id"], m["away"], m["away_goals"], m["home_goals"])):
                r = table.setdefault(tid, {"team_id": tid, "team": tname, "played": 0, "won": 0, "draw": 0, "lost": 0, "points": 0, "goals_for": 0, "goals_against": 0})
                r["played"] += 1; r["goals_for"] += gf; r["goals_against"] += ga
                r["won" if gf > ga else "draw" if gf == ga else "lost"] += 1
                r["points"] += 3 if gf > ga else 1 if gf == ga else 0
        ranked = sorted(table.values(), key=lambda r: (-r["points"], -(r["goals_for"] - r["goals_against"]), -r["goals_for"], r["team"]))
        for i, r in enumerate(ranked, 1):
            r["position"], r["goal_difference"] = i, r["goals_for"] - r["goals_against"]
        finished = sum(m["status"] == "FINISHED" for m in matches)
        c.write(c.DATA / "_standings" / f"{code}.json", {"source": "classement calculé d'après les résultats (Wikipédia)", "competition": code, "name": name,
                                                        "fetched_at": c.iso(c.NOW), "finished": finished, "matchday": None, "tables": [{"group": None, "table": ranked}]})
        if not (c.DATA / "_scorers" / f"{code}.json").exists():
            c.write(c.DATA / "_scorers" / f"{code}.json", {"source": "aucune source gratuite pour les buteurs de cette compétition", "competition": code, "scorers": []})
        followed = {t["fd_id"]: t["slug"] for t in c.read(c.TEAMS_FILE, [])}
        mine = sorted({followed[i] for m in matches for i in (m["home_id"], m["away_id"]) if i in followed})
        print(f"{name} : {len(matches)} matchs dont {finished} joués, {len(ranked)} équipes ; équipes suivies : {', '.join(mine) or 'aucune'}")


if __name__ == "__main__":
    main()
