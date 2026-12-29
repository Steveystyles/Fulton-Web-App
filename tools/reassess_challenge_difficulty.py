"""Reassess existing drafts without modifying or importing the review queue."""
import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from tools.challenge_difficulty import assess_difficulty, validate_assessment
from tools.draft_daily_challenge import digest
from tools.maintain_challenge_bank import configured_writer, load_queue, queue_lock, write_review_report


def save(path, document):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def reassess(queue, output, request, limit):
    """Checkpoint results against the exact reviewed draft, stopping on service errors."""
    if not 1 <= limit <= 100:
        raise ValueError("Limit must be between 1 and 100.")
    document = json.loads(output.read_text(encoding="utf-8")) if output.exists() else {
        "version": 1, "kind": "challenge-difficulty-assessments", "assessments": []}
    if document.get("version") != 1 or document.get("kind") != "challenge-difficulty-assessments":
        raise ValueError("Unsupported assessment file.")
    existing = {(item["id"], item["draftDigest"]) for item in document["assessments"]}
    count = 0
    for entry in queue["drafts"]:
        if entry.get("digest") != digest(entry) or entry.get("critique", {}).get("passed") is not True:
            continue
        question = entry["question"]
        if question["category"] == "football" and entry.get("factCheck", {}).get("passed") is not True:
            continue
        identity = (question["id"], entry["digest"])
        if identity in existing:
            continue
        try:
            assessment = assess_difficulty(question, request)
        except (ValueError, RuntimeError, OSError) as error:
            document["lastError"] = f"Assessment stopped ({type(error).__name__})."
            save(output, document)
            return count
        document["assessments"].append({"id": identity[0], "draftDigest": identity[1],
                                        "previousLevel": question["level"], "assessment": assessment,
                                        "assessedAt": datetime.now(timezone.utc).isoformat()})
        document.pop("lastError", None)
        save(output, document)
        existing.add(identity)
        count += 1
        if count >= limit:
            break
    return count


def apply_assessments(queue, assessments):
    """Attach saved suggestions only to the exact draft that was assessed."""
    by_draft = {}
    for record in assessments:
        key = record["id"], record["draftDigest"]
        value = validate_assessment(record["assessment"])
        if key in by_draft and by_draft[key] != (record["previousLevel"], value):
            raise ValueError("Conflicting assessments for the same draft.")
        by_draft[key] = record["previousLevel"], value
    applied = 0
    for entry in queue["drafts"]:
        question = entry["question"]
        key = question["id"], entry.get("digest")
        if (key not in by_draft or "difficultyAssessment" in entry or entry.get("digest") != digest(entry)
                or entry.get("critique", {}).get("passed") is not True
                or question["level"] != by_draft[key][0]
                or (question["category"] == "football" and entry.get("factCheck", {}).get("passed") is not True)):
            continue
        entry["difficultyAssessment"] = by_draft[key][1]
        entry["digest"] = digest(entry)
        applied += 1
    return applied


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--queue", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=2)
    parser.add_argument("--replay", type=Path, help="Saved assessments JSON to apply to a new review queue")
    args = parser.parse_args()
    if args.queue.resolve() == args.output.resolve():
        parser.error("The assessment output must not overwrite the queue.")
    if args.replay:
        document = json.loads(args.replay.read_text(encoding="utf-8"))
        if document.get("kind") != "challenge-difficulty-assessments" or document.get("version") != 1:
            parser.error("Unsupported assessment file.")
        queue = load_queue(args.queue)
        applied = apply_assessments(queue, document["assessments"])
        with queue_lock(args.output):
            if args.output.suffix != ".json" or args.output.with_suffix(".md").exists():
                parser.error("Choose a new JSON output with an unused report name.")
            args.output.parent.mkdir(parents=True, exist_ok=True)
            with args.output.open("x", encoding="utf-8") as handle:
                json.dump(queue, handle, indent=2, ensure_ascii=False)
            ready = write_review_report(args.output.with_suffix(".md"), queue, only_ready=True)
        print(f"Recovered {applied} assessments. {ready} questions passed the current review checks.")
        return
    with queue_lock(args.output):
        count = reassess(load_queue(args.queue), args.output, configured_writer(), args.limit)
    print(f"Assessed {count} drafts; no questions were imported.")


if __name__ == "__main__":
    main()
