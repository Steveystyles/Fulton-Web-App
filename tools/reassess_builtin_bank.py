"""Prepare difficulty suggestions for the built-in bank; never alter game data."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re

import daily_challenge as challenge
from daily_challenge_bank import pool_bank
from tools.challenge_difficulty import assess_difficulty
from tools.maintain_challenge_bank import configured_writer, markdown_text, queue_lock

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ASSESSMENTS = ROOT / "data" / "challenge-builtin-difficulty-assessments.json"
DEFAULT_REPORT = ROOT / "data" / "challenge-builtin-difficulty-review.md"


def question_digest(item):
    return hashlib.sha256(json.dumps(item, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def load(path):
    if not path.exists():
        return {"version": 1, "kind": "built-in-difficulty-review", "assessments": [], "errors": []}
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("version") != 1 or data.get("kind") != "built-in-difficulty-review":
        raise ValueError("Unsupported built-in difficulty review file.")
    return data


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def balanced_order(items):
    """Interleave levels and categories so early reviews cover the whole game."""
    groups = {(level, category): [] for level in challenge.ACTIVE_TIERS for category in ("football", "general")}
    for item in items:
        groups[(challenge.play_tier(item["level"]), item["category"])].append(item)
    result = []
    for index in range(max((len(group) for group in groups.values()), default=0)):
        for group in groups.values():
            if index < len(group):
                result.append(group[index])
    return result


def reassess(items, data, request, limit, checkpoint):
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Limit must be between 1 and 100.")
    challenge.validate_bank(items)
    known = {(entry["id"], entry["questionDigest"]) for entry in data["assessments"]}
    count = 0
    for item in balanced_order(items):
        identity = (item["id"], question_digest(item))
        if identity in known:
            continue
        try:
            assessment = assess_difficulty(item, request)
        except (ValueError, RuntimeError, OSError) as error:
            detail = str(error)
            status = re.search(r"\bHTTP (\d{3})\b", detail)
            quota = ", daily quota exceeded" if "daily quota exceeded" in detail.casefold() else ""
            code = f", HTTP {status.group(1)}" if status else ""
            data["errors"] = [*data["errors"][-99:], {"id": item["id"],
                              "kind": "service" if isinstance(error, (RuntimeError, OSError)) else "candidate",
                              "reason": f"Assessment stopped ({type(error).__name__}{code}{quota})."}]
            data["errorCount"] = data.get("errorCount", 0) + 1
            checkpoint(data)
            return count
        data["assessments"].append({"id": item["id"], "questionDigest": identity[1],
                                    "previousLevel": item["level"], "assessment": assessment,
                                    "assessedAt": datetime.now(timezone.utc).isoformat()})
        known.add(identity)
        count += 1
        checkpoint(data)
        if count == limit:
            break
    return count


def write_report(path, items, data):
    by_identity = {(entry["id"], entry["questionDigest"]): entry for entry in data["assessments"]}
    lines = ["# Built-in Daily Challenge difficulty review", "",
             "Suggestions are subjective, do not verify the facts, and do not change the live bank. "
             "Check each question, its source and suggested difficulty before accepting a change.", ""]
    for item in items:
        entry = by_identity.get((item["id"], question_digest(item)))
        assessment = entry["assessment"] if entry else {}
        lines.extend([f"## {markdown_text(item['prompt'])}", "",
                      f"**Current tag:** {challenge.LEVELS[challenge.play_tier(item['level'])]}  ",
                      f"**Suggested tag:** {markdown_text(challenge.play_label(assessment.get('level', 'Awaiting assessment')))}  ",
                      f"**Reason:** {markdown_text(assessment.get('reason', 'Not yet assessed'))}  ",
                      f"**Source:** <{item['source']}>  ",
                      f"**ID:** `{item['id']}`", "",
                      "**Answers:** " + ", ".join(markdown_text(answer["name"]) for answer in item["answers"]), ""])
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text("\n".join(lines), encoding="utf-8")
    os.replace(temporary, path)


def assess_file(output, report, writer, *, limit=1):
    """Assess at most limit built-in questions, preserving existing snapshots."""
    if output.resolve() == report.resolve():
        raise ValueError("Review data and report must use different files.")
    with queue_lock(output):
        data, items = load(output), pool_bank()
        previous_errors = data.get("errorCount", 0)
        count = reassess(items, data, writer, limit, lambda value: save(output, value))
        write_report(report, items, data)
    issue = data["errors"][-1] if data.get("errorCount", 0) > previous_errors else None
    return count, issue


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("status", "assess"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=3)
    args = parser.parse_args()
    if args.output.resolve() == args.report.resolve():
        parser.error("Review data and report must use different files.")
    with queue_lock(args.output):
        data, items = load(args.output), pool_bank()
        previous_errors = data.get("errorCount", 0)
        if args.command == "assess":
            reassess(items, data, configured_writer(), args.limit, lambda value: save(args.output, value))
        write_report(args.report, items, data)
    current = {(entry["id"], entry["questionDigest"]) for entry in data["assessments"]}
    counts = Counter(item["category"] for item in items if (item["id"], question_digest(item)) in current)
    print(f"Assessed {sum(counts.values())} of {len(items)} current built-in questions; no game data changed.")
    if args.command == "assess" and data.get("errorCount", 0) > previous_errors:
        print(data["errors"][-1]["reason"])
        raise SystemExit(1)


if __name__ == "__main__":
    main()
