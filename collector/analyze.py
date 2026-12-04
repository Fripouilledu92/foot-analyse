#!/usr/bin/env python3
"""Analyse des titres de presse par IA (Gemini, offre gratuite).

L'IA lit uniquement des titres. Elle trie (concerne l'équipe ou non), range par
catégorie, traduit, et donne une interprétation du ton et de l'impact possible.
Ce sont des interprétations, jamais des faits : le fait reste le titre sourcé.

La fiabilité ne vient pas de l'IA mais des sources : une information est
« confirmée » si elle vient d'une source officielle, ou d'au moins deux médias
reconnus différents. Sinon elle est « non confirmée » et ne doit rien modifier.

Vie privée : tout titre sur la famille, le couple ou la vie personnelle d'une
personne (hors annonce faite par elle-même ou par le club) est écarté.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import timedelta

import collect as c
import news as news_mod
import news

KEY = os.environ.get("GEMINI_API_KEY", "")
MODELS = os.environ.get("GEMINI_MODELS", "gemini-flash-lite-latest,gemini-3.5-flash-lite,gemini-flash-latest").split(",")
MAX_CALLS = int(os.environ.get("MAX_AI_CALLS", "2"))  # par passage, pour rester dans le quota gratuit
BATCH = 25          # lots plus petits : réponses plus rapides, moins de risque d'attente longue
MIN_BATCH = 5
MAX_AGE_DAYS = 3     # un titre plus vieux non analysé est abandonné
EVENT_DAYS = 30
MAX_TRIES = 3
ORDER = {"officiel": 0, "reconnu": 1, "non classé": 2}

CATEGORIES = ["blessure", "suspension", "declaration", "contrat_transfert", "discipline",
              "vie_du_groupe", "evenement_personnel_annonce", "avant_match", "resultat_match",
              "autre", "exclu_vie_privee"]
TONES = ["positif", "neutre", "negatif", "sans_objet"]
IMPACTS = ["fort", "moyen", "faible", "aucun"]

SCHEMA = {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
    "id": {"type": "STRING"},
    "relevant": {"type": "BOOLEAN"},
    "category": {"type": "STRING", "enum": CATEGORIES},
    "persons": {"type": "ARRAY", "items": {"type": "STRING"}},
    "event_key": {"type": "STRING"},
    "summary_fr": {"type": "STRING"},
    "tone": {"type": "STRING", "enum": TONES},
    "impact": {"type": "STRING", "enum": IMPACTS},
    "why_fr": {"type": "STRING"},
}, "required": ["id", "relevant", "category", "persons", "event_key", "summary_fr", "tone", "impact", "why_fr"]}}

PROMPT = """Tu es analyste football. Tu reçois des titres de presse sur l'équipe masculine professionnelle de {team}.
Certaines lignes sont suivies, après « || », d'un extrait de l'article : sers-t'en pour être plus précis (qui, quoi, durée d'absence, propos tenus).
Tu ne disposes QUE de ces titres et extraits : n'ajoute aucune information qui n'y figure pas. Si le texte ne permet pas de savoir, dis-le.

Pour chaque ligne « id | langue | média | titre || extrait éventuel », renvoie un objet :
- id : recopié tel quel.
- relevant : true seulement si le titre concerne l'équipe première masculine de {team}, ses joueurs, son staff ou ses dirigeants. false pour : équipe féminine, jeunes, billetterie, diffusion télé, paris et cotes, la ville, un autre club sans lien, homonymes.
- category :
  blessure (blessure, retour, état de forme médical annoncé), suspension, declaration (propos d'un joueur, entraîneur ou dirigeant),
  contrat_transfert, discipline (sanction, exclusion du groupe), vie_du_groupe (tensions, ambiance, choix de l'entraîneur),
  evenement_personnel_annonce (naissance, deuil, absence personnelle, UNIQUEMENT si annoncé par la personne ou le club),
  avant_match, resultat_match, autre,
  exclu_vie_privee : tout titre portant sur la famille, le conjoint, la vie sentimentale, les opinions ou la vie privée d'un proche, les sorties, la santé non officielle. Dans ce cas : relevant=false, persons=[], summary_fr="", why_fr="", event_key="".
- persons : noms des personnes de {team} citées dans le titre (liste vide sinon).
- event_key : identifiant court en minuscules sans accents, mots séparés par des tirets, désignant l'événement précis (ex. « blessure-dupont-cuisse », « prolongation-martin-2029 »). Deux titres qui parlent du même événement, même dans des langues différentes, doivent avoir le même event_key. Réutilise un identifiant de la liste « événements déjà connus » s'il s'agit du même événement. Vide si relevant=false.
- summary_fr : le titre reformulé en une phrase de français simple, sans rien ajouter. Vide si relevant=false.
- tone : ton du propos ou de la nouvelle pour l'équipe (positif, neutre, negatif), sans_objet si relevant=false.
- impact : effet possible sur les prochaines performances de l'équipe. fort = absence ou retour d'un titulaire, crise, changement d'entraîneur. moyen = joueur de rotation, tension rapportée, déclaration marquante. faible = information d'ambiance. aucun = sans effet sportif, ou relevant=false.
- why_fr : une phrase expliquant pourquoi cela peut, ou ne peut pas, influencer la performance. Vide si relevant=false.

Événements déjà connus : {known}

Titres :
{lines}"""


class QuotaError(Exception):
    pass


AI_PER_RUN = int(os.environ.get("MAX_AI_PER_RUN", "12"))  # plafond d'appels IA par passage, toutes équipes confondues
_asked = [0]


STARTED = time.monotonic()
TIME_BUDGET = int(os.environ.get("AI_TIME_BUDGET", "330"))   # secondes : au-delà, on s'arrête et on reprend au passage suivant
CALL_TIMEOUT = 70                                            # une réponse plus lente que cela est abandonnée


def out_of_time():
    return time.monotonic() - STARTED > TIME_BUDGET


def ask(prompt, schema=SCHEMA):
    if _asked[0] >= AI_PER_RUN:
        raise QuotaError("plafond d'appels IA du passage atteint")
    if out_of_time():
        raise QuotaError("temps alloué à l'IA écoulé pour ce passage")
    _asked[0] += 1
    body = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0, "responseMimeType": "application/json",
                             "responseSchema": schema},
    }).encode()
    failures = []
    for model in MODELS:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        req = urllib.request.Request(url, data=body, headers={
            "x-goog-api-key": KEY, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=CALL_TIMEOUT) as r:
                j = json.loads(r.read().decode())
            text = j["candidates"][0]["content"]["parts"][0]["text"]
            return json.loads(text), model
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:200].replace("\n", " ")
            if e.code in (429, 500, 503, 404):
                failures.append(f"{model} HTTP {e.code}")
                continue  # quota ou panne : on tente le modèle suivant
            raise RuntimeError(f"{model} HTTP {e.code} {detail}")
        except (KeyError, IndexError, json.JSONDecodeError, urllib.error.URLError, TimeoutError) as e:
            failures.append(f"{model} {type(e).__name__}")
    raise QuotaError(" ; ".join(failures))


def valid(a, batch_ids):
    return (isinstance(a, dict) and a.get("id") in batch_ids and isinstance(a.get("relevant"), bool)
            and a.get("category") in CATEGORIES and a.get("tone") in TONES and a.get("impact") in IMPACTS
            and isinstance(a.get("persons"), list))


def analyze_team(team, errors, max_calls=None):
    max_calls = MAX_CALLS if max_calls is None else max_calls
    tdir = c.DATA / team["slug"]
    news = c.read(tdir / "news.json", {"items": []})["items"]
    store = c.read(tdir / "news_analysis.json", {"items": {}, "tries": {}})
    done, tries = store["items"], store.get("tries", {})
    by_id = {i["id"]: i for i in news}
    limit = c.iso(c.NOW - timedelta(days=MAX_AGE_DAYS))
    # Économie du quota d'IA, sans rien changer aux analyses :
    #  - un média « non classé » ne peut jamais confirmer une information ; ses titres ne sont donc lus par l'IA
    #    que la veille et le jour d'un match (40 plus récents), quand une rumeur mérite d'être affichée ;
    #  - un titre identique repris par plusieurs médias n'est lu qu'une fois, le résultat est recopié.
    near = news_mod.match_near(tdir, hours=24)
    fresh = lambda i: (i["id"] not in done and tries.get(i["id"], 0) < MAX_TRIES
                       and (i["published_at"] or i["first_seen_at"]) >= limit)
    excerpts = c.read(c.ROOT / ".cache" / "press.json", {})   # résumés et extraits lus pendant ce passage, jamais enregistrés
    by_title = {}
    for i in news:
        if i["id"] in done:
            by_title.setdefault(news_mod.normalize(i["title"]), done[i["id"]])
    todo, twins, seen, loose = [], {}, {}, 0
    for i in sorted(news, key=lambda i: i["published_at"] or "", reverse=True):  # les plus récents d'abord
        if not fresh(i):
            continue
        key = news_mod.normalize(i["title"])
        if key in by_title:                      # même titre déjà analysé : on recopie
            done[i["id"]] = dict(by_title[key])
            continue
        if key in seen:                          # même titre dans ce lot : il suivra le premier
            twins.setdefault(seen[key], []).append(i["id"])
            continue
        trusted = i["reliability"] != "non classé" or i.get("direct")
        if not trusted:
            if not near or loose >= BATCH:
                continue
            loose += 1
        seen[key] = i["id"]
        todo.append(i)
    todo.sort(key=lambda i: ORDER[i["reliability"]])           # officiel, reconnu, le reste (tri stable)
    todo.sort(key=lambda i: i["id"] not in excerpts)          # d'abord ce qu'on a pu lire au-delà du titre

    # Pour économiser le quota : on attend d'avoir quelques titres, sauf si l'un d'eux patiente depuis 3 heures.
    waiting = c.iso(c.NOW - timedelta(hours=3))
    if len(todo) < MIN_BATCH and not match_soon(tdir) and not any(i["first_seen_at"] <= waiting for i in todo):
        todo = []

    calls = 0
    while todo and calls < max_calls:
        batch, todo = todo[:BATCH], todo[BATCH:]
        known = sorted({a["event_key"] for a in done.values() if a.get("event_key")})[-80:]
        lines = "\n".join(f"{i['id']} | {i['lang']} | {i['media']} | {i['title']}"
                          + (f" || {excerpts[i['id']]}" if i["id"] in excerpts else "") for i in batch)
        calls += 1
        try:
            answers, model = ask(PROMPT.format(team=team["name"], known=", ".join(known) or "aucun", lines=lines))
        except QuotaError as e:
            print(f"{team['slug']} : IA indisponible ou quota atteint ({e}), reprise au prochain passage")
            break
        except RuntimeError as e:
            errors.append(f"{team['slug']} analyse : {e}")
            break
        ids = {i["id"] for i in batch}
        for a in answers if isinstance(answers, list) else []:
            if not valid(a, ids):
                continue
            nid = a["id"]
            if a["category"] == "exclu_vie_privee" or not a["relevant"]:
                # On ne conserve aucun détail sur ce qui est hors sujet ou privé.
                rec = {"relevant": False,
                       "category": "exclu_vie_privee" if a["category"] == "exclu_vie_privee" else "autre"}
            else:
                rec = {k: a[k] for k in ("relevant", "category", "persons", "event_key", "summary_fr",
                                         "tone", "impact", "why_fr")}
                rec["event_key"] = a["event_key"].strip().lower() or nid
                rec["basis"] = "extrait" if nid in excerpts else "titre"
            rec["model"], rec["analyzed_at"] = model, c.iso(c.NOW)
            done[nid] = rec
            for twin in twins.get(nid, []):
                done[twin] = dict(rec)
        for i in batch:
            if i["id"] not in done:
                tries[i["id"]] = tries.get(i["id"], 0) + 1

    # Ménage : on oublie les analyses de titres qui ne sont plus conservés.
    done = {k: v for k, v in done.items() if k in by_id}
    tries = {k: v for k, v in tries.items() if k in by_id and k not in done}
    c.write(tdir / "news_analysis.json", {
        "note": "Interprétations produites par IA à partir des titres, et d'un extrait de l'article quand il a pu être lu. Ce ne sont pas des faits.",
        "items": done, "tries": tries})
    events = build_events(by_id, done)
    c.write(tdir / "events.json", {
        "note": "Confirmé = une source officielle, ou au moins deux médias reconnus différents. "
                "Un événement non confirmé ne doit modifier aucune analyse à lui seul.",
        "events": events})
    pending = sum(1 for i in news if fresh(i) and (i["reliability"] != "non classé" or i.get("direct")))
    print(f"{team['slug']} : {calls} appel(s) IA, {len(done)} titres analysés, {pending} en attente, "
          f"{len(events)} événements dont {sum(e['confirmed'] for e in events)} confirmés")


def match_soon(tdir, hours=4):
    """Vrai si un match de cette équipe commence dans les prochaines heures."""
    soon, now = c.iso(c.NOW + timedelta(hours=hours)), c.iso(c.NOW)
    dates = [m["utc_date"] for m in c.read(tdir / "matches.json", {"matches": []})["matches"]]
    dates += [fx["utc_date"] for fx in c.read(tdir / "af_fixtures.json", {}).values()]
    return any(now <= d <= soon for d in dates)


def build_events(by_id, done):
    limit = c.iso(c.NOW - timedelta(days=EVENT_DAYS))
    groups = {}
    for nid, a in done.items():
        item = by_id.get(nid)
        if not item or not a.get("relevant") or a["impact"] == "aucun":
            continue
        if a["category"] in ("avant_match", "resultat_match") and a["impact"] == "faible":
            continue  # simple annonce ou compte rendu : déjà couvert par les données de match
        if (item["published_at"] or item["first_seen_at"]) < limit:
            continue
        groups.setdefault(a["event_key"], []).append((item, a))
    events = []
    for key, pairs in groups.items():
        pairs.sort(key=lambda p: (ORDER[p[0]["reliability"]], p[0]["published_at"] or ""))
        best = representative([a for i, a in pairs if i["reliability"] == pairs[0][0]["reliability"]])
        official = {i["domain"] for i, _ in pairs if i["reliability"] == "officiel"}
        recognized = {i["domain"] for i, _ in pairs if i["reliability"] == "reconnu"}
        confirmed = bool(official) or len(recognized) >= 2
        dates = sorted(i["published_at"] or i["first_seen_at"] for i, _ in pairs)
        events.append({
            "key": key, "category": best["category"], "persons": merge_names(p for _, a in pairs for p in a["persons"]),
            "summary_fr": best["summary_fr"], "tone": best["tone"], "impact": best["impact"],
            "why_fr": best["why_fr"], "kind": "interprétation IA d'après les titres",
            "confirmed": confirmed,
            "reliability": ("élevée (source officielle)" if official else
                            "bonne (plusieurs médias reconnus)" if confirmed else
                            "moyenne (un seul média reconnu)" if recognized else
                            "faible (aucune source reconnue)"),
            "first_date": dates[0], "last_date": dates[-1],
            "sources": [{"media": i["media"], "domain": i["domain"], "reliability": i["reliability"],
                         "lang": i["lang"], "title": i["title"], "published_at": i["published_at"],
                         "link": i["link"]} for i, _ in pairs][:12],
            "source_count": len(pairs),
        })
    events.sort(key=lambda e: e["last_date"], reverse=True)
    return events


def words(text):
    return {w for w in news.normalize(text).split() if len(w) > 3}


def representative(analyses):
    """Parmi les sources les plus fiables, le résumé le plus proche de tous les autres."""
    sample = analyses[:60]
    count = {}
    for a in sample:
        for w in words(a["summary_fr"]):
            count[w] = count.get(w, 0) + 1

    def score(a):
        ws = words(a["summary_fr"])
        return sum(count[w] for w in ws) / (len(ws) or 1)
    return max(sample, key=score)


def merge_names(names):
    """« Fabregas », « Cesc Fabregas » et « Cesc Fàbregas » désignent la même personne."""
    kept = {}
    for name in sorted(set(names), key=len, reverse=True):
        key = news.normalize(name)
        if key and not any(key in other.split() or key == other or f" {key} " in f" {other} " for other in kept):
            kept[key] = name
    return sorted(kept.values())


def main():
    teams = c.read(c.TEAMS_FILE, None)
    if not teams:
        sys.exit(f"Liste d'équipes introuvable ou vide : {c.TEAMS_FILE}")
    errors = []
    if not KEY:
        print("ERREUR clé Gemini manquante")
        sys.exit(1)
    # Les équipes dont la presse est la moins analysée passent en premier, avec davantage d'appels : une équipe
    # ajoutée récemment rattrape ainsi son retard au lieu d'attendre derrière celles qui sont déjà à jour.
    depth = lambda t: len(c.read(c.DATA / t["slug"] / "news_analysis.json", {"items": {}})["items"])
    for team in sorted((t for t in teams if t.get("news_query")), key=depth):
        if out_of_time():
            print("analyse de la presse : temps alloué écoulé, la suite au prochain passage")
            break
        analyze_team(team, errors, max_calls=3 if depth(team) < 100 else None)
    for e in errors:
        print("ERREUR", e)
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
