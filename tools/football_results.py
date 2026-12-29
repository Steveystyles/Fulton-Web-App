"""Reviewed men's football records, indexed by end year or tournament edition."""
import re

from daily_challenge import POOL_RANGES
from daily_challenge_bank import FIFA, SFA, answers, clubs, question


# Each row follows the same competition order. Never infer missing seasons.
COMPETITIONS = (
    ("fa-cup", "FA Cup", "https://www.rsssf.org/tablese/engcuphist.html"),
    ("premier", "English Premier League", "https://www.premierleague.com/en/news/58905/premier-league-explained"),
    ("champions", "UEFA Champions League", "https://www.rsssf.org/tablese/ec1.html"),
    ("scottish-cup", "Scottish Cup", SFA),
    ("europa", "UEFA Europa League", "https://editorial.uefa.com/resources/02a9-2182f80a7e42-8214b9863767-1000/uefa_europa_league_2025_26_season_review.pdf#page=31"),
)
WINNERS = {
    2011: ("Manchester City", "Manchester United", "Barcelona", "Celtic", "Porto"),
    2012: ("Chelsea", "Manchester City", "Chelsea", "Heart of Midlothian", "Atlético Madrid"),
    2013: ("Wigan Athletic", "Manchester United", "Bayern Munich", "Celtic", "Chelsea"),
    2014: ("Arsenal", "Manchester City", "Real Madrid", "St Johnstone", "Sevilla"),
    2015: ("Arsenal", "Chelsea", "Barcelona", "Inverness Caledonian Thistle", "Sevilla"),
    2016: ("Manchester United", "Leicester City", "Real Madrid", "Hibernian", "Sevilla"),
    2017: ("Arsenal", "Chelsea", "Real Madrid", "Celtic", "Manchester United"),
    2018: ("Chelsea", "Manchester City", "Real Madrid", "Celtic", "Atlético Madrid"),
    2019: ("Manchester City", "Manchester City", "Liverpool", "Celtic", "Chelsea"),
    2020: ("Arsenal", "Liverpool", "Bayern Munich", "Celtic", "Sevilla"),
    2021: ("Leicester City", "Manchester City", "Chelsea", "St Johnstone", "Villarreal"),
    2022: ("Liverpool", "Manchester City", "Real Madrid", "Rangers", "Eintracht Frankfurt"),
    2023: ("Manchester City", "Manchester City", "Manchester City", "Celtic", "Sevilla"),
    2024: ("Manchester United", "Manchester City", "Real Madrid", "Celtic", "Atalanta"),
    2025: ("Crystal Palace", "Liverpool", "Paris Saint-Germain", "Aberdeen", "Tottenham Hotspur"),
}
EARLY_PREMIER = dict(enumerate((
    "Manchester United", "Manchester United", "Blackburn Rovers", "Manchester United",
    "Manchester United", "Arsenal", "Manchester United", "Manchester United",
    "Manchester United", "Arsenal", "Manchester United", "Arsenal", "Chelsea", "Chelsea",
    "Manchester United", "Manchester United", "Manchester United", "Chelsea",
), 1993))

ALIASES = {
    "Paris Saint-Germain": ["PSG", "Paris SG"],
    "Atlético Madrid": ["Atlético de Madrid", "Atleti"],
    "Eintracht Frankfurt": ["Frankfurt"],
    "Hibernian": ["Hibs"],
    "Crystal Palace": ["Palace"],
}


VARIETY = {
    "premier-relegation": ("clubs relegated from the English Premier League",
        "https://www.nbcsports.com/soccer/news/premier-league-relegation-history-relegated-teams-by-season-length-of-absence", ((2019, 2025), (2022, 2025), (2017, 2018), (2016, 2016)), {
            2016: "Newcastle United|Norwich City|Aston Villa",
            2017: "Sunderland|Middlesbrough|Hull City",
            2018: "Swansea City|Stoke City|West Bromwich Albion",
            2019: "Cardiff City|Fulham|Huddersfield Town",
            2020: "Bournemouth|Watford|Norwich City",
            2021: "Fulham|West Bromwich Albion|Sheffield United",
            2022: "Burnley|Watford|Norwich City",
            2023: "Leicester City|Leeds United|Southampton",
            2024: "Luton Town|Burnley|Sheffield United",
            2025: "Southampton|Leicester City|Ipswich Town",
        }),
    "premier-boot": ("players who won or shared the English Premier League Golden Boot",
        "https://www.premierleague.com/en/news/1206108/premier-league-golden-boot-award-winners-and-top-scorers", ((2008, 2024), (2015, 2024), (2012, 2017), (2011, 2011)), {
            2008: "Cristiano Ronaldo", 2009: "Nicolas Anelka", 2010: "Didier Drogba",
            2011: "Carlos Tevez|Dimitar Berbatov",
            2012: "Robin van Persie", 2013: "Robin van Persie", 2014: "Luis Suárez",
            2015: "Sergio Agüero", 2016: "Harry Kane", 2017: "Harry Kane",
            2018: "Mohamed Salah", 2019: "Pierre-Emerick Aubameyang|Sadio Mané|Mohamed Salah",
            2020: "Jamie Vardy", 2021: "Harry Kane", 2022: "Mohamed Salah|Son Heung-min",
            2023: "Erling Haaland", 2024: "Erling Haaland",
        }),
    "champions-finalists": ("clubs that reached the men's UEFA Champions League final",
        "https://www.rsssf.org/ec/ec1stats.html", ((2014, 2025), (2019, 2025), (2015, 2018), (2016, 2017)), {
            2014: "Real Madrid|Atlético Madrid",
            2015: "Barcelona|Juventus", 2016: "Real Madrid|Atlético Madrid",
            2017: "Real Madrid|Juventus", 2018: "Real Madrid|Liverpool",
            2019: "Liverpool|Tottenham Hotspur", 2020: "Bayern Munich|Paris Saint-Germain",
            2021: "Chelsea|Manchester City", 2022: "Real Madrid|Liverpool",
            2023: "Manchester City|Inter Milan", 2024: "Real Madrid|Borussia Dortmund",
            2025: "Paris Saint-Germain|Inter Milan",
        }),
    "fa-cup-finalists": ("clubs that reached the men's FA Cup final",
        "https://www.rsssf.org/tablese/engcuphist.html", ((2011, 2025), (2019, 2025), (2015, 2018), (2013, 2013)), {
            2011: "Manchester City|Stoke City", 2012: "Chelsea|Liverpool",
            2013: "Wigan Athletic|Manchester City", 2014: "Arsenal|Hull City", 2015: "Arsenal|Aston Villa",
            2016: "Manchester United|Crystal Palace", 2017: "Arsenal|Chelsea",
            2018: "Chelsea|Manchester United", 2019: "Manchester City|Watford",
            2020: "Arsenal|Chelsea", 2021: "Leicester City|Chelsea", 2022: "Liverpool|Chelsea",
            2023: "Manchester City|Manchester United", 2024: "Manchester United|Manchester City",
            2025: "Crystal Palace|Manchester City",
        }),
    "euro-quarterfinals": ("countries that played in the men's quarter-finals",
        ("https://www.uefa.com/uefaeuro/history/news/0275-151eb1c333ea-d30deec67b13-1000--uefa-euro-2024-results-when-and-where-were-the-matches/",
         "https://www.uefa.com/uefaeuro/history/news/0254-0d41684d1216-06773df7faed-1000--euro-2020-all-the-fixtures/"), ((2020, 2020), (2024, 2024), (2020, 2020), (2020, 2020)), {
            2024: "Spain|Germany|Portugal|France|England|Switzerland|Netherlands|Türkiye",
            2020: "Switzerland|Spain|Belgium|Italy|Czech Republic|Denmark|Ukraine|England",
        }),
}
TOPICS = [topic for topic, _, _ in COMPETITIONS] + list(VARIETY)
INPUT_NAMES = {
    "Newcastle United": "Newcastle|Newcastle Utd", "Hull City": "Hull", "Swansea City": "Swansea",
    "Stoke City": "Stoke",
    "Leeds United": "Leeds|Leeds Utd", "Ipswich Town": "Ipswich", "Luton Town": "Luton",
    "Norwich City": "Norwich", "Sheffield United": "Sheffield Utd|Sheff Utd|Sheff United",
    "West Bromwich Albion": "West Brom|WBA", "Bournemouth": "AFC Bournemouth",
    "Cardiff City": "Cardiff", "Huddersfield Town": "Huddersfield",
    "Türkiye": "Turkey", "Netherlands": "Holland|The Netherlands",
    "Czech Republic": "Czechia", "United States": "USA|US",
    "South Korea": "Korea Republic",
    "Wolverhampton Wanderers": "Wolves|Wolverhampton",
    "West Ham United": "West Ham",
}

# Curated surname forms; names with known ambiguity are intentionally omitted.
# Matching also checks the complete Golden Boot record, not just today's pool.
PLAYER_SURNAMES = {
    "Nicolas Anelka": "Anelka", "Didier Drogba": "Drogba", "Carlos Tevez": "Tevez",
    "Dimitar Berbatov": "Berbatov", "Robin van Persie": "Van Persie",
    "Sergio Agüero": "Aguero", "Harry Kane": "Kane", "Mohamed Salah": "Salah",
    "Sadio Mané": "Mane", "Pierre-Emerick Aubameyang": "Aubameyang", "Jamie Vardy": "Vardy",
}
PLAYER_FULL_NAME_VARIANTS = {"Son Heung-min": ["Heung Min Son"]}


def player_aliases(name):
    """Accept curated surnames only when unique among the recorded winners."""
    from daily_challenge import normalize

    aliases = list(PLAYER_FULL_NAME_VARIANTS.get(name, ()))
    surname = PLAYER_SURNAMES.get(name)
    if surname:
        surname_key = normalize(surname)
        winners = {winner for row in VARIETY["premier-boot"][3].values() for winner in row.split("|")}
        matches = {winner for winner in winners if normalize(winner).endswith(surname_key)}
        if matches == {name}:
            aliases.append(surname)
    return aliases

# Complete last-16 fields transcribed from the governing bodies' result lists.
KNOCKOUT_LAST_16 = (
    ("world-cup-round16", 2006,
     "https://datencenter.dfb.de/en/competitions/fifa-world-cup/seasons/2006-in-germany",
     "Germany|Sweden|Argentina|Mexico|England|Ecuador|Portugal|Netherlands|Italy|Australia|Switzerland|Ukraine|Brazil|Ghana|Spain|France"),
    ("world-cup-round16", 2010,
     "https://datencenter.dfb.de/en/competitions/fifa-world-cup/seasons/2010-in-south-africa?datacenter_name=data-center",
     "Uruguay|South Korea|United States|Ghana|Germany|England|Argentina|Mexico|Netherlands|Slovakia|Brazil|Chile|Paraguay|Japan|Spain|Portugal"),
    ("world-cup-round16", 2014,
     "https://datencenter.dfb.de/en/competitions/fifa-world-cup/seasons/2014-in-brasil/matchday/round-of-sixteen",
     "Brazil|Chile|Colombia|Uruguay|Netherlands|Mexico|Costa Rica|Greece|France|Nigeria|Germany|Algeria|Argentina|Switzerland|Belgium|United States"),
    ("world-cup-round16", 2018,
     "https://datencenter.dfb.de/en/competitions/fifa-world-cup/seasons/2018-in-russia?datacenter_name=data-center",
     "France|Argentina|Uruguay|Portugal|Spain|Russia|Croatia|Denmark|Brazil|Mexico|Belgium|Japan|Sweden|Switzerland|Colombia|England"),
    ("euro-round16", 2016,
     "https://www.uefa.com/uefaeuro/history/news/0253-0d804d9ffe1a-7cb08295efda-1000%E2%80%93uefa-euro-2016-final-tournament-schedule/",
     "Switzerland|Poland|Wales|Northern Ireland|Croatia|Portugal|France|Republic of Ireland|Germany|Slovakia|Hungary|Belgium|Italy|Spain|England|Iceland"),
    ("euro-round16", 2024,
     "https://www.uefa.com/uefaeuro/history/news/0275-151eb1c333ea-d30deec67b13-1000--uefa-euro-2024-results-when-and-where-were-the-matches/",
     "Switzerland|Italy|Germany|Denmark|England|Slovakia|Spain|Georgia|France|Belgium|Portugal|Slovenia|Romania|Netherlands|Austria|Türkiye"),
    ("world-cup-round16", 2022,
     "https://www.fifa.com/en/articles/knockout-phase-possible-opponents-road-to-the-final-fifa-world-cup-qatar-2022",
     "Netherlands|United States|Argentina|Australia|England|Senegal|France|Poland|Japan|Croatia|Brazil|South Korea|Morocco|Spain|Portugal|Switzerland"),
)


def knockout_last16_question(topic, year):
    row = next(((source, names) for key, edition, source, names in KNOCKOUT_LAST_16
                if key == topic and edition == year), None)
    if row is None:
        raise ValueError("No reviewed knockout record for this edition.")
    source, names = row
    names = names.split("|")
    if len(names) != 16 or len(set(names)) != 16:
        raise ValueError("Knockout record must contain sixteen distinct teams.")
    title = "UEFA EURO" if topic == "euro-round16" else "FIFA World Cup"
    records = {name: [str(year)] for name in names}
    return build_list(0, topic, f"countries that played in the men's {title} round of 16",
                      f"in {year}", source, records, True,
                      key=f"pool-{topic}-0-{year}")


def variety_question(level, topic):
    description, url, windows, rows = VARIETY[topic]
    start, end = windows[level]
    tournament = topic == "euro-quarterfinals"
    players = topic == "premier-boot"
    if tournament:
        url = url[0 if start == 2024 else 1]
        stage = ("round of 16", "quarter-finals", "semi-finals", "final")[level]
        description = f"countries that played in the men's {stage}"
        if level != 1:
            participants = {
                0: rows[2020] + "|Wales|Austria|Netherlands|Portugal|Croatia|France|Germany|Sweden",
                2: "Italy|Spain|England|Denmark",
                3: "Italy|England",
            }
            rows = {2020: participants[level]}
    records = {}
    for year in range(start, end + 1):
        names = rows.get(year, "").split("|")
        expected = (16, 8, 4, 2)[level] if tournament else 3 if topic == "premier-relegation" else 2
        if players:
            expected = {2011: 2, 2019: 3, 2022: 2}.get(year, 1)
        if len(set(names)) != expected or len(names) != expected or not all(names):
            raise ValueError(f"Incomplete or repeated results for {topic} in {year}.")
        label = str(year) if tournament else f"{year-1}–{year%100:02}"
        for name in names:
            records.setdefault(name, []).append(label)
    scope = f"between {start-1}–{start%100:02} and {end-1}–{end%100:02} inclusive"
    if start == end:
        scope = f"in {start-1}–{start%100:02}"
    if tournament:
        scope = f"at UEFA EURO {start}" + (" (played in 2021)" if start == 2020 else "")
    return build_list(level, topic, description, scope, url, records, players or tournament)


WORLD_CUP_WINNERS = {
    1930: "Uruguay", 1934: "Italy", 1938: "Italy", 1950: "Uruguay", 1954: "West Germany",
    1958: "Brazil", 1962: "Brazil", 1966: "England", 1970: "Brazil", 1974: "West Germany",
    1978: "Argentina", 1982: "Italy", 1986: "Argentina", 1990: "West Germany", 1994: "Brazil",
    1998: "France", 2002: "Brazil", 2006: "Italy", 2010: "Spain", 2014: "Germany",
    2018: "France", 2022: "Argentina",
}


def first_world_cup_winners(count, level=0):
    """Count first titles by country, including West Germany under Germany."""
    records = {}
    for year, winner in WORLD_CUP_WINNERS.items():
        country = "Germany" if winner == "West Germany" else winner
        records.setdefault(country, []).append(str(year))
        if len(records) == count:
            break
    if not 2 <= count <= len(records):
        raise ValueError("The requested first winners are outside the reviewed editions.")
    description = f"first {count} countries to win the men's World Cup"
    item, evidence = build_list(level, "world-cup-first-winners", description, "", FIFA, records, True,
                                key=f"pool-world-cup-first-winners-{level}-{count}")
    item["prompt"] = f"Name the {description}."
    for answer in item["answers"]:
        if answer["name"] == "Germany":
            answer["aliases"].append("West Germany")
    return item, evidence


def single_final_pair(item):
    """A single final is a head-to-head fixture, even when phrased as a list."""
    if item.get("category") != "football" or len(item.get("answers", ())) != 2:
        return False
    prompt = item.get("prompt", "").casefold()
    if not re.search(r"\b(?:clubs|teams|countries|nations|finalists)\b", prompt):
        return False
    if re.search(r"\b(?:semi|quarter)[ -]finals?\b", prompt):
        return False
    if not re.search(r"\b(?:finals?|finalists)\b", prompt):
        return False
    if "finals" in prompt and re.search(r"\b(?:multiple|two|three|four|five|several|different|successive|consecutive)\b", prompt):
        return False
    if item.get("topic") == "euro-quarterfinals":
        return True
    # A season such as 2023–24 is one fixture. A range such as
    # 2022–23 to 2024–25 may cover several finals with repeat teams.
    if item.get("topic", "").endswith("-finalists"):
        years = re.findall(r"\b(?:19|20)\d{2}\b", prompt)
        return len(years) < 2 or len(set(years)) == 1
    return not re.search(r"\b(?:between|from|through|across)\b.*\b(?:and|to|through)\b", prompt)


def build_list(level, topic, description, scope, url, records, people_or_countries=False, *, key=None):
    low, high = POOL_RANGES[level]
    if not low <= len(records) <= high:
        raise ValueError(f"{topic} needs {low} to {high} distinct answers.")
    prompt = f"Name as many {description} as you can {scope}."
    accepted = answers(sorted(records)) if people_or_countries else clubs(sorted(records))
    evidence = []
    for answer in accepted:
        name = answer["name"]
        answer["aliases"].extend(ALIASES.get(name, []))
        if name in INPUT_NAMES:
            answer["aliases"].extend(INPUT_NAMES[name].split("|"))
        if topic == "premier-boot":
            answer["aliases"].extend(player_aliases(name))
        answer["aliases"] = list(dict.fromkeys(answer["aliases"]))
        record = f"{name} — {description} — " + ", ".join(records[name])
        evidence.append({"answer": name, "sources": [{"source_url": url, "title": description,
                         "snippet": "Summary of competition records", "excerpt": record}]})
    item = question(key or f"pool-{topic}-{level}", level, "football", topic, prompt, accepted, url)
    item.update(mode="pool", required=len(records))
    item["explanation"] = " · ".join(f"{name} ({', '.join(years)})" for name, years in sorted(records.items()))
    return item, evidence


def results_question(level, index):
    if level not in range(4) or index not in range(len(TOPICS)):
        raise ValueError("No reviewed list for this level or competition.")
    if TOPICS[index] in VARIETY:
        return variety_question(level, TOPICS[index])
    topic, title, url = COMPETITIONS[index]
    low, high = POOL_RANGES[level]
    records = {}
    first = 1993 if topic == "premier" else 2011
    for year in range(2025, first - 1, -1):
        row = WINNERS.get(year, ())
        if year < 2011:
            winner = EARLY_PREMIER.get(year)
        else:
            winner = row[index] if len(row) == len(COMPETITIONS) else None
        if not winner or not winner.strip():
            raise ValueError(f"Missing winner for {title} in {year}.")
        if winner not in records and len(records) == high:
            break
        records.setdefault(winner, []).insert(0, f"{year-1}–{year%100:02}")
        start = year
    return build_list(level, topic, f"clubs that won the men's {title}",
                      f"from {start-1}–{start%100:02} to 2024–25 inclusive", url, records)


def scoped_results_question(level, topic, start, end):
    """Build a complete, bounded list from recorded seasons (indexed by end year)."""
    if level not in range(4) or not isinstance(start, int) or not isinstance(end, int) or start > end:
        raise ValueError("Invalid football record scope.")
    if topic == "euro-quarterfinals":
        raise ValueError("Tournament stages need a separate reviewed record.")
    if topic in VARIETY:
        description, url, _, rows = VARIETY[topic]
        if start < min(rows) or end > max(rows):
            raise ValueError("Football scope extends beyond reviewed records.")
        expected = lambda year: ({2011: 2, 2019: 3, 2022: 2}.get(year, 1)
                                 if topic == "premier-boot" else 3 if topic == "premier-relegation" else 2)
        people = topic == "premier-boot"
        raw = {}
        for year in range(start, end + 1):
            names = rows.get(year, "").split("|")
            if len(names) != expected(year) or len(names) != len(set(names)) or not all(names):
                raise ValueError(f"Incomplete results for {topic} in {year}.")
            raw[year] = names
    else:
        found = next(((key, title, url) for key, title, url in COMPETITIONS if key == topic), None)
        if found is None:
            raise ValueError("Unknown football record topic.")
        _, title, url = found
        description = f"clubs that won the men's {title}"
        people = False
        first = 1993 if topic == "premier" else 2011
        if start < first or end > 2025:
            raise ValueError("Football scope extends beyond reviewed records.")
        index = [key for key, _, _ in COMPETITIONS].index(topic)
        raw = {}
        for year in range(start, end + 1):
            row = WINNERS.get(year, ())
            name = EARLY_PREMIER.get(year) if year < 2011 else row[index] if len(row) == len(COMPETITIONS) else None
            if not name:
                raise ValueError(f"Missing winner for {topic} in {year}.")
            raw[year] = [name]
    records = {}
    for year, names in raw.items():
        for name in names:
            records.setdefault(name, []).append(f"{year-1}–{year%100:02}")
    scope = (f"in {start-1}–{start%100:02}" if start == end else
             f"from {start-1}–{start%100:02} to {end-1}–{end%100:02} inclusive")
    item, evidence = build_list(level, topic, description, scope, url, records, people,
                                key=f"pool-{topic}-{level}-{start}-{end}")
    if not people:
        for answer in item["answers"]:
            name = answer["name"]
            answer["aliases"] = [alias for alias in answer["aliases"]
                                 if alias not in {f"{name} FC", f"{name} Football Club"}]
    return item, evidence
