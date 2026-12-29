"""Record a person's difficulty decision for a built-in question; do not apply it."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path

from daily_challenge import LEVELS, PLAY_LEVELS
from daily_challenge_bank import pool_bank
from tools.challenge_difficulty import validate_assessment
from tools.maintain_challenge_bank import queue_lock
from tools.reassess_builtin_bank import load as load_assessments, question_digest


def decision_digest(decision):
    fields = {key: value for key, value in decision.items() if key != "digest"}
    return hashlib.sha256(json.dumps(fields, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def make_decision(question, assessment, level, reason):
    if (type(level) is not int or level not in range(4) or not isinstance(reason, str)
            or not 1 <= len(reason.strip()) <= 500):
        raise ValueError("A reviewed difficulty and reason are required.")
    if (assessment.get("id") != question["id"]
            or assessment.get("questionDigest") != question_digest(question)
            or assessment.get("previousLevel") != question["level"]):
        raise ValueError("Assessment does not match the current built-in question.")
    suggestion = validate_assessment(assessment.get("assessment"))
    decision = {"id": question["id"], "questionDigest": question_digest(question),
                "previousLevel": question["level"], "level": level, "reason": reason.strip(),
                "assessment": suggestion, "reviewedAt": datetime.now(timezone.utc).isoformat()}
    decision["digest"] = decision_digest(decision)
    return decision


def load_decisions(path):
    if not path.exists():
        return {"version": 1, "kind": "built-in-difficulty-decisions", "decisions": []}
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("version") != 1 or data.get("kind") != "built-in-difficulty-decisions":
        raise ValueError("Unsupported built-in difficulty decision file.")
    return data


def save_decision(path, decision):
    with queue_lock(path):
        data = load_decisions(path)
        if any(row["id"] == decision["id"] and row["questionDigest"] == decision["questionDigest"]
               for row in data["decisions"]):
            raise ValueError("This question version already has a difficulty decision.")
        data["decisions"].append(decision)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assessments", type=Path, required=True)
    parser.add_argument("--id", required=True)
    parser.add_argument("--level", choices=[name.lower() for name in PLAY_LEVELS], required=True)
    parser.add_argument("--reason", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.assessments.resolve() == args.output.resolve():
        parser.error("Decisions must not overwrite the assessment file.")
    questions = [item for item in pool_bank() if item["id"] == args.id]
    if len(questions) != 1:
        raise ValueError("Built-in question ID is missing or ambiguous.")
    assessments = [row for row in load_assessments(args.assessments)["assessments"]
                   if row["id"] == args.id and row["questionDigest"] == question_digest(questions[0])]
    if len(assessments) != 1:
        raise ValueError("Current question needs exactly one matching assessment.")
    decision = make_decision(questions[0], assessments[0], [name.lower() for name in LEVELS].index(args.level), args.reason)
    save_decision(args.output, decision)
    print("Recorded a review decision; no game data or question bank changed.")


if __name__ == "__main__":
    main()
