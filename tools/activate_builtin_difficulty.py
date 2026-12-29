"""Store personally reviewed built-in tags after a coverage check; never import questions."""
import argparse
from contextlib import closing
from datetime import date, timedelta
import json
from pathlib import Path
import sqlite3

import daily_challenge as challenge
from tools.maintain_challenge_bank import forecast, game_today
from tools.preview_builtin_difficulty import reviewed_bank
from tools.review_builtin_difficulty import load_decisions


def apply_reviewed_decisions(conn, decisions, start, *, days=30):
    """Append reviewed decisions atomically only if the reviewed bank can fill future days."""
    if conn.in_transaction:
        raise ValueError("Finish the current transaction before applying difficulty decisions.")
    if not decisions or not 1 <= days <= 365:
        raise ValueError("At least one decision and a valid forecast length are required.")
    start = date.fromisoformat(start) if isinstance(start, str) else start
    if not isinstance(start, date):
        raise ValueError("Invalid forecast date.")
    try:
        conn.execute("BEGIN IMMEDIATE")
        latest = {item["id"]: item for item in challenge.latest_builtin_decisions(conn)}
        original_latest = dict(latest)
        seen = set()
        for decision in decisions:
            if not isinstance(decision, dict) or not isinstance(decision.get("id"), str) or decision["id"] in seen:
                raise ValueError("Incoming decisions must have unique question IDs.")
            seen.add(decision["id"])
            # Validate each decision even when it replaces an older review.
            reviewed_bank(challenge.pool_bank(), [decision])
            latest[decision["id"]] = decision
        bank = reviewed_bank(challenge.pool_bank(), list(latest.values()))
        first = (start - timedelta(days=30)).isoformat()
        end = (start + timedelta(days=days)).isoformat()
        snapshots = {day: json.loads(data) for day, data in conn.execute(
            "SELECT game_date, questions_json FROM daily_challenge_days WHERE game_date >= ? AND game_date < ?",
            (first, end))}
        history = {day: data for day, data in snapshots.items() if day < start.isoformat()}
        approved = [item for item in challenge.approved_questions(conn) if item.get("difficultyReviewed") is True]
        # Existing future snapshots must not mask a lack of new-question coverage.
        forecast(approved, start=start, days=days, snapshots=history, builtins=bank)
        projected = forecast(approved, start=start, days=days, snapshots=snapshots, builtins=bank)
        inserted = 0
        for decision in decisions:
            serialized = json.dumps(decision, ensure_ascii=False, sort_keys=True)
            prior = conn.execute("SELECT decision_json FROM daily_challenge_difficulty_reviews WHERE decision_digest=?",
                                 (decision["digest"],)).fetchone()
            if prior and json.loads(prior[0]) != decision:
                raise ValueError("A stored difficulty decision digest conflicts with this decision.")
            if prior and original_latest.get(decision["id"], {}).get("digest") != decision["digest"]:
                raise ValueError("An older difficulty decision cannot replace a newer review.")
            if not prior:
                conn.execute("INSERT INTO daily_challenge_difficulty_reviews "
                             "(question_id, decision_digest, decision_json) VALUES (?, ?, ?)",
                             (decision["id"], decision["digest"], serialized))
                inserted += 1
        conn.commit()
        return {"inserted": inserted, "reviewedQuestions": len(bank), "forecast": projected}
    except Exception:
        conn.rollback()
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--decisions", type=Path, required=True)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--start-date", help="ISO date for the coverage check")
    parser.add_argument("--apply", action="store_true", required=True, help="Explicitly store the reviewed decisions")
    args = parser.parse_args()
    if not args.decisions.is_file() or not args.database.is_file():
        parser.error("Existing decision and challenge database files are required.")
    if not 30 <= args.days <= 365:
        parser.error("Activation requires a coverage check of at least 30 days.")
    document = load_decisions(args.decisions)
    with closing(sqlite3.connect(args.database.resolve().as_uri() + "?mode=rw", uri=True)) as conn:
        result = apply_reviewed_decisions(conn, document["decisions"],
                                          date.fromisoformat(args.start_date) if args.start_date else game_today(),
                                          days=args.days)
    print(f"Stored {result['inserted']} reviewed difficulty decisions; existing snapshots and questions were not changed.")
    print("The reviewed bank still requires explicit configuration before new days use it.")


if __name__ == "__main__":
    main()
