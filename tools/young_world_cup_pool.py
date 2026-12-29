"""Draft a source-backed young-scorers list for human review; never import it."""
from html import unescape
import re

from collections import defaultdict

from daily_challenge import is_list_prompt, normalize
from daily_challenge import LEVELS
from tools.challenge_difficulty import validate_assessment
from tools.source_list_drafting import draft_records, trial_digest


SOURCE = "https://www.statpiece.com/records/youngest-goal-scorers"
QUESTION_ID = "ai-pool-world-cup-under19-through2022"
TOPIC = "world-cup-young-scorers"
CURATED_SURNAMES = {"Michael Owen": "Owen", "Dmitri Sychev": "Sychev", "Lionel Messi": "Messi"}
REFERENCE = ("Name as many players as you can who scored for their own team at the men's FIFA World Cup "
             "before their 19th birthday, through the 2022 tournament inclusive, excluding own goals.")

def _plain(value):
    return " ".join(unescape(re.sub(r"<[^>]*>", " ", value)).split())


def youngest_scorers(page):
    """Read a ranked table and require the first player aged 19 as a completeness boundary."""
    section = re.search(r"Youngest Goal Scorers\s*</h[1-6]>.*?<table\b[^>]*>(.*?)</table>", page, re.I | re.S)
    if not section:
        raise ValueError("Missing youngest-scorers table.")
    rows = []
    for raw in re.findall(r"<tr\b[^>]*>(.*?)</tr>", section.group(1), re.I | re.S):
        cells = [_plain(cell) for cell in re.findall(r"<td\b[^>]*>(.*?)</td>", raw, re.I | re.S)]
        if not cells:
            continue
        if len(cells) != 6 or not re.fullmatch(r"\d+", cells[0]) or not re.fullmatch(r"\d{4}", cells[5]):
            raise ValueError("Incomplete youngest-scorer row.")
        age = re.fullmatch(r"(\d{1,2})y\s+(\d{1,3})d", cells[2])
        if not age or int(age[2]) > 365 or int(cells[0]) != len(rows) + 1 or not cells[1]:
            raise ValueError("Invalid youngest-scorer ranking.")
        rows.append({"rank": int(cells[0]), "name": cells[1], "ageYears": int(age[1]),
                     "ageDays": int(age[2]), "country": cells[3], "opponent": cells[4], "year": int(cells[5])})
        if len(rows) > 1 and (rows[-1]["ageYears"], rows[-1]["ageDays"]) < (rows[-2]["ageYears"], rows[-2]["ageDays"]):
            raise ValueError("Youngest-scorer rankings are not ordered by age.")
        if rows[-1]["ageYears"] >= 19:
            break
    if not rows or rows[-1]["ageYears"] < 19:
        raise ValueError("The table does not include a 19-year-old boundary; completeness cannot be checked.")
    selected = [row for row in rows[:-1] if row["year"] <= 2022]
    names = [normalize(row["name"]) for row in selected]
    if not 1 <= len(names) <= 20 or len(names) != len(set(names)):
        raise ValueError("Invalid or repeated player names in the answer pool.")
    return selected


def validate_prompt(prompt):
    if not isinstance(prompt, str) or not 12 <= len(prompt.strip()) <= 300:
        raise ValueError("Invalid list question.")
    text = prompt.strip()
    lower = text.casefold()
    if (not is_list_prompt(text) or not text.endswith(".")
            or "fifa world cup" not in lower or not re.search(r"\bmen['’]s\b", lower)
            or not re.search(r"\bscor", lower)
            or not re.search(r"\b(?:before (?:their |his |her |the )?19th birthday|(?:under|younger than) (?:the age of )?19)\b", lower)
            or not re.search(r"\b(?:(?:through|until|up to|including)(?: and including)? (?:the )?2022|2022 (?:tournament )?inclusive)\b", lower)
            or "excluding own goals" not in lower
            or re.search(r"\b(?:not|never|except|without|other than|qualif\w*|friendl\w*)\b", lower)
            or sorted(re.findall(r"\d+", text)) != ["19", "2022"]):
        raise ValueError("The draft changed the men's tournament, age, date or own-goal scope.")
    return text


def player_answers(rows):
    """Use only curated surnames, and only when unique in this answer pool."""
    names = [row["name"] for row in rows]
    answers = []
    for name in names:
        surname = CURATED_SURNAMES.get(name)
        matches = [other for other in names if surname and normalize(other).endswith(normalize(surname))]
        aliases = [surname] if surname and matches == [name] else []
        answers.append({"name": name, "aliases": aliases})
    return answers


def draft(page, request, checkpoint=lambda result: None, *, previous=None):
    rows = youngest_scorers(page)
    return draft_records(rows, player_answers(rows), SOURCE, REFERENCE, validate_prompt, request,
                         checkpoint, previous=previous)


def verify_question(question, page):
    """Rebuild the bounded answer pool; never trust a source or answer supplied by AI."""
    if (question.get("id") != QUESTION_ID or question.get("topic") != TOPIC or question.get("source") != SOURCE
            or question.get("category") != "football" or question.get("mode") != "pool"
            or question.get("format") == "single"):
        raise ValueError("The young-scorers question identity or source changed.")
    validate_prompt(question.get("prompt"))
    rows = youngest_scorers(page)
    expected = player_answers(rows)
    if question.get("answers") != expected or question.get("required") != len(expected):
        raise ValueError("The young-scorers answer pool differs from the published ranking.")
    by_year = defaultdict(list)
    for row in rows:
        by_year[row["year"]].append(row["name"])
    return {"passed": True, "kind": "ranked-source-table", "source": SOURCE,
            "checkedAnswers": len(expected), "records": dict(by_year)}


def prepare_review_draft(result, page):
    """Package an AI-written list for the existing human review queue; never import it."""
    from tools.draft_daily_challenge import digest

    try:
        intact = isinstance(result, dict) and result.get("digest") == trial_digest(result)
    except (KeyError, TypeError):
        intact = False
    if (not intact or result.get("source") != SOURCE
            or not isinstance(result.get("critique"), dict) or result["critique"].get("passed") is not True
            or not isinstance(result["critique"].get("reason"), str)):
        raise ValueError("Only a critic-passing list can enter the review queue.")
    assessment = validate_assessment(result.get("difficultyAssessment"))
    if assessment["level"] not in LEVELS:
        raise ValueError("A usable independent difficulty assessment is required.")
    original = result.get("question")
    if not isinstance(original, dict) or not isinstance(original.get("answers"), list):
        raise ValueError("The generated answer pool is missing.")
    question = {"id": QUESTION_ID, "level": LEVELS.index(assessment["level"]), "category": "football",
                "topic": TOPIC, "prompt": original.get("prompt"), "mode": "pool",
                "required": len(original.get("answers", [])), "answers": original.get("answers"), "source": SOURCE}
    check = verify_question(question, page)
    rows = youngest_scorers(page)
    evidence = [{"answer": row["name"], "sources": [{"source_url": SOURCE,
                 "title": "Youngest World Cup scorers ranking", "snippet": "Parsed source ranking row",
                 "excerpt": f"{row['name']}, {row['country']}, {row['year']}, age {row['ageYears']}"}]} for row in rows]
    entry = {"question": question, "evidence": evidence, "critique": result["critique"],
             "difficultyAssessment": assessment, "factCheck": check,
             "poolTrial": {"digest": result["digest"], "source": SOURCE}}
    entry["digest"] = digest(entry)
    return entry
