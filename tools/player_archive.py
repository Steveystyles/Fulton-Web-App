"""Player lists from complete, finished competitions. Only the wording comes from AI."""
from collections import Counter, defaultdict
import csv
from datetime import date
from io import StringIO
import re

import daily_challenge as game
from quiz_evidence import USER_AGENT
from safe_http import fetch_public_bytes
from tools import football_archive as archive

INTERNATIONAL = "https://raw.githubusercontent.com/martj42/international_results/master/"
FPL = "https://raw.githubusercontent.com/vaastav/Fantasy-Premier-League/master/data/"
COMPETITIONS = {"WC": "FIFA World Cup", "EU": "UEFA Euro"}
PREFIX = "ai-player-"
KIND = "complete-player-archive"
FULL_NAMES = {
    "Bruno Borges Fernandes": "Bruno Fernandes", "Bruno Miguel Borges Fernandes": "Bruno Fernandes",
    "Cristiano Ronaldo dos Santos Aveiro": "Cristiano Ronaldo", "Darwin Núñez Ribeiro": "Darwin Núñez",
    "Gabriel Fernando de Jesus": "Gabriel Jesus", "Gabriel Martinelli Silva": "Gabriel Martinelli",
    "Heung-Min Son": "Son Heung-min", "João Pedro Junqueira de Jesus": "João Pedro",
    "Matheus Santos Carneiro Da Cunha": "Matheus Cunha", "Diogo Teixeira da Silva": "Diogo Jota",
}


def source_urls(code, year):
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
    return records, [name for _, name in roster]


def tournament_records(code, year, pages):
    """Check all match scores before using individual goals. Shoot-outs are separate."""
    goals_url, results_url = source_urls(code, year)
    fixtures = {}
    for row in rows(results_url, pages):
        if row["tournament"] != COMPETITIONS[code] or row["date"][:4] != str(year):
            continue
        key = (row["date"], row["home_team"], row["away_team"])
        if key in fixtures or key[1] == key[2]:
            raise ValueError("Duplicate tournament fixture.")
        fixtures[key] = (int(row["home_score"]), int(row["away_score"]))
    count = (104 if year >= 2026 else 64) if code == "WC" else (51 if year >= 2016 else 31)
    if len(fixtures) != count:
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
    records = defaultdict(lambda: defaultdict(list))
    goal_totals = Counter()
    for match, score in fixtures.items():
        _, home, away = match
        goals = events[match]
        totals = Counter(event[2] for event in goals)
        if (totals[home], totals[away]) != score or len(set(goals)) != len(goals):
            raise ValueError("Scorer data disagrees with the tournament scores.")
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
    return records, [name for name, _ in roster]


HEADINGS = {
    "hat-trick": "scored a Premier League hat-trick",
    "away-brace": "scored at least twice in an away win in the Premier League",
    "losing-brace": "scored at least twice and still lost in the Premier League",
    "draw-brace": "scored at least twice in a Premier League draw",
    "short-brace": "scored at least twice in a Premier League game despite playing fewer than 45 minutes",
    "own-goal": "scored at both ends in the same Premier League game",
    "big-brace": "scored at least twice in a Premier League match against Arsenal, Liverpool, Manchester City or Manchester United",
    "brace": "scored at least twice in one match at the {competition}",
    "early": "scored in the first ten minutes of a match at the {competition}",
    "penalty": "scored a penalty at the {competition} outside a shoot-out",
    "extra-time": "scored in extra time at the {competition}",
    "late-winner": "scored a winner in the 80th minute or later at the {competition}",
    "four-goals": "scored at least four goals at the {competition}",
}


def candidates(code, year, pages):
    """Cache the checked lists for one pass, never across review and publication."""
    key = (code, year)
    if key not in pages:
        try:
            records, roster = league_records(year, pages) if code == "PL" else tournament_records(code, year, pages)
        except (KeyError, TypeError, csv.Error) as error:
            raise ValueError("Incomplete player source fields.") from error
        if code == "PL":
            scope = f"{year}–{(year + 1) % 100:02}"
        else:
            scope = "2020 (played in 2021)" if year == 2021 else str(year)
        source, results = source_urls(code, year)
        competition = {"WC": "men’s World Cup", "EU": "men’s Euros", "PL": "Premier League"}[code]
        family = {"WC": "world-cup", "EU": "euro", "PL": "premier"}[code]
        checked = {}
        for rule, players in records.items():
            if not 2 <= len(players) <= 20 or any(roster.count(name) != 1 for name in players):
                continue
            if len({game.normalize(FULL_NAMES.get(name, name)) for name in players}) != len(players):
                continue
            accepted = player_names(players, roster)
            prompt = "Name the players who " + HEADINGS[rule].format(competition=competition) + "."
            item = {"id": f"{PREFIX}{code}-{year}-{rule}", "category": "football", "mode": "pool",
                    "topic": family + "-players-" + rule, "prompt": prompt, "scopeNote": scope,
                    "source": source, "answers": accepted, "required": len(accepted)}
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
    expected, check = candidates(code, year, pages).get(item["id"], (None, None))
    if expected is None or any(item.get(k) != v for k, v in expected.items() if k != "prompt"):
        raise ValueError("Player list, scope or aliases have changed.")
    archive.validate_wording(item["prompt"], expected["prompt"])
    return check
