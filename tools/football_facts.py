"""Rebuild football answer pools from published results, independently of the AI."""
from collections import defaultdict
from html import unescape
import re
from urllib.parse import urlsplit

from daily_challenge import normalize
from safe_http import fetch_public_bytes
from quiz_evidence import USER_AGENT
from tools.football_results import (COMPETITIONS, EARLY_PREMIER, VARIETY, WINNERS, build_list,
                                    WORLD_CUP_WINNERS, first_world_cup_winners,
                                    knockout_last16_question, results_question, scoped_results_question, variety_question)
from tools.single_football_records import RECORDS as SINGLE_RECORDS, single_reference
from tools.discovery_evidence import resolve_source, validate_discovery_question


WORLD_CUP_2022 = "https://datencenter.dfb.de/en/competitions/fifa-world-cup/seasons/2022-in-qatar?datacenter_name=data-center"
BOOT_BACKUP = "https://en.wikipedia.org/wiki/Premier_League_Golden_Boot"
PUBLISHED_SOURCES = {topic: VARIETY[topic][1] for topic in
                     ("fa-cup-finalists", "champions-finalists", "premier-relegation")}
PUBLISHED_SOURCES["scottish-cup-finalists"] = "https://www.rsssf.org/tabless/scotcuphist.html"
WINNER_SOURCES = {
    "premier": "https://www.rsssf.org/tablese/engchamp.html",
    "fa-cup": "https://www.rsssf.org/tablese/engcuphist.html",
    "champions": "https://www.rsssf.org/tablese/ec1.html",
    "scottish-cup": "https://www.rsssf.org/tabless/scotcuphist.html",
    "europa": "https://www.rsssf.org/tablese/ec3b.html",
}
SOURCE_NAMES = {"Internazionale": "Inter Milan", "Bayern München": "Bayern Munich",
                "USA": "United States", "Korea Republic": "South Korea", "Turkey": "Türkiye",
                "Heart Of Midlothian": "Heart of Midlothian", "St. Johnstone": "St Johnstone",
                "St. Mirren": "St Mirren", "Inverness Caled.Thistle": "Inverness Caledonian Thistle"}


def plain(html):
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def season_rows(topic, page):
    """Return all names per season, including winners sharing an award."""
    rows = defaultdict(list)
    if topic == "premier-boot":
        year = None
        remaining = 0
        for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>", page, re.I | re.S):
            cells = [plain(cell) for cell in re.findall(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", row, re.I | re.S)]
            if cells and re.fullmatch(r"\d{4}/\d{2}", cells[0]):
                if remaining:
                    raise ValueError("Incomplete shared Golden Boot record.")
                year = int(cells.pop(0)[:4]) + 1
                span = re.search(r'rowspan="(\d+)"', row)
                remaining = int(span[1]) if span else 1
            if remaining:
                if len(cells) != 3 or not cells[2].rstrip("*").isdigit():
                    raise ValueError("Incomplete Golden Boot row.")
                rows[year].append(cells[0])
                remaining -= 1
        if remaining:
            raise ValueError("Incomplete shared Golden Boot record.")
    elif topic == "premier-relegation":
        for line in re.split(r"<br\s*/?>|</?p\b[^>]*>", page, flags=re.I):
            match = re.fullmatch(r"(\d{4})-(\d{2}): (.+)", plain(line))
            if match and int(match[2]) == (int(match[1]) + 1) % 100:
                rows[int(match[1]) + 1].extend(name.strip() for name in match[3].split(","))
    else:
        for line in page.splitlines():
            match = re.match(r"^(\d{4}) (.+?) \d+[+*]? (.+?) \d+[+*]?(?: |$)", plain(line))
            if match:
                rows[int(match[1])].extend(match.groups()[1:])
    return rows


def backup_boot_rows(page):
    rows = defaultdict(list)
    year = None
    remaining = 0
    tables = re.findall(r"<table\b[^>]*>.*?</table>", page, re.I | re.S)
    table = next((table for table in tables if "Premier League Golden Boot winners" in plain(table)[:100]), "")
    if not table:
        raise ValueError("Missing Golden Boot winners table.")
    for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>", table, re.I | re.S):
        season = re.search(r"<td\b([^>]*)>\s*<a\b[^>]*>\s*(\d{4})[–-](\d{2})\s*</a>", row, re.I)
        if season:
            if remaining:
                raise ValueError("Incomplete shared Golden Boot record.")
            year = int(season[2]) + 1
            if int(season[3]) != year % 100:
                raise ValueError("Invalid Golden Boot season.")
            span = re.search(r'rowspan="(\d+)"', season[1], re.I)
            remaining = int(span[1]) if span else 1
        if remaining:
            name = re.search(r'<th\b[^>]*scope="row"[^>]*>.*?<span class="fn">(.*?)</span>',
                             row, re.I | re.S)
            if not name:
                raise ValueError("Missing Golden Boot winner.")
            rows[year].append(plain(name[1]))
            remaining -= 1
    if remaining:
        raise ValueError("Incomplete shared Golden Boot record.")
    return rows


def tournament_teams(page, year, stage):
    if stage == "world-cup":
        section = re.search(r"round of sixteen\s+\(" + str(year) + r"-.*?</h[1-6]>(.*?)(?=<h[1-6]\b|$)",
                            page, re.S | re.I)
        if not section:
            raise ValueError("Missing World Cup round of 16.")
        teams = re.findall(r'c-MatchTable-team--(?:home|away)"[^>]*data-team-kind="national"[^>]*>(.*?)</div>',
                           section[1], re.S)
        return [plain(team) for team in teams]
    if f"UEFA EURO {year}" not in plain(page[:10000]):
        raise ValueError("Wrong UEFA tournament edition.")
    headings = list(re.finditer(
        r"<(?:b|strong|h[1-6])\b[^>]*>(?:EURO \d{4} )?(final|semi-finals?|quarter-finals?|round of 16|group stage)\b",
        page, re.I))
    section = next((page[heading.end():following.start()] for heading, following in zip(headings, headings[1:])
                    if heading[1].lower().rstrip("s") == stage.rstrip("s")), None)
    if not section:
        raise ValueError("Missing UEFA tournament stage.")
    matches = []
    for href, label in re.findall(r'<a\b[^>]*href="([^"]*/match[/=][^"]*)"[^>]*>(.*?)</a>', section, re.I | re.S):
        name = plain(label).split(" (")[0]
        if matches and matches[-1][0] == href:
            matches[-1][1] += " " + name
        else:
            matches.append([href, name])
    teams = []
    for _, label in matches:
        pair = re.split(r"\s+\d+-\d+\s+", label)
        if len(pair) != 2:
            raise ValueError("Incomplete UEFA match result.")
        teams.extend(pair)
    return teams


def winner_rows(topic, page, *, start=1993, end=2100):
    """Read winner names from a bounded published table; reject duplicate seasons."""
    if topic not in WINNER_SOURCES:
        raise ValueError("Unknown winner record.")
    if topic in {"premier", "champions", "europa"}:
        heading = r"FA Premier League Champions 1993-now" if topic == "premier" else r"Palmares"
        section = re.search(heading + r".*?<pre\b[^>]*>(.*?)</pre>", page, re.I | re.S)
        if not section:
            raise ValueError("Missing published winners table.")
        lines = section.group(1).splitlines()
    else:
        lines = page.splitlines()
    rows = {}
    for raw in lines:
        text = plain(raw)
        if topic == "premier":
            match = re.fullmatch(r"(\d{4})\s+[-*]?\s*(.+?)\s*", text)
            if not match:
                continue
            year, name = int(match[1]), match[2].strip()
        elif topic in {"champions", "europa"}:
            match = re.fullmatch(r"(\d{4})/(\d{2})\s+(.+?)\s*", text)
            if not match:
                continue
            year = int(match[1]) + 1
            if int(match[2]) != year % 100:
                raise ValueError("Invalid published winner season.")
            name = match[3].strip()
        else:
            match = re.fullmatch(r"(\d{4})\s+(.+?)\s+(\d+)[+*]?\s+(.+?)\s+(\d+)[+*]?(.*)", text)
            if not match:
                continue
            year, name, first, second, detail = int(match[1]), match[2].strip(), int(match[3]), int(match[5]), match[6]
            if not start <= year <= end:
                continue
            if first < second or (first == second and not re.search(r"\bpen(?:alties)?\b", detail, re.I)):
                raise ValueError("Published final result does not establish the first team as winner.")
        if not start <= year <= end:
            continue
        if year in rows or not name:
            raise ValueError("Repeated or missing published winner.")
        rows[year] = SOURCE_NAMES.get(name, name)
    if not rows:
        raise ValueError("No published winner rows found.")
    return rows


def winner_reference(item):
    """Recover the original achievement and season boundaries from the record ID."""
    match = re.fullmatch(r"ai-pool-(fa-cup|premier|champions|scottish-cup|europa)-([0-3])(?:-(\d{4})-(\d{4}))?", item.get("id", ""))
    if not match or item.get("topic") != match[1] or item.get("recordLevel", item.get("level")) != int(match[2]):
        raise ValueError("Winner question identity does not match its scope.")
    topic, level = match[1], int(match[2])
    if match[3]:
        start, end = int(match[3]), int(match[4])
        expected, _ = scoped_results_question(level, topic, start, end)
    else:
        index = [entry[0] for entry in COMPETITIONS].index(topic)
        expected, _ = results_question(level, index)
        seasons = re.findall(r"(\d{4})[–-]\d{2}", expected["prompt"])
        if not seasons:
            raise ValueError("Winner question has no bounded seasons.")
        start, end = int(seasons[0]) + 1, int(seasons[-1]) + 1
    return expected, start, end


def verify_winners(item, pages):
    """Compare every season, including repeat winners, with the published archive."""
    expected, start, end = winner_reference(item)
    topic = item["topic"]
    from tools.draft_daily_challenge import validate_football_scope, validate_prompt
    validate_football_scope(validate_prompt(item.get("prompt"), expected["prompt"]), topic, expected["prompt"])
    if (item.get("source") != expected["source"] or item.get("answers") != expected["answers"]
            or sorted(re.findall(r"\d+", item.get("prompt", ""))) != sorted(re.findall(r"\d+", expected["prompt"]))):
        raise ValueError("Winner question source, answers or dates differ from the reviewed record.")
    source = WINNER_SOURCES[topic]
    rows = winner_rows(topic, cached_page(source, pages), start=start, end=end)
    index = [entry[0] for entry in COMPETITIONS].index(topic)
    checked = {}
    for year in range(start, end + 1):
        expected_name = EARLY_PREMIER.get(year) if topic == "premier" and year < 2011 else (WINNERS.get(year) or (None,) * len(COMPETITIONS))[index]
        actual = rows.get(year)
        if not expected_name or not actual or normalize(actual) != normalize(expected_name):
            raise ValueError(f"Published winner for {year} is missing or differs from the reviewed record.")
        checked[year] = [actual]
    return {"passed": True, "source": source, "checkedAnswers": len(expected["answers"]), "records": checked}


def verify_first_world_cup_winners(item, pages):
    match = re.fullmatch(r"ai-pool-world-cup-first-winners-([0-3])-(\d+)", item["id"])
    if not match or int(match[1]) != item["level"]:
        raise ValueError("Invalid first-winners record.")
    expected, _ = first_world_cup_winners(int(match[2]), item["level"])
    if any(item.get(key) != expected[key] for key in ("source", "answers", "prompt", "topic")):
        raise ValueError("The first-winners question changed its source, scope or answers.")
    source = "https://www.rsssf.org/tablesw/worldcup.html"
    page = cached_page(source, pages)
    section = re.search(r"Palmares.*?<pre\b[^>]*>(.*?)</pre>", page, re.I | re.S)
    if not section:
        raise ValueError("Missing World Cup winners table.")
    rows = {}
    for line in section[1].splitlines():
        row = re.fullmatch(r"(\d{4})\s+(.+)", plain(line))
        if not row:
            continue
        year = int(row[1])
        if year in rows:
            raise ValueError("Repeated World Cup edition.")
        rows[year] = row[2]
    checked = {}
    countries = set()
    for year, winner in WORLD_CUP_WINNERS.items():
        if rows.get(year) != winner:
            raise ValueError(f"World Cup winner for {year} is missing or different.")
        checked[year] = [winner]
        countries.add("Germany" if winner == "West Germany" else winner)
        if len(countries) == int(match[2]):
            break
    return {"passed": True, "source": source, "checkedAnswers": len(countries), "records": checked}


def reference(item):
    """Resolve only known records. Never fetch a URL supplied by a model or queue."""
    topic = item["topic"]
    level = item.get("recordLevel", item["level"])
    prefix = f"ai-pool-{topic}-{level}"
    suffix = item["id"].removeprefix(prefix)
    if topic in ("world-cup-round16", "euro-round16") and re.fullmatch(r"-\d{4}", suffix):
        year = int(suffix[1:])
        expected, _ = knockout_last16_question(topic, year)
        return expected, year, year
    if topic not in VARIETY:
        raise ValueError("No independent results reader for this competition.")
    if not suffix:
        expected, _ = variety_question(level, topic)
        start, end = VARIETY[topic][2][level]
    elif re.fullmatch(r"-\d{4}-\d{4}", suffix):
        start, end = map(int, suffix[1:].split("-"))
        expected, _ = scoped_results_question(level, topic, start, end)
    else:
        raise ValueError("Unrecognised football question scope.")
    return expected, start, end


def published_page(url):
    body, charset = fetch_public_bytes(url, timeout=15, max_bytes=1_500_000,
                                       headers={"User-Agent": USER_AGENT},
                                       allowed_hosts=[urlsplit(url).hostname])
    return body.decode("windows-1252" if urlsplit(url).hostname == "www.rsssf.org" else charset, errors="replace")


def cached_page(url, pages):
    """Fetch each source once per pass, including temporary failures."""
    if url not in pages:
        try:
            pages[url] = published_page(url)
        except OSError as error:
            pages[url] = error
    if isinstance(pages[url], OSError):
        raise pages[url]
    return pages[url]


def published_results_question(topic, level, start, end, page, *, rows=None):
    """Build a complete bounded list from published season results."""
    if rows is None:
        rows = season_rows(topic, page)
    earliest = 2011 if topic == "scottish-cup-finalists" else 1993
    if topic not in PUBLISHED_SOURCES or start > end or start < earliest or end > 2100:
        raise ValueError("Invalid competition results scope.")
    records = {}
    for year in range(start, end + 1):
        names = rows.get(year, [])
        expected = 3 if topic == "premier-relegation" else 2
        if len(names) != expected or len(set(names)) != expected:
            raise ValueError(f"Incomplete competition results for {year}.")
        for name in names:
            name = SOURCE_NAMES.get(name, name)
            records.setdefault(name, []).append(f"{year - 1}–{year % 100:02}")
    scope = (f"in {start-1}–{start%100:02}" if start == end else
             f"from {start-1}–{start%100:02} to {end-1}–{end%100:02} inclusive")
    descriptions = {
        "fa-cup-finalists": "clubs that reached the men's FA Cup final",
        "champions-finalists": "clubs that reached the men's UEFA Champions League final",
        "premier-relegation": "clubs relegated from the English Premier League",
        "scottish-cup-finalists": "clubs that reached the men's Scottish Cup final",
    }
    item, evidence = build_list(level, topic,
                                descriptions[topic], scope,
                                PUBLISHED_SOURCES[topic], records,
                                key=f"pool-live-{topic}-{level}-{start}-{end}")
    for answer in item["answers"]:
        name = answer["name"]
        answer["aliases"] = [alias for alias in answer["aliases"]
                             if alias not in {f"{name} FC", f"{name} Football Club"}]
    return item, evidence


def published_finalists_question(topic, level, start, end, page, *, rows=None):
    return published_results_question(topic, level, start, end, page, rows=rows)


def published_fa_cup_question(level, start, end, page, *, rows=None):
    return published_finalists_question("fa-cup-finalists", level, start, end, page, rows=rows)


def compare_names(names, expected, scope):
    actual = [normalize(SOURCE_NAMES.get(name, name)) for name in names]
    wanted = {normalize(name): name for name in expected}
    if not actual or len(actual) != len(set(actual)):
        raise ValueError(f"Missing or repeated results for {scope}.")
    if set(actual) != set(wanted):
        missing = [name for key, name in wanted.items() if key not in actual]
        extra = [name for name, key in zip(names, actual) if key not in wanted]
        raise ValueError(f"{scope} differs from the published results. Missing {missing}, unexpected {extra}.")


def verify_football(item, pages):
    if item.get("id", "").startswith("ai-scottish-"):
        from tools.scottish_records import reconstruct
        return reconstruct(item, pages)
    if item.get("id", "").startswith("ai-player-"):
        from tools.player_archive import reconstruct
        return reconstruct(item, pages)
    if item.get("id", "").startswith("ai-archive-"):
        from tools.football_archive import reconstruct
        return reconstruct(item, pages)
    from tools import football_achievements
    if item.get("topic") in football_achievements.RECORDS:
        return football_achievements.verify_question(item, pages)
    if item.get("topic") == "world-cup-first-winners":
        return verify_first_world_cup_winners(item, pages)
    if item.get("topic") in WINNER_SOURCES:
        return verify_winners(item, pages)
    if item.get("id", "").startswith("ai-list-"):
        from tools.review_list_evidence import validate_metadata, verify_question
        source, corroboration = validate_metadata(item)
        return verify_question(item, cached_page(source, pages), cached_page(corroboration, pages))
    if item.get("topic") == "champions-repeat-final-scorers":
        from tools.champions_final_scorers_pool import SOURCE, verify_question
        return verify_question(item, cached_page(SOURCE, pages))
    if item.get("topic") == "world-cup-young-scorers":
        from tools.young_world_cup_pool import SOURCE, verify_question
        return verify_question(item, cached_page(SOURCE, pages))
    if item.get("id", "").startswith("ai-discovery-"):
        source_id = item.get("sourceId")
        source = resolve_source(source_id, item.get("source"))
        return validate_discovery_question(item, cached_page(source, pages))
    if item.get("format") == "single":
        key = item["id"].removeprefix("ai-pool-single-")
        if key not in SINGLE_RECORDS or item["id"] != "ai-pool-single-" + key:
            raise ValueError("Unknown single-player record.")
        expected, _, _ = single_reference(key, item["level"])
        if (item["source"] != expected["source"] or item["answers"] != expected["answers"]
                or item["topic"] != expected["topic"]):
            raise ValueError("Single-player record differs from its reviewed source.")
        page = cached_page(expected["source"], pages)
        from tools.review_list_evidence import VisibleText
        parser = VisibleText()
        parser.feed(page)
        text = " ".join(" ".join(parser.parts).split())
        anchors = SINGLE_RECORDS[key]["sourceAnchors"]
        for match in re.finditer(re.escape(anchors[1]), text, re.I):
            passage = text[max(0, match.start() - 900):match.end() + 500]
            if all(normalize(anchor) in normalize(passage) for anchor in anchors):
                return {"passed": True, "source": expected["source"], "checkedAnswers": 1,
                        "passage": passage}
        raise ValueError("The published source does not confirm the complete uniqueness claim.")
    live = re.fullmatch(r"ai-pool-live-(fa-cup-finalists|champions-finalists|premier-relegation|scottish-cup-finalists)-([0-3])-(\d{4})-(\d{4})", item["id"])
    if live:
        topic, level, start, end = live[1], int(live[2]), int(live[3]), int(live[4])
        if item["topic"] != topic or item.get("recordLevel", item["level"]) != level:
            raise ValueError("Question identity does not match its scope.")
        source = PUBLISHED_SOURCES[topic]
        page = cached_page(source, pages)
        rows = season_rows(topic, page)
        expected, _ = published_results_question(topic, level, start, end, page, rows=rows)
        if item["source"] != source or item["answers"] != expected["answers"]:
            raise ValueError("Answer list differs from the published competition results.")
        if sorted(re.findall(r"\d+", item["prompt"])) != sorted(re.findall(r"\d+", expected["prompt"])):
            raise ValueError("Question dates differ from the published results.")
        return {"passed": True, "source": source, "checkedAnswers": len(expected["answers"]),
                "records": {year: rows[year] for year in range(start, end + 1)}}
    expected, start, end = reference(item)
    topic = item["topic"]
    if item["id"] != "ai-" + expected["id"] or item["source"] != expected["source"]:
        raise ValueError("Question identity or source differs from the record.")
    if sorted(re.findall(r"\d+", item["prompt"])) != sorted(re.findall(r"\d+", expected["prompt"])):
        raise ValueError("Question dates differ from the result scope.")
    source = WORLD_CUP_2022 if topic == "world-cup-round16" and start == 2022 else expected["source"]
    try:
        page = cached_page(source, pages)
    except OSError:
        if topic != "premier-boot":
            raise
        source = BOOT_BACKUP
        page = cached_page(source, pages)
    if topic in ("world-cup-round16", "euro-round16", "euro-quarterfinals"):
        stage = "world-cup" if topic == "world-cup-round16" else ("round of 16", "quarter-finals", "semi-finals", "final")[expected["level"]]
        names = tournament_teams(page, start, stage)
        rows = {start: names}
    else:
        published = backup_boot_rows(page) if source == BOOT_BACKUP else season_rows(topic, page)
        rows = {year: published.get(year, []) for year in range(start, end + 1)}
        for year, names in rows.items():
            compare_names(names, VARIETY[topic][3][year].split("|"), str(year))
    if len(rows) == 1 and len(set(rows[start])) != len(rows[start]):
        raise ValueError("Repeated team or player in the same round.")
    names = list(dict.fromkeys(name for row in rows.values() for name in row))
    compare_names(names, [answer["name"] for answer in expected["answers"]], "Reference list")
    compare_names(names, [answer["name"] for answer in item["answers"]], "Answer pool")
    if item["answers"] != expected["answers"]:
        raise ValueError("Answer names or aliases differ from the configured list.")
    return {"passed": True, "source": source, "records": rows, "checkedAnswers": len(names)}
