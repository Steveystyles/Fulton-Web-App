"""Scottish football questions reconstructed from cup finals and European ties."""
from collections import defaultdict
import re

from daily_challenge_bank import SFA, answers, clubs
from tools.football_facts import cached_page, plain
from tools.football_archive import validate_wording

PREFIX = "ai-scottish-"
KIND = "complete-scottish-record"
LEAGUE_CUP = "https://spfl.co.uk/pages/league-cup-winners"
EUROPE = "https://fitbastats.com/stmirren/team_results_list_country.php"
FINAL_2013 = "https://spfl.co.uk/news/on-this-day-170313"
FINAL_2025 = "https://spfl.co.uk/news/st-mirren-win-the-premier-sports-cup"
SOURCES = {
    "st-mirren-cup-wins": (SFA, LEAGUE_CUP),
    "st-mirren-europe": (EUROPE,),
    "st-mirren-scorers": (FINAL_2013, FINAL_2025),
    "cup-double": (SFA, LEAGUE_CUP),
    "beat-celtic": (LEAGUE_CUP,),
    "away-from-hampden": (SFA,),
}


def table_rows(page):
    for raw in re.findall(r"<tr\b[^>]*>(.*?)</tr>", page, re.I | re.S):
        yield [plain(c) for c in re.findall(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", raw, re.I | re.S)]


def finals(pages):
    cup, league = {}, {}
    for row in table_rows(cached_page(SFA, pages)):
        if len(row) != 5 or not re.fullmatch(r"\d{4}[-–]\d{2}", row[0]):
            continue
        year = int(row[0][:4])
        if not 1925 <= year <= 2025:
            continue
        if year in cup or int(row[0][-2:]) != (year + 1) % 100:
            raise ValueError("Invalid Scottish Cup season.")
        cup[year] = row[1:]
    # The Scottish Cup was suspended during the Second World War.
    if cup.keys() != set(range(1925, 2026)) - set(range(1939, 1946)):
        raise ValueError("Incomplete Scottish Cup history.")
    text = plain(cached_page(LEAGUE_CUP, pages))
    pattern = r"(\d{4})/(\d{2}) - (.+?) (\d+)-(\d+) (.*?)(?= \d{4}/\d{2} - | Upcoming Fixtures)"
    for year, end, winner, a, b, opponent in re.findall(pattern, text):
        year = int(year)
        if year > 2025:
            continue
        if year in league or int(end) != (year + 1) % 100 or int(a) < int(b):
            raise ValueError("Invalid League Cup final.")
        if a == b and winner + " won" not in opponent:
            raise ValueError("Unconfirmed League Cup shoot-out.")
        league[year] = (winner, f"{a}–{b}", opponent.split(" (")[0])
    if league.keys() != set(range(1946, 2026)):
        raise ValueError("Incomplete League Cup history.")
    return cup, league


def european_opponents(pages):
    ties = defaultdict(list)
    for row in table_rows(cached_page(EUROPE, pages)):
        if len(row) != 7 or not row[2].startswith(("UEFA ", "European Cup Winners Cup")):
            continue
        day, venue, competition, club, _, _, score = row
        if not re.fullmatch(r"\d{2}/\d{2}/\d{4}", day) or not re.fullmatch(r"\d+-\d+", score):
            raise ValueError("Invalid St Mirren European fixture.")
        year = int(day[-4:])
        if year <= 2024:
            ties[year, club].append((venue, tuple(map(int, score.split("-")))))
    if len(ties) != 9 or any(sorted(v for v, _ in games) != ["Away", "Home"] for games in ties.values()):
        raise ValueError("Incomplete St Mirren European ties.")
    records = {}
    for (year, club), games in ties.items():
        a, b = map(sum, zip(*(score for _, score in games)))
        if a == b:
            raise ValueError("Unresolved European tie.")
        if a < b:
            name = {"Hammarby IF": "Hammarby", "Saint-Etienne": "Saint-Étienne", "SK Brann": "Brann"}.get(club, club)
            records[name] = f"{year} · {name} won {b}–{a} on aggregate"
    return records


def scorers(pages):
    first, second = (plain(cached_page(url, pages)) for url in (FINAL_2013, FINAL_2025))
    if ("Esmael Goncalves, Steven Thompson and Conor Newton struck" not in first
            or "St Mirren defeated Heart of Midlothian 3-2" not in first
            or "St Mirren beat Celtic 3-1" not in second or "Marcus Fraser headed Saints in front" not in second
            or "Jonah Ayunga scored" not in second or "Ayunga clinched it" not in second):
        raise ValueError("St Mirren scorers no longer match the SPFL reports.")
    records = {name: "2013 · St Mirren 3–2 Hearts" for name in ("Esmaël Gonçalves", "Steven Thompson", "Conor Newton")}
    records["Marcus Fraser"] = "2025 · St Mirren 3–1 Celtic · Fraser opened the scoring"
    records["Jonah Ayunga"] = "2025 · St Mirren 3–1 Celtic · Ayunga scored twice"
    return records


def candidates(pages):
    if "scottish-records" in pages:
        return pages["scottish-records"]
    result = {}

    def add(key, heading, note, records, players=False):
        if not 2 <= len(records) <= 8:
            raise ValueError("Scottish question needs two to eight answers.")
        names = sorted(records)
        aliases = {"Esmaël Gonçalves": "Gonçalves", "Conor Newton": "Newton",
                   "Steven Thompson": "Thompson", "Jonah Ayunga": "Ayunga", "Marcus Fraser": "Fraser"}
        accepted = answers(names, aliases) if players else clubs(names)
        if "Saint-Étienne" in records:
            next(a for a in accepted if a["name"] == "Saint-Étienne")["aliases"].append("St Etienne")
        source = SOURCES[key][0]
        item = {"id": PREFIX + key, "topic": "scottish-" + key, "category": "football", "mode": "pool",
                "prompt": "Name the " + heading + ".", "scopeNote": note, "source": source,
                "answers": accepted, "required": len(names)}
        check = {"passed": True, "kind": KIND, "source": source, "checkedAnswers": len(names),
                 "records": {name: f"{name} · {records[name]}" for name in names}}
        if len(SOURCES[key]) == 2:
            check["corroborationSource"] = SOURCES[key][1]
        result[item["id"]] = item, check

    cup, league = finals(pages)
    beaten = {}
    for label, table in (("Scottish Cup", cup), ("League Cup", league)):
        for year, (winner, score, opponent, *_) in table.items():
            if winner == "St Mirren":
                final_year = year if year == 2025 else year + 1
                detail = f"{final_year} {label} · St Mirren {score.replace(' *', '')} {opponent}"
                if "*" in score:
                    detail += " after extra time"
                beaten[opponent] = beaten[opponent] + " · " + detail if opponent in beaten else detail
    add("st-mirren-cup-wins", "clubs St Mirren beat in Scottish Cup or Scottish League Cup finals",
        "Through 2025–26", beaten)
    add("st-mirren-europe", "clubs that knocked St Mirren out of Europe",
        "UEFA competitions through 2024–25", european_opponents(pages))
    add("st-mirren-scorers", "players who scored for St Mirren in their Scottish League Cup final wins",
        "2013 and 2025", scorers(pages), players=True)
    doubles = defaultdict(list)
    for year, (winner, score, opponent) in league.items():
        if cup[year][0] == winner:
            doubles[winner].append(str(year + 1))
    add("cup-double", "clubs that won the Scottish Cup and League Cup in the same season",
        "Through 2025–26", {club: "Cup doubles in " + ", ".join(years) for club, years in doubles.items()})
    celtic = {}
    for year, (winner, score, opponent) in league.items():
        if opponent == "Celtic":
            final_year = year if year == 2025 else year + 1
            detail = f"{final_year} · {winner} {score} Celtic"
            celtic[winner] = detail + (" · won on penalties" if score == "2–2" else "")
    add("beat-celtic", "clubs that beat Celtic in a Scottish League Cup final", "Through 2025–26", celtic)
    away = {winner: f"{year + 1} · {winner} {score} {opponent} at {ground}"
            for year, (winner, score, opponent, ground) in cup.items()
            if year >= 1946 and "Hampden" not in ground}
    add("away-from-hampden", "clubs that won the Scottish Cup in a final away from Hampden",
        "Since the Second World War · through 2025–26", away)
    pages["scottish-records"] = result
    return result


def reconstruct(item, pages):
    expected, check = candidates(pages)[item["id"]]
    if any(item.get(k) != v for k, v in expected.items() if k != "prompt"):
        raise ValueError("Scottish record, names or scope changed.")
    validate_wording(item["prompt"], expected["prompt"])
    return check
