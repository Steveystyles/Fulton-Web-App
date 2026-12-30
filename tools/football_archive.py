"""Reconstruct football lists from complete, closed seasons and tournament results."""
import csv
from collections import Counter, defaultdict
from datetime import date
from io import StringIO
import re

import daily_challenge as challenge
from daily_challenge_bank import answers, clubs
from quiz_evidence import USER_AGENT
from safe_http import fetch_public_bytes
from tools.football_facts import cached_page

UK = "https://football-data.co.uk/mmz4281/"
EUROPE = "https://raw.githubusercontent.com/openfootball/"
LEAGUES = {"E0": ("Premier League", "premier", 20, 38),
           "E1": ("Championship", "english-championship", 24, 46),
           "SC0": ("Scottish Premiership", "scottish-league", 12, 38)}
EUROS = {2008: "austria-switzerland", 2012: "poland-ukraine", 2016: "france", 2024: "germany"}
WORLD_CUPS = {2006: "germany", 2014: "brazil", 2018: "russia", 2022: "qatar"}
CLUB_NAMES = {
    "Man City": "Manchester City", "Man United": "Manchester United", "Newcastle": "Newcastle United",
    "Tottenham": "Tottenham Hotspur", "Leeds": "Leeds United", "West Ham": "West Ham United",
    "West Brom": "West Bromwich Albion", "Leicester": "Leicester City", "Wolves": "Wolverhampton Wanderers",
    "Brighton": "Brighton & Hove Albion", "Birmingham": "Birmingham City", "Blackburn": "Blackburn Rovers",
    "Bolton": "Bolton Wanderers", "Burton": "Burton Albion", "Cardiff": "Cardiff City", "Charlton": "Charlton Athletic",
    "Coventry": "Coventry City", "Derby": "Derby County", "Huddersfield": "Huddersfield Town", "Hull": "Hull City",
    "Ipswich": "Ipswich Town", "Luton": "Luton Town", "Norwich": "Norwich City", "Nott'm Forest": "Nottingham Forest",
    "Oxford": "Oxford United", "Peterboro": "Peterborough United", "Plymouth": "Plymouth Argyle",
    "Preston": "Preston North End", "QPR": "Queens Park Rangers", "Rotherham": "Rotherham United",
    "Sheffield Weds": "Sheffield Wednesday", "Stoke": "Stoke City", "Swansea": "Swansea City",
    "Wigan": "Wigan Athletic", "Wycombe": "Wycombe Wanderers", "Hamilton": "Hamilton Academical",
    "Hearts": "Heart of Midlothian", "Inverness C": "Inverness Caledonian Thistle", "Partick": "Partick Thistle",
    "FC Bayern München": "Bayern Munich", "Bayern München": "Bayern Munich", "FC Internazionale Milano": "Inter Milan",
    "Inter": "Inter Milan", "AFC Ajax": "Ajax", "SSC Napoli": "Napoli", "Club Atlético de Madrid": "Atlético Madrid",
    "Sport Lisboa e Benfica": "Benfica", "Sporting Clube de Portugal": "Sporting Lisbon", "Turkey": "Türkiye",
    "Ireland": "Republic of Ireland", "Czechia": "Czech Republic", "FC Porto": "Porto",
    "Bayer 04 Leverkusen": "Bayer Leverkusen", "Club Brugge KV": "Club Brugge", "AS Monaco": "Monaco",
    "Olympique de Marseille": "Marseille", "FC København": "Copenhagen",
}


def club_name(value):
    value = re.sub(r" (?:FC|CF|BC|SK)$", "", value.strip())
    return CLUB_NAMES.get(value, CLUB_NAMES.get(value.removeprefix("FC "), value.removeprefix("FC ")))


def source_url(code, year):
    if code in LEAGUES:
        return f"{UK}{year % 100:02}{(year + 1) % 100:02}/{code}.csv"
    if code == "CL":
        return f"{EUROPE}champions-league/master/{year}-{(year + 1) % 100:02}/cl.txt"
    if code == "EU":
        return f"{EUROPE}euro/master/{year}--{EUROS[year]}/euro.txt"
    if code == "WC":
        return f"{EUROPE}worldcup/master/{year}--{WORLD_CUPS[year]}/cup_finals.txt"
    raise ValueError("Unrecognised football archive.")


def pages_for(code, year, pages):
    url = source_url(code, year)
    if code not in LEAGUES:
        return cached_page(url, pages)
    if url not in pages:
        try:
            raw, _ = fetch_public_bytes(url, timeout=15, max_bytes=1500000, headers={"User-Agent": USER_AGENT},
                                        allowed_hosts=["football-data.co.uk", "www.football-data.co.uk"])
            pages[url] = raw.decode("utf-8-sig", errors="replace")
        except (OSError, ValueError) as error:
            pages[url] = error
    if isinstance(pages[url], Exception):
        raise pages[url]
    return pages[url]


def league_matches(code, year, page):
    """Require every fixture, including the Scottish league's post-split games."""
    _, _, teams, games = LEAGUES[code]
    counts, fixtures, matches = Counter(), Counter(), []
    fields = ("Div", "Date", "HomeTeam", "AwayTeam", "FTHG", "FTAG", "FTR")
    columns = None
    for row in csv.reader(StringIO(page)):
        if not row or not row[0]:
            continue
        if row[0] == "Div":
            if columns is not None or any(row.count(field) != 1 for field in fields):
                raise ValueError("Missing or duplicated match columns.")
            columns = [row.index(field) for field in fields]
            continue
        if columns is not None:
            if len(row) <= max(columns):
                raise ValueError("Missing league match fields.")
            row = [row[index] for index in columns]
        if len(row) < 7 or row[0] != code:
            raise ValueError("Wrong league or missing match fields.")
        when = row[1].split("/")
        if len(when) != 3 or int(when[-1]) not in (year, year + 1, year % 100, (year + 1) % 100):
            raise ValueError("Match outside the requested season.")
        home, away = map(club_name, row[2:4])
        if not home or not away or home == away or not all(x.isdigit() for x in row[4:6]):
            raise ValueError("Unplayed or invalid fixture.")
        a, b = map(int, row[4:6])
        if row[6] != ("H" if a > b else "A" if b > a else "D"):
            raise ValueError("Inconsistent match result.")
        counts.update([home, away])
        fixtures[home, away] += 1
        matches.append((home, away, a, b))
    if len(counts) != teams or set(counts.values()) != {games} or len(fixtures) != teams * (teams - 1):
        raise ValueError("Incomplete league season.")
    if code != "SC0" and max(fixtures.values()) != 1:
        raise ValueError("Repeated fixture.")
    return matches


def tournament_matches(code, year, page):
    matches, stage = [], ""
    if code == "CL":
        expected = 189 if year >= 2024 else 119 if year == 2019 else 125
        teams = 36 if year >= 2024 else 32
        if f"Champions League {year}/{(year + 1) % 100:02}" not in page[:140]:
            raise ValueError("Wrong Champions League edition.")
        pattern = r"^\s*(?:\d+:\d+\s*)?(.+?) \([A-Z]{3}\)\s+v (.+?) \([A-Z]{3}\)\s+(\d+)-(\d+)"
    elif code == "WC":
        expected, teams = 16, 16
        if f"World Cup {year}" not in page[:100]:
            raise ValueError("Wrong World Cup edition.")
        pattern = (r"^\s*(?:\d+:\d+\s*(?:UTC[+-]\d+\s*)?|[A-Za-z]{3} [A-Za-z]{3} \d+\s+)"
                   r"(.+?)\s+(\d+)-(\d+)(?: pen\. \d+-\d+)?(?: a\.e\.t\.?)?"
                   r"(?: \([^)]+\))?(?:, \d+-\d+ pen\.)?\s+(.+?)\s+@")
    else:
        expected, teams = (51, 24) if year >= 2016 else (31, 16)
        if f"Euro {year}" not in page[:140]:
            raise ValueError("Wrong Euro edition.")
        pattern = r"^\s*(?:\d+:\d+\s*(?:\([^)]+\)\s*)?)?(.+?)\s+(\d+)-(\d+)(?: pen\. \d+-\d+)?(?: a\.e\.t\.)?(?: \([^)]+\))?\s+(.+?)\s+@"
    for line in page.splitlines():
        if line.startswith("▪"):
            stage = line.lstrip("▪ ").split("|")[0].split(", ")[-1].strip().lower().replace("-", "")
        if code == "CL" and " v " not in line:
            continue
        if code in ("EU", "WC") and (" @ " not in line or not re.search(r"\d-\d", line)):
            continue
        match = re.search(pattern, line)
        if not match or not stage:
            raise ValueError("Unreadable tournament fixture.")
        if code == "CL":
            home, away, a, b = match.groups()
        else:
            home, a, b, away = match.groups()
        shootout = None
        if code == "WC":
            home, away = [name.replace("USA", "United States") for name in (home, away)]
        if "pen." in line:
            # Some editions put the shoot-out before the match score. Keep
            # its winner separately from the goals scored during the match.
            kicks = re.search(r"(\d+)-(\d+) pen\.", line)
            if not kicks or int(kicks[1]) == int(kicks[2]):
                raise ValueError("Unreadable shoot-out.")
            shootout = club_name(home if int(kicks[1]) > int(kicks[2]) else away)
            if line[kicks.start() - 2:kicks.start()] != ", ":
                score = re.match(r"\s+(\d+)-(\d+)", line[kicks.end():])
                if not score:
                    raise ValueError("Missing match score.")
                a, b = score.groups()
        matches.append((club_name(home), club_name(away), int(a), int(b), stage, shootout))
    if len(matches) != expected or len({name for row in matches for name in row[:2]}) != teams:
        raise ValueError("Incomplete tournament.")
    if sum(row[4] == "quarterfinals" for row in matches) != (4 if code != "CL" or year == 2019 else 8):
        raise ValueError("Incomplete quarter-finals.")
    if code == "WC" and Counter(r[4] for r in matches)["round of 16"] != 8:
        raise ValueError("Incomplete last 16.")
    return matches


def league_lists(code, matches):
    title, _, _, _ = LEAGUES[code]
    goals, defeats, points, difference = (Counter() for _ in range(4))
    opponents, away_wins, home_wins = (defaultdict(set) for _ in range(3))
    for home, away, a, b in matches:
        goals[home] += a
        goals[away] += b
        difference[home] += a - b
        difference[away] += b - a
        if a == b:
            points.update([home, away])
            continue
        winner, loser = (home, away) if a > b else (away, home)
        points[winner] += 3
        defeats[loser] += 1
        opponents[winner].add(loser)
        (home_wins if a > b else away_wins)[winner].add(loser)
    if code == "E0":
        ranked = sorted(points, key=lambda team: (points[team], difference[team], goals[team]), reverse=True)
        if points[ranked[3]] != points[ranked[4]] or difference[ranked[3]] != difference[ranked[4]]:
            yield "top-four", "Clubs that finished in the Premier League top four", set(ranked[:4])
        for club in ("Manchester City", "Liverpool", "Manchester United", "Arsenal"):
            slug = club.lower().replace(" ", "-")
            yield "beat-" + slug, f"Clubs that beat {club} in the Premier League", {
                team for team in opponents if club in opponents[team]}
            yield "away-" + slug, f"Clubs that won away to {club} in the Premier League", {
                team for team in away_wins if club in away_wins[team]}
        yield "beat-both", "Clubs that beat both Liverpool and Manchester City in the Premier League", {
            team for team in opponents if {"Liverpool", "Manchester City"} <= opponents[team]}
        yield "double", "Clubs that beat Manchester United home and away in the Premier League", {
            team for team in opponents if "Manchester United" in home_wins[team] & away_wins[team]}
        yield "six-goals", "Clubs that scored six or more goals in a Premier League match", {
            team for home, away, a, b in matches for team, goals_for in ((home, a), (away, b)) if goals_for >= 6}
        yield "double-city", "Clubs that beat Manchester City home and away in the Premier League", {
            team for team in opponents if "Manchester City" in home_wins[team] & away_wins[team]}
        yield "double-arsenal", "Clubs that beat Arsenal home and away in the Premier League", {
            team for team in opponents if "Arsenal" in home_wins[team] & away_wins[team]}
    elif code == "SC0":
        for club in ("Celtic", "Rangers"):
            yield "beat-" + club.lower(), f"Clubs that beat {club} in the Scottish Premiership", {
                team for team in opponents if club in opponents[team]}
            yield "away-" + club.lower(), f"Clubs that won away to {club} in the Scottish Premiership", {
                team for team in away_wins if club in away_wins[team]}
        yield "both", "Clubs that beat both Celtic and Rangers in the Scottish Premiership", {
            team for team in opponents if {"Celtic", "Rangers"} <= opponents[team]}
        yield "away-both", "Clubs that won away to both Celtic and Rangers in the Scottish Premiership", {
            team for team in away_wins if {"Celtic", "Rangers"} <= away_wins[team]}
    elif code == "E1":
        yield "points", "Clubs that earned at least 80 points on the pitch in the Championship", {
            team for team in points if points[team] >= 80}
        for club in ("Leeds United", "Sunderland", "Newcastle United", "Aston Villa", "Leicester City"):
            if club in goals:
                yield "beat-" + club.lower().replace(" ", "-"), f"Clubs that beat {club} in the Championship", {
                    team for team in opponents if club in opponents[team]}
    threshold = 70 if code == "E1" else 60
    yield "away-thrashing", f"Clubs that won an away match by at least four goals in the {title}", {
        away for home, away, a, b in matches if b - a >= 4}
    yield "six-away", f"Clubs that scored six or more goals away from home in the {title}", {
        away for home, away, a, b in matches if b >= 6}
    yield "five-home", f"Clubs that scored five or more goals at home in the {title}", {
        home for home, away, a, b in matches if a >= 5}
    yield "high-draw", f"Clubs involved in a 3–3 draw in the {title}", {
        team for home, away, a, b in matches if a == b == 3 for team in (home, away)}
    yield "goals", f"Clubs that scored at least {threshold} goals in the {title}", {
        team for team, value in goals.items() if value >= threshold}
    yield "losses", f"Clubs that lost fewer than ten matches in the {title}", {
        team for team in goals if defeats[team] < 10}


def tournament_lists(code, matches):
    noun, title = {"EU": ("Countries", "men’s Euros"), "WC": ("Countries", "men’s World Cup"),
                   "CL": ("Clubs", "men’s Champions League")}[code]
    if code == "WC":
        yield "last16", "Countries that reached the last 16 of the men’s World Cup", {
            team for row in matches if row[4] == "round of 16" for team in row[:2]}
        yield "clean-sheets", "Countries that kept a clean sheet in the men’s World Cup knockout rounds", {
            team for home, away, a, b, _, _ in matches
            for team, conceded in ((home, b), (away, a)) if not conceded}
    for stage, label in (("quarterfinals", "quarter-finals"), ("semifinals", "semi-finals")):
        yield stage, f"{noun} that reached the {title} {label}", {
            team for row in matches if row[4] == stage for team in row[:2]}
    yield "shootouts", f"{noun} that won a penalty shoot-out at the {title}", {
        row[5] for row in matches if row[5]}
    stage = " knockout rounds" if code == "WC" else ""
    yield "four-goals", f"{noun} that scored at least four goals in a match at the {title}{stage}", {
        team for home, away, a, b, _, _ in matches
        for team, goals in ((home, a), (away, b)) if goals >= 4}
    if code == "EU":
        yield "unbeaten", "Countries that went unbeaten in the men’s Euros group stage", {
            team for row in matches if row[4].startswith("group") for team in row[:2]} - {
            row[0] if row[2] < row[3] else row[1] for row in matches
            if row[4].startswith("group") and row[2] != row[3]}
    elif code == "CL":
        yield "beat-real", "Clubs that beat Real Madrid in the men’s Champions League", {
            row[0] if row[2] > row[3] else row[1] for row in matches
            if "Real Madrid" in row[:2] and row[2] != row[3]} - {"Real Madrid"}
        yield "away", "Clubs that won away in the men’s Champions League quarter-finals", {
            row[1] for row in matches if row[4] == "quarterfinals" and row[3] > row[2]}


def candidates(code, year, pages):
    page = pages_for(code, year, pages)
    source = source_url(code, year)
    if code in LEAGUES:
        lists = league_lists(code, league_matches(code, year, page))
        family = LEAGUES[code][1]
    else:
        lists = tournament_lists(code, tournament_matches(code, year, page))
        family = {"CL": "champions", "EU": "euro", "WC": "world-cup"}[code]
    for rule, title, names in lists:
        if code == "CL" and year == 2019 and rule == "away":
            continue
        if not 2 <= len(names) <= 20:
            continue
        accepted = answers(sorted(names)) if code in ("EU", "WC") else clubs(sorted(names))
        for answer in accepted:
            for short, long in CLUB_NAMES.items():
                if long == answer["name"] and short not in answer["aliases"] and short != "Ireland":
                    answer["aliases"].append(short)
        if code in ("EU", "WC"):
            for answer in accepted:
                if answer["name"] == "Türkiye":
                    answer["aliases"] = ["Turkey"]
                if answer["name"] == "United States":
                    answer["aliases"] = ["USA", "US"]
        key = f"{code}-{year}-{rule}"
        scope = str(year) if code in ("EU", "WC") else f"{year}–{(year + 1) % 100:02}"
        item = {"id": "ai-archive-" + key, "topic": family + "-" + rule,
                "category": "football", "mode": "pool", "prompt": "Name the " + title[0].lower() + title[1:] + ".",
                "scopeNote": scope, "answers": accepted, "required": len(accepted), "source": source}
        yield item


def reconstruct(item, pages):
    match = re.fullmatch(r"ai-archive-(E0|E1|SC0|CL|EU|WC)-(\d{4})-([a-z0-9-]+)", item["id"])
    if not match:
        raise ValueError("Unknown match archive question.")
    code, year = match[1], int(match[2])
    if (year < 2015 and code not in ("EU", "WC")) or year >= date.today().year or (
            code == "EU" and year not in EUROS) or (code == "WC" and year not in WORLD_CUPS):
        raise ValueError("Unknown or open competition.")
    expected = next((q for q in candidates(code, year, pages) if q["id"] == item["id"]), None)
    if expected is None or any(item.get(k) != v for k, v in expected.items() if k != "prompt"):
        raise ValueError("The verified list, scope or aliases have changed.")
    validate_wording(item["prompt"], expected["prompt"])
    page = pages_for(code, year, pages)
    matches = league_matches(code, year, page) if code in LEAGUES else tournament_matches(code, year, page)
    records = {}
    for answer in expected["answers"]:
        name = answer["name"]
        fixtures = [m for m in matches if name in m[:2]]
        scores = [f"{m[0]} {m[2]}–{m[3]} {m[1]}" + (f" ({m[5]} won on pens)" if len(m) > 5 and m[5] else "")
                  for m in fixtures]
        if code in LEAGUES:
            scored = sum(m[2] if m[0] == name else m[3] for m in fixtures)
            lost = sum((m[2] < m[3]) if m[0] == name else (m[3] < m[2]) for m in fixtures)
            if match[3] in ("top-four", "goals", "points", "losses"):
                points = sum(1 if m[2] == m[3] else 3 if (m[2] > m[3]) == (m[0] == name) else 0
                             for m in fixtures)
                records[name] = f"{name} · {points} points, {scored} goals, {lost} defeats"
                continue
        if match[3] in ("semifinals", "quarterfinals", "away", "last16"):
            scores = [s for m, s in zip(fixtures, scores) if m[4] == (
                "quarterfinals" if match[3] == "away" else "round of 16" if match[3] == "last16" else match[3])
                and (match[3] != "away" or (m[1] == name and m[3] > m[2]))]
        elif match[3] == "clean-sheets":
            scores = [s for m, s in zip(fixtures, scores) if m[3 if m[0] == name else 2] == 0]
        elif match[3] == "shootouts":
            scores = [s for m, s in zip(fixtures, scores) if m[5] == name]
        elif match[3] == "away-thrashing":
            scores = [s for m, s in zip(fixtures, scores) if m[1] == name and m[3] - m[2] >= 4]
        elif match[3] == "six-away":
            scores = [s for m, s in zip(fixtures, scores) if m[1] == name and m[3] >= 6]
        elif match[3] == "five-home":
            scores = [s for m, s in zip(fixtures, scores) if m[0] == name and m[2] >= 5]
        elif match[3] == "high-draw":
            scores = [s for m, s in zip(fixtures, scores) if m[2] == m[3] == 3]
        elif match[3].startswith(("beat-", "away-", "double", "both")):
            scores = [s for m, s in zip(fixtures, scores) if m[2] != m[3] and (m[2] > m[3]) == (m[0] == name)]
            if match[3].startswith("away-"):
                scores = [s for s in scores if s.endswith(" " + name)]
            if "both" in match[3]:
                rivals = ("Celtic", "Rangers") if code == "SC0" else ("Liverpool", "Manchester City")
                scores = [s for s in scores if any(rival in s for rival in rivals)]
            else:
                opponent = match[3].removeprefix("beat-").removeprefix("away-").removeprefix("double-")
                opponent = {"real": "Real Madrid", "double": "Manchester United", "city": "Manchester City"}.get(
                    opponent, opponent.replace("-", " ").title())
                scores = [s for s in scores if opponent in s]
        elif match[3] in ("six-goals", "four-goals"):
            scores = [s for m, s in zip(fixtures, scores) if m[2 if m[0] == name else 3] >= (
                6 if match[3] == "six-goals" else 4)]
        elif match[3] == "unbeaten":
            scores = [s for m, s in zip(fixtures, scores) if m[4].startswith("group")]
        if not scores:
            raise ValueError("Missing match evidence for a qualifying team.")
        records[name] = " · ".join(scores)
    return {"passed": True, "kind": "complete-match-archive", "source": expected["source"],
            "checkedAnswers": len(expected["answers"]), "records": records}


def validate_wording(prompt, reference):
    """Only allow equivalent wording for a fixed, machine-verifiable achievement."""
    if not challenge.is_list_prompt(prompt) or not prompt.endswith("."):
        raise ValueError("Expected a list heading.")
    def canonical(text):
        text = re.sub(r"\s+", " ", text.strip())
        text = re.sub(r"^name (?:the |all (?:of the )?|as many )", "", text.casefold())
        text = text.replace(" as you can", "").replace("clubs who", "clubs that")
        text = text.replace("countries who", "countries that").replace("teams that", "clubs that")
        text = text.replace("six or more", "at least six").replace("at least 6", "at least six")
        text = text.replace("at least 4", "at least four").replace("fewer than 10", "fewer than ten")
        return text.replace("won away to", "won away at").replace("men's", "men’s")
    if canonical(prompt) != canonical(reference):
        raise ValueError("The wording changed the competition or achievement.")
