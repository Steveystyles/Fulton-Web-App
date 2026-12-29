"""Preview a human-reviewed built-in bank without altering questions or snapshots."""
import argparse
from contextlib import closing
from copy import deepcopy
from datetime import date
from pathlib import Path
import sqlite3

import daily_challenge as challenge
from daily_challenge_bank import pool_bank
from tools.challenge_difficulty import validate_assessment
from tools.maintain_challenge_bank import forecast, game_today, read_snapshots
from tools.reassess_builtin_bank import question_digest
from tools.review_builtin_difficulty import decision_digest, load_decisions


def reviewed_bank(items, decisions):
    """Return reviewed copies only; reject stale or malformed decisions."""
    challenge.validate_bank(items)
    by_id = {item["id"]: item for item in items}
    result, seen = [], set()
    for decision in decisions:
        if not isinstance(decision, dict) or decision.get("digest") != decision_digest(decision):
            raise ValueError("A difficulty decision changed after review.")
        identifier = decision.get("id")
        item = by_id.get(identifier)
        if (item is None or identifier in seen or decision.get("questionDigest") != question_digest(item)
                or decision.get("previousLevel") != item["level"]):
            raise ValueError("A difficulty decision is missing, duplicated or stale.")
        level, reason = decision.get("level"), decision.get("reason")
        if type(level) is not int or level not in range(4) or not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 500:
            raise ValueError("A difficulty decision has an invalid level or reason.")
        validate_assessment(decision.get("assessment"))
        revised = deepcopy(item)
        revised["level"] = level
        result.append(revised)
        seen.add(identifier)
    challenge.validate_bank(result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--decisions", type=Path, required=True)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--start-date", help="ISO date for the preview")
    args = parser.parse_args()
    if not args.decisions.is_file():
        parser.error("The decision file must already exist.")
    if not args.database.is_file():
        parser.error("An existing challenge database is required to include its snapshots.")
    if not 1 <= args.days <= 365:
        parser.error("--days must be between 1 and 365.")
    bank = reviewed_bank(pool_bank(), load_decisions(args.decisions)["decisions"])
    try:
        with closing(sqlite3.connect(args.database.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
            conn.execute("SELECT 1 FROM daily_challenge_days LIMIT 1")
    except sqlite3.Error:
        parser.error("The database does not contain Daily Challenge snapshots.")
    start = date.fromisoformat(args.start_date) if args.start_date else game_today()
    snapshots = read_snapshots(args.database, start, args.days)
    try:
        result = forecast([], start=start, days=args.days, snapshots=snapshots, builtins=bank)
    except ValueError as error:
        print(f"Reviewed bank cannot fill the preview yet: {error}")
        raise SystemExit(1)
    print(f"Reviewed built-in questions: {len(bank)}; next {result['days']} days have {result['repeats']} repeats.")
    print("Preview only: no questions, difficulty tags or snapshots were changed.")


if __name__ == "__main__":
    main()
