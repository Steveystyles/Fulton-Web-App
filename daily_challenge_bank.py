"""Curated, fixed-scope facts for the Daily Challenge.

The years in each prompt are inclusive. Sources are shown after a player finishes.
"""

SFA = "https://www.scottishfa.co.uk/en/scottish-cup-winners"
FA = "https://www.thefa.com/competitions/thefacup/fa-cup-finals"
UEFA = "https://www.uefa.com/uefachampionsleague/history/"
UEFA_REPORT = "https://www.uefa.com/uefachampionsleague/news/0275-1541637ad1db-88aeeefefefd-1000--all-time-european-cup-honours-board/"
FIFA = "https://www.fifa.com/en/articles/world-cup-champions-1930-1978-uruguay-italy-germany-brazil-england-argentina"
FIFA_RECENT = "https://www.fifa.com/en/tournaments/mens/worldcup/articles/teams-most-wins-titles-trophies"
PL = "https://www.premierleague.com/en/premier-league-explained"
SCOTTISH_LEAGUE = "https://spfl.co.uk/league/premiership/archive"
NASA = "https://ssd.jpl.nasa.gov/planets/index.html"
RSC = "https://periodic-table.rsc.org/"
IOC = "https://stillmed.olympics.com/media/Document%20Library/OlympicOrg/IOC/What-We-Do/Promote-Olympism/Olympic-Values-Education-Programme/Toolkit/The-Fundamentals/English.pdf"

# A vertical bar separates accepted spellings of the same answer.
CLUBS = {
    "Manchester United": "Man United|Man Utd|Manchester Utd|Man U",
    "Manchester City": "Man City|Manchester C",
    "Blackburn Rovers": "Blackburn",
    "Leicester City": "Leicester|Leicester FC",
    "Liverpool": "Liverpool FC",
    "Arsenal": "Arsenal FC",
    "Chelsea": "Chelsea FC",
    "Celtic": "Celtic FC",
    "Rangers": "Rangers FC|Glasgow Rangers",
    "Heart of Midlothian": "Hearts|Heart of Midlothian FC",
    "Hibernian": "Hibs|Hibernian FC",
    "Dundee United": "Dundee Utd|Dundee U",
    "St Johnstone": "Saint Johnstone|St Johnstone FC",
    "Inverness Caledonian Thistle": "Inverness CT|Inverness Caley Thistle|ICT",
    "St Mirren": "Saint Mirren|St Mirren FC",
    "Aberdeen": "Aberdeen FC",
    "Motherwell": "Motherwell FC",
    "Kilmarnock": "Killie|Kilmarnock FC",
    "Dunfermline Athletic": "Dunfermline|Dunfermline FC",
    "Tottenham Hotspur": "Tottenham|Spurs",
    "Coventry City": "Coventry",
    "Hamburg": "Hamburger SV|Hamburg SV|HSV",
    "Portsmouth": "Pompey|Portsmouth FC",
    "Wigan Athletic": "Wigan|Wigan FC",
    "Bayern Munich": "Bayern|Bayern Munchen|Bayern München|FC Bayern Munich",
    "AC Milan": "Milan|A C Milan",
    "Inter Milan": "Inter|Internazionale|Inter Milano",
    "Real Madrid": "Real|Real Madrid CF",
    "Barcelona": "FC Barcelona|Barca|Barça",
    "Porto": "FC Porto",
    "Ajax": "Ajax Amsterdam|AFC Ajax",
    "Juventus": "Juve",
    "Borussia Dortmund": "Dortmund|BVB",
    "Marseille": "Olympique Marseille|Olympique de Marseille",
}


def answers(names, aliases=None):
    aliases = aliases or {}
    return [{"name": name, "aliases": [a for a in aliases.get(name, "").split("|") if a]}
            for name in names]


def clubs(names):
    result = answers(names, CLUBS)
    for item in result:
        name = item["name"]
        item["aliases"] = list(dict.fromkeys([*item["aliases"], f"{name} FC", f"{name} Football Club"]))
    return result


def question(key, level, category, topic, prompt, accepted, source):
    return {"id": key, "level": level, "category": category, "topic": topic,
            "prompt": prompt, "required": (5, 3, 1, 1)[level],
            "answers": accepted, "source": source}


def historical_lists(*, short=False):
    # Each entry is the winner of the final in the corresponding calendar year.
    histories = [
        ("scottish-window", "the Scottish Cup", 1947, SFA, """
Aberdeen|Rangers|Rangers|Rangers|Celtic|Motherwell|Rangers|Celtic|Clyde|Heart of Midlothian
Falkirk|Clyde|St Mirren|Rangers|Dunfermline Athletic|Rangers|Rangers|Rangers|Celtic|Rangers
Celtic|Dunfermline Athletic|Celtic|Aberdeen|Celtic|Celtic|Rangers|Celtic|Celtic|Rangers
Celtic|Rangers|Rangers|Celtic|Rangers|Aberdeen|Aberdeen|Aberdeen|Celtic|Aberdeen
St Mirren|Celtic|Celtic|Aberdeen|Motherwell|Rangers|Rangers|Dundee United|Celtic|Rangers
Kilmarnock|Heart of Midlothian|Rangers|Rangers|Celtic|Rangers|Rangers|Celtic|Celtic|Heart of Midlothian
Celtic|Rangers|Rangers|Dundee United|Celtic|Heart of Midlothian|Celtic|St Johnstone|Inverness Caledonian Thistle|Hibernian
Celtic|Celtic|Celtic|Celtic|St Johnstone
"""),
        ("fa-window", "the men's FA Cup", 1981, FA, """
Tottenham Hotspur|Tottenham Hotspur|Manchester United|Everton|Manchester United|Liverpool|Coventry City|Wimbledon|Liverpool|Manchester United
Tottenham Hotspur|Liverpool|Arsenal|Manchester United|Everton|Manchester United|Chelsea|Arsenal|Manchester United|Chelsea
Liverpool|Arsenal|Arsenal|Manchester United|Arsenal|Liverpool|Chelsea|Portsmouth|Chelsea|Chelsea
Manchester City|Chelsea|Wigan Athletic|Arsenal|Arsenal|Manchester United|Arsenal|Chelsea|Manchester City|Arsenal|Leicester City
"""),
        ("uefa-window", "the UEFA Champions League", 1993, UEFA, """
Marseille|AC Milan|Ajax|Juventus|Borussia Dortmund|Real Madrid|Manchester United|Real Madrid|Bayern Munich|Real Madrid
AC Milan|Porto|Liverpool|Barcelona|AC Milan|Manchester United|Barcelona|Inter Milan|Barcelona|Chelsea
Bayern Munich|Real Madrid|Barcelona|Real Madrid|Real Madrid|Real Madrid|Liverpool|Bayern Munich|Chelsea
"""),
    ]
    for key, competition, first, source, text in histories:
        winners = [name.strip() for line in text.strip().splitlines() for name in line.split("|")]
        last = first + len(winners) - 1
        seen = set()
        for start in range(first, last - (2 if short else 8), 3):
            for length in ((3, 4, 5) if short else (10, 15, 20, 25)):
                end = start + length - 1
                if end > last:
                    continue
                names = sorted(set(winners[start - first:end - first + 1]))
                signature = tuple(names)
                eligible = 2 <= len(names) <= 3 if short else len(names) >= 5
                if not eligible or signature in seen:
                    continue
                seen.add(signature)
                if short:
                    prompt = (f"Name as many clubs as you can that won {competition} from "
                              f"{start - 1}–{start % 100:02} to {end - 1}–{end % 100:02} inclusive.")
                    item = question(f"pool-{key}-{start}-{end}", 3, "football", key, prompt, clubs(names), source)
                    item.update(mode="pool", required=len(names))
                    yield item
                    continue
                for level in (0, 1):
                    count = (5, 3)[level]
                    prompt = (f"Name {count} clubs that won {competition} from "
                              f"{start - 1}–{start % 100:02} to {end - 1}–{end % 100:02}.")
                    item = question(f"{key}-{start}-{end}-{level}", level, "football", key,
                                    prompt, clubs(names), source)
                    item["explanation"] = f"The complete list for these seasons contains {len(names)} clubs."
                    yield item


def bank():
    result = []
    lists = [
        ("premier", "Name {n} clubs that won the Premier League from 1992–93 to 2020–21.",
         clubs(["Manchester United", "Blackburn Rovers", "Arsenal", "Chelsea", "Manchester City", "Leicester City", "Liverpool"]), PL),
        ("premier-recent", "Name {n} clubs that won the Premier League from 2000–01 to 2020–21.",
         clubs(["Manchester United", "Arsenal", "Chelsea", "Manchester City", "Leicester City", "Liverpool"]), PL),
        ("scottish-league", "Name {n} clubs that won Scotland's top league from 1960–61 to 2020–21.",
         clubs(["Rangers", "Celtic", "Dundee", "Kilmarnock", "Aberdeen", "Dundee United"]), SCOTTISH_LEAGUE),
        ("scottish-recent", "Name {n} clubs that won the Scottish Cup from 2000–01 to 2020–21.",
         clubs(["Celtic", "Rangers", "Heart of Midlothian", "Dundee United", "St Johnstone", "Inverness Caledonian Thistle", "Hibernian"]), SFA),
        ("scottish-older", "Name {n} clubs that won the Scottish Cup from 1980–81 to 1998–99.",
         clubs(["Rangers", "Aberdeen", "Celtic", "St Mirren", "Motherwell", "Dundee United", "Kilmarnock", "Heart of Midlothian"]), SFA),
        ("scottish-early", "Name {n} clubs that won the Scottish Cup from 1946–47 to 1969–70.",
         clubs(["Aberdeen", "Rangers", "Celtic", "Motherwell", "Clyde", "Heart of Midlothian", "Falkirk", "St Mirren", "Dunfermline Athletic"]), SFA),
        ("scottish-nineties", "Name {n} clubs that won the Scottish Cup from 1989–90 to 1998–99.",
         clubs(["Aberdeen", "Motherwell", "Rangers", "Dundee United", "Celtic", "Kilmarnock", "Heart of Midlothian"]), SFA),
        ("english-cup", "Name {n} clubs that won the men's FA Cup from 2000–01 to 2020–21.",
         clubs(["Liverpool", "Arsenal", "Manchester United", "Chelsea", "Portsmouth", "Manchester City", "Wigan Athletic", "Leicester City"]), FA),
        ("english-cup-older", "Name {n} clubs that won the men's FA Cup from 1980–81 to 1999–2000.",
         clubs(["Tottenham Hotspur", "Manchester United", "Everton", "Liverpool", "Coventry City", "Wimbledon", "Arsenal", "Chelsea"]), FA),
        ("english-cup-recent", "Name {n} clubs that won the men's FA Cup from 2011–12 to 2020–21.",
         clubs(["Chelsea", "Wigan Athletic", "Arsenal", "Manchester United", "Manchester City", "Leicester City"]), FA),
        ("champions", "Name {n} clubs that won the UEFA Champions League from 1992–93 to 2020–21.",
         clubs(["Marseille", "AC Milan", "Ajax", "Juventus", "Borussia Dortmund", "Real Madrid", "Manchester United", "Bayern Munich", "Porto", "Liverpool", "Barcelona", "Inter Milan", "Chelsea"]), UEFA),
        ("champions-early", "Name {n} clubs that won the UEFA Champions League from 1992–93 to 2003–04.",
         clubs(["Marseille", "AC Milan", "Ajax", "Juventus", "Borussia Dortmund", "Real Madrid", "Manchester United", "Bayern Munich", "Porto"]), UEFA),
        ("champions-recent", "Name {n} clubs that won the UEFA Champions League from 2004–05 to 2020–21.",
         clubs(["Liverpool", "Barcelona", "AC Milan", "Manchester United", "Inter Milan", "Chelsea", "Bayern Munich", "Real Madrid"]), UEFA),
        ("world-cup", "Name {n} countries that won the men's FIFA World Cup from 1930 to 2022.",
         answers(["Argentina", "Brazil", "England", "France", "Germany", "Italy", "Spain", "Uruguay"],
                 {"Germany": "West Germany|Federal Republic of Germany"}), FIFA_RECENT),
        ("world-cup-early", "Name {n} countries that won the men's FIFA World Cup from 1930 to 1978.",
         answers(["Uruguay", "Italy", "West Germany", "Brazil", "England", "Argentina"], {"West Germany": "Germany|Federal Republic of Germany"}), FIFA),
        ("world-cup-recent", "Name {n} countries that won the men's FIFA World Cup from 1982 to 2022.",
         answers(["Italy", "Argentina", "Germany", "Brazil", "France", "Spain"], {"Germany": "West Germany|Federal Republic of Germany"}), FIFA_RECENT),
        ("european-cup", "Name {n} clubs that won the European Cup from 1955–56 to 1991–92.",
         clubs(["Real Madrid", "Benfica", "Inter Milan", "Celtic", "Manchester United", "AC Milan", "Ajax", "Bayern Munich", "Liverpool", "Nottingham Forest", "Aston Villa", "Steaua Bucharest", "Porto", "PSV Eindhoven", "Red Star Belgrade", "Barcelona", "Feyenoord", "Hamburg", "Juventus"]), UEFA_REPORT),
        ("planets", "Name {n} planets in our Solar System, as classified by the IAU.",
         answers(["Mercury", "Venus", "Earth", "Mars", "Jupiter", "Saturn", "Uranus", "Neptune"]), NASA),
        ("summer-games", "Name {n} host cities of the Summer Olympics from 1980 through 2020.",
         answers(["Moscow", "Los Angeles", "Seoul", "Barcelona", "Atlanta", "Sydney", "Athens", "Beijing", "London", "Rio de Janeiro", "Tokyo"],
                 {"Rio de Janeiro": "Rio", "Beijing": "Peking"}), IOC),
        ("elements", "Name {n} of the first 20 chemical elements by atomic number.",
         answers(["Hydrogen", "Helium", "Lithium", "Beryllium", "Boron", "Carbon", "Nitrogen", "Oxygen", "Fluorine", "Neon", "Sodium", "Magnesium", "Aluminium", "Silicon", "Phosphorus", "Sulfur", "Chlorine", "Argon", "Potassium", "Calcium"],
                 {"Aluminium": "Aluminum", "Sulfur": "Sulphur"}), RSC),
    ]
    for topic, prompt, accepted, source in lists:
        category = "general" if topic in {"planets", "summer-games", "elements"} else "football"
        for level in (0, 1):
            result.append(question(f"{topic}-{level}", level, category, topic,
                                   prompt.format(n=(5, 3)[level]), accepted, source))
            result[-1]["explanation"] = f"The complete list for this question contains {len(accepted)} valid answers."

    # Year, winner, finalist. The final year is used to identify the season.
    finals = [
        ("scottish-cup", "Scottish Cup", SFA, [
            (1987, "St Mirren", "Dundee United"), (1991, "Motherwell", "Dundee United"),
            (1994, "Dundee United", "Rangers"), (1997, "Kilmarnock", "Falkirk"),
            (2006, "Heart of Midlothian", "Gretna"), (2010, "Dundee United", "Ross County"),
            (2012, "Heart of Midlothian", "Hibernian"), (2014, "St Johnstone", "Dundee United"),
            (2015, "Inverness Caledonian Thistle", "Falkirk"), (2016, "Hibernian", "Rangers"),
            (2021, "St Johnstone", "Hibernian")]),
        ("fa-cup", "men's FA Cup", FA, [
            (1986, "Liverpool", "Everton"), (1987, "Coventry City", "Tottenham Hotspur"),
            (1988, "Wimbledon", "Liverpool"), (1991, "Tottenham Hotspur", "Nottingham Forest"),
            (1995, "Everton", "Manchester United"), (2008, "Portsmouth", "Cardiff City"),
            (2011, "Manchester City", "Stoke City"), (2013, "Wigan Athletic", "Manchester City"),
            (2021, "Leicester City", "Chelsea")]),
        ("champions-final", "UEFA Champions League", UEFA, [
            (2004, "Porto", "Monaco"), (2005, "Liverpool", "AC Milan"),
            (2006, "Barcelona", "Arsenal"), (2008, "Manchester United", "Chelsea"),
            (2010, "Inter Milan", "Bayern Munich"), (2012, "Chelsea", "Bayern Munich"),
            (2014, "Real Madrid", "Atletico Madrid"), (2019, "Liverpool", "Tottenham Hotspur"),
            (2020, "Bayern Munich", "Paris Saint-Germain")]),
        ("world-final", "men's FIFA World Cup", FIFA_RECENT, [
            (1982, "Italy", "West Germany"), (1986, "Argentina", "West Germany"),
            (1990, "West Germany", "Argentina"), (1994, "Brazil", "Italy"),
            (1998, "France", "Brazil"), (2002, "Brazil", "Germany"),
            (2006, "Italy", "France"), (2010, "Spain", "Netherlands"),
            (2014, "Germany", "Argentina"), (2018, "France", "Croatia"), (2022, "Argentina", "France")]),
    ]
    other_aliases = {"West Germany": "Germany|Federal Republic of Germany", "Spain": "España",
                     "Germany": "Deutschland", "Netherlands": "Holland", "Italy": "Italia",
                     "France": "French Republic", "Argentina": "Argentine Republic", "Brazil": "Brasil"}
    for topic, competition, source, rows in finals:
        for year, winner, runner_up in rows:
            # The same archive provides the answer for each final.
            aliases = {**CLUBS, **other_aliases}
            prompt = f"Who won the {year} {competition} final against {runner_up}?"
            for level in ((3,) if year < 2000 else (2,)):
                result.append(question(f"{topic}-{year}-{level}", level, "football", topic,
                                       prompt, answers([winner], aliases) if topic == "world-final" else clubs([winner]),
                                       f"https://www.uefa.com/uefachampionsleague/history/seasons/{year - 1}/" if topic == "champions-final" else source))
                result[-1]["explanation"] = f"{winner} beat {runner_up} in the {year} {competition} final."

    scorers = [
        ("1987-scorer", "Who scored the winning goal for St Mirren in the 1987 Scottish Cup final?", "Ian Ferguson", "https://150.scottishfa.co.uk/classic-moments/the-scottish-cup/st-mirren-1-dundee-united-0-1987/"),
        ("1994-scorer", "Who scored Dundee United's goal in the 1994 Scottish Cup final?", "Craig Brewster", "https://www.dundeeunitedfc.co.uk/news/5954/Hall-of-Fame-2019---Craig-Brewster.html"),
        ("2016-scorer", "Who scored Hibernian's late winner in the 2016 Scottish Cup final?", "David Gray", "https://www.scottishfa.co.uk/en/news/scottish-cup-top-unrivalled-moments-2016-17"),
        ("2017-scorer", "Who scored Celtic's late winner in the 2017 Scottish Cup final?", "Tom Rogic", "https://www.scottishfa.co.uk/en/news/scottish-cup-top-unrivalled-moments-2016-17"),
    ]
    for key, prompt, name, source in scorers:
        result.append(question(key, 3, "football", "scottish-scorers", prompt,
                               answers([name], {name: name.split()[-1]}), source))
        result[-1]["explanation"] = f"{name} scored in the final described in the question."
    result.append(question("christie-cross-border", 3, "football", "scottish-scorers",
                           "Who scored for Queen's Park in the 1884 FA Cup final and the 1886 Scottish Cup final?",
                           answers(["Robert Christie"], {"Robert Christie": "Bob Christie|Christie|Robert Main Christie"}),
                           "https://queensparkfc.co.uk/wp-content/uploads/2020/05/Queens-Park-A4-Pamphlet.pdf"))
    result[-1]["explanation"] = "Robert Christie scored for Queen's Park against Blackburn Rovers in 1884 and against Renton in 1886."

    # Fixed historical clues give the harder levels more variety than asking
    # for the winner of a final when the runner-up is already named.
    player_clues = [
        (2, "scotland-world-1978", "scotland-international",
         "Who scored Scotland's third goal against the Netherlands at the 1978 men's World Cup?",
         "Archie Gemmill", "Gemmill", "https://150.scottishfa.co.uk/classic-moments/unforgettable-goals/archie-gemmill-v-holland-1978/"),
        (2, "man-united-1999", "champions-scorers",
         "Who scored Manchester United's winning goal in the 1999 Champions League final?",
         "Ole Gunnar Solskjaer", "Solskjaer|Ole Gunnar Solskjær|Solskjær", "https://www.uefa.com/uefachampionsleague/match/56379/"),
        (2, "wigan-2013", "fa-cup-scorers",
         "Who scored Wigan Athletic's winning goal in the 2013 men's FA Cup final?",
         "Ben Watson", "Watson", "https://www.thefa.com/news/2020/apr/09/wigan-athletic-manchester-city-fa-cup-final-2013-flashback-090420"),
        (2, "france-world-2022", "world-cup-scorers",
         "Who scored all three of France's goals in the 2022 men's World Cup final?",
         "Kylian Mbappe", "Mbappe|Kylian Mbappé|Mbappé", "https://www.fifa.com/en/articles/world-cup-2022-qatar-france-mbappe-argentina-return"),
        (2, "celtic-europe-1967", "european-cup-scorers",
         "Who scored Celtic's winning goal against Inter Milan in the 1967 European Cup final?",
         "Stevie Chalmers", "Steve Chalmers|Chalmers", "https://www.uefa.com/uefachampionsleague/news/0258-0e6a053a5775-dc924599f3ea-1000%E2%80%931966-67-celtic-adventure-reaps-reward/"),
        (3, "celtic-scottish-2007", "scottish-scorers",
         "Who scored Celtic's late winner against Dunfermline Athletic in the 2007 Scottish Cup final?",
         "Jean-Joel Perrier-Doumbe", "Perrier-Doumbe|Jean-Joël Perrier-Doumbé|Jean Joel Perrier Doumbe",
         "https://www.scottishfa.co.uk/en/news/preview-celtic-and-dunfermline-athletic-face-off-in-scottish-gas-mens-scottish-cup-final"),
        (3, "rangers-scottish-2002", "scottish-scorers",
         "Who scored Rangers' late winner against Celtic in the 2002 Scottish Cup final?",
         "Peter Lovenkrands", "Lovenkrands|Peter Løvenkrands|Løvenkrands",
         "https://www.scottishfa.co.uk/en/news/scottish-gas-unveils-mural-at-hampden-park-to-celebrate-150-year-history"),
        (3, "everton-1995", "fa-cup-scorers",
         "Who scored Everton's winning goal against Manchester United in the 1995 men's FA Cup final?",
         "Paul Rideout", "Rideout", "https://www.thefa.com/news/2014/may/16/reds-v-blues-famous-cup-finals"),
        (3, "liverpool-istanbul-2005", "champions-scorers",
         "Who scored Liverpool's equaliser after a saved penalty in the 2005 Champions League final?",
         "Xabi Alonso", "Alonso", "https://www.uefa.com/uefachampionsleague/news/0251-0e99b2382f3a-7aaf0f99afd5-1000%E2%80%93champions-league-100-club-xabi-alonso/"),
        (3, "coventry-1987", "fa-cup-scorers",
         "Who scored Coventry City's diving header in the 1987 men's FA Cup final?",
         "Keith Houchen", "Houchen", "https://www.thefa.com/news/2014/may/16/keith-houchen-illustration-match-programme"),
    ]
    for level, key, topic, prompt, name, aliases, source in player_clues:
        result.append(question(key, level, "football", topic, prompt, answers([name], {name: aliases}), source))
        result[-1]["explanation"] = f"{name} is the answer to the historical clue."

    moons = {2: [("Titan", "Saturn"), ("Ganymede", "Jupiter"), ("Triton", "Neptune"), ("Phobos", "Mars")],
             3: [("Deimos", "Mars"), ("Callisto", "Jupiter"), ("Enceladus", "Saturn"),
                 ("Miranda", "Uranus"), ("Io", "Jupiter"), ("Rhea", "Saturn")]}
    for level, pairs in moons.items():
        for moon, planet in pairs:
            result.append(question(f"moon-{moon}-{level}", level, "general", "planet-moons",
                                   f"Which planet does the moon {moon} orbit?", answers([planet]),
                                   f"https://science.nasa.gov/solar-system/"))
            result[-1]["explanation"] = f"{moon} is a moon of {planet}."
    elements = [(11, "Sodium", "Na"), (12, "Magnesium", "Mg"), (13, "Aluminium", "Al"),
                (14, "Silicon", "Si"), (15, "Phosphorus", "P"), (16, "Sulfur", "S"),
                (17, "Chlorine", "Cl"), (18, "Argon", "Ar"), (19, "Potassium", "K"), (20, "Calcium", "Ca")]
    for number, name, symbol in elements:
        aliases = {"Aluminium": "Aluminum", "Sulfur": "Sulphur"}
        result.append(question(f"element-{number}-2", 2, "general", "element-symbols",
                               f"Which element has atomic number {number}?", answers([name], aliases), f"{RSC}element/{number}"))
        result[-1]["explanation"] = f"{name} has atomic number {number} and symbol {symbol}."
    for number, name, symbol in [(21, "Scandium", "Sc"), (22, "Titanium", "Ti"), (23, "Vanadium", "V"),
                                 (24, "Chromium", "Cr"), (25, "Manganese", "Mn"), (26, "Iron", "Fe"),
                                 (27, "Cobalt", "Co"), (28, "Nickel", "Ni"), (29, "Copper", "Cu"),
                                 (30, "Zinc", "Zn"), (31, "Gallium", "Ga"), (32, "Germanium", "Ge"),
                                 (33, "Arsenic", "As"), (34, "Selenium", "Se"), (35, "Bromine", "Br"), (36, "Krypton", "Kr")]:
        result.append(question(f"element-{number}-3", 3, "general", "element-symbols",
                               f"Which element has the chemical symbol {symbol}?", answers([name]), f"{RSC}element/{number}"))
        result[-1]["explanation"] = f"{symbol} is the symbol for {name}, atomic number {number}."
    result.extend(historical_lists())
    return result


def pool_bank():
    """Derive the offline game from complete curated lists, keeping legacy snapshots intact."""
    items = [q for q in bank() if q["level"] == 0]
    result = list(historical_lists(short=True))
    for q in items:
        size = len(q["answers"])
        level = 0 if size >= 12 else 1 if size >= 8 else 2
        subject = q["prompt"].removeprefix("Name 5 ").rstrip(".")
        if q["topic"] == "elements":
            subject = "chemical elements with atomic numbers 1 to 20"
        noun = next(n for n in ("host cities", "chemical elements", "clubs", "countries", "planets")
                    if subject.startswith(n))
        result.append(dict(q, id="pool-" + q["id"], mode="pool", level=level, required=size,
                           prompt=f"Name as many {noun} as you can{subject[len(noun):]}."))

    general = {q["topic"]: q for q in items if q["category"] == "general"}
    for level, first, last in ((0, 1, 15), (1, 1, 10), (2, 11, 16), (3, 17, 19), (3, 13, 15)):
        source = general["elements"]
        result.append(dict(source, id=f"pool-elements-{first}-{last}", mode="pool", level=level,
                           prompt=f"Name as many elements as you can with atomic numbers {first} to {last} inclusive.",
                           answers=source["answers"][first-1:last], required=last-first+1,
                           explanation="The elements are shown in atomic number order."))
    for level, first, last in ((2, 1996, 2016), (3, 1980, 1988), (3, 1992, 2000)):
        source = general["summer-games"]
        names = source["answers"][(first-1980)//4:(last-1980)//4+1]
        result.append(dict(source, id=f"pool-olympics-{first}-{last}", mode="pool", level=level,
                           prompt=f"Name as many Summer Olympic host cities as you can from {first} to {last} inclusive.",
                           answers=names, required=len(names), explanation="Host cities are listed in Games order."))
    return result
