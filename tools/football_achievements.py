"""Bounded football achievements reconstructed from complete published lists."""
import re

from daily_challenge import is_list_prompt, normalize
from tools.football_facts import cached_page, plain

UEFA = "https://www.uefa.com/uefachampionsleague/news/0252-0e98c715bb79-dea77f56e2bd-1000--final-records-and-statistics/"
UEFA_SCORERS = "https://www.uefa.com/uefachampionsleague/news/02a5-20c0036fdd68-24f4edb28b7b-1000--kai-havertz-becomes-ninth-player-to-score-in-multiple-cha/"
SUBSTITUTES = "https://thefootballfaithful.com/players-score-hat-tricks-as-substitutes/"
FINALS_NOTE = "Men’s Champions League, through the 2025–26 final. Own goals and shoot-outs don’t count."

# Each summary has a fixed scope and a reviewed set of names. The live source
# must still match the whole set before a question can be drafted or approved.
RECORDS = {
    "premier-former-club-hat-tricks": (
        "https://www.premierleague.com/en/news/3832550",
        "Name the players who scored a Premier League hat-trick against a former club.",
        "Men’s Premier League, through 26 December 2023.",
        ("Andy Cole", "Marcus Bent", "Josh King", "Chris Wood")),
    "premier-goal-assist-own-goal": (
        "https://www.premierleague.com/en/news/3806929",
        "Name the players who scored, assisted and scored an own goal in the same Premier League game.",
        "Men’s Premier League, through 3 December 2023.",
        ("Kevin Davies", "Wayne Rooney", "Gareth Bale", "Jacob Ramsey", "Son Heung-min")),
    "champions-different-clubs": (
        UEFA, "Name the players who scored for two different clubs in Champions League finals.",
        FINALS_NOTE, ("Cristiano Ronaldo", "Mario Mandžukić", "Kai Havertz")),
    "champions-final-braces": (
        UEFA, "Name the players who scored twice in a single Champions League final.",
        FINALS_NOTE, ("Gareth Bale", "Hernán Crespo", "Désiré Doué", "Filippo Inzaghi",
                      "Daniele Massaro", "Diego Milito", "Karl-Heinz Riedle", "Cristiano Ronaldo")),
    "premier-substitute-hat-tricks": (
        SUBSTITUTES, "Name the first 7 players to score a Premier League hat-trick off the bench.",
        "Men’s Premier League.", ("Ole Gunnar Solskjaer", "Jimmy Floyd Hasselbaink",
                                   "Robert Earnshaw", "Emmanuel Adebayor", "Romelu Lukaku",
                                   "Steven Naismith", "Son Heung-min")),
}
SURNAMES = {
    "Mario Mandžukić": "Mandžukić", "Kai Havertz": "Havertz", "Gareth Bale": "Bale",
    "Hernán Crespo": "Crespo", "Filippo Inzaghi": "Inzaghi", "Daniele Massaro": "Massaro",
    "Diego Milito": "Milito", "Karl-Heinz Riedle": "Riedle", "Ole Gunnar Solskjaer": "Solskjaer",
    "Jimmy Floyd Hasselbaink": "Hasselbaink", "Robert Earnshaw": "Earnshaw",
    "Emmanuel Adebayor": "Adebayor", "Romelu Lukaku": "Lukaku", "Steven Naismith": "Naismith",
}


def final_rows(page, heading):
    """Read only the Champions League paragraph, excluding European Cup records."""
    section = re.search(r"<h3\b[^>]*>\s*(?:<b>)?" + re.escape(heading)
                        + r"(?:</b>)?\s*</h3>\s*<p\b[^>]*>(.*?)</p>", page, re.I | re.S)
    if not section:
        raise ValueError("Missing UEFA finals record.")
    rows = [plain(row) for row in re.split(r"<br\s*/?>", section[1], flags=re.I)]
    if rows[0] != "UEFA Champions League":
        raise ValueError("Wrong UEFA competition.")
    for row in rows[1:]:
        match = re.fullmatch(r"(\d+) (.+?) \((.+)\)", row)
        if not match:
            raise ValueError("Incomplete UEFA result.")
        yield int(match[1]), match[2], match[3]


def source_records(topic, page):
    if topic in ("premier-former-club-hat-tricks", "premier-goal-assist-own-goal"):
        text = plain(page)
        if topic == "premier-former-club-hat-tricks":
            anchor = "fourth player to score a hat-trick against a former club after "
            current = "Chris Wood"
            context = "Chris Wood made a devastating return"
        else:
            anchor = "fifth Premier League player to score (one), assist (one) and score an own goal (one) in the same Premier League game after "
            current = "Son Heung-min"
            context = "Spurs’ Son was just the "
        if anchor not in text or current not in text or context not in text:
            raise ValueError("The Premier League report no longer confirms the full achievement.")
        previous = text.split(anchor, 1)[1].split(".", 1)[0]
        names = re.findall(r"([A-Z][a-z]+ [A-Z][a-z]+) (?:against|in) ", previous)
        report = text[text.index(context):].split(".", 1)[0]
        summary = anchor + previous
        if topic == "premier-former-club-hat-tricks" and "hat-trick against his former club" not in report:
            raise ValueError("The report does not confirm the current player's hat-trick.")
        records = [(name, summary) for name in reversed(names)]
        records.append((current, report))
    elif topic == "premier-substitute-hat-tricks":
        if "players to score a premier league hat-trick as a substitute" not in plain(page).casefold():
            raise ValueError("Missing substitute hat-trick record.")
        rows = []
        for heading in re.findall(r"<h[2-4]\b[^>]*>(.*?)</h[2-4]>", page, re.I | re.S):
            match = re.fullmatch(r"(.+?) [–—-] (.+) \((\d{4})\)", plain(heading))
            if match:
                rows.append((match[1], match[2], int(match[3])))
        if [row[2] for row in rows] != [1999, 2004, 2005, 2008, 2013, 2015, 2022]:
            raise ValueError("Substitute hat-tricks are incomplete or out of order.")
        records = [(name, f"{match} ({year})") for name, match, year in rows]
    elif topic == "champions-different-clubs":
        rows = final_rows(page, "Which player has scored most goals in Champions League finals?")
        records = [(name, clubs) for _, name, clubs in rows if len(clubs.split(", ")) == 2]
    else:
        rows = final_rows(page, "Which players have scored more than once in a Champions League final?")
        records = [(name, match) for goals, name, match in rows if goals == 2]
    expected = RECORDS[topic][3]
    if sorted(normalize(name) for name, _ in records) != sorted(map(normalize, expected)):
        raise ValueError("The source list differs from the reviewed football record.")
    if topic == "premier-substitute-hat-tricks" and [name for name, _ in records] != list(expected):
        raise ValueError("The first seven substitutes are out of order.")
    return records


def reference(topic):
    source, prompt, note, names = RECORDS[topic]
    answers = [{"name": name, "aliases": [SURNAMES[name]] if name in SURNAMES else []}
               for name in names]
    return {"id": "pool-" + topic, "topic": topic, "category": "football", "mode": "pool",
            "level": 2 if topic.startswith("champions-") else 3,
            "prompt": prompt, "scopeNote": note, "source": source, "answers": answers,
            "required": len(answers)}


def validate_prompt(topic, prompt):
    """Permit natural wording changes while preserving the achievement exactly."""
    text = prompt.strip().casefold()
    text = re.sub(r"^name (?:as many |all (?:of the )?|the )", "", text)
    text = text.replace(" as you can", "").replace("footballers", "players")
    text = text.replace("two different teams", "two different clubs").replace("two clubs", "two different clubs")
    text = text.replace("in one champions league final", "in a single champions league final")
    text = text.replace("scored a brace", "scored twice").replace("scored two goals", "scored twice")
    text = text.replace("as a substitute", "off the bench").replace("after coming off the bench", "off the bench")
    text = text.replace("first seven", "first 7")
    text = text.replace("the champions league", "champions league").replace("the premier league", "premier league")
    text = text.replace("a hat-trick against their former club", "a hat-trick against a former club")
    text = text.replace("against their former club", "against a former club")
    text = text.replace("against one of their former clubs", "against a former club")
    text = text.replace("provided an assist", "assisted").replace("got an assist", "assisted")
    text = text.replace("scored a goal, assisted", "scored, assisted").replace("assisted, and", "assisted and")
    text = text.replace("premier league match", "premier league game")
    if not is_list_prompt(prompt) or text != RECORDS[topic][1].casefold()[len("name the "):]:
        raise ValueError("The draft changed the achievement or its scope.")
    return prompt


def question_from_source(topic, pages):
    question = reference(topic)
    records = source_records(topic, cached_page(question["source"], pages))
    evidence = [{"answer": name, "sources": [{"source_url": question["source"],
                "title": question["prompt"], "snippet": "Published football record",
                "excerpt": f"{name} — {detail}"}]} for name, detail in records]
    if topic == "champions-different-clubs":
        text = plain(cached_page(UEFA_SCORERS, pages))
        if "one of only three players" not in text or "two different clubs" not in text:
            raise ValueError("UEFA did not confirm the number of players with this achievement.")
        for entry in evidence:
            row = re.search(re.escape(entry["answer"]) + r" \(([^()]+)\)", text)
            if not row or len(re.findall(r"[A-Za-z]+ \d{4}/\d{2}", row[1])) != 2:
                raise ValueError("The UEFA finals and clubs could not be confirmed.")
            entry["sources"].append({"source_url": UEFA_SCORERS, "title": "UEFA final goals by club and season",
                                     "snippet": "Champions League finals", "excerpt": row[0]})
    return question, evidence


def validate_question(item):
    expected = reference(item["topic"])
    expected["id"] = "ai-" + expected["id"]
    validate_prompt(item["topic"], item["prompt"])
    if any(item.get(key) != value for key, value in expected.items() if key != "prompt"):
        raise ValueError("The achievement, source, player names or scope changed.")


def verify_question(item, pages):
    validate_question(item)
    _, records = question_from_source(item["topic"], pages)
    return {"passed": True, "kind": "source-list-snapshot", "source": item["source"],
            "checkedAnswers": len(records)}
