#!/usr/bin/env python3
"""Compositions officielles et alertes de dernière minute.

Une composition officielle est un FAIT (publiée environ une heure avant le match).
On la compare aux joueurs décisifs de l'équipe (buts et passes décisives) et, quand
la saison est assez notée, aux titulaires habituels. Si des cadres manquent, on
produit une alerte et on corrige l'estimation de buts du modèle.

La correction est volontairement simple et prudente : on retire à l'équipe la moitié
de la part de ses buts marquée par les absents, avec un plancher. C'est une
estimation, affichée avec le pronostic d'avant correction.
"""
import re
from datetime import timedelta

import collect as c
import news
import teamdb
import sportmonks
import sportsmole

BREAKING_WINDOW = timedelta(hours=24)
BREAKING_CATEGORIES = ("blessure", "suspension", "discipline", "vie_du_groupe")
MIN_FACTOR = 0.6
SHRINK_ABS = 12     # nombre de matchs « sans lui » à partir duquel le constat pèse autant que l'a priori
MIN_SEEN = 3        # en dessous, les matchs « sans lui » ne prouvent rien (un seul match = du bruit) : non comptés
SURE_SEEN = 6       # en dessous, le constat peut réduire le poids d'un joueur de moitié au plus, jamais l'annuler
HISTORY = c.DATA / "_state" / "absences_history.json"


def effect(part, played, results, missed_dates, before, comps=None, regular=None):
    """Ce que l'absence d'UN joueur change vraiment pour son équipe. Estimation.

    Trois idées :
    1. A priori, un absent retire la moitié de la part des buts de l'équipe qu'il a marquée (son niveau offensif).
    2. Constat : sur les matchs déjà joués sans lui, l'équipe marque-t-elle moins, encaisse-t-elle plus ?
       Plus ces matchs sont nombreux, plus le constat remplace l'a priori. Marche dans les deux sens :
       un gros buteur bien remplacé pèse peu, un défenseur discret dont l'absence fait encaisser pèse.
    3. Déjà compté : les chiffres de l'équipe incluent déjà les matchs joués sans lui. On ne retire que le reste.
    """
    done = [r for r in results if r["date"][:10] < before]
    n_all = len(done)
    gf = sum(r["goals_for"] for r in done) / n_all if n_all else 0
    ga = sum(r["goals_against"] for r in done) / n_all if n_all else 0
    without = [r for r in done if r["date"][:10] in missed_dates]
    n = len(without)
    # Un absent qui ne marque pas compte aussi (gardien, défenseur, milieu) : petit effet forfaitaire, plus fort s'il
    # est titulaire habituel d'après les feuilles de match observées, nul s'il ne joue presque jamais.
    # regular : True (titulaire habituel), False (ne joue presque pas), None (inconnu, faute de matchs observés).
    base_att, base_def = {True: (0.02, 0.03), False: (0.0, 0.0), None: (0.0075, 0.01)}[regular]
    prior = 0.5 * part + base_att
    att, dfn, seen = prior, base_def, None
    if n:
        gf_w, ga_w = sum(r["goals_for"] for r in without) / n, sum(r["goals_against"] for r in without) / n
        seen = {"matches": n, "goals_for": round(gf_w, 2), "goals_for_season": round(gf, 2),
                "goals_against": round(ga_w, 2), "goals_against_season": round(ga, 2),
                "points_per_game": round(sum({"V": 3, "N": 1}.get(r["result"], 0) for r in without) / n, 2)}
        # Les buts d'un match varient beaucoup d'une fois sur l'autre : un ou deux matchs sans le joueur ne disent rien
        # de son importance. Le constat ne compte qu'à partir de MIN_SEEN matchs, et pèse peu tant qu'ils sont rares.
        if n >= MIN_SEEN and gf > 0:
            att = (n * (1 - gf_w / gf) + SHRINK_ABS * prior) / (n + SHRINK_ABS)
        if n >= MIN_SEEN and ga > 0:
            dfn = (n * (ga_w / ga - 1) + SHRINK_ABS * base_def) / (n + SHRINK_ABS)
        if n < SURE_SEEN:
            att, dfn = max(att, 0.5 * prior), max(dfn, 0.5 * base_def)
    att, dfn = max(-0.10, min(0.40, att)), max(-0.10, min(0.30, dfn))
    # « played » ne couvre que les compétitions où le joueur figure au classement des buteurs : on compare à ces matchs-là.
    in_comps = sum(1 for r in done if not comps or r.get("competition") in comps)
    missed = max(n, in_comps - played) if played is not None and in_comps else n
    absorbed = min(1.0, missed / n_all) if n_all else 0.0
    undo = lambda f: f / ((1 - absorbed) + f * absorbed)   # la moyenne de l'équipe contient déjà une part de matchs sans lui
    f_att, f_def = undo(1 - att), undo(1 + dfn)
    loss = (1 - f_att) + (f_def - 1)
    # « Fait mieux sans lui » ne se dit que d'un titulaire habituel, sur assez de matchs : pour un remplaçant, l'écart
    # vient surtout des matchs qu'il joue (rotation, adversaires), pas de lui.
    weight = ("l'équipe fait mieux sans lui" if loss < -0.01 and regular is True and n >= SURE_SEEN else
              "sans effet mesurable" if loss < 0.01 else
              "faible" if loss < 0.03 else "moyen" if loss < 0.08 else "fort")
    why = []
    if n >= 1:
        fr = lambda x: str(x).replace(".", ",")     # virgule décimale, à la française
        why.append(f"sans lui sur {n} match(s) : {fr(seen['goals_for'])} but(s) marqué(s) par match contre {fr(seen['goals_for_season'])} en moyenne, "
                   f"{fr(seen['goals_against'])} encaissé(s) contre {fr(seen['goals_against_season'])}"
                   + (" (trop peu de matchs pour en tirer une conclusion : non compté)" if n < MIN_SEEN else ""))
    if missed >= 2 and n_all:
        why.append(f"déjà absent d'environ {missed} des {n_all} matchs joués : c'est en grande partie déjà dans les chiffres de l'équipe"
                   if absorbed >= 0.4 else f"a déjà manqué environ {missed} des {n_all} matchs joués")
    if regular is True:
        why.append("titulaire habituel d'après les feuilles de match observées")
    elif regular is False:
        why.append("joue très peu d'après les feuilles de match observées")
    elif not part:
        why.append("importance réelle inconnue (aucun but, trop peu de matchs observés) : petit effet forfaitaire compté")
    if not why:
        why.append("aucun match sans lui observé : poids estimé d'après sa part des buts et des occasions créées" if part else
                   "aucun but, aucune occasion créée connue et aucun match sans lui observé : aucun effet chiffré")
    return {"f_att": f_att, "f_def": f_def, "loss": loss, "weight": weight, "why": " ; ".join(why), "seen": seen,
            "missed": missed, "absorbed_pct": round(100 * absorbed)}


def tally(scorers_):
    agg = {}
    for s in scorers_ or []:
        a = agg.setdefault(pkey(s["player"]), {"goals": 0, "assists": 0, "played": None, "comps": set(), "name": s["player"]})
        a["goals"] += s.get("goals") or 0
        a["assists"] += s.get("assists") or 0
        if s.get("played") is not None:
            a["played"] = (a["played"] or 0) + s["played"]
            a["comps"].add(s.get("competition"))
    return agg


def surname(name):
    parts = news.normalize(name).split()
    return parts[-1] if parts else ""


def key_players(scorers, limit=5):
    """Joueurs décisifs : les plus gros totaux buts + passes décisives, toutes compétitions couvertes."""
    agg = {}
    for s in scorers or []:
        p = agg.setdefault(s["player"], {"name": s["player"], "goals": 0, "assists": 0})
        p["goals"] += s.get("goals") or 0
        p["assists"] += s.get("assists") or 0
    ranked = sorted(agg.values(), key=lambda p: -(p["goals"] + p["assists"]))
    return [p for p in ranked if p["goals"] + p["assists"] >= 2][:limit]


def from_sportmonks(m, team_af_id, fd_ids):
    """Composition officielle relevée par Sportmonks, remise au format habituel. None si elle n'est pas encore parue."""
    nxt = sportmonks.next_for(fd_ids[0], fd_ids[1], m["home"], m["kickoff"])
    if not nxt or len(nxt[0].get("xi") or []) < 11 or len(nxt[1].get("xi") or []) < 11:
        return None
    side = lambda s, tid: {"team": {"id": tid, "name": s.get("name")}, "formation": None, "coach": None,
                           "startXI": [{"player": {"id": None, "name": n}} for n in s["xi"]],
                           "substitutes": [{"player": {"id": None, "name": n}} for n in s.get("bench") or []]}
    return {"source": nxt[0].get("source") or "sportmonks.com", "captured_at": nxt[2], "lineups": [side(nxt[0], team_af_id or -2), side(nxt[1], -1)]}


def load(tdir, m):
    """Composition officielle capturée pour ce match, si elle existe."""
    fixtures = c.read(tdir / "af_fixtures.json", {})
    if m["key"].startswith("af-"):
        fid = m["key"][3:]
    else:
        fid = next((k for k, fx in fixtures.items() if fx["utc_date"][:10] == m["kickoff"][:10]), None)
    return c.read(tdir / "lineups" / f"{fid}.json", None) if fid else None


def check(lineup, af_team_id, is_team, scorers, team_goals, usual=None):
    """Analyse la composition d'une des deux équipes. usual : identifiants des titulaires habituels."""
    side = next((lu for lu in lineup.get("lineups", [])
                 if (lu["team"]["id"] == af_team_id) == is_team and lu.get("startXI")), None)
    if not side:
        return None
    xi = [p["player"] for p in side["startXI"]]
    bench = [p["player"] for p in side.get("substitutes", [])]
    xi_names, bench_names = {surname(p["name"]) for p in xi}, {surname(p["name"]) for p in bench}
    keys = []
    for k in key_players(scorers):
        s = surname(k["name"])
        keys.append({**k, "status": "titulaire" if s in xi_names else "remplaçant" if s in bench_names else "absent du groupe"})
    missing = [k for k in keys if k["status"] != "titulaire"]
    share = sum(k["goals"] for k in missing) / team_goals if team_goals else 0
    usual_in = None if not usual else sum(1 for p in xi if p["id"] in usual)
    level = None
    if keys and (keys[0]["status"] != "titulaire" or len(missing) >= 2) or (usual_in is not None and usual_in <= 5):
        level = "fort"
    elif missing or (usual_in is not None and usual_in <= 7):
        level = "moyen"
    name = side["team"]["name"]
    bits = []
    if missing:
        bits.append("pas titulaire" + ("s" if len(missing) > 1 else "") + " : "
                    + ", ".join(f"{k['name']} ({k['goals']} buts, {k['assists']} passes, {k['status']})" for k in missing))
    if usual_in is not None:
        bits.append(f"{usual_in} titulaires habituels sur 11")
    return {
        "team": name, "captured_at": lineup.get("captured_at"), "formation": side.get("formation"),
        "coach": (side.get("coach") or {}).get("name"), "starters": [p["name"] for p in xi],
        "key_players": keys, "missing_key": [k["name"] for k in missing],
        "usual_starters_in_xi": usual_in, "level": level,
        "goal_share_missing_pct": round(100 * share, 1),
        "factor": round(max(MIN_FACTOR, 1 - 0.5 * share), 3),
        "summary_fr": (f"{name} : " + " ; ".join(bits)) if bits else f"{name} : tous les joueurs décisifs sont titulaires",
        "source": (lineup.get("source") or "api-football.com") + " (composition officielle)",
    }


def usual_starters(players, min_matches=3):
    """Les 11 joueurs les plus utilisés de la saison en cours, dès qu'assez de matchs sont notés."""
    rated = [p for p in players or [] if p.get("matches", 0) >= min_matches]
    if len(rated) < 11:
        return None
    return {p["id"] for p in sorted(rated, key=lambda p: -p["minutes"])[:11]}


def breaking(team_events, opp_events, team_lu, opp_lu, team_name, opp_name):
    """Alertes de dernière minute, les plus graves et les plus sûres d'abord."""
    limit = c.iso(c.NOW - BREAKING_WINDOW)
    out = []
    for lu in (team_lu, opp_lu):
        if lu and lu["level"]:
            out.append({"level": lu["level"], "kind": "composition", "team": lu["team"], "confirmed": True,
                        "title": "Composition officielle remaniée" if lu["level"] == "fort" else "Cadre absent du onze de départ",
                        "detail": lu["summary_fr"], "time": lu["captured_at"],
                        "effect": "L'estimation de buts de cette équipe a été corrigée." if lu["factor"] < 1 else
                                  "Aucune correction chiffrée : les absents n'ont pas marqué.",
                        "sources": [{"media": "API-Football", "reliability": "officiel", "link": None}]})
    for events, name in ((team_events, team_name), (opp_events, opp_name)):
        for e in events or []:
            if e["impact"] != "fort" or e["category"] not in BREAKING_CATEGORIES or e["first_date"] < limit:
                continue
            out.append({"level": "fort", "kind": "presse", "team": name, "confirmed": e["confirmed"],
                        "title": {"blessure": "Blessure, forfait ou retour", "suspension": "Suspension",
                                  "discipline": "Problème de discipline", "vie_du_groupe": "Problème interne"}[e["category"]],
                        "detail": e["summary_fr"], "time": e["first_date"], "key": e["key"],
                        "effect": "Information prise en compte dans l'analyse." if e["confirmed"] else
                                  "Non confirmée : affichée pour information, elle ne modifie ni l'analyse ni les probabilités.",
                        "sources": [{k: s.get(k) for k in ("media", "reliability", "link")} for s in e["sources"][:3]]})
    out.sort(key=lambda b: (not b["confirmed"], b["level"] != "fort", b["time"] or ""), reverse=False)
    return out


# ---------- absents officiels (blessés, suspendus) et charge de minutes ----------

PARTS = (("cruciate", "ligament croisé du genou"), ("acl", "ligament croisé du genou"), ("meniscus", "ménisque"), ("knee", "genou"),
         ("hamstring", "ischio-jambiers"), ("achilles", "tendon d'Achille"), ("ankle", "cheville"), ("calf", "mollet"),
         ("thigh", "cuisse"), ("groin", "aine"), ("adductor", "adducteurs"), ("hip", "hanche"), ("foot", "pied"), ("toe", "orteil"),
         ("heel", "talon"), ("leg", "jambe"), ("back", "dos"), ("shoulder", "épaule"), ("collarbone", "clavicule"), ("rib", "côte"),
         ("head", "tête"), ("concussion", "commotion"), ("hand", "main"), ("wrist", "poignet"), ("arm", "bras"), ("muscle", "muscle"))
WHOLE = (("red card", "suspendu (carton rouge)"), ("yellow card", "suspendu (cumul de cartons jaunes)"), ("suspen", "suspendu"),
         ("illness", "malade"), ("ill", "malade"), ("virus", "malade"), ("surgery", "opération"), ("inactive", "hors du groupe"),
         ("loan", "prêté par l'adversaire : ne peut pas jouer ce match"), ("personal", "raisons personnelles"),
         ("national", "retenu en sélection"), ("coach", "choix de l'entraîneur"), ("rest", "au repos"), ("knock", "coup"),
         ("fitness", "manque de condition"), ("unknown", "motif non précisé"))


def reason_fr(text):
    """Motif d'absence en français. Les fournisseurs l'écrivent en anglais (« Knee Injury », « Red Card »)."""
    if not text:
        return "motif non précisé"
    base, _, tail = text.partition(", retour prévu le ")
    low = " " + base.lower() + " "
    out = next((fr for en, fr in WHOLE if en in low and not (en in ("ill", "rest") and f" {en} " not in low)), None)
    if not out:
        part = next((fr for en, fr in PARTS if en in low), None)
        if part:
            kind = "fracture" if ("broken" in low or "fractur" in low) else "rupture" if ("tear" in low or "ruptur" in low) else "blessure"
            out = "blessure musculaire" if part == "muscle" and kind == "blessure" else f"{kind} : {part}"
        elif any(w in low for w in ("injur", "problem", "strain")):
            out = "blessure (sans précision)"
        else:
            out = base.strip()          # déjà en français, ou motif inconnu : laissé tel quel
    if tail:
        y, m, d = (tail.split("-") + ["", ""])[:3]
        out += f", retour prévu le {d}/{m}/{y}" if d and m else f", retour prévu le {tail}"
    return out


def pkey(name):
    """Clé de rapprochement entre les deux fournisseurs : nom de famille + initiale du prénom."""
    parts = news.normalize(name).split()
    return (parts[-1] + "|" + parts[0][0]) if parts else ""


JUNK = set("""league ligue liga cup coupe copa trophy champions europa conference premier bundesliga serie eredivisie
stadium stadion stade arena park camp nou bernabeu anfield trafford emirates etihad wembley san siro road lane
city united fc cf club real athletic atletico sporting""".split())
_NAMES = {}


def roster(fd_id):
    """Noms connus du groupe d'une équipe : effectif relevé (équipes suivies) et joueurs vus sur ses feuilles de match."""
    if fd_id in _NAMES:
        return _NAMES[fd_id]
    names = set()
    slug = next((t["slug"] for t in c.read(c.TEAMS_FILE, []) if t.get("fd_id") == fd_id), None)
    _NAMES[("full", fd_id)] = bool(slug)      # effectif complet connu (équipe suivie) ou seulement les joueurs vus jouer
    if slug:
        names |= {p["name"] for p in (c.read(c.DATA / slug / "squad.json", {}) or {}).get("squad", [])}
    for db in (sportmonks.load(fd_id),):
        for mt in (db or {}).get("matches", {}).values():
            names |= {p["name"] for p in mt["players"].values()}
    _NAMES[fd_id] = [t for t in (news.normalize(n).split() for n in names) if t]
    return _NAMES[fd_id]


def in_roster(name, ros):
    """Ce nom désigne-t-il un joueur du groupe ? Même nom de famille, et même prénom ou même initiale s'il y en a un."""
    nt = news.normalize(name).split()
    if not nt:
        return False
    for rt in ros:
        if len(rt) == 1 and rt[0] in nt:      # joueur connu sous un seul nom (« Emerson », « Rodri »)
            return True
        if nt[-1] not in rt and not (len(nt) >= 2 and " ".join(nt[-2:]) in " ".join(rt)):
            continue
        if len(nt) == 1 or len(rt) == 1 or nt[0] in rt or nt[0][0] == rt[0][0]:
            return True
    return False


def club_words():
    if "clubs" not in _NAMES:
        _NAMES["clubs"] = {news.normalize(x[k]) for f in (c.DATA / "_matches").glob("*.json")
                           for x in c.read(f, {"matches": []})["matches"] for k in ("home", "away") if x.get(k)}
    return _NAMES["clubs"]


def press_clean(sm, fd_ids):
    """Absents lus dans la presse, contrôlés : on ne garde qu'un nom qui est un joueur du groupe de l'équipe.

    L'article cite aussi des clubs, des stades, des compétitions et des joueurs d'autres équipes : sans ce contrôle,
    « Champions League », « Camp Nou » ou un joueur du Real Madrid se retrouvaient dans les absents.
    Un joueur rangé du mauvais côté mais connu dans l'autre groupe est replacé. Quand on ne connaît pas le groupe
    d'une équipe (adversaire jamais observé), on écarte au moins ce qui n'est manifestement pas un joueur."""
    ros = {"team": roster(fd_ids[0]), "opp": roster(fd_ids[1])}
    out, dropped = {"team": [], "opp": []}, []
    for k, other in (("team", "opp"), ("opp", "team")):
        for x in sm[k].get("out") or []:
            name = re.sub(r"['’]s$", "", x["player"].strip(" .,;:"))
            nt = news.normalize(name).split()
            junk = (not nt or set(nt) & JUNK or news.normalize(name) in club_words()
                    or (len(nt) > 1 and any(set(nt) <= set(w.split()) for w in club_words())))
            mine, theirs = in_roster(name, ros[k]), in_roster(name, ros[other])
            known = len(ros[k]) >= 14 and _NAMES.get(("full", fd_ids[0 if k == "team" else 1]))   # effectif complet connu
            if junk and not mine:
                dropped.append(name)
            elif mine or (not known and not theirs):
                out[k].append({**x, "player": name})
            elif theirs or (not junk and _NAMES.get(("full", fd_ids[0 if k == "team" else 1])) and not _NAMES.get(("full", fd_ids[1 if k == "team" else 0]))):
                # connu dans l'autre groupe, ou inconnu d'un effectif complet alors que l'autre n'est connu qu'en partie
                # (joueur blessé de longue date d'un adversaire non suivi) : rangé de l'autre côté
                out[other].append({**x, "player": name})
            else:
                dropped.append(name)
    seen = set()
    for k in out:
        out[k] = [x for x in out[k] if not (pkey(x["player"]) in seen or seen.add(pkey(x["player"])))]
    if dropped:
        print(f"presse : {len(dropped)} nom(s) écarté(s), pas des joueurs du groupe ({', '.join(dropped[:8])})")
    return out


def absences(tdir, m, team_af_id, scorers, opp_scorers, results, opp_results, fd_ids=(None, None)):
    """Absents annoncés par le fournisseur pour ce match, des deux côtés, chacun pesé selon ce qu'il change vraiment.

    Renvoie None si la liste n'est pas encore publiée (elle l'est la veille et le jour du match)."""
    fixtures = c.read(tdir / "af_fixtures.json", {})
    fid = m["key"][3:] if m["key"].startswith("af-") else next(
        (k for k, fx in fixtures.items() if fx["utc_date"][:10] == m["kickoff"][:10]), None)
    data = c.read(c.DATA / "_injuries" / f"{m['kickoff'][:10]}.json", None)
    items = [x for x in (data or {}).get("items", []) if fid and str(x["fixture"]) == str(fid)]
    source, fetched = "api-football.com (liste officielle des absents)", (data or {}).get("fetched_at")
    if not items:
        # Pas de liste chez le premier fournisseur (championnat non couvert, liste pas relevée, ou compte indisponible) :
        # on prend les joueurs indisponibles relevés par Sportmonks, quand le championnat est couvert.
        nxt = sportmonks.next_for(fd_ids[0], fd_ids[1], m["home"], m["kickoff"])
        if nxt and (nxt[0].get("sidelined") or nxt[1].get("sidelined")):
            mine_id = team_af_id or -2
            items = [{"team_id": mine_id if k == 0 else -1, "player": x["player"], "type": "Missing Fixture",
                      "reason": x["reason"] + (f", retour prévu le {x['until']}" if x.get("until") else "")}
                     for k in (0, 1) for x in nxt[k]["sidelined"]]
            team_af_id = mine_id
            source, fetched = (nxt[0].get("source") or "sportmonks.com") + " (joueurs indisponibles)", nxt[2]
    press, link = False, None
    if not items:
        # Toujours rien : l'avant-match de Sports Mole, lu automatiquement. Une seule source de presse, donc ces
        # absents ne comptent que pour moitié dans le calcul.
        sm = sportsmole.next_for(tdir.name, m["kickoff"][:10])
        if sm and sm["team"].get("out") is not None:
            mine_id = team_af_id or -2
            clean = press_clean(sm, fd_ids)
            items = [{"team_id": mine_id if k == "team" else -1, "player": x["player"],
                      "type": "Missing Fixture" if x["status"] == "absent" else "Questionable", "reason": x["reason"]}
                     for k in ("team", "opp") for x in clean[k]]
            team_af_id = mine_id
            press, link = True, sm["link"]
            source = ("Sports Mole (avant-match de presse, une seule source : compté pour moitié"
                      + ("" if sm.get("ai") else " ; noms relevés par lecture automatique sans IA, moins fiable")
                      + " ; seuls les noms reconnus dans le groupe de l'équipe sont gardés)")
            fetched = sm["fetched_at"]
    if not items:
        # Aucune ligne pour ce match : on ne peut pas en conclure qu'il n'y a aucun absent, l'information manque.
        return None
    history = c.read(HISTORY, {})
    dbs = {}

    def side(mine, scorers_, res):
        goals = sum(r["goals_for"] for r in res)
        agg = tally(scorers_)
        rows, penalty, share, f_att, f_def = [], 0.0, 0.0, 1.0, 1.0
        for x in items:
            if (x["team_id"] == team_af_id) != mine:
                continue
            g = agg.get(pkey(x["player"]))
            if not g:   # même joueur écrit autrement par les deux sources (« Bartra » / « Marc Bartra »)
                hit = teamdb.best_name(x["player"], [v["name"] for v in agg.values()])
                g = next((v for v in agg.values() if v["name"] == hit), None) or {"goals": 0, "assists": 0, "played": None, "comps": set()}
            out = x["type"] == "Missing Fixture"
            goal_part = (g["goals"] / goals) if goals else 0
            dates = set((history.get(str(x["team_id"]), {}).get(pkey(x["player"])) or {}).get("dates", []))
            # Base des équipes observées : matchs où il n'était pas sur la feuille, et sa part des occasions créées.
            # Feuilles de match de toute la saison (Sportmonks) quand le championnat est couvert ; sinon, la base
            # construite match après match depuis le lancement.
            if x["team_id"] not in dbs:
                dbs[x["team_id"]] = sportmonks.load(fd_ids[0] if mine else fd_ids[1]) or teamdb.load(x["team_id"])
            db = dbs[x["team_id"]]
            key = teamdb.resolve(db, x["player"]) or pkey(x["player"])
            dates |= teamdb.missed_dates(db, key, m["kickoff"][:10])
            ch = teamdb.chances(db, key, m["kickoff"][:10])
            # Niveau offensif : les buts, et les occasions créées dès qu'on en a observé assez (un créateur compte aussi).
            part = goal_part if not ch else 0.65 * goal_part + 0.35 * ch["share"]
            e = effect(part, g["played"], res, dates, m["kickoff"][:10], g["comps"],
                       teamdb.regular(db, key, m["kickoff"][:10]))
            k = 1 if out else 0.5   # incertain : moitié de l'effet
            if press:
                k *= 0.5            # source de presse unique : moitié de l'effet
            # Coût sur la note de disponibilité : une base pour l'absence, plus ce que l'absence change réellement.
            penalty += k * ((5 + 2 * min(g["assists"], 5)) * (1 - e["absorbed_pct"] / 100) + 160 * max(0.0, e["loss"]))
            f_att *= 1 - k * (1 - e["f_att"])
            f_def *= 1 + k * (e["f_def"] - 1)
            if out:
                share += goal_part
            rows.append({"player": x["player"], "status": "absent" if out else "incertain", "reason": reason_fr(x["reason"]),
                         "goals": g["goals"], "assists": g["assists"], "key": e["weight"] in ("moyen", "fort"),
                         "weight": e["weight"], "why": e["why"], "seen": e["seen"], "missed": e["missed"],
                         "chances_created": ch["created"] if ch else None,
                         "chance_share_pct": round(100 * ch["share"], 1) if ch else None,
                         "chance_matches": ch["matches"] if ch else None})
        rows.sort(key=lambda r: (r["status"] != "absent", -(r["goals"] + r["assists"])))
        return {"list": rows, "absent": sum(r["status"] == "absent" for r in rows),
                "doubtful": sum(r["status"] == "incertain" for r in rows),
                "availability": round(max(0, min(100, 100 - penalty))), "goal_share_missing_pct": round(100 * share, 1),
                "raw_factor": round(max(MIN_FACTOR, 1 - 0.5 * share), 3),
                # Des absents ne renforcent presque jamais une équipe : le gain possible est plafonné très bas, d'autant
                # que plusieurs absents partagent souvent les mêmes matchs « sans eux » et se compteraient en double.
                "factor": round(max(MIN_FACTOR, min(1.02, f_att)), 3),
                "factor_defense": round(max(0.98, min(1.30, f_def)), 3)}
    return {"source": source, "fetched_at": fetched, "press": press, "link": link,
            "method": "chaque absent est pesé selon sa part des buts et, dès que deux matchs de son équipe ont été observés, "
                      "sa part des occasions créées, puis corrigé par ce que l'équipe fait réellement sans lui "
                      "et par les matchs qu'il a déjà manqués",
            "team": side(True, scorers, results), "opponent": side(False, opp_scorers, opp_results)}


def minutes_load(tdir, days=10):
    """Charge réelle : minutes jouées sur les derniers jours par les 11 joueurs les plus utilisés de la saison.

    Calculée sur les matchs de la saison capturés ; None tant qu'il y en a moins de deux."""
    season = c.NOW.year if c.NOW.month >= 7 else c.NOW.year - 1
    matches = [m for m in c.read(tdir / "ratings.json", {}).get("matches", []) if m["season"] == season]
    if len(matches) < 2:
        return None
    total, recent = {}, {}
    limit = c.iso(c.NOW - timedelta(days=days))
    for m in matches:
        for p in m["players"]:
            total[p["id"]] = total.get(p["id"], 0) + p["minutes"]
            if c.iso(c.parse(m["date"])) >= limit:
                recent[p["id"]] = recent.get(p["id"], 0) + p["minutes"]
    core = sorted(total, key=lambda k: -total[k])[:11]
    avg = sum(recent.get(k, 0) for k in core) / len(core)
    return {"value": round(max(20, min(100, 100 - (avg - 90) / 3))) if avg > 90 else 100, "minutes": round(avg), "days": days}
