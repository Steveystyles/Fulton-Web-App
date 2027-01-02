"""Generate and publish only verifiable football lists. No model supplies answers."""
from collections import Counter
from contextlib import closing
import hashlib
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3

import daily_challenge as game
from tools import football_archive as archive, player_archive, scottish_records
from tools.challenge_difficulty import RUBRIC, count_based_reason, validate_assessment
from tools.draft_daily_challenge import approve, digest
from tools.maintain_challenge_bank import (ROOT, TARGET, answer_overlap, forecast, game_today, load_queue,
                                            queue_issue, queue_lock, read_snapshots, save_queue, write_review_report)

LAUNCH = ROOT / "deploy" / "name-as-many.json"
BATCH = 8
CLUB_FEATS = ("-own-goal", "-two-clubs", "-short-brace", "-losing-brace")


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
        "Write short UK football list questions from these checked briefs. Use 'Name the clubs...', "
        "'Name the players...', 'Name the only player...' or 'Name the countries...' and a final full stop. "
        "Lead with the shared achievement. Keep each supplied achievement exactly as written "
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
            source = player_archive if item["id"].startswith(player_archive.PREFIX) else archive
            if item["id"].startswith(scottish_records.PREFIX):
                source = scottish_records
            check = source.reconstruct(item, pages)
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
        "For player questions consider the fame of the players and how memorable the matches were. "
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
        if item.get("format") == "single" and game.play_label(assessment["level"]) != "Hard":
            if held is not None:
                held.append({"id": key, "reason": "Unique record needs a Hard rating."})
            continue
        item["level"] = game.LEVELS.index(game.play_label(assessment["level"]))
        if check.get("kind") in (player_archive.KIND, scottish_records.KIND):
            item["explanation"] = "\n".join(check["records"][a["name"]] for a in item["answers"])
            if check.get("corroborationSource"):
                item["sources"] = [{"answer": a["name"], "url": check["corroborationSource"]} for a in item["answers"]]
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


def player_batch(questions, queue, pages, start, limit=BATCH):
    """Choose varied player facts from closed competitions, independently of team supply."""
    known = {q["id"] for q in questions}
    known.update(d["question"]["id"] for d in queue["drafts"])
    known.update(h["id"] for h in queue.get("held", []))
    end = start.year if start.month >= 8 else start.year - 1
    editions = [("PL", year, False) for year in range(end - 1, max(2019, end - 7), -1)]
    if end > player_archive.PL_LAST_SEASON:
        editions.append(("PL", player_archive.PL_LAST_SEASON, True))
    editions += [(code, max(y for y in sizes if y <= end), True) for code, sizes in player_archive.EDITION_SIZES.items()]
    candidates = []
    errors = []
    for code, year, career in editions:
        try:
            records = player_archive.candidates(code, year, pages, career=career)
        except (OSError, ValueError) as error:
            errors.append(f"{code} {year}: {str(error)[:100]}")
            continue
        candidates.extend(q for q, _ in records.values() if q["id"] not in known and distinct(q, questions)
                          and (career or q["topic"].endswith(CLUB_FEATS)))
    queue["playerSourceErrors"] = errors
    result = []
    history = [*questions, *(d["question"] for d in queue["drafts"] if not queue_issue(d))]
    topics = Counter(q["topic"].split("-players-")[-1] for q in history if game.player_record(q))
    competitions = Counter(game.topic_family(q["topic"]) for q in history if game.player_record(q))
    editions_used = Counter()
    club_uses = Counter()
    club_names = set(player_archive.TRIO_CLUBS).union(*player_archive.RIVALS)
    groups = {q["id"]: {club for club in club_names if club in q["prompt"]}
              for q in candidates if "-career-clubs-" in q["id"]}
    for item in history:
        if "-career-clubs-" in item["id"]:
            club_uses.update(club for club in club_names if club in item["prompt"])
    order = {item["id"]: i for i, item in enumerate(candidates)}

    def rank(item):
        rule = item["topic"].split("-players-")[-1]
        family = game.topic_family(item["topic"])
        clubs = groups.get(item["id"], ())
        return ((family == "premier") != prefer_clubs, topics[rule],
                not clubs if family == "premier" else False, item.get("format") == "single",
                sum(club_uses[club] for club in clubs), order[item["id"]] if clubs else 0,
                editions_used[family, item["scopeNote"]], competitions[family], -int(item["id"].split("-")[3]),
                item["id"])
    while candidates and len(result) < limit:
        club_count = sum(q["topic"].startswith("premier-") for q in result)
        prefer_clubs = club_count <= len(result) - club_count
        item = min(candidates, key=rank)
        candidates.remove(item)
        if item.get("format") == "single" and any(q.get("format") == "single" for q in result):
            continue
        if any(item["topic"].endswith(suffix) and any(q["topic"].endswith(suffix) for q in result)
               for suffix in ("-both-ends", "-four-editions", "-two-finals", "-losing-brace", "-short-brace")):
            continue
        if distinct(item, result):
            result.append(item)
            club_uses.update(groups.get(item["id"], ()))
            topics[item["topic"].split("-players-")[-1]] += 1
            family = game.topic_family(item["topic"])
            competitions[family] += 1
            editions_used[family, item["scopeNote"]] += 1
    return result


def player_supply(questions, snapshots, queue):
    """Count distinct unseen player pools, keeping review drafts separate from live stock."""
    used = {game.answer_set(q) for pair in snapshots.values() for q in pair}
    live = {game.answer_set(q) for q in questions if game.player_record(q)} - used
    pending = {game.answer_set(d["question"]) for d in queue["drafts"]
               if game.player_record(d["question"]) and not queue_issue(d)} - used - live
    return len(live), len(pending)


def stage_players(questions, snapshots, queue, writer, today, checkpoint):
    """Prepare a review batch only. The worker never imports player drafts."""
    pages = {}
    # Keep the original reviews for audit and recheck ambiguous wording before further drafting.
    rewrites = [d for d in queue["drafts"] if d["question"]["id"].startswith(player_archive.PREFIX)
                and "at both ends" in d["question"]["prompt"].casefold()]
    if rewrites and "playerBatch" not in queue:
        batch = []
        for draft in rewrites:
            key = draft["question"]["id"]
            _, _, code, year, rule = key.split("-", 4)
            records = player_archive.candidates(code, int(year), pages, career=rule.startswith("career-"))
            item, check = records[key]
            if check != draft["factCheck"] or item["answers"] != draft["question"]["answers"]:
                raise ValueError("The player record changed during the wording review.")
            batch.append(item)
        queue["playerBatch"] = batch
        queue.setdefault("supersededPlayerDrafts", []).extend(rewrites)
        queue["drafts"] = [d for d in queue["drafts"] if d not in rewrites]
        checkpoint()
    # Preserve the original trial for audit, outside the pending review list.
    retired = [d for d in queue["drafts"] if d["question"]["id"].startswith(player_archive.PREFIX)
               and "-career-" not in d["question"]["id"] and not d["question"]["topic"].endswith(CLUB_FEATS)]
    if retired:
        queue.setdefault("supersededPlayerDrafts", []).extend(retired)
        queue["drafts"] = [d for d in queue["drafts"] if d not in retired]
        checkpoint()
    live, pending = player_supply(questions, snapshots, queue)
    missing = TARGET["football"] - live - pending
    known = {q["id"] for q in questions}
    known.update(d["question"]["id"] for d in queue["drafts"])
    known.update(h["id"] for h in queue.get("held", []))
    scottish = {scottish_records.PREFIX + key for key in scottish_records.SOURCES} - known
    if "playerBatch" not in queue and scottish:
        batch = [item for item, _ in scottish_records.candidates(pages).values()
                 if item["id"] in scottish and distinct(item, questions)]
        if batch:
            queue["playerBatch"] = batch
            checkpoint()
    if missing <= 0 and "playerBatch" not in queue:
        return
    if "playerBatch" not in queue:
        queue["playerBatch"] = player_batch(questions, queue, pages, today, min(missing, BATCH))
        checkpoint()
    batch = queue["playerBatch"]
    if not batch:
        queue.pop("playerBatch")
        queue["playerSourceErrors"].append("No unused player records in this pass.")
        return
    held = []
    drafts = draft_batch(batch, pages, writer, held=held)
    existing = [*questions, *(d["question"] for d in queue["drafts"] if not queue_issue(d))]
    for draft in drafts:
        issue = queue_issue(draft)
        if not issue and not distinct(draft["question"], existing):
            issue = "Player list already covered."
        if issue:
            held.append({"id": draft["question"]["id"], "reason": issue})
        else:
            queue["drafts"].append(draft)
            existing.append(draft["question"])
    queue.setdefault("held", []).extend(held)
    queue.pop("playerBatch")
    checkpoint()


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
    live, pending = player_supply(questions, snapshots, queue)
    status["players"] = {"fresh": live, "awaitingReview": pending, "target": TARGET["football"]}
    path = path.with_name("challenge-status.json")
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(status, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)
    if error:
        error["failures"] = failures


def maintain(database, path, writer, *, review_players=False):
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
            def checkpointed(role, prompt, schema):
                key = hashlib.sha256(prompt.encode()).hexdigest()
                responses = queue.setdefault("responses", {})
                if key not in responses:
                    responses[key] = writer(role, prompt, schema)
                    save_queue(path, queue)
                return responses[key]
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
                elif review_players:
                    stage_players(questions, snapshots, queue, checkpointed, today, lambda: save_queue(path, queue))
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
