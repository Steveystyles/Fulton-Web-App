"""Maintain a bounded discovery queue for human review; never import questions."""
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path

from tools.discover_football_facts import SOURCES, discover, resume
from tools.discovery_evidence import resolve_source
from tools.football_facts import published_page
from tools.maintain_challenge_bank import markdown_text, queue_lock
from tools.draft_daily_challenge import reviewable
from daily_challenge_bank import pool_bank
from tools.maintain_challenge_bank import (DEFAULT_PASSING_REPORT, DEFAULT_REPORT, approved, load_queue,
                                          replenish_queue, save_queue, write_review_report)
from tools.search_football_sources import QUERIES, canonical_source, searched_source_id, search_sources
from tools.challenge_difficulty import LEVELS
from daily_challenge import ACTIVE_TIERS, play_label
from tools.maintain_challenge_bank import inventory, maintenance_banks


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DISCOVERY_QUEUE = ROOT / "data" / "challenge-discovery-queue.json"
DEFAULT_DISCOVERY_REPORT = ROOT / "data" / "challenge-discovery-review.md"
MAX_PENDING = 30


def load_discovery_queue(path):
    if not path.exists():
        return {"version": 1, "kind": "football-discovery-queue", "candidates": [], "errors": [], "decisions": {}}
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("version") != 1 or data.get("kind") != "football-discovery-queue":
        raise ValueError("Unsupported football discovery queue.")
    data.setdefault("decisions", {})
    if not isinstance(data["decisions"], dict):
        raise ValueError("Invalid discovery review decisions.")
    return data


def save_discovery_queue(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def write_discovery_report(path, data):
    lines = ["# Football fact discoveries for review", "",
             "These are proposals, not verified answers. Check the full source, scope, aliases and difficulty before approval. Nothing here is imported automatically.", ""]
    for candidate in data["candidates"]:
        item = candidate["question"]
        critique = candidate.get("critique") or {}
        assessment = candidate.get("difficultyAssessment") or {}
        decision = data.get("decisions", {}).get(candidate["id"], {})
        lines.extend([f"## {markdown_text(item['prompt'])}", "",
                      f"**Status:** {markdown_text(decision.get('status', 'Rejected by critic' if critique.get('passed') is False else 'Needs human verification'))}  ",
                      f"**Answer:** {markdown_text(item['answers'][0]['name'])}  ",
                      f"**Suggested difficulty:** {markdown_text(assessment.get('level', 'Not assessed: critic failed' if critique.get('passed') is False else 'Awaiting assessment'))}  ",
                      f"**Requested difficulty:** {markdown_text(candidate.get('requestedLevel', 'Not specified'))}  ",
                      f"**Critic:** {markdown_text('Passed' if critique.get('passed') is True else 'Failed' if critique.get('passed') is False else 'Awaiting review')} — {markdown_text(critique.get('reason', 'No assessment yet'))}  ",
                      f"**Source:** <{candidate['source']}>  ",
                      f"**Publisher date:** {markdown_text(candidate.get('sourceDate', 'Unavailable; check manually'))}  ",
                      f"**Source passage:** {markdown_text(candidate['sourceQuote'])}  ",
                      f"**Candidate:** `{candidate['id']}`", ""])
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text("\n".join(lines), encoding="utf-8")
    os.replace(temporary, path)


def maintain_discovery_queue(path, writer, *, max_pending=MAX_PENDING, fetch=published_page,
                             search=search_sources, previous=(), target_level=None):
    """Attempt or resume one discovery; checkpoint every model stage."""
    if type(max_pending) is not int or not 1 <= max_pending <= 100:
        raise ValueError("Invalid discovery queue limit.")
    with queue_lock(path):
        data = load_discovery_queue(path)
        def checkpoint(candidate):
            old = next((i for i, item in enumerate(data["candidates"]) if item["id"] == candidate["id"]), None)
            if old is None:
                data["candidates"].append(candidate.copy())
            else:
                data["candidates"][old] = candidate.copy()
            data["updatedAt"] = datetime.now(timezone.utc).isoformat()
            save_discovery_queue(path, data)
            write_discovery_report(path.with_name(DEFAULT_DISCOVERY_REPORT.name), data)
        outstanding = [item for item in data["candidates"] if item["id"] not in data["decisions"]
                       and (item.get("critique") or {}).get("passed") is not False]
        pending = next((item for item in outstanding
                        if item.get("critique") is None or
                        (item.get("critique", {}).get("passed") is True and item.get("difficultyAssessment") is None)), None)
        if pending is None and len(outstanding) >= max_pending:
            return data, 0, None
        sources = {url: key for key, url in SOURCES.items()}
        if pending is not None:
            source_id = pending.get("sourceId") or sources.get(pending.get("source"))
            source = resolve_source(source_id, pending.get("source"))
        else:
            counts = Counter(item.get("source") for item in data["candidates"])
            attempts = data.setdefault("sourceAttempts", {})
            if (not isinstance(attempts, dict) or any(type(value) is not int or value < 0 for value in attempts.values())):
                raise ValueError("Invalid discovery source history.")
            source_id, source = None, None
            if sum(attempts.values()) % 4 == 3:
                search_count = data.get("searchAttempts", 0)
                if type(search_count) is not int or search_count < 0:
                    raise ValueError("Invalid discovery search history.")
                try:
                    offset = (search_count // len(QUERIES) % 101) * 4
                    found = search(QUERIES[search_count % len(QUERIES)], offset=offset)
                    known = set(SOURCES.values()) | {item.get("source") for item in data["candidates"]}
                    for candidate_url in found:
                        try:
                            candidate_url = canonical_source(candidate_url)
                        except ValueError:
                            continue
                        if candidate_url not in known:
                            source, source_id = candidate_url, searched_source_id(candidate_url)
                            break
                except (ValueError, RuntimeError, OSError):
                    pass  # The fixed, source-checked catalogue remains available.
                data["searchAttempts"] = search_count + 1
            if source_id is None:
                source_id = min(SOURCES, key=lambda key: (attempts.get(key, 0), counts[SOURCES[key]]))
                source = SOURCES[source_id]
            attempts[source_id] = attempts.get(source_id, 0) + 1
            save_discovery_queue(path, data)
        try:
            page = fetch(source)
        except (ValueError, RuntimeError, OSError) as error:
            issue = {"kind": "source", "reason": f"Source unavailable ({type(error).__name__})."}
            data["errors"] = [*data["errors"][-99:], issue]
            save_discovery_queue(path, data)
            write_discovery_report(path.with_name(DEFAULT_DISCOVERY_REPORT.name), data)
            return data, 1, issue
        try:
            if pending is not None:
                resume(pending, source_id, page, writer, checkpoint)
            else:
                existing = [*previous, *(item["question"]["prompt"] for item in data["candidates"])]
                discover(source_id, page, writer, checkpoint, previous=existing, source_url=source,
                         target_level=target_level)
            return data, 1, None
        except (ValueError, RuntimeError, OSError) as error:
            issue = {"kind": "service" if isinstance(error, (RuntimeError, OSError)) else "candidate",
                     "reason": str(error)[:220]}
            data["errors"] = [*data["errors"][-99:], issue]
            save_discovery_queue(path, data)
            write_discovery_report(path.with_name(DEFAULT_DISCOVERY_REPORT.name), data)
            return data, 1, issue


def resolve_discovery(path, candidate_id, status, reason, *, reviewed_draft=None):
    """Record a human disposition without deleting history or importing anything."""
    if status not in {"reviewed", "dismissed"} or not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 500:
        raise ValueError("A valid human review decision and reason are required.")
    with queue_lock(path):
        data = load_discovery_queue(path)
        matches = [item for item in data["candidates"] if item.get("id") == candidate_id]
        if len(matches) != 1 or candidate_id in data["decisions"]:
            raise ValueError("Candidate is missing, ambiguous or already resolved.")
        candidate = matches[0]
        decision = {"status": status, "reason": reason.strip(),
                    "decidedAt": datetime.now(timezone.utc).isoformat(), "candidateDigest": candidate["digest"]}
        if status == "reviewed":
            review = reviewed_draft.get("discoveryReview", {}) if isinstance(reviewed_draft, dict) else {}
            if (not isinstance(reviewed_draft, dict) or not isinstance(review, dict) or not reviewable(reviewed_draft)
                    or review.get("candidateDigest") != candidate["digest"]
                    or reviewed_draft["question"]["id"] != "ai-" + candidate_id):
                raise ValueError("A matching reviewed draft is required.")
            decision["draftDigest"] = reviewed_draft["digest"]
        data["decisions"][candidate_id] = decision
        save_discovery_queue(path, data)
        write_discovery_report(path.with_name(DEFAULT_DISCOVERY_REPORT.name), data)
        return decision


def choose_discovery_level(queue, discovery, builtins, approved_items):
    """Aim at the smallest reviewed football level; never treat legacy tags as reviewed."""
    reviewed = [item for item in approved_items if item.get("difficultyReviewed") is True]
    _, _, counts, pending = inventory(reviewed, queue, builtins=builtins if builtins is not None else [])
    known_ids = {item["id"] for item in reviewed}
    known_ids.update(entry.get("question", {}).get("id") for entry in queue["drafts"])
    for item in discovery.get("candidates", []):
        if (item.get("id") in discovery.get("decisions", {}) or
                "ai-" + str(item.get("id")) in known_ids or
                (item.get("critique") or {}).get("passed") is not True):
            continue
        level = play_label((item.get("difficultyAssessment") or {}).get("level"))
        if level in LEVELS:
            pending[(ACTIVE_TIERS[LEVELS.index(level)], "football")] += 1
    rotation = sum(discovery.get("sourceAttempts", {}).values()) % len(LEVELS)
    level = min(range(len(LEVELS)), key=lambda i: (counts[(ACTIVE_TIERS[i], "football")] + pending[(ACTIVE_TIERS[i], "football")],
                                                   (i - rotation) % len(LEVELS)))
    return LEVELS[level]


def maintain_source_list(queue_path, database, writer, module, key, label, *, fetch=published_page):
    """Queue one source-reconstructed list and checkpoint each model stage."""
    QUESTION_ID, SOURCE = module.QUESTION_ID, module.SOURCE
    draft, prepare_review_draft = module.draft, module.prepare_review_draft
    pending_key, history_key = key + "Pending", key + "History"

    with queue_lock(queue_path):
        queue = load_queue(queue_path)
        known = {entry.get("question", {}).get("id") for entry in queue["drafts"]}
        known.update(item["id"] for item in approved(database))
        if QUESTION_ID in known:
            return None
        try:
            page = fetch(SOURCE)
        except (ValueError, RuntimeError, OSError) as error:
            issue = {"kind": "source", "reason": f"{label} source unavailable ({type(error).__name__})."}
        else:
            try:
                def checkpoint(result):
                    queue[pending_key] = deepcopy(result)
                    queue["updatedAt"] = datetime.now(timezone.utc).isoformat()
                    save_queue(queue_path, queue)
                result = draft(page, writer, checkpoint, previous=queue.get(pending_key))
                entry = prepare_review_draft(result, page)
                queue["drafts"].append(entry)
                queue.pop(pending_key, None)
                issue = None
            except ValueError as error:
                issue = {"kind": "candidate", "reason": str(error)[:220]}
                pending = queue.pop(pending_key, None)
                if pending is not None:
                    queue.setdefault(history_key, []).append(pending)
            except (RuntimeError, OSError) as error:
                issue = {"kind": "service", "reason": str(error)[:220]}
        if issue:
            queue["errors"].append(issue)
        queue["updatedAt"] = datetime.now(timezone.utc).isoformat()
        save_queue(queue_path, queue)
        write_review_report(queue_path.with_name(DEFAULT_REPORT.name), queue)
        write_review_report(queue_path.with_name(DEFAULT_PASSING_REPORT.name), queue, only_ready=True)
        return issue


def maintain_young_list(queue_path, database, writer, *, fetch=published_page):
    from tools import young_world_cup_pool
    return maintain_source_list(queue_path, database, writer, young_world_cup_pool, "youngList", "Young-scorer", fetch=fetch)


def maintain_champions_list(queue_path, database, writer, *, fetch=published_page):
    from tools import champions_final_scorers_pool
    return maintain_source_list(queue_path, database, writer, champions_final_scorers_pool, "championsList", "Champions scorer", fetch=fetch)


def maintain_list_research(queue_path, writer):
    from tools.maintain_list_research import DEFAULT_QUEUE, maintain
    return maintain(queue_path.with_name(DEFAULT_QUEUE.name), writer)


def enrich_list_research(queue_path):
    from tools.maintain_list_research import DEFAULT_QUEUE
    from tools.research_list_evidence import enrich_one
    try:
        return enrich_one(queue_path.with_name(DEFAULT_QUEUE.name))
    except (ValueError, RuntimeError, OSError):
        return None  # Evidence search must not stop the existing review queue.


def maintain_combined_pass(discovery_path, queue_path, database, writer, *, max_drafts=8):
    """Prepare list questions and occasional reviewed unique records without automatic import."""
    from tools.reassess_builtin_bank import DEFAULT_ASSESSMENTS, DEFAULT_REPORT, assess_file
    last_error = maintain_young_list(queue_path, database, writer)
    if not last_error or last_error.get("kind") != "service":
        list_error = maintain_champions_list(queue_path, database, writer)
        if list_error:
            last_error = list_error
    if not last_error or last_error.get("kind") != "service":
        research_error = maintain_list_research(queue_path, writer)
        if research_error:
            last_error = research_error
    if not last_error or last_error.get("kind") != "service":
        enrich_list_research(queue_path)
    if not last_error or last_error.get("kind") != "service":
        _, difficulty_error = assess_file(DEFAULT_ASSESSMENTS, DEFAULT_REPORT, writer, limit=4)
        if difficulty_error:
            last_error = difficulty_error
    if not last_error or last_error.get("kind") != "service":
        queue, _, new_errors = replenish_queue(queue_path, database, writer, max_drafts)
        if new_errors:
            last_error = queue["errors"][-1]
    return last_error
