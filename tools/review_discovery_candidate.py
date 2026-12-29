"""Prepare a personally reviewed discovery as a draft; never import it."""
import argparse
import json
from pathlib import Path

from daily_challenge import LEVELS, PLAY_LEVELS
from tools.challenge_difficulty import validate_assessment
from tools.discovery_evidence import SOURCES, resolve_source, valid_reviewed_surname, validate_discovery_question
from tools.discover_football_facts import resume
from tools.draft_daily_challenge import digest, review_issue
from tools.football_facts import published_page
from tools.maintain_challenge_bank import queue_lock
from tools.maintain_discovery_bank import load_discovery_queue


def prepare_reviewed_candidate(candidate, source_id, page, level, reason, *, surname=None, surname_reason=None):
    """Record a person's explicit fact, wording and difficulty review without importing."""
    if (type(level) is not int or level not in range(4) or not isinstance(reason, str)
            or not 1 <= len(reason.strip()) <= 500):
        raise ValueError("A reviewed difficulty and reason are required.")
    if (not isinstance(candidate, dict) or not isinstance(candidate.get("critique"), dict)
            or candidate["critique"].get("passed") is not True):
        raise ValueError("The AI critic must pass the discovery before review.")
    validate_assessment(candidate.get("difficultyAssessment"))
    source = resolve_source(source_id, candidate.get("source"))
    def no_model(*args):
        raise ValueError("The discovery assessment is incomplete.")
    resume(candidate, source_id, page, no_model, lambda _: None)
    proposal = candidate["question"]
    if (surname is None) != (surname_reason is None):
        raise ValueError("A reviewed surname requires a separate reason explaining why it is unambiguous.")
    if surname is not None and (not valid_reviewed_surname(proposal["answers"][0]["name"], surname)
            or not isinstance(surname_reason, str) or not 1 <= len(surname_reason.strip()) <= 500):
        raise ValueError("A reviewed surname must be a complete name ending, with an unambiguous-use reason.")
    reviewed_answers = [{"name": proposal["answers"][0]["name"], "aliases": [surname.strip()] if surname else []}]
    question = {"id": "ai-" + candidate["id"], "level": level, "category": "football",
                "topic": "football-records", "prompt": proposal["prompt"], "mode": "pool", "format": "single",
                "required": 1, "answers": reviewed_answers, "source": source,
                "sourceId": source_id, "sourceQuote": candidate["sourceQuote"]}
    if candidate.get("sourceDate"):
        question["sourceDate"] = candidate["sourceDate"]
    check = validate_discovery_question(question, page)
    draft = {"question": question, "evidence": [{"answer": question["answers"][0]["name"],
              "sources": [{"source_url": question["source"], "title": "Reviewed source passage",
                           "snippet": "Published source quotation", "excerpt": question["sourceQuote"]}]}],
             "critique": candidate["critique"], "difficultyAssessment": candidate["difficultyAssessment"],
             "difficultyDecision": {"level": level, "previousLevel": level, "reason": reason.strip(),
                                    "originalDigest": candidate["digest"]},
             "discoveryReview": {"verified": True, "reason": reason.strip(), "candidateDigest": candidate["digest"]},
             "factCheck": check}
    if surname:
        draft["discoveryReview"]["surnameReview"] = {"surname": surname.strip(), "reason": surname_reason.strip()}
    draft["digest"] = digest(draft)
    issue = review_issue(draft)
    if issue:
        raise ValueError(issue)
    return draft


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", help="Optional source key; normally inferred")
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--input", type=Path, help="One candidate file")
    inputs.add_argument("--queue", type=Path, help="Discovery queue containing the candidate")
    parser.add_argument("--id", help="Candidate ID when using --queue")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--level", choices=[name.lower() for name in PLAY_LEVELS], required=True)
    parser.add_argument("--reason", required=True, help="Person's fact and difficulty review note")
    parser.add_argument("--surname", help="Optional reviewed, unambiguous surname")
    parser.add_argument("--surname-reason", help="Why this surname is unambiguous for this question")
    args = parser.parse_args()
    if bool(args.queue) != bool(args.id):
        parser.error("Use --id with --queue.")
    input_path = args.input or args.queue
    if input_path.resolve() == args.output.resolve():
        parser.error("The reviewed draft must not overwrite its candidate or queue.")
    if args.queue:
        with queue_lock(args.queue):
            document = load_discovery_queue(args.queue)
            matches = [item for item in document["candidates"] if item.get("id") == args.id]
            if len(matches) != 1 or args.id in document["decisions"]:
                raise ValueError("Candidate is missing, ambiguous or already resolved.")
            candidate = matches[0]
    else:
        candidate = json.loads(args.input.read_text(encoding="utf-8"))
    source_id = args.source or candidate.get("sourceId") or next(
        (key for key, value in SOURCES.items() if value == candidate.get("source")), None)
    source = resolve_source(source_id, candidate.get("source"))
    with queue_lock(args.output):
        if args.output.exists():
            raise ValueError("Choose a new output file.")
        draft = prepare_reviewed_candidate(candidate, source_id, published_page(source),
                                           [name.lower() for name in LEVELS].index(args.level), args.reason,
                                           surname=args.surname, surname_reason=args.surname_reason)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="utf-8", newline="\n") as handle:
            json.dump({"version": 1, "drafts": [draft]}, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
    print("Prepared a reviewed draft; no question was imported.")


if __name__ == "__main__":
    main()
