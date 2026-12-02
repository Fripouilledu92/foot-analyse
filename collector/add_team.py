#!/usr/bin/env python3
"""Ajoute une équipe à suivre, à partir de son nom.

    python collector/add_team.py "Bologna"

Le script cherche l'équipe chez les deux fournisseurs de données, puis l'ajoute à
config/teams.json. Si le nom est ambigu ou introuvable, il n'ajoute rien et liste
ce qu'il a trouvé. La collecte horaire prend ensuite l'équipe en charge toute seule.

Championnats couverts gratuitement : Serie A, Premier League, Liga, Bundesliga,
Ligue 1, Eredivisie, Primeira Liga, Championship, Série A brésilienne.
"""
import json
import re
import sys

import collect as c
import news

COMPETITIONS = ["SA", "PL", "PD", "BL1", "FL1", "DED", "PPL", "ELC", "BSA", "CL"]  # CL en dernier : club d'un championnat non couvert
REF = {"SA": ("Italy", "Serie A"), "PL": ("England", "Premier League"), "PD": ("Spain", "La Liga"),
       "BL1": ("Germany", "Bundesliga"), "FL1": ("France", "Ligue 1"), "ELC": ("England", "Championship"),
       "DED": ("Netherlands", "Eredivisie"), "PPL": ("Portugal", "Primeira Liga"), "BSA": ("Brazil", "Serie A")}
GENERIC = {"ac", "fc", "us", "ss", "as", "bc", "cf", "cfc", "ssc", "acf", "afc", "sc", "calcio", "club", "football", "de"}
NOT_FIRST_TEAM = re.compile(r"\b(w|women|u\d\d|ii|b)\b", re.I)


def tokens(name):
    return {t for t in news.normalize(name).split() if t not in GENERIC and not t.isdigit()}


def find_football_data(query):
    want = tokens(query)
    found = []
    for code in COMPETITIONS:
        try:
            j = c.fd_get(f"/competitions/{code}/teams")
        except RuntimeError as e:
            print(f"(championnat {code} non lu : {e})")
            continue
        for t in j.get("teams", []):
            names = tokens(t["name"]) | tokens(t.get("shortName") or "")
            if want and want <= names:
                found.append({"id": t["id"], "name": t["name"], "short": t.get("shortName") or t["name"],
                              "country": (t.get("area") or {}).get("name"), "competition": code})
        if found:
            break  # une équipe n'est que dans un seul championnat
    return found


def find_api_football(query, country):
    word = max(tokens(query), key=len)
    teams = c.af_get("/teams", search=word)
    want = tokens(query)
    out = [t["team"] for t in teams
           if want <= tokens(t["team"]["name"]) and not NOT_FIRST_TEAM.search(t["team"]["name"])
           and (not country or t["team"]["country"] == country)]
    exact = [t for t in out if tokens(t["name"]) == want]
    return exact or out


def main():
    if len(sys.argv) not in (2, 3) or not sys.argv[1].strip():
        sys.exit('Usage : python collector/add_team.py "Nom de l\'équipe"')
    query = sys.argv[1].strip()
    teams = c.read(c.TEAMS_FILE, [])
    fd = find_football_data(query)
    exact = [t for t in fd if tokens(t["short"]) == tokens(query) or tokens(t["name"]) == tokens(query)]
    if len(fd) > 1 and len(exact) == 1:
        fd = exact
    if len(fd) != 1:
        print(f"football-data.org : {len(fd)} équipe(s) pour « {query} »", [t["name"] for t in fd])
        sys.exit("Rien n'a été ajouté. Essaie un nom plus précis, ou vérifie que le championnat est couvert.")
    fd = fd[0]
    if any(t.get("fd_id") == fd["id"] for t in teams):
        sys.exit(f"{fd['name']} est déjà suivie.")
    alias = sys.argv[2].strip() if len(sys.argv) == 3 else None  # autre nom, si le second fournisseur appelle l'équipe autrement
    if alias and alias.isdigit():  # identifiant API-Football donné directement, quand plusieurs clubs portent le même nom
        af = [{"id": int(alias)}]
    else:
        af = (find_api_football(alias, fd["country"]) if alias else None) or \
            find_api_football(fd["short"], fd["country"]) or find_api_football(query, fd["country"])
    if len(af) != 1:
        print(f"api-football.com : {len(af)} équipe(s) pour « {fd['short']} »", [(t["id"], t["name"]) for t in af])
        sys.exit("Rien n'a été ajouté : identifiant API-Football ambigu ou introuvable.")
    slug = news.normalize(fd["short"]).replace(" ", "-")
    if any(t["slug"] == slug for t in teams):
        sys.exit(f"Le nom court « {slug} » est déjà pris.")
    # Le nom court seul ramène trop de bruit (souvent un nom de ville) : on lui adjoint un mot de football.
    common = af[0].get("name") or fd["short"]  # le nom courant du club, celui qu'emploie la presse
    query_news = f'"{fd["name"]}"'
    if common != fd["name"]:
        query_news += f' OR ("{common}" (football OR calcio OR fútbol OR Fußball))'
    entry = {"slug": slug, "name": fd["name"], "fd_id": fd["id"], "af_id": af[0]["id"], "news_query": query_news,
             "competitions": [] if fd["competition"] == "CL" else [fd["competition"]], "ref_leagues": [list(REF[fd["competition"]])] if fd["competition"] in REF else []}
    teams.append(entry)
    c.TEAMS_FILE.write_text(json.dumps(teams, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("Équipe ajoutée :", json.dumps(entry, ensure_ascii=False))
    if fd["competition"] == "CL":
        print("Attention : championnat national non couvert. Suivi limité à la Ligue des champions pour le calendrier et le classement.")
    print(f"Championnat : {fd['competition']}. Elle apparaîtra sur le site après le prochain passage de la collecte.")


if __name__ == "__main__":
    main()
