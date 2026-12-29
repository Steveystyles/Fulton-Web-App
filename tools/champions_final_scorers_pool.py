"""Build a bounded Champions League scorer pool from a published complete list."""
from html import unescape
import re

from daily_challenge import is_list_prompt, normalize
from daily_challenge import LEVELS
from tools.challenge_difficulty import validate_assessment
from tools.source_list_drafting import draft_records, trial_digest

SOURCE = "https://thefootballfaithful.com/every-player-to-score-in-multiple-champions-league-finals/"
QUESTION_ID = "ai-pool-champions-repeat-final-scorers-through2026"
TOPIC = "champions-repeat-final-scorers"
REFERENCE = ("Name as many players as you can who scored for their own team in at least two separate "
             "men's UEFA Champions League finals, from 1992/93 through 2025/26 inclusive, excluding own goals.")
# The source's complete May 2026 list was cross-checked against UEFA. Require this
# exact snapshot, rather than silently accepting a truncated or later-edited list.
EXPECTED = {
    "Cristiano Ronaldo": ("2007/08", "2013/14", "2016/17"),
    "Raúl González": ("1999/2000", "2001/02"),
    "Samuel Eto'o": ("2005/06", "2008/09"),
    "Lionel Messi": ("2008/09", "2010/11"),
    "Sergio Ramos": ("2013/14", "2015/16"),
    "Mario Mandžukić": ("2012/13", "2016/17"),
    "Gareth Bale": ("2013/14", "2017/18"),
    "Vinícius Júnior": ("2021/22", "2023/24"),
    "Kai Havertz": ("2020/21", "2025/26"),
}
CURATED_SURNAMES = {"Lionel Messi": "Messi", "Sergio Ramos": "Ramos", "Mario Mandžukić": "Mandžukić",
                    "Gareth Bale": "Bale", "Kai Havertz": "Havertz"}


def plain(value):
    return " ".join(unescape(re.sub(r"<[^>]*>", " ", value)).replace("’", "'").split())


def source_records(page):
    heading = re.search(r"<h[1-6]\b[^>]*>(?:(?!</h[1-6]>).)*Every player to score in multiple Champions League finals:(?:(?!</h[1-6]>).)*</h[1-6]>\s*<ul\b[^>]*>(.*?)</ul>", page, re.I | re.S)
    if not heading:
        raise ValueError("Missing complete Champions League scorer list.")
    rows = []
    for raw in re.findall(r"<li\b[^>]*>(.*?)</li>", heading[1], re.I | re.S):
        text = plain(raw)
        row = re.fullmatch(r"(.+?)\s*[–—-]\s*(\d+)\s*\((.+)\)", text)
        if not row:
            raise ValueError("Malformed Champions League scorer row.")
        names = {normalize(name): name for name in EXPECTED}
        name = names.get(normalize(row[1]))
        seasons = re.findall(r"\b\d{4}/(?:\d{4}|\d{2})\b", row[3])
        if name is None or int(row[2]) != len(seasons) or tuple(seasons) != EXPECTED[name]:
            raise ValueError("The scorer list differs from the UEFA-cross-checked snapshot.")
        rows.append({"name": name, "seasons": seasons, "detail": row[3]})
    if len(rows) != len(EXPECTED) or {r["name"] for r in rows} != set(EXPECTED):
        raise ValueError("The scorer list is incomplete or repeats a player.")
    return rows


def validate_prompt(prompt):
    if not isinstance(prompt, str) or not 12 <= len(prompt.strip()) <= 300:
        raise ValueError("Invalid list question.")
    text = prompt.strip()
    lower = text.casefold()
    if (not is_list_prompt(text) or not text.endswith(".")
            or "uefa champions league" not in lower or not re.search(r"\bmen['’]s\b", lower)
            or not re.search(r"\bscor", lower) or not re.search(r"\bfinals\b", lower)
            or "for their own team" not in lower
            or not re.search(r"\b(?:at least two|two or more) separate\b", lower)
            or "from 1992/93 through 2025/26 inclusive" not in lower
            or "excluding own goals" not in lower
            or re.search(r"\b(?:not|never|except|without|other than|qualif\w*|friendl\w*)\b", lower)
            or re.findall(r"\d+", text) != ["1992", "93", "2025", "26"]):
        raise ValueError("The draft changed the Champions League finals scope.")
    return text


def player_answers(rows):
    names = [row["name"] for row in rows]
    answers = []
    for name in names:
        surname = CURATED_SURNAMES.get(name)
        matches = [other for other in names if surname and normalize(other).endswith(normalize(surname))]
        answers.append({"name": name, "aliases": [surname] if surname and matches == [name] else []})
    return answers


def draft(page, request, checkpoint=lambda result: None, *, previous=None):
    rows = source_records(page)
    return draft_records(rows, player_answers(rows), SOURCE, REFERENCE, validate_prompt, request,
                         checkpoint, previous=previous)


def verify_question(question, page):
    if (question.get("id") != QUESTION_ID or question.get("topic") != TOPIC or question.get("source") != SOURCE
            or question.get("category") != "football" or question.get("mode") != "pool"
            or question.get("format") == "single"):
        raise ValueError("The Champions League scorer question identity or source changed.")
    validate_prompt(question.get("prompt"))
    rows = source_records(page)
    expected = player_answers(rows)
    if question.get("answers") != expected or question.get("required") != len(expected):
        raise ValueError("The Champions League scorer pool differs from the published list.")
    return {"passed": True, "kind": "source-list-snapshot", "source": SOURCE,
            "checkedAnswers": len(expected)}


def prepare_review_draft(result, page):
    from tools.draft_daily_challenge import digest
    try:
        intact = isinstance(result, dict) and result.get("digest") == trial_digest(result)
    except (KeyError, TypeError):
        intact = False
    if (not intact or result.get("source") != SOURCE or not isinstance(result.get("critique"), dict)
            or result["critique"].get("passed") is not True or not isinstance(result["critique"].get("reason"), str)):
        raise ValueError("Only a critic-passing list can enter the review queue.")
    assessment = validate_assessment(result.get("difficultyAssessment"))
    original = result.get("question")
    if assessment["level"] not in LEVELS or not isinstance(original, dict) or not isinstance(original.get("answers"), list):
        raise ValueError("The generated list or its difficulty is missing.")
    question = {"id": QUESTION_ID, "level": LEVELS.index(assessment["level"]), "category": "football",
                "topic": TOPIC, "prompt": original.get("prompt"), "mode": "pool",
                "required": len(original["answers"]), "answers": original["answers"], "source": SOURCE}
    check = verify_question(question, page)
    evidence = [{"answer": row["name"], "sources": [{"source_url": SOURCE,
                 "title": "Players who scored in multiple Champions League finals", "snippet": "Published list row",
                 "excerpt": f"{row['name']}: {row['detail']}"}]} for row in source_records(page)]
    entry = {"question": question, "evidence": evidence, "critique": result["critique"],
             "difficultyAssessment": assessment, "factCheck": check,
             "poolTrial": {"digest": result["digest"], "source": SOURCE}}
    entry["digest"] = digest(entry)
    return entry
