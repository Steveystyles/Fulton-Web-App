from copy import deepcopy
from contextlib import closing
import unittest
import json
import sqlite3
import tempfile
from pathlib import Path
from unittest.mock import patch

from tools.maintain_challenge_bank import forecast
from tools.preview_builtin_difficulty import main, reviewed_bank
from tools.reassess_builtin_bank import question_digest
from tools.review_builtin_difficulty import make_decision


def item(level, category):
    return {"id": f"{level}-{category}", "level": level, "category": category, "topic": f"topic-{level}",
            "prompt": "Name as many finalists as you can.", "required": 2, "mode": "pool",
            "answers": [{"name": f"Team {level} A", "aliases": []}, {"name": f"Team {level} B", "aliases": []}],
            "source": "https://example.org/finals"}


class BuiltInPreviewTests(unittest.TestCase):
    def test_reviewed_copies_can_fill_a_forecast_without_changing_originals_or_snapshots(self):
        originals = [item(level, category) for level in range(4) for category in ("football", "general")]
        before = deepcopy(originals)
        decisions = []
        for q in originals:
            entry = {"id": q["id"], "questionDigest": question_digest(q), "previousLevel": q["level"],
                     "assessment": {"level": "Hard", "reason": "Specific record"}}
            decisions.append(make_decision(q, entry, 3 - q["level"], "Reviewed"))
        bank = reviewed_bank(originals, decisions)
        self.assertEqual([q["level"] for q in bank], [3, 3, 2, 2, 1, 1, 0, 0])
        snapshots = {"2026-12-21": deepcopy([originals[0], originals[2], originals[4], originals[7]])}
        saved_snapshots = deepcopy(snapshots)
        result = forecast([], start="2026-12-21", days=4, snapshots=snapshots, builtins=bank)
        self.assertEqual(result["days"], 4)
        self.assertEqual(originals, before)
        self.assertEqual(snapshots, saved_snapshots)

    def test_stale_and_tampered_decisions_are_rejected(self):
        question = item(0, "football")
        entry = {"id": question["id"], "questionDigest": question_digest(question), "previousLevel": 0,
                 "assessment": {"level": "Easy", "reason": "Familiar"}}
        decision = make_decision(question, entry, 0, "Reviewed")
        changed = deepcopy(question)
        changed["prompt"] += " Changed."
        with self.assertRaisesRegex(ValueError, "stale"):
            reviewed_bank([changed], [decision])
        decision["level"] = 3
        with self.assertRaisesRegex(ValueError, "changed"):
            reviewed_bank([question], [decision])

    def test_preview_does_not_create_or_modify_a_database(self):
        with tempfile.TemporaryDirectory() as directory:
            decisions, database = Path(directory) / "decisions.json", Path(directory) / "quiz.db"
            decisions.write_text(json.dumps({"version": 1, "kind": "built-in-difficulty-decisions", "decisions": []}), encoding="utf-8")
            args = ["preview", "--decisions", str(decisions), "--database", str(database)]
            with patch("sys.argv", args), self.assertRaises(SystemExit):
                main()
            self.assertFalse(database.exists())
            with closing(sqlite3.connect(database)) as conn, conn:
                conn.execute("CREATE TABLE unrelated (id INTEGER)")
            before = database.read_bytes()
            with patch("sys.argv", args), self.assertRaises(SystemExit):
                main()
            self.assertEqual(database.read_bytes(), before)
