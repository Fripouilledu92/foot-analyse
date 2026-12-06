#!/usr/bin/env python3
"""Avant-matchs de Sports Mole : onze probable et joueurs annoncés absents, pour tous les grands championnats.

Sports Mole publie avant chaque match un article « prediction, team news, lineups ». On y lit deux choses :
  - le onze probable de chaque équipe (une ligne au format fixe) : c'est une ESTIMATION de journaliste, pas la
    composition officielle ;
  - le paragraphe « Team News », d'où l'IA tire la liste des joueurs annoncés absents ou incertains. Chaque nom
    rendu par l'IA doit figurer mot pour mot dans le texte, sinon il est écarté.

Règles de lecture : Obscura en mode normal, règles robots respectées, une page par match, relue au plus toutes
les 8 heures. Le texte de l'article n'est jamais enregistré : seuls les noms et le lien vers la source le sont.
Une seule source de presse : ces absents comptent pour moitié dans le calcul (voir lineups.absences).
"""
import os
import re
import sys
import time
from datetime import timedelta

import collect as c
import feeds
import news

BASE = "https://www.sportsmole.co.uk"
DB = c.DATA / "_sportsmole"
DAYS_AHEAD = 4
REFRESH = timedelta(hours=8)
MAX_PAGES = int(os.environ.get("SPORTSMOLE_PAGES", "12"))
TIME_BUDGET = int(os.environ.get("SPORTSMOLE_TIME", "150"))
STARTED = time.monotonic()
GENERIC = {"fc", "cf", "ac", "as", "sc", "afc", "club", "de", "la", "le", "real", "sporting", "city", "united", "town",
           "olympique", "stade", "racing", "athletic", "atletico", "fk", "sk", "sv", "vfl", "vfb", "tsg", "rb", "us", "ss",
           "calcio", "1907", "1909", "04", "05", "1899", "football", "the", "and", "st", "saint"}
ABBR = {"man": "manchester", "utd": "united", "mbach": "monchengladbach", "spurs": "tottenham", "wolves": "wolverhampton",
        "psg": "paris", "forest": "nottingham", "koln": "cologne", "bayern": "bayern", "sittard": "fortuna",
        "leverkusen": "leverkusen", "gladbach": "monchengladbach", "brugge": "brugge", "sociedad": "sociedad"}
MONTHS = {m: i for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), 1)}
SCHEMA = {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
    "side": {"type": "STRING", "enum": ["home", "away"]},
    "player": {"type": "STRING"},
    "status": {"type": "STRING", "enum": ["out", "doubtful"]},
    "reason": {"type": "STRING"}}, "required": ["side", "player", "status", "reason"]}}
PROMPT = """You read the "Team News" paragraph of a football match preview: {home} (home) vs {away} (away).
List ONLY the players the text says will miss this match or are doubtful for it (injury, illness, suspension,
ban, international duty, not registered). status "out" = will miss or is expected to miss; "doubtful" = a doubt, a
late fitness test, "could miss". Do NOT list players who are back, available, fit, rested by choice, or merely
mentioned. Copy each player's name exactly as written in the text. side = "home" for {home}, "away" for {away}.
reason = a few words in French (exemples : "ischio-jambiers", "genou", "suspendu", "malade", "raison non précisée").
If nobody is out or doubtful, return an empty list.

TEXT:
{text}"""


def tokens(*names):
    out = set()
    for n in names:
        for t in news.normalize(n or "").replace("-", " ").split():
            t = ABBR.get(t, t)
            if t not in GENERIC and len(t) > 2:
                out.add(t)
    return out


def same(a, b):
    """Deux jeux de mots désignent la même équipe : un mot commun, ou l'un commence par l'autre (au moins 4 lettres)."""
    return bool(a & b) or any(len(x) >= 4 and len(y) >= 4 and (x.startswith(y) or y.startswith(x)) for x in a for y in b)


def wanted():
    """Prochains matchs de nos équipes dans les jours qui viennent, le plus proche d'abord."""
    out = []
    limit = c.NOW + timedelta(days=DAYS_AHEAD)
    for team in c.read(c.TEAMS_FILE, []) or []:
        for f in sorted((c.DATA / team["slug"] / "upcoming").glob("*.json")):
            p = c.read(f, {})
            if not p.get("kickoff") or p.get("frozen"):
                continue
            k = c.parse(p["kickoff"])
            if c.NOW - timedelta(hours=1) <= k <= limit:
                out.append({"slug": team["slug"], "mine": tokens(team["name"], *(team.get("aliases") or [])),
                            "opp": tokens(p["opponent"]), "opponent": p["opponent"], "home": p["home"],
                            "kickoff": p["kickoff"], "date": p["kickoff"][:10]})
    return sorted(out, key=lambda w: w["kickoff"])


def index():
    """Liste des avant-matchs publiés : (adresse, mots de l'équipe à domicile, mots de l'équipe à l'extérieur)."""
    page, err = feeds.run([BASE + "/football/preview/", "--dump", "html"], 60)
    if not page:
        print(f"Sports Mole : liste des avant-matchs illisible ({err})")
        return []
    out = {}
    for href in re.findall(r'href="(/football/[^"]*/preview/[^"]+\.html)"', page):
        m = re.search(r"/([^/]+?)-vs-([^/]+?)-prediction[^/]*_(\d+)\.html$", href)
        if m:
            out[m.group(3)] = (BASE + href, tokens(m.group(1)), tokens(m.group(2)))
    return list(out.values())


def parse(text):
    """Date du match, texte « Team News » et les deux onze probables (domicile d'abord)."""
    d = re.search(r"\b(" + "|".join(MONTHS) + r") (\d{1,2}), (\d{4})\b", text)
    date = f"{d.group(3)}-{MONTHS[d.group(1)]:02d}-{int(d.group(2)):02d}" if d else None
    upd = re.search(r"Last updated: (\d{2} \w{3} \d{4} \d{2}:\d{2})", text) or re.search(r"\|\s*(\d{2} \w{3} \d{4} \d{2}:\d{2})", text)
    xis = []
    for label, line in re.findall(r"^[ \t]*(.+?) possible starting lineup:[ \t]*\n\s*([^\n]+)", text, re.M):
        rows = [[n.strip() for n in part.split(",") if n.strip()] for part in line.split(";")]
        names = [n for r in rows for n in r]
        if len(names) == 11:
            # « lines » : nombre de joueurs par ligne, du gardien aux attaquants (ex. 1-4-2-3-1), pour dessiner le terrain.
            xis.append({"label": label.strip(), "xi": names, "lines": [len(r) for r in rows if r]})
    start, end = text.find("\nTeam News"), text.find("possible starting lineup")
    body = text[start + 10:end] if 0 <= start < end else ""
    body = "\n".join(l.strip() for l in body.splitlines()[:-1] if l.strip() and not l.strip().startswith("©"))
    return date, (upd.group(1) if upd else None), body, xis


def absentees(body, home, away):
    """Joueurs annoncés absents ou incertains, tirés du texte par l'IA. None si l'IA n'a pas pu répondre."""
    if not body.strip():
        return [], []
    import analyze
    try:
        rows, _ = analyze.ask(PROMPT.format(home=home, away=away, text=body[:6000]), SCHEMA)
    except Exception as e:
        print(f"Sports Mole : absents non extraits ({type(e).__name__} {str(e)[:90]})")
        return None
    flat = news.normalize(body)
    sides = ([], [])
    for r in rows or []:
        name = (r.get("player") or "").strip()
        last = news.normalize(name).split()[-1:] or [""]
        if not name or last[0] not in flat.split():      # nom absent du texte : écarté
            continue
        sides[0 if r["side"] == "home" else 1].append(
            {"player": name, "status": "absent" if r["status"] == "out" else "incertain", "reason": (r.get("reason") or "")[:60]})
    return sides


OUT_WORDS = ("sidelined", "ruled out", "miss", "absent", "unavailable", "suspended", "suspension", "banned", "ban ",
             "surgery", "recovering", "treatment", "out of action", "will not feature", "remains out", "remain out",
             "long-term", "sideline", "out of the contest", " is out", " are out", "torn", "ruptur", "fractur", "broken", "injured", "injury", "injuries")
DOUBT_WORDS = ("doubt", "fitness test", "late call", "assessed", "could miss", "may miss", "might miss", "knock",
               "touch and go", "be monitored", "question mark", "strain", "issue", "problem", "illness", "ill ", "sore")
BACK_WORDS = ("back in", "is back", "are back", "return", "available again", "fit again", "recovered", "in contention",
              "boost", "shaken off", "cleared", "served", "passed fit", "ready to")
REASONS = (("hamstring", "ischio-jambiers"), ("knee", "genou"), ("ankle", "cheville"), ("calf", "mollet"), ("thigh", "cuisse"),
           ("groin", "aine"), ("achilles", "tendon d'Achille"), ("foot", "pied"), ("back", "dos"), ("shoulder", "épaule"),
           ("muscle", "muscle"), ("concussion", "commotion"), ("ill", "malade"), ("suspen", "suspendu"), ("ban", "suspendu"),
           ("red card", "suspendu"), ("yellow", "suspendu"), ("knock", "coup"), ("surgery", "opération"), ("hip", "hanche"), ("heel", "talon"))
NAME = re.compile(r"\b([A-Z][\w'’.-]+(?: (?:de|da|van|von|der|den|el|al|le|la|di|dos|ter|ten|[A-Z][\w'’.-]+)){1,3})")


def by_rule(body, home, away, xis):
    """Lecture sans IA, quand son quota est épuisé. Phrase par phrase : un nom de joueur, dans un morceau de phrase qui
    parle d'absence et pas de retour. Les joueurs du onze probable sont écartés (annoncés titulaires). L'article parle
    de l'équipe à domicile d'abord, puis de l'autre : le changement se fait au premier paragraphe qui nomme l'équipe
    à l'extérieur. Moins fiable que l'IA : c'est dit dans la source affichée."""
    starters = {news.normalize(n).split()[-1] for x in xis for n in x["xi"] if news.normalize(n).split()}
    ht, at = tokens(home), tokens(away)
    skip = {news.normalize(w) for w in (home + " " + away).split()}
    sides, side, seen = ([], []), 0, set()
    for k, para in enumerate(body.split("\n")):
        head = tokens(*re.findall(r"[A-Z][\w-]+", para[:160]))
        if k and side == 0 and same(at, head) and not same(ht, head):
            side = 1
        for sent in re.split(r"(?<=[.!?])\s+", para):
            for seg in re.split(r" while | but | though | whereas |;", sent):
                low = " " + seg.lower() + " "
                found = []      # (nom, statut, raison)
                # « Nom (genou) » : la forme la plus sûre, le joueur est à l'infirmerie.
                for name, part in re.findall(NAME.pattern + r" \(([A-Za-z ]{3,20})\)", seg):
                    found.append((name, "absent", next((fr for en, fr in REASONS if en in part.lower()), part.lower())))
                if not any(w in low for w in BACK_WORDS):
                    status = "absent" if any(w in low for w in OUT_WORDS) else "incertain" if any(w in low for w in DOUBT_WORDS) else None
                    if status and any(w in low for w in ("doubt", "could ", "may ", "might ", "fitness test")):
                        status = "incertain"
                    reason = next((fr for en, fr in REASONS if en in low), "raison non précisée")
                    if status:
                        found += [(n, status, reason) for n in NAME.findall(seg)]
                        # Joueur désigné par un seul nom, sujet direct d'un verbe d'absence (« Yamal will be missing »).
                        found += [(n, status, reason) for n in re.findall(r"\b([A-Z][\w'’-]{2,}) (?:will be missing|will miss|is out\b|is suspended|has been ruled out|remains out|is sidelined|will be sidelined|is ruled out|is unavailable|is banned|will be absent|is a doubt|is doubtful)", seg)]
                for name, status, reason in found:
                    name = re.sub(r"^(Due|Also|At|As|With|While|Meanwhile|However|The|And|But|Head|Coach|Manager|Boss|For|Goalkeeper|Defender|Midfielder|Striker|Forward|Winger|Captain|Skipper|Keeper) ", "", name).strip()
                    parts = news.normalize(name).split()
                    if (not parts or parts[-1] in starters or set(parts) & skip or not name.split()[-1][0].isupper()
                            or any(name in x or x in name for x in seen)):
                        continue
                    seen.add(name)
                    sides[side].append({"player": name, "status": status, "reason": reason})
    return sides


def main():
    store = c.read(DB / "next.json", {"matches": {}})
    todo = wanted()
    today = c.NOW.strftime("%Y-%m-%d")
    store["matches"] = {k: v for k, v in store["matches"].items() if v["date"] >= today}
    # Relu toutes les 8 heures ; toutes les 2 heures tant que l'IA n'a pas pu extraire les absents.
    stale = lambda e: (not e or "lines" not in e["team"]
                       or c.parse(e["fetched_at"]) < c.NOW - (REFRESH if e.get("ai") else timedelta(hours=2)))
    need = [w for w in todo if stale(store["matches"].get(f"{w['date']}|{w['slug']}"))]
    if not need:
        print("Sports Mole : rien à relire")
        c.write(DB / "next.json", store)
        return
    previews, pages, read = index(), {}, 0
    for w in need:
        if read >= MAX_PAGES or time.monotonic() - STARTED > TIME_BUDGET:
            break
        h, a = (w["mine"], w["opp"]) if w["home"] else (w["opp"], w["mine"])
        url = next((u for u, ph, pa in previews if same(h, ph) and same(a, pa)), None)
        if not url:
            continue
        if url not in pages:
            text, err = feeds.run([url, "--dump", "text"], 60)
            read += 1
            if not text:
                print(f"Sports Mole : page illisible ({err})")
                continue
            date, upd, body, xis = parse(text)
            if date is None or abs((c.parse(date + "T12:00:00Z") - c.parse(w["date"] + "T12:00:00Z")).days) > 1 or len(xis) != 2:
                pages[url] = None       # pas le bon match, ou page au format inattendu : on n'en tire rien
                continue
            names = (xis[0]["label"], xis[1]["label"])
            out = absentees(body, *names)
            pages[url] = {"updated": upd, "xis": xis, "ai": out is not None, "out": out or by_rule(body, *names, xis)}
        pg = pages[url]
        if not pg:
            continue
        mine, opp = (0, 1) if w["home"] else (1, 0)
        out = pg["out"]
        store["matches"][f"{w['date']}|{w['slug']}"] = {
            "date": w["date"], "opponent": w["opponent"], "link": url, "updated": pg["updated"], "fetched_at": c.iso(c.NOW),
            "ai": pg["ai"],
            "team": {"name": pg["xis"][mine]["label"], "xi": pg["xis"][mine]["xi"], "lines": pg["xis"][mine]["lines"], "out": out[mine]},
            "opp": {"name": pg["xis"][opp]["label"], "xi": pg["xis"][opp]["xi"], "lines": pg["xis"][opp]["lines"], "out": out[opp]}}
    c.write(DB / "next.json", store)
    done = sum(1 for v in store["matches"].values() if v.get("ai"))
    print(f"Sports Mole : {read} page(s) lue(s), {len(store['matches'])} match(s) avec onze probable, dont {done} avec absents extraits")


def next_for(slug, date):
    return (c.read(DB / "next.json", {"matches": {}})["matches"]).get(f"{date}|{slug}")


def probable(slug, date):
    """Onze probable des deux équipes, présenté comme une estimation de presse."""
    e = next_for(slug, date)
    if not e:
        return None
    return {"team": {"name": e["team"]["name"], "xi": e["team"]["xi"], "lines": e["team"].get("lines")},
            "opponent": {"name": e["opp"]["name"], "xi": e["opp"]["xi"], "lines": e["opp"].get("lines")},
            "source": "Sports Mole (onze probable de la rédaction, pas la composition officielle)",
            "link": e["link"], "updated": e.get("updated"), "fetched_at": e["fetched_at"]}


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # cette source ne doit jamais bloquer la collecte
        print(f"Sports Mole indisponible ({type(e).__name__} {e})")
        sys.exit(0)
