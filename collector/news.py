#!/usr/bin/env python3
"""Collecte de la presse et des déclarations, dans plusieurs langues.

Source : flux RSS de Google Actualités, interrogé par équipe et par langue.
On ne garde que le titre, le média, la date et le lien : jamais le texte de
l'article (droit d'auteur). Chaque média reçoit un niveau de fiabilité d'après
config/sources.json :
  officiel    le club, la ligue, l'UEFA
  reconnu     presse sportive ou généraliste établie
  non classé  tout le reste : ne doit jamais modifier une analyse à lui seul
"""
import hashlib
import time
import urllib.error
import re
import os
import sys
import unicodedata
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import timedelta
from email.utils import parsedate_to_datetime

import collect as c

EDITIONS = {  # langue : paramètres de l'édition Google Actualités
    "it": "hl=it&gl=IT&ceid=IT:it",
    "fr": "hl=fr&gl=FR&ceid=FR:fr",
    "en": "hl=en-GB&gl=GB&ceid=GB:en",
    "es": "hl=es&gl=ES&ceid=ES:es",
    "de": "hl=de&gl=DE&ceid=DE:de",
    "pt": "hl=pt-PT&gl=PT&ceid=PT:pt-150",
}
KEEP_DAYS = 45
FIRST_RUN_DAYS = 7
NORMAL_DAYS = 2
QUIET_TTL = timedelta(hours=3)
errors = []


def domain(url):
    host = urllib.parse.urlparse(url or "").netloc.lower()
    return host[4:] if host.startswith("www.") else host


def tier(dom, sources):
    for level in ("officiel", "reconnu"):
        for known in sources.get(level, []):
            if dom == known or dom.endswith("." + known):
                return level
    return "non classé"


def normalize(text):
    text = unicodedata.normalize("NFKD", text.lower())
    return re.sub(r"[^a-z0-9]+", " ", "".join(ch for ch in text if not unicodedata.combining(ch))).strip()


def fetch_feed(query, days, edition):
    q = urllib.parse.quote(f"{query} when:{days}d")
    url = f"https://news.google.com/rss/search?q={q}&{edition}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (foot-analyse, usage personnel)"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return ET.fromstring(r.read())


def match_near(tdir, hours=6):
    lo, hi = c.iso(c.NOW - timedelta(hours=4)), c.iso(c.NOW + timedelta(hours=hours))
    dates = [m["utc_date"] for m in c.read(tdir / "matches.json", {"matches": []})["matches"]]
    dates += [fx["utc_date"] for fx in c.read(tdir / "af_fixtures.json", {}).values()]
    return any(lo <= d <= hi for d in dates)


def collect_team(team, sources, force=False):
    path = c.DATA / team["slug"] / "news.json"
    store = c.read(path, {"items": []})
    # Hors période de match, la presse d'une équipe n'est relue que toutes les 3 heures.
    last = store.get("fetched_at")
    if not force and last and c.parse(last) > c.NOW - QUIET_TTL and not match_near(c.DATA / team["slug"]):
        return 0, len(store["items"])
    known = {i["id"]: i for i in store["items"]}
    days = NORMAL_DAYS if known else FIRST_RUN_DAYS
    added = 0
    for lang, edition in EDITIONS.items():
        time.sleep(1.5)  # on espace les demandes pour ne pas saturer la source
        try:
            root = fetch_feed(team["news_query"], days, edition)
        except urllib.error.HTTPError as e:
            if e.code == 429:  # trop de demandes : ce n'est pas une panne, on reprendra au prochain passage
                print(f"{team['slug']} presse {lang} : limite de la source atteinte, reprise au prochain passage")
                continue
            print(f"{team['slug']} presse {lang} : HTTP {e.code}, reprise au prochain passage")
            continue
        except Exception as e:  # une langue en panne ne bloque pas les autres
            errors.append(f"{team['slug']} presse {lang} : {type(e).__name__} {e}")
            continue
        for item in root.iter("item"):
            src = item.find("source")
            title = (item.findtext("title") or "").strip()
            media = (src.text or "").strip() if src is not None else ""
            if media and title.endswith(" - " + media):  # Google ajoute le média en fin de titre
                title = title[: -len(media) - 3].strip()
            dom = domain(src.get("url") if src is not None else "")
            try:
                published = c.iso(parsedate_to_datetime(item.findtext("pubDate")))
            except (TypeError, ValueError):
                published = None
            if not title or not dom:
                continue
            uid = hashlib.sha1(f"{dom}|{normalize(title)}".encode()).hexdigest()[:16]
            if uid in known:
                continue
            known[uid] = {
                "id": uid, "title": title, "media": media, "domain": dom,
                "reliability": tier(dom, sources), "lang": lang,
                "published_at": published, "first_seen_at": c.iso(c.NOW),
                "link": item.findtext("link"),
            }
            added += 1
    limit = c.iso(c.NOW - timedelta(days=KEEP_DAYS))
    items = [i for i in known.values() if (i["published_at"] or i["first_seen_at"]) >= limit]
    items.sort(key=lambda i: (i["published_at"] or i["first_seen_at"], i["id"]), reverse=True)
    c.write(path, {"fetched_at": c.iso(c.NOW), "source": "Google Actualités (flux RSS) : titres et liens uniquement",
                   "query": team["news_query"], "items": items})
    return added, len(items)


def main():
    teams = c.read(c.TEAMS_FILE, None)
    if not teams:
        sys.exit(f"Liste d'équipes introuvable ou vide : {c.TEAMS_FILE}")
    sources = c.read(c.TEAMS_FILE.parent / "sources.json", {})
    # Les équipes dont la presse est la plus ancienne passent d'abord ; au-delà du temps alloué, la suite attend
    # le passage suivant. Une équipe qui joue dans les 6 heures passe toujours.
    started, budget = time.monotonic(), int(os.environ.get("NEWS_TIME_BUDGET", "240"))
    last = lambda t: (c.read(c.DATA / t["slug"] / "news.json", {}) or {}).get("fetched_at") or ""
    todo = sorted((t for t in teams if t.get("news_query")), key=lambda t: (not match_near(c.DATA / t["slug"]), last(t)))
    skipped = 0
    for team in todo:
        if time.monotonic() - started > budget and not match_near(c.DATA / team["slug"]):
            skipped += 1
            continue
        added, total = collect_team(team, sources)
        print(f"{team['slug']} : {added} nouveaux titres, {total} conservés")
    if skipped:
        print(f"presse : temps alloué écoulé, {skipped} équipe(s) reportée(s) au prochain passage")
    for e in errors:
        print("ERREUR", e)
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
