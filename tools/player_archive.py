"""Player lists from complete, finished competitions. Only the wording comes from AI."""
from collections import Counter, defaultdict
import csv
from datetime import date
from io import StringIO
from itertools import combinations
import re

import daily_challenge as game
from quiz_evidence import USER_AGENT
from safe_http import fetch_public_bytes
from tools import football_archive as archive

INTERNATIONAL = "https://raw.githubusercontent.com/martj42/international_results/master/"
FPL = "https://raw.githubusercontent.com/vaastav/Fantasy-Premier-League/master/data/"
PL_HISTORY = "https://raw.githubusercontent.com/ethankaufman/PL-History-Dashboard/main/data/"
PL_LAST_SEASON = 2025
RIVALS = (
    ("Arsenal", "Tottenham Hotspur"), ("Manchester United", "Manchester City"),
    ("Liverpool", "Everton"), ("Liverpool", "Manchester United"),
    ("Leeds United", "Manchester United"), ("Aston Villa", "Birmingham City"),
    ("Newcastle United", "Sunderland"), ("Southampton", "Portsmouth"),
    ("Nottingham Forest", "Derby County"), ("West Bromwich Albion", "Wolverhampton Wanderers"),
    ("Brighton & Hove Albion", "Crystal Palace"), ("Chelsea", "Tottenham Hotspur"),
    ("Arsenal", "Liverpool"), ("Arsenal", "Manchester United"), ("Arsenal", "Aston Villa"),
    ("Manchester City", "Tottenham Hotspur"), ("Manchester United", "Tottenham Hotspur"),
)
TRIO_CLUBS = ("Arsenal", "Chelsea", "Liverpool", "Manchester City", "Manchester United", "Tottenham Hotspur",
              "Everton", "Newcastle United", "West Ham United", "Aston Villa")
COMPETITIONS = {"WC": "FIFA World Cup", "EU": "UEFA Euro"}
PREFIX = "ai-player-"
KIND = "complete-player-archive"
MAX_PLAYERS = 8
EDITION_SIZES = {
    "WC": {1930: 18, 1934: 17, 1938: 18, 1950: 22, 1954: 26, 1958: 35,
           1962: 32, 1966: 32, 1970: 32, 1974: 38, 1978: 38, 1982: 52, 1986: 52,
           1990: 52, 1994: 52, 1998: 64, 2002: 64, 2006: 64, 2010: 64, 2014: 64,
           2018: 64, 2022: 64, 2026: 104},
    "EU": {1960: 4, 1964: 4, 1968: 5, 1972: 4, 1976: 4, 1980: 14, 1984: 15,
           1988: 15, 1992: 15, 1996: 31, 2000: 31, 2004: 31, 2008: 31, 2012: 31,
           2016: 51, 2021: 51, 2024: 51},
}
FULL_NAMES = {
    "Andrew Cole": "Andy Cole",
    "Bruno Borges Fernandes": "Bruno Fernandes", "Bruno Miguel Borges Fernandes": "Bruno Fernandes",
    "Cristiano Ronaldo dos Santos Aveiro": "Cristiano Ronaldo", "Darwin Núñez Ribeiro": "Darwin Núñez",
    "Gabriel Fernando de Jesus": "Gabriel Jesus", "Gabriel Martinelli Silva": "Gabriel Martinelli",
    "Heung-Min Son": "Son Heung-min", "João Pedro Junqueira de Jesus": "João Pedro",
    "Matheus Santos Carneiro Da Cunha": "Matheus Cunha", "Diogo Teixeira da Silva": "Diogo Jota",
}


def source_urls(code, year, *, career=False):
    if code == "PL" and career:
        return PL_HISTORY + "player_seasons.csv", PL_HISTORY + "appearances_lean.csv"
    if code == "PL":
        season = f"{year}-{(year + 1) % 100:02}"
        return FPL + season + "/gws/merged_gw.csv", archive.source_url("E0", year)
    if code in COMPETITIONS:
        return INTERNATIONAL + "goalscorers.csv", INTERNATIONAL + "results.csv"
    raise ValueError("Unknown player competition.")


def rows(url, pages):
    if url not in pages:
        try:
            raw, _ = fetch_public_bytes(url, timeout=20, max_bytes=14_000_000,
                                        headers={"User-Agent": USER_AGENT}, allowed_hosts=["raw.githubusercontent.com"])
            pages[url] = raw.decode("utf-8-sig")
        except (OSError, ValueError) as error:
            pages[url] = error
    if isinstance(pages[url], Exception):
        raise pages[url]
    reader = csv.DictReader(StringIO(pages[url]))
    if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
        raise ValueError("Missing or duplicate player columns.")
    return reader


def player_names(names, roster):
    """Allow a surname only when it identifies one player across the whole source."""
    surnames = Counter(game.normalize(FULL_NAMES.get(name, name).split()[-1]) for name in roster)
    result = []
    for raw in sorted(names):
        name = FULL_NAMES.get(raw, raw)
        surname = name.split()[-1]
        key = game.normalize(surname)
        aliases = [raw] if raw != name else []
        if (len(name.split()) == 2 and len(key) >= 3 and surnames[key] == 1
                and key not in {"son", "junior", "jr", "neto", "pedro", "heungmin", "ronaldo"}):
            aliases.append(surname)
        result.append({"name": name, "aliases": aliases})
    return result


def add(records, rule, name, detail):
    records[rule][name].append(detail)


def league_records(year, pages):
    """Reconcile every player goal, including own goals, against the independent fixture list."""
    fixtures = archive.league_matches("E0", year, archive.pages_for("E0", year, pages))
    expected = {(home, away): (a, b) for home, away, a, b in fixtures}
    teams_url = source_urls("PL", year)[0].replace("gws/merged_gw.csv", "teams.csv")
    short = {"Man Utd": "Manchester United", "Spurs": "Tottenham Hotspur", "Sheffield Utd": "Sheffield United"}
    teams = {row["id"]: archive.club_name(short.get(row["name"], row["name"])) for row in rows(teams_url, pages)}
    if len(teams) != 20 or set(teams.values()) != {team for match in expected for team in match}:
        raise ValueError("Incomplete league club identifiers.")
    scores, fixture_ids, seen, roster = Counter(), {}, set(), set()
    scorers = {}
    scored_for = defaultdict(dict)
    records = defaultdict(lambda: defaultdict(list))
    for row in rows(source_urls("PL", year)[0], pages):
        team = archive.club_name(short.get(row["team"], row["team"]))
        if row["was_home"] not in ("True", "False"):
            raise ValueError("Missing home or away flag.")
        home = row["was_home"] == "True"
        opponent = teams.get(row["opponent_team"])
        match = (team, opponent) if home else (opponent, team)
        score = int(row["team_h_score"]), int(row["team_a_score"])
        if not row["fixture"] or expected.get(match) != score or fixture_ids.setdefault(row["fixture"], match) != match:
            raise ValueError("Player fixture disagrees with the league results.")
        key = row["fixture"], row["element"]
        name = row["name"].strip()
        if key in seen or not name or not row["element"]:
            raise ValueError("Duplicate or inconsistent player record.")
        seen.add(key)
        roster.add((row["element"], name))
        goals, own, minutes = (int(row[field]) for field in ("goals_scored", "own_goals", "minutes"))
        if min(goals, own, minutes) < 0 or (goals + own and not minutes):
            raise ValueError("Invalid player goal or appearance.")
        scores[match, team] += goals
        scores[match, opponent] += own
        if not goals:
            continue
        if scorers.setdefault(row["element"], name) != name:
            raise ValueError("Inconsistent goalscorer identity.")
        scored, conceded = score if home else score[::-1]
        detail = f"{match[0]} {score[0]}–{score[1]} {match[1]} ({goals} scored)"
        scored_for[name].setdefault(team, detail)
        if goals >= 3:
            add(records, "hat-trick", name, detail)
        if goals >= 2 and not home and scored > conceded:
            add(records, "away-brace", name, detail)
        if goals >= 2 and scored < conceded:
            add(records, "losing-brace", name, detail)
        if goals >= 2 and minutes < 45:
            add(records, "short-brace", name, f"{detail} in {minutes} minutes played")
        if own:
            add(records, "own-goal", name, detail + " and an own goal")
        if goals >= 2 and scored == conceded:
            add(records, "draw-brace", name, detail)
        if goals >= 2 and opponent in ("Manchester City", "Liverpool", "Manchester United", "Arsenal"):
            add(records, "big-brace", name, detail)
    if len(fixture_ids) != len(expected) or set(fixture_ids.values()) != set(expected):
        raise ValueError("Incomplete player fixtures.")
    if any((scores[match, match[0]], scores[match, match[1]]) != score for match, score in expected.items()):
        raise ValueError("Player goals do not reconcile with the league scores.")
    for name, clubs in scored_for.items():
        if len(clubs) > 1:
            records["two-clubs"][name] = list(clubs.values())
    return records, [name for _, name in roster]


def club_appearances(year, pages):
    """Match playing records by league player ID. A squad place alone never qualifies."""
    if year != PL_LAST_SEASON:
        raise ValueError("Unsupported Premier League archive.")
    seasons_url, lineups_url = source_urls("PL", year, career=True)
    fixtures = {}
    clubs = defaultdict(set)
    for row in rows(PL_HISTORY + "matches.csv", pages):
        match = row["match_id"]
        season = int(row["season"][:4])
        if match in fixtures or row["home"] == row["away"]:
            raise ValueError("Duplicate or invalid Premier League fixture.")
        fixtures[match] = (season, row["home"], row["away"])
        clubs[season].update((row["home"], row["away"]))
    sizes = {y: 22 if y < 1995 else 20 for y in range(1992, year + 1)}
    if (Counter(y for y, _, _ in fixtures.values()) != {y: n * (n - 1) for y, n in sizes.items()}
            or set(clubs) != set(sizes) or any(len(clubs[y]) != n for y, n in sizes.items())
            or len(set(fixtures.values())) != len(fixtures)):
        raise ValueError("Incomplete Premier League fixture history.")
    names, stats = {}, {}
    for row in rows(seasons_url, pages):
        player, name = row["player_id"], row["player"].strip()
        season, club = int(row["season"][:4]), row["club"]
        key = (player, season, club)
        appearances = int(row["appearances"])
        if (not player or not name or names.setdefault(player, name) != name or key in stats
                or club not in clubs[season] or not 0 <= appearances <= 2 * (sizes[season] - 1)):
            raise ValueError("Invalid player season record.")
        stats[key] = appearances
    played, seen = Counter(), set()
    for row in rows(lineups_url, pages):
        match, player, side = row["match_id"], row["player_id"], row["side"]
        if side not in ("H", "A") or (match, player) in seen or match not in fixtures:
            raise ValueError("Duplicate or invalid appearance.")
        seen.add((match, player))
        season, home, away = fixtures[match]
        played[player, season, home if side == "H" else away] += 1
    # The official season totals occasionally differ from line-up counts. Both must
    # agree that a player appeared for that club in that season, including loans.
    if played.keys() != {key for key, total in stats.items() if total > 0}:
        raise ValueError("Club appearances disagree with the season records.")
    by_club = defaultdict(dict)
    for player, season, club in sorted(played):
        by_club[club].setdefault(player, season)
    return by_club, names


def club_records(year, pages):
    by_club, names = club_appearances(year, pages)
    records = {}
    for group in (*RIVALS, *combinations(TRIO_CLUBS, 3)):
        shared = set.intersection(*(set(by_club[club]) for club in group))
        if not 1 <= len(shared) <= MAX_PLAYERS:
            continue
        rule = "clubs-" + "-".join(group).lower().replace(" ", "-")
        rule = rule.replace("manchester-", "man-").replace("tottenham-hotspur", "spurs").replace("newcastle-united", "newcastle")
        rule = rule.replace("west-ham-united", "west-ham").replace("wolverhampton-wanderers", "wolves")
        rule = rule.replace("brighton-&-hove-albion", "brighton")
        title = ("both " if len(group) == 2 else "") + ", ".join(group[:-1]) + " and " + group[-1]
        records[rule] = {}
        for player in sorted(shared):
            evidence = []
            for club in group:
                season = by_club[club][player]
                first = f"{season}–{(season + 1) % 100:02}" if season != 1999 else "1999–2000"
                evidence.append(f"{club} ({first})")
            records[rule][names[player]] = ["First Premier League appearances · " + ", ".join(evidence)]
        if len(records[rule]) != len(shared):
            del records[rule]
            continue
        records[rule] = (f"played for {title}", records[rule])
    return records, list(names.values())


def tournament_matches(code, year, pages, *, history=False):
    """Check all match scores before using individual goals. Shoot-outs are separate."""
    goals_url, results_url = source_urls(code, year)
    fixtures = {}
    for row in rows(results_url, pages):
        if row["tournament"] != COMPETITIONS[code]:
            continue
        edition = int(row["date"][:4])
        if edition > year or (not history and edition != year):
            continue
        key = (row["date"], row["home_team"], row["away_team"])
        if key in fixtures or key[1] == key[2]:
            raise ValueError("Duplicate tournament fixture.")
        fixtures[key] = (int(row["home_score"]), int(row["away_score"]))
    sizes = {y: n for y, n in EDITION_SIZES[code].items() if y <= year and (history or y == year)}
    if not sizes or Counter(int(k[0][:4]) for k in fixtures) != sizes:
        raise ValueError("Incomplete tournament results.")
    events = defaultdict(list)
    roster = set()
    for row in rows(goals_url, pages):
        key = (row["date"], row["home_team"], row["away_team"])
        if key not in fixtures:
            continue
        name, team = row["scorer"].strip(), row["team"]
        minute = int(row["minute"])
        if (not name or name == "NA" or team not in key[1:] or not 1 <= minute <= 120
                or any(row[field] not in ("TRUE", "FALSE") for field in ("own_goal", "penalty"))):
            raise ValueError("Incomplete scoring event.")
        own = row["own_goal"] == "TRUE"
        if not own:
            roster.add((name, team))
        events[key].append((minute, name, team, own, row["penalty"] == "TRUE"))
    for match, score in fixtures.items():
        _, home, away = match
        goals = events[match]
        totals = Counter(event[2] for event in goals)
        if (totals[home], totals[away]) != score or len(set(goals)) != len(goals):
            raise ValueError("Scorer data disagrees with the tournament scores.")
    return fixtures, events, [name for name, _ in roster]


def tournament_records(code, year, pages):
    fixtures, events, roster = tournament_matches(code, year, pages)
    records = defaultdict(lambda: defaultdict(list))
    goal_totals = Counter()
    for match, score in fixtures.items():
        _, home, away = match
        goals = events[match]
        by_player = defaultdict(list)
        for minute, name, team, own, penalty in goals:
            if not own:
                by_player[name, team].append((minute, penalty))
        for (name, team), strikes in by_player.items():
            times = ", ".join(f"{minute}′" + (" pen" if penalty else "") for minute, penalty in strikes)
            detail = f"{home} {score[0]}–{score[1]} {away} ({times})"
            scored, conceded = score if team == home else score[::-1]
            goal_totals[name] += len(strikes)
            add(records, "total", name, detail)
            if len(strikes) >= 2:
                add(records, "brace", name, detail)
            if any(minute <= 10 for minute, _ in strikes):
                add(records, "early", name, detail)
            if any(penalty for _, penalty in strikes):
                add(records, "penalty", name, detail)
            if any(minute > 90 for minute, _ in strikes):
                add(records, "extra-time", name, detail)
            if (scored == conceded + 1 and goals[-1][1:3] == (name, team)
                    and not goals[-1][3] and goals[-1][0] >= 80
                    and all(event[0] < goals[-1][0] for event in goals[:-1])):
                add(records, "late-winner", name, detail)
    records["four-goals"] = {name: matches for name, matches in records.pop("total").items()
                            if goal_totals[name] >= 4}
    return records, roster


def career_records(code, year, pages):
    """Find connections across the full competition, including the 1968 Euros final replay."""
    fixtures, events, roster = tournament_matches(code, year, pages, history=True)
    finals = {day[:4]: day for day, _, _ in sorted(fixtures)}
    records = defaultdict(lambda: defaultdict(list))
    goals_by_edition = defaultdict(lambda: defaultdict(list))
    finals_by_player = defaultdict(list)
    hat_tricks = defaultdict(list)
    for match, score in sorted(fixtures.items()):
        day, home, away = match
        edition = day[:4]
        final = (day == finals[edition] and edition != "1950") or day == "1968-06-08"
        strikes = defaultdict(list)
        own = set()
        for minute, name, team, own_goal, penalty in events[match]:
            if own_goal:
                own.add(name)
            else:
                strikes[name].append((minute, penalty))
        for name, goals in strikes.items():
            times = ", ".join(f"{minute}′" + (" pen" if penalty else "") for minute, penalty in goals)
            detail = f"{edition} · {home} {score[0]}–{score[1]} {away} ({times})"
            goals_by_edition[name][edition].append(detail)
            if final:
                finals_by_player[name].append(detail)
            if len(goals) >= 3:
                hat_tricks[name].append(detail)
            if name in own:
                own_minutes = [str(m) for m, player, _, own_goal, _ in events[match] if player == name and own_goal]
                detail += " and an own goal at " + ", ".join(own_minutes) + "′"
                add(records, "both-ends", name, detail)
                if final:
                    add(records, "both-ends-final", name, detail)
            if final and len(goals) >= 3:
                add(records, "final-hat-trick", name, detail)
    for name, editions in goals_by_edition.items():
        final_goals = finals_by_player[name]
        triples = hat_tricks[name]
        if len(editions) >= 4:
            records["four-editions"][name] = [games[0] for games in editions.values()]
        if len({match[:4] for match in final_goals}) >= 2:
            records["two-finals"][name] = final_goals
        if len({match[:4] for match in triples}) >= 2:
            records["two-hat-tricks"][name] = triples
        if triples and final_goals and code == "EU":
            records["hat-trick-and-final"][name] = list(dict.fromkeys(triples + final_goals))
    return records, roster


HEADINGS = {
    "both-ends": "scored a goal and an own goal in the same match at the {competition}",
    "both-ends-final": "scored a goal and an own goal in a {competition} final",
    "final-hat-trick": "scored a hat-trick in a {competition} final",
    "four-editions": "scored at four or more men's World Cups",
    "two-finals": "scored in two different {competition} finals",
    "two-hat-tricks": "scored hat-tricks at two different men's World Cups",
    "hat-trick-and-final": "scored both a hat-trick and a goal in the final at the {competition}",
    "hat-trick": "scored a Premier League hat-trick",
    "away-brace": "scored at least twice in an away win in the Premier League",
    "losing-brace": "scored at least twice and still lost in the Premier League",
    "draw-brace": "scored at least twice in a Premier League draw",
    "short-brace": "scored at least twice in a Premier League game despite playing fewer than 45 minutes",
    "own-goal": "scored a goal and an own goal in the same Premier League match",
    "two-clubs": "scored for two different clubs in the same Premier League season",
    "big-brace": "scored at least twice in a Premier League match against Arsenal, Liverpool, Manchester City or Manchester United",
    "brace": "scored at least twice in one match at the {competition}",
    "early": "scored in the first ten minutes of a match at the {competition}",
    "penalty": "scored a penalty at the {competition} outside a shoot-out",
    "extra-time": "scored in extra time at the {competition}",
    "late-winner": "scored a winner in the 80th minute or later at the {competition}",
    "four-goals": "scored at least four goals at the {competition}",
}


def candidates(code, year, pages, *, career=False):
    """Cache the checked lists for one pass, never across review and publication."""
    key = (code, year, career)
    if key not in pages:
        try:
            if career and code == "PL":
                records, roster = club_records(year, pages)
            elif career:
                records, roster = career_records(code, year, pages)
            else:
                records, roster = league_records(year, pages) if code == "PL" else tournament_records(code, year, pages)
        except (KeyError, TypeError, csv.Error) as error:
            raise ValueError("Incomplete player source fields.") from error
        if career and code == "PL":
            scope = f"Premier League appearances · 1992–93 to {year}–{(year + 1) % 100:02}"
        elif career:
            scope = f"Through {year} · Shoot-outs don’t count"
        elif code == "PL":
            scope = f"{year}–{(year + 1) % 100:02}"
        else:
            scope = "2020 (played in 2021)" if year == 2021 else str(year)
        source, results = source_urls(code, year, career=career)
        competition = {"WC": "men’s World Cup", "EU": "men’s Euros", "PL": "Premier League"}[code]
        family = {"WC": "world-cup", "EU": "euro", "PL": "premier"}[code]
        checked = {}
        for rule, players in records.items():
            if rule.startswith("clubs-"):
                ending, players = players
            else:
                ending = HEADINGS[rule].format(competition=competition)
            if not (1 if career else 2) <= len(players) <= MAX_PLAYERS:
                continue
            if any(roster.count(name) != 1 for name in players):
                continue
            if len({game.normalize(FULL_NAMES.get(name, name)) for name in players}) != len(players):
                continue
            accepted = player_names(players, roster)
            if rule == "four-editions" and code == "EU":
                ending = "scored at four or more men's Euros"
            if rule == "two-finals" and code == "EU":
                ending = "scored in two different men's European Championship finals"
            prompt = ("Name the only player who " if len(players) == 1 else "Name the players who ") + ending + "."
            if career:
                rule = "career-" + rule
            item = {"id": f"{PREFIX}{code}-{year}-{rule}", "category": "football", "mode": "pool",
                    "topic": family + "-players-" + rule, "prompt": prompt, "scopeNote": scope,
                    "source": source, "answers": accepted, "required": len(accepted)}
            if len(players) == 1:
                item["format"] = "single"
            check = {"passed": True, "kind": KIND, "source": source, "corroborationSource": results,
                     "checkedAnswers": len(accepted), "records": {
                         FULL_NAMES.get(name, name): f"{FULL_NAMES.get(name, name)} · " + " · ".join(details)
                         for name, details in players.items()}}
            game.validate_bank([dict(item, level=2)])
            checked[item["id"]] = (item, check)
        pages[key] = checked
    return pages[key]


def reconstruct(item, pages):
    match = re.fullmatch(r"ai-player-(PL|WC|EU)-(\d{4})-([a-z-]+)", item["id"])
    if not match:
        raise ValueError("Unknown player record.")
    code, year = match[1], int(match[2])
    today = date.today()
    if year < 1998 or year > today.year or (code == "PL" and year == today.year):
        raise ValueError("Open or unsupported player competition.")
    if today.month < 8 and (year == today.year or (code == "PL" and year == today.year - 1)):
        raise ValueError("Open or unsupported player competition.")
    career = match[3].startswith("career-")
    expected, check = candidates(code, year, pages, career=career).get(item["id"], (None, None))
    if expected is None or any(item.get(k) != v for k, v in expected.items() if k != "prompt"):
        raise ValueError("Player list, scope or aliases have changed.")
    if item.get("format") != expected.get("format"):
        raise ValueError("The player record format changed.")
    if item.get("format") == "single":
        if item["prompt"] != expected["prompt"]:
            raise ValueError("The unique record wording changed.")
    else:
        archive.validate_wording(item["prompt"], expected["prompt"])
    return check
