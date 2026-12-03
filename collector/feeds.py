#!/usr/bin/env python3
"""Presse en direct : flux des grands journaux de sport, lus avec le navigateur Obscura.

Google Actualités ne donne que des titres, et interdit aux robots de suivre ses liens.
Les journaux, eux, publient leur propre flux : titre, court résumé et lien réel de l'article.
Ce script :
  1. lit chaque flux (une demande par journal et par passage) ;
  2. rattache chaque article aux équipes suivies dont le nom apparaît dans le titre ou le résumé ;
  3. pour les équipes qui jouent bientôt, ouvre l'article lui-même et en garde un extrait.

Règles respectées : Obscura est lancé en mode normal avec --obey-robots, donc un site qui
refuse les robots n'est pas lu. Le résumé et l'extrait ne servent qu'à l'analyse du passage
en cours : ils sont rangés dans un dossier temporaire, jamais enregistrés ni publiés. Seuls
le titre, le média et le lien sont conservés, comme pour le reste de la presse.
"""
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from datetime import timedelta
from email.utils import parsedate_to_datetime

import collect as c
import news

OBSCURA = os.environ.get("OBSCURA") or shutil.which("obscura") or os.path.expanduser("~/.local/bin/obscura")
CACHE = c.ROOT / ".cache" / "press.json"   # temporaire : jamais enregistré dans le dépôt
READ_PER_RUN = int(os.environ.get("MAX_ARTICLES_READ", "8"))   # articles ouverts en entier par passage
SOON = timedelta(hours=36)
MAX_AGE = timedelta(days=3)
SUMMARY_CHARS, TEXT_CHARS = 400, 1400


def run(args, timeout):
    try:
        r = subprocess.run([OBSCURA, "--obey-robots", "fetch", *args], capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, type(e).__name__
    if r.returncode != 0:
        return None, (r.stderr.decode("utf-8", "ignore").strip().splitlines() or ["échec"])[-1][-160:]
    return r.stdout.decode("utf-8", "ignore"), None


def clean(text):
    text = re.sub(r"<[^>]+>", " ", html.unescape(text or ""))
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def parse(xml):
    """Articles d'un flux RSS ou Atom : titre, lien, résumé, date."""
    try:
        root = ET.fromstring(xml.encode("utf-8"))
    except ET.ParseError:
        return []
    out = []
    for it in root.iter():
        tag = it.tag.rsplit("}", 1)[-1]
        if tag not in ("item", "entry"):
            continue
        get = lambda name: next((ch for ch in it if ch.tag.rsplit("}", 1)[-1] == name), None)
        first = lambda *names: next((e for e in map(get, names) if e is not None), None)
        title, link, desc, date = get("title"), get("link"), first("description", "summary"), first("pubDate", "updated", "published")
        url = (link.text or link.get("href") or "").strip() if link is not None else ""
        try:
            published = c.iso(parsedate_to_datetime(date.text)) if date is not None and date.text else None
        except (TypeError, ValueError):
            published = None
        if title is not None and clean(title.text) and url.startswith("http"):
            out.append({"title": clean(title.text), "link": url.split("#")[0], "summary": clean(desc.text if desc is not None else ""),
                        "published_at": published})
    return out


def aliases(team):
    """Noms sous lesquels la presse désigne l'équipe : ceux écrits entre guillemets dans sa recherche de presse."""
    names = set(re.findall(r'"([^"]+)"', team.get("news_query") or "")) | {team["name"]}
    generic = {"football", "calcio", "fútbol", "fussball", "serie a", "la liga", "inter", "sporting"}
    keep = [n for n in names if len(n) >= 3 and n.lower() not in generic] + list(team.get("aliases", []))
    return re.compile(r"(?<!\w)(" + "|".join(re.escape(news.normalize(n)) for n in sorted(keep, key=len, reverse=True)) + r")(?!\w)") if keep else None


def article_text(url):
    """Extrait du corps d'un article : ses paragraphes, sans les menus. None si le site refuse ou ne répond pas."""
    text, err = run([url, "--dump", "text", "--timeout", "20"], 40)
    if text is None:
        return None, err
    paragraphs = [re.sub(r"\s+", " ", ln).strip() for ln in text.splitlines()]
    body = " ".join(p for p in paragraphs if len(p) >= 90)
    return (body[:TEXT_CHARS] or None), None


def main():
    if not os.path.exists(OBSCURA):
        print("presse directe : navigateur Obscura absent, étape ignorée")
        return
    teams = [t for t in c.read(c.TEAMS_FILE, []) if t.get("news_query")]
    feeds = c.read(c.TEAMS_FILE.parent / "feeds.json", [])
    sources = c.read(c.TEAMS_FILE.parent / "sources.json", {})
    patterns = {t["slug"]: aliases(t) for t in teams}
    stores = {t["slug"]: c.read(c.DATA / t["slug"] / "news.json", {"items": []}) for t in teams}
    known = {slug: {i["id"]: i for i in s["items"]} for slug, s in stores.items()}
    soon = {t["slug"] for t in teams if news.match_near(c.DATA / t["slug"], hours=SOON.total_seconds() / 3600)}
    limit = c.iso(c.NOW - MAX_AGE)
    cache, added, to_read, ok_feeds = {}, 0, [], 0
    for feed in feeds:
        xml, err = run([feed["url"], "--dump", "original", "--timeout", "20"], 40)
        if xml is None:
            print(f"presse directe : {feed['media']} non lu ({err})")
            continue
        ok_feeds += 1
        for a in parse(xml):
            if a["published_at"] and a["published_at"] < limit:
                continue
            hay = news.normalize(a["title"] + " " + a["summary"])
            dom = news.domain(a["link"])
            uid = hashlib.sha1(f"{dom}|{news.normalize(a['title'])}".encode()).hexdigest()[:16]
            for slug, pat in patterns.items():
                if not pat or not pat.search(hay):
                    continue
                item = known[slug].get(uid)
                if item is None:
                    item = known[slug][uid] = {"id": uid, "title": a["title"], "media": feed["media"], "domain": dom,
                                               "reliability": news.tier(dom, sources), "lang": feed["lang"],
                                               "published_at": a["published_at"], "first_seen_at": c.iso(c.NOW), "link": a["link"]}
                    added += 1
                item["link"], item["direct"] = a["link"], True    # lien réel de l'article, lisible
                if a["summary"]:
                    cache[uid] = a["summary"][:SUMMARY_CHARS]
                if slug in soon and not item.get("read_at"):
                    to_read.append((a["published_at"] or "", slug, uid))
    read = 0
    for _, slug, uid in sorted(set(to_read), reverse=True):   # les plus récents d'abord
        if read >= READ_PER_RUN:
            break
        item = known[slug][uid]
        if item.get("read_at"):
            continue
        text, err = article_text(item["link"])
        for s in known:                       # un même article peut concerner les deux équipes d'un match
            if uid in known[s]:
                known[s][uid]["read_at"] = c.iso(c.NOW)
        read += 1
        if text:
            cache[uid] = text
        else:
            print(f"presse directe : article non lu chez {item['domain']} ({err or 'texte vide'})")
    for t in teams:
        slug = t["slug"]
        items = sorted(known[slug].values(), key=lambda i: (i["published_at"] or i["first_seen_at"], i["id"]), reverse=True)
        store = stores[slug]
        store["items"] = items
        store["source"] = "Google Actualités (titres) et flux directs des journaux (titres et liens)"
        if items:
            c.write(c.DATA / slug / "news.json", store)
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(cache, ensure_ascii=False))
    print(f"presse directe : {ok_feeds}/{len(feeds)} flux lus, {added} nouveaux articles rattachés, "
          f"{read} article(s) ouvert(s) en entier, {len(cache)} extrait(s) pour l'analyse de ce passage")


if __name__ == "__main__":
    main()
