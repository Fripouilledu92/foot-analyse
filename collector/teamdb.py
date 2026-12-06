#!/usr/bin/env python3
"""Base de données de toutes les équipes déjà observées, suivies ou non.

Chaque match capturé chez le fournisseur (ceux des équipes suivies, et ceux des autres
clubs de leurs championnats) contient la feuille de match des DEUX équipes : qui était
dans le groupe, combien de minutes, buts, passes décisives, occasions créées, tirs, note.
On range tout cela par équipe, une fois pour toutes. Quand une équipe revient comme
adversaire, ses chiffres sont déjà là.

Deux usages :
  - savoir quels matchs un joueur a manqués (absent de la feuille de match), pour
    mesurer ce que son équipe fait réellement sans lui ;
  - connaître sa part des occasions créées, en plus de sa part des buts.

Limite : le fournisseur gratuit ne donne que les matchs de la veille, du jour et du
lendemain. La base ne remonte donc pas avant le lancement ; elle grossit chaque jour.
"""
import collect as c
import news

DB = c.DATA / "_teamdb"


def pkey(name):
    parts = news.normalize(name).split()
    return (parts[-1] + "|" + parts[0][0]) if parts else ""


def best_name(name, candidates):
    """Parmi des noms de joueurs d'une même équipe, celui qui désigne le même joueur que « name ». None si aucun ou doute.

    Les fournisseurs n'écrivent pas les noms pareil : « Marcus Thuram-Ulien » / « M. Thuram », « Bartra » / « M. Bartra »,
    « Nicolás Ezequiel Fernández » / « E. Fernández ». La seule clé « nom + initiale » ratait ces joueurs, qui passaient
    alors pour des joueurs « qui ne jouent presque pas »."""
    nt = news.normalize(name).split()
    if not nt:
        return None
    scored = []
    for cand in candidates:
        ct = news.normalize(cand).split()
        if not ct:
            continue
        if ct == nt:
            scored.append((100, cand))
            continue
        common = {t for t in nt if len(t) >= 3} & {t for t in ct if len(t) >= 3}
        if not common:
            continue
        score = 50 + 10 * len(common) + (10 if nt[-1] == ct[-1] else 0)
        if len(nt) > 1 and len(ct) > 1:
            if nt[0][0] == ct[0][0]:
                score += 10
            elif ct[0][0] in {t[0] for t in nt} or nt[0][0] in {t[0] for t in ct}:
                score += 5          # initiale d'un deuxième prénom (« E. Fernández » pour Nicolás Ezequiel)
            elif len(common) < 2:
                score -= 25         # même nom de famille, autre prénom : un autre joueur
        scored.append((score, cand))
    scored.sort(reverse=True)
    if not scored or scored[0][0] < 60 or (len(scored) > 1 and scored[1][0] == scored[0][0] and scored[1][1] != scored[0][1]):
        return None
    return scored[0][1]


def resolve(db, name):
    """Clé de ce joueur dans la base d'une équipe (None si on ne l'y trouve pas)."""
    if not db:
        return None
    cache = db.setdefault("_names", {})
    if not cache:
        for m in db["matches"].values():
            for k, pl in m["players"].items():
                cache.setdefault(pl["name"], k)
    if pkey(name) in cache.values():
        return pkey(name)
    hit = best_name(name, cache)
    return cache[hit] if hit else None


def rows(side):
    out = {}
    for p in side.get("players", []):
        st = (p.get("statistics") or [{}])[0]
        g = st.get("games") or {}
        k = pkey(p["player"]["name"])
        if not k:
            continue
        try:
            rating = round(float(g.get("rating")), 2) if g.get("rating") else None
        except (TypeError, ValueError):
            rating = None
        out[k] = {"name": p["player"]["name"], "min": g.get("minutes") or 0, "pos": g.get("position"),
                  "goals": (st.get("goals") or {}).get("total") or 0, "assists": (st.get("goals") or {}).get("assists") or 0,
                  "key": (st.get("passes") or {}).get("key") or 0, "shots": (st.get("shots") or {}).get("total") or 0,
                  "rating": rating}
    return out


def build():
    files = sorted(c.DATA.glob("*/match_stats/*.json")) + sorted((c.DATA / "_reference").glob("*.json"))
    dbs, added = {}, 0
    for f in files:
        m = c.read(f, None)
        if not m or len(m.get("players") or []) != 2 or not m.get("teams"):
            continue
        fid, date = str(m["fixture"]["id"]), m["fixture"]["date"][:10]
        names = {m["teams"][s]["id"]: m["teams"][s]["name"] for s in ("home", "away")}
        goals = {m["teams"]["home"]["id"]: m["goals"]["home"], m["teams"]["away"]["id"]: m["goals"]["away"]}
        for side in m["players"]:
            tid = side["team"]["id"]
            players = rows(side)
            if sum(p["min"] for p in players.values()) < 600:   # feuille incomplète : match pas terminé
                continue
            db = dbs.get(tid) or dbs.setdefault(tid, c.read(DB / f"{tid}.json", {"team_id": tid, "name": names.get(tid), "matches": {}}))
            opp = next((i for i in names if i != tid), None)
            if fid not in db["matches"]:
                added += 1
            db["matches"][fid] = {"date": date, "opponent": names.get(opp), "goals_for": goals.get(tid),
                                  "goals_against": goals.get(opp), "players": players}
    for tid, db in dbs.items():
        c.write(DB / f"{tid}.json", db)
    index = {}
    for f in sorted(DB.glob("*.json")):
        if f.stem == "index":
            continue
        d = c.read(f, {})
        dates = sorted(x["date"] for x in d.get("matches", {}).values())
        index[f.stem] = {"name": d.get("name"), "matches": len(dates), "first": dates[0] if dates else None, "last": dates[-1] if dates else None}
    c.write(DB / "index.json", {"updated_at": c.iso(c.NOW), "teams": index})
    print(f"base des équipes : {len(index)} équipes, {sum(v['matches'] for v in index.values())} feuilles de match, {added} nouvelle(s)")


def load(team_id):
    return c.read(DB / f"{team_id}.json", None) if team_id else None


def missed_dates(db, key, before):
    """Dates des matchs où ce joueur, déjà vu dans le groupe de l'équipe, n'était pas sur la feuille de match."""
    if not db:
        return set()
    ms = [m for m in db["matches"].values() if m["date"] < before]
    if not any(key in m["players"] for m in ms):
        return set()
    return {m["date"] for m in ms if key not in m["players"]}


def chances(db, key, before):
    """Occasions créées par ce joueur et part de celles de son équipe, sur les matchs observés. None s'il y en a moins de 2."""
    if not db:
        return None
    ms = [m for m in db["matches"].values() if m["date"] < before]
    total = sum(p["key"] for m in ms for p in m["players"].values())
    if len(ms) < 2 or not total:
        return None
    mine = sum(m["players"][key]["key"] for m in ms if key in m["players"])
    return {"created": mine, "team": total, "share": mine / total, "matches": len(ms)}


def regular(db, key, before):
    """Titulaire habituel ? True s'il a joué au moins 45 minutes dans la moitié des matchs observés (2 au minimum),
    False s'il n'a presque jamais joué sur 8 matchs observés ou plus, None si on ne peut pas savoir."""
    if not db:
        return None
    ms = [m for m in db["matches"].values() if m["date"] < before]
    if len(ms) < 3:
        return None
    share = sum(1 for m in ms if m["players"].get(key, {}).get("min", 0) >= 45) / len(ms)
    if share >= 0.5:
        return True
    # « Joue très peu » ne se conclut que sur une large part de la saison : sur quelques matchs récents, un titulaire
    # blessé depuis trois semaines aurait l'air de ne jamais jouer.
    return False if len(ms) >= 8 and share < 0.15 else None


if __name__ == "__main__":
    build()
