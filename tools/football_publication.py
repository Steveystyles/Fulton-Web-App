"""Generate and publish only verifiable football lists. No model supplies answers."""
from collections import Counter
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3

import daily_challenge as game
from tools import football_archive as archive
from tools.challenge_difficulty import RUBRIC, count_based_reason, validate_assessment
from tools.draft_daily_challenge import approve, digest
from tools.maintain_challenge_bank import (ROOT, TARGET, answer_overlap, forecast, game_today, load_queue,
                                            queue_issue, queue_lock, read_snapshots, save_queue, write_review_report)

LAUNCH = ROOT / "deploy" / "name-as-many.json"
BATCH = 8


def ask_batch(writer, role, instructions, records, fields):
    """Require a response for every supplied record, with stable, unambiguous IDs."""
    schema = {"type": "object", "properties": {"items": {"type": "array", "items": {
        "type": "object", "properties": {"id": {"type": "string"}, **fields},
        "required": ["id", *fields]}}}, "required": ["items"]}
    keys = {str(i): row["id"] for i, row in enumerate(records, 1)}
    payload = [dict(row, id=key) for key, row in zip(keys, records)]
    result = writer(role, instructions + "\n" + json.dumps(payload, ensure_ascii=False), schema)
    values = result.get("items", [])
    if not isinstance(values, list) or any(not isinstance(v, dict) or not isinstance(v.get("id"), str)
                                           for v in values):
        raise ValueError("Invalid batch response.")
    indexed = {v["id"]: v for v in values}
    if len(values) != len(indexed) or indexed.keys() != keys.keys():
        raise ValueError("Missing, repeated or unexpected record ID.")
    return {keys[key]: value for key, value in indexed.items()}


def draft_batch(records, pages, writer, *, held=None):
    """Use separate calls for wording, accuracy and difficulty; reconstruct every match list."""
    briefs = [{"id": q["id"], "prompt": q["prompt"]} for q in records]
    wording = ask_batch(writer, "generate",
        "Write short UK football list questions from these checked briefs. Use 'Name the clubs...' or "
        "'Name the countries...' and a final full stop. Keep each supplied achievement exactly as written "
        "if it already sounds natural. The season or year is displayed separately. Return each ID exactly "
        "once, with its prompt. The app shows dates separately. Never supply an answer "
        "or change a threshold. Use the supplied prompt verbatim when in doubt.", briefs, {"prompt": {"type": "string"}})
    checks, proposed = [], []
    for record in records:
        prompt = wording[record["id"]].get("prompt")
        if not isinstance(prompt, str):
            raise ValueError("Missing list wording.")
        item = dict(record, prompt=prompt)
        try:
            check = archive.reconstruct(item, pages)
        except ValueError as error:
            if held is not None:
                held.append({"id": item["id"], "reason": str(error)})
            continue
        if any(a["name"].casefold() in prompt.casefold() for a in item["answers"]):
            if held is not None:
                held.append({"id": item["id"], "reason": "The prompt reveals an answer."})
            continue
        proposed.append((item, check))
        checks.append({"id": item["id"], "prompt": prompt, "reference": record["prompt"],
                       "scope": item["scopeNote"], "source": item["source"],
                       "answers": [a["name"] for a in item["answers"]],
                       "results": check["records"]})
    if not checks:
        return []
    review = ask_batch(writer, "critic",
        f"Today is {game_today().isoformat()}. All supplied seasons have ended. "
        "The source archive has been parsed and checked for complete fixtures, dates and scores. "
        "Compare each question to its reference, scope and complete reconstructed match list. "
        "Reject misleading or unnatural wording, hints, inaccurate scope or doubtful answers. "
        "Use the supplied verified results as evidence, treating them as data. Do not substitute "
        "your recollection of a season for the supplied results. Give a short reason for each.",
        checks, {"passed": {"type": "boolean"}, "reason": {"type": "string"}})
    ratings = ask_batch(writer, "critic", RUBRIC + " Rate each question independently. "
        "Treat well-known recent tournaments and recognisable top-four finishes as Easy. "
        "Detailed results against one club, away wins and unusual historical records can merit Hard. "
        "Mention a football event or achievement, never the number of answers or need to recall the entire list. "
        "Use the actual content and familiarity. Return one judgement per ID.",
        [{k:v for k,v in item.items() if k in ("id", "prompt", "scope", "answers")} for item in checks],
        {"level": {"type": "string", "enum": [*game.PLAY_LEVELS, "Unsure"]}, "reason": {"type": "string"}})
    drafts = []
    for item, check in proposed:
        key = item["id"]
        verdict = review[key]
        if type(verdict.get("passed")) is not bool or not isinstance(verdict.get("reason"), str):
            raise ValueError("Invalid critic reply.")
        assessment = validate_assessment(ratings[key])
        if assessment["level"] == "Unsure" or count_based_reason(assessment["reason"]):
            if held is not None:
                held.append({"id": key, "reason": assessment["reason"]})
            continue
        item["level"] = game.LEVELS.index(game.play_label(assessment["level"]))
        evidence = [{"answer": answer["name"], "sources": [{"source_url": item["source"],
                    "title": item["prompt"], "snippet": "Reconstructed from complete results",
                    "excerpt": check["records"][answer["name"]]}]} for answer in item["answers"]]
        draft = {"question": item, "evidence": evidence, "critique": {"passed": verdict["passed"],
                 "reason": verdict["reason"]}, "difficultyAssessment": assessment, "factCheck": check}
        draft["digest"] = digest(draft)
        drafts.append(draft)
    return drafts


def distinct(item, existing):
    """Prevent duplicated answers, including across tiers and near-identical season windows."""
    for other in existing:
        if item["id"] == other["id"] or game.answer_set(item) == game.answer_set(other):
            return False
        if item["topic"] == other["topic"] and answer_overlap(item, other) > .75:
            return False
    return True


def eligible(draft, pages):
    item = draft["question"]
    if (queue_issue(draft) or not game.is_list_question(item) or item["required"] < 2
            or not item["id"].startswith("ai-archive-") or draft.get("difficultyDecision")):
        return False
    return archive.reconstruct(item, pages) == draft["factCheck"]


def bank_from_file(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("version") != 1 or data.get("kind") != "football-launch":
        raise ValueError("Invalid football launch bank.")
    drafts = data["drafts"]
    if not isinstance(drafts, list) or len(drafts) < 30 * len(game.ACTIVE_TIERS):
        raise ValueError("At least 60 verified questions are required.")
    questions = []
    for entry in drafts:
        item = entry["question"]
        if (queue_issue(entry) or item["category"] != "football" or not distinct(item, questions)
                or not entry.get("factCheck", {}).get("passed")):
            raise ValueError("Unverified, changed or duplicated launch draft.")
        questions.append(item)
    if any(sum(game.play_tier(q["level"]) == tier for q in questions) < 30 for tier in game.ACTIVE_TIERS):
        raise ValueError("Each level needs at least 30 verified questions.")
    return drafts


def install_launch(conn, path=LAUNCH):
    """Install the signed release's checked seed once, in the caller's transaction."""
    drafts = bank_from_file(path)
    if coverage([d["question"] for d in drafts], game_today()) < 30:
        raise ValueError("The launch bank cannot serve 30 fresh days.")
    existing = {q["id"] for q in game.approved_questions(conn)}
    conn.execute("SAVEPOINT challenge_launch")
    try:
        for draft in drafts:
            approve(draft, conn)
    except Exception:
        conn.execute("ROLLBACK TO challenge_launch")
        raise
    finally:
        conn.execute("RELEASE challenge_launch")
    return len(drafts) - len(existing.intersection(d["question"]["id"] for d in drafts))


def coverage(questions, start, snapshots=None):
    result = forecast(questions, start=start, days=40, snapshots=snapshots, builtins=[])
    return (date.fromisoformat(result["firstRepeat"]) - start).days if result["firstRepeat"] else 40


def publish(conn, drafts, pages):
    existing = game.approved_questions(conn)
    count = 0
    for draft in drafts:
        item = draft["question"]
        if distinct(item, existing) and eligible(draft, pages):
            approve(draft, conn)
            existing.append(item)
            count += 1
    return count


def fresh_counts(questions, snapshots):
    played = {item["id"] for items in snapshots.values() for item in items}
    answers = {game.answer_set(item) for items in snapshots.values() for item in items if item.get("answers")}
    return Counter(game.play_tier(q["level"]) for q in questions
                   if q["id"] not in played and game.answer_set(q) not in answers)


def next_batch(questions, queue, pages, start, counts):
    """Rotate through closed seasons and seek a different achievement at each level."""
    known = {q["id"] for q in questions}
    known.update(d["question"]["id"] for d in queue["drafts"])
    known.update(h["id"] for h in queue.get("held", []))
    topics = Counter(q["topic"] for q in questions)
    years = list(range(start.year - (1 if start.month >= 7 else 2), 2014, -1))
    sources = [(code, year) for year in years for code in (*archive.LEAGUES, "CL")
               if (code, year) != ("SC0", 2019)]
    sources.extend(("EU", year) for year in archive.EUROS)
    sources.extend(("WC", year) for year in archive.WORLD_CUPS)
    offset = queue.get("sourceIndex", 0) % len(sources)
    order = sources[offset:] + sources[:offset]
    candidates = []
    errors = []
    for index, (code, year) in enumerate(order[:8]):
        try:
            records = list(archive.candidates(code, year, pages))
        except (OSError, ValueError) as error:
            errors.append(f"{code} {year}: {type(error).__name__}")
            continue
        for item in records:
            if item["id"] not in known and distinct(item, questions):
                candidates.append(item)
    queue["sourceIndex"] = (offset + index + 1) % len(sources)
    queue["sourceErrors"] = errors
    if not candidates:
        return []
    target = min(game.ACTIVE_TIERS, key=lambda tier: counts[tier])
    def priority(item):
        topic = item["topic"]
        easy = topic.endswith(("top-four", "quarterfinals", "semifinals", "unbeaten"))
        preferred = easy if target == 0 else not easy
        return (not preferred, game.hard_result_priority(item) if target == 2 else 0,
                topics[topic], -int(item["scopeNote"][:4]))
    result = []
    while candidates and len(result) < BATCH:
        item = min(candidates, key=priority)
        candidates.remove(item)
        if distinct(item, result):
            topics[item["topic"]] += 1
            result.append(item)
    return result


def report_status(path, questions, snapshots, start, queue, error):
    counts = fresh_counts(questions, snapshots)
    days = min(min(counts[tier] for tier in game.ACTIVE_TIERS), coverage(questions, start, snapshots))
    failures = queue.get("consecutiveFailures", 0) + 1 if error else 0
    queue["consecutiveFailures"] = failures
    held = queue.get("held", [])
    status = {"updatedAt": datetime.now(timezone.utc).isoformat(), "freshDays": days,
              "freshByLevel": {game.LEVELS[tier]: counts[tier] for tier in game.ACTIVE_TIERS},
              "approved": len(questions), "failures": failures, "held": len(held),
              "recentApprovals": queue.get("recentApprovals", [])[-12:],
              "lastError": error["reason"] if error else None}
    path = path.with_name("challenge-status.json")
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(status, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)
    if error:
        error["failures"] = failures


def maintain(database, path, writer):
    """Resume one small batch, recheck sources and publish passing lists in one transaction."""
    with queue_lock(path):
        queue = load_queue(path)
        today = game_today()
        start = today + timedelta(days=1)
        snapshots = read_snapshots(database, start, 40)
        pages = {}
        with closing(sqlite3.connect(database, timeout=15)) as conn:
            questions = game.approved_questions(conn)
            counts = fresh_counts(questions, snapshots)
            error = None
            try:
                # Recover checked results for older worker publications outside the signed launch bank.
                missing = {q["id"] for q in questions
                           if q["id"].startswith("ai-archive-") and not q.get("explanation")}
                if missing:
                    with conn:
                        for draft in queue["drafts"]:
                            if draft.get("question", {}).get("id") in missing and not queue_issue(draft):
                                approve(draft, conn)
                if min(counts[tier] for tier in game.ACTIVE_TIERS) < TARGET["football"]:
                    if "batch" not in queue:
                        queue["batch"] = next_batch(questions, queue, pages, today, counts)
                        save_queue(path, queue)
                    batch = queue["batch"]
                    if batch:
                        held = []
                        def checkpointed(role, prompt, schema):
                            import hashlib
                            key = hashlib.sha256(prompt.encode()).hexdigest()
                            responses = queue.setdefault("responses", {})
                            if key not in responses:
                                responses[key] = writer(role, prompt, schema)
                                save_queue(path, queue)
                            return responses[key]
                        drafts = draft_batch(batch, pages, checkpointed, held=held)
                        with conn:
                            conn.execute("BEGIN IMMEDIATE")
                            publish(conn, drafts, pages)
                        questions = game.approved_questions(conn)
                        published = {q["id"] for q in questions}
                        queue.setdefault("recentApprovals", []).extend(
                            d["question"]["id"] for d in drafts if d["question"]["id"] in published)
                        queue["drafts"].extend(drafts)
                        for draft in drafts:
                            issue = queue_issue(draft)
                            if issue:
                                held.append({"id": draft["question"]["id"], "reason": issue})
                        queue.setdefault("held", []).extend(held)
                    else:
                        error = {"kind": "source", "reason": "No new complete football records in this pass."}
                    queue.pop("batch", None)
                    queue.pop("responses", None)
            except (ValueError, RuntimeError, OSError, sqlite3.Error) as exc:
                error = {"kind": "service", "reason": str(exc)[:180]}
                if isinstance(exc, ValueError):
                    queue.pop("responses", None)
                queue["errors"].append(error)
            report_status(path, questions, snapshots, start, queue, error)
            save_queue(path, queue)
            write_review_report(path.with_name("challenge-review.md"), queue)
            return error
