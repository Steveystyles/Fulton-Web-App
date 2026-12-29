from copy import deepcopy
from contextlib import closing
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import daily_challenge as challenge
from tools.activate_builtin_difficulty import apply_reviewed_decisions, main
from tools.maintain_challenge_bank import inventory, maintenance_banks
from tools.reassess_builtin_bank import question_digest
from tools.review_builtin_difficulty import make_decision


def item(level, category):
    return {"id": f"{level}-{category}", "level": level, "category": category, "topic": f"topic-{level}",
            "prompt": "Name as many finalists as you can.", "required": 2, "mode": "pool",
            "answers": [{"name": f"Team {level} A", "aliases": []}, {"name": f"Team {level} B", "aliases": []}],
            "source": "https://example.org/finals"}


def decision(question, level):
    assessment = {"id": question["id"], "questionDigest": question_digest(question),
                  "previousLevel": question["level"], "assessment": {"level": "Hard", "reason": "Specific"}}
    return make_decision(question, assessment, level, "Reviewed the level")


class BuiltInActivationTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        challenge.initialize_database(self.db)
        self.db.commit()
        self.items = [item(level, category) for level in range(4) for category in ("football", "general")]
        self.decisions = [decision(q, 3 - q["level"]) for q in self.items]
        self.patch = patch.object(challenge, "pool_bank", return_value=self.items)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def tearDown(self):
        self.db.close()

    def test_reviewed_selection_preserves_existing_snapshot(self):
        old = deepcopy([self.items[0], self.items[2], self.items[4], self.items[7]])
        self.db.execute("INSERT INTO daily_challenge_days VALUES (?,?)", ("2026-12-21", json.dumps(old)))
        self.db.commit()
        result = apply_reviewed_decisions(self.db, self.decisions, "2026-12-22", days=4)
        self.assertEqual(result["inserted"], 8)
        self.assertEqual(result["reviewedQuestions"], 8)
        with patch.dict("os.environ", {"CHALLENGE_REVIEWED_BUILTINS": "1"}):
            self.assertEqual(challenge.current_questions(self.db, "2026-12-21"), old)
            new = challenge.current_questions(self.db, "2026-12-22")
        self.assertEqual([q["level"] for q in new], [0, 1, 2])
        self.assertTrue(all(q["level"] == max(0, 2 - int(q["id"][0])) for q in new))

    def test_insufficient_or_tampered_decisions_are_not_partially_stored(self):
        with self.assertRaises(ValueError):
            apply_reviewed_decisions(self.db, self.decisions[:1], "2026-12-22", days=2)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM daily_challenge_difficulty_reviews").fetchone()[0], 0)
        bad = deepcopy(self.decisions)
        bad[-1]["level"] = 1
        with self.assertRaises(ValueError):
            apply_reviewed_decisions(self.db, bad, "2026-12-22", days=2)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM daily_challenge_difficulty_reviews").fetchone()[0], 0)

    def test_future_snapshots_do_not_hide_insufficient_reviewed_coverage(self):
        snapshot = [self.items[0], self.items[2], self.items[4], self.items[7]]
        self.db.execute("INSERT INTO daily_challenge_days VALUES (?,?)", ("2026-12-22", json.dumps(snapshot)))
        self.db.commit()
        with self.assertRaises(ValueError):
            apply_reviewed_decisions(self.db, self.decisions[:1], "2026-12-22", days=1)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM daily_challenge_difficulty_reviews").fetchone()[0], 0)

    def test_opt_in_excludes_legacy_approved_questions_without_a_reviewed_tag(self):
        apply_reviewed_decisions(self.db, self.decisions, "2026-12-22", days=2)
        legacy = dict(self.items[0], id="legacy-approved")
        challenge.store_approved(self.db, legacy)
        self.db.commit()
        original = challenge.select_questions
        with patch.dict("os.environ", {"CHALLENGE_REVIEWED_BUILTINS": "1"}), \
             patch.object(challenge, "select_questions", wraps=original) as selected:
            challenge.current_questions(self.db, "2026-12-22")
        self.assertEqual(selected.call_args.args[2], [])

    def test_reapplying_current_decisions_is_idempotent(self):
        apply_reviewed_decisions(self.db, self.decisions, "2026-12-22", days=2)
        result = apply_reviewed_decisions(self.db, self.decisions, "2026-12-22", days=2)
        self.assertEqual(result["inserted"], 0)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM daily_challenge_difficulty_reviews").fetchone()[0], 8)

    def test_older_decision_cannot_replace_newer_review(self):
        apply_reviewed_decisions(self.db, self.decisions, "2026-12-22", days=2)
        question = self.items[0]
        entry = {"id": question["id"], "questionDigest": question_digest(question),
                 "previousLevel": question["level"], "assessment": {"level": "Hard", "reason": "Specific"}}
        newer = make_decision(question, entry, self.decisions[0]["level"], "Reviewed again")
        apply_reviewed_decisions(self.db, [newer], "2026-12-22", days=2)
        with self.assertRaisesRegex(ValueError, "older difficulty decision"):
            apply_reviewed_decisions(self.db, [self.decisions[0]], "2026-12-22", days=2)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM daily_challenge_difficulty_reviews").fetchone()[0], 9)
        current = {row["id"]: row for row in challenge.latest_builtin_decisions(self.db)}
        self.assertEqual(current[question["id"]]["digest"], newer["digest"])

    def test_stale_reviews_fail_closed_for_new_days_but_preserve_old_snapshots(self):
        old = deepcopy([self.items[0], self.items[2], self.items[4], self.items[7]])
        self.db.execute("INSERT INTO daily_challenge_days VALUES (?,?)", ("2026-12-21", json.dumps(old)))
        self.db.commit()
        apply_reviewed_decisions(self.db, self.decisions, "2026-12-22", days=2)
        changed = deepcopy(self.items)
        changed[0]["prompt"] += " Changed."
        with patch.object(challenge, "pool_bank", return_value=changed), \
             patch.dict("os.environ", {"CHALLENGE_REVIEWED_BUILTINS": "1"}):
            self.assertEqual(challenge.current_questions(self.db, "2026-12-21"), old)
            with self.assertRaisesRegex(ValueError, "stale"):
                challenge.current_questions(self.db, "2026-12-22")

    def test_maintenance_uses_the_same_reviewed_bank_as_the_live_selector(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "quiz.db"
            with closing(sqlite3.connect(path)) as db:
                challenge.initialize_database(db)
                db.commit()
                apply_reviewed_decisions(db, self.decisions, "2026-12-22", days=2)
                challenge.store_approved(db, dict(self.items[0], id="legacy"))
                challenge.store_approved(db, dict(self.items[2], id="reviewed", difficultyReviewed=True))
                db.commit()
            with patch.dict("os.environ", {"CHALLENGE_REVIEWED_BUILTINS": "1"}):
                builtins, approved = maintenance_banks(path)
            self.assertEqual(len(builtins), 8)
            self.assertEqual([q["id"] for q in approved], ["reviewed"])
            live, _, counts, _ = inventory(approved, {"drafts": []}, builtins=builtins)
            self.assertEqual(len(live), 9)
            self.assertEqual(sum(counts.values()), 9)

    def test_activation_command_requires_explicit_apply_and_keeps_snapshots(self):
        with tempfile.TemporaryDirectory() as directory:
            database, decisions = Path(directory) / "quiz.db", Path(directory) / "decisions.json"
            snapshot = [self.items[0], self.items[2], self.items[4], self.items[7]]
            with closing(sqlite3.connect(database)) as db:
                challenge.initialize_database(db)
                db.execute("INSERT INTO daily_challenge_days VALUES (?,?)", ("2026-12-21", json.dumps(snapshot)))
                db.commit()
            decisions.write_text(json.dumps({"version": 1, "kind": "built-in-difficulty-decisions",
                                             "decisions": self.decisions}), encoding="utf-8")
            args = ["activate", "--database", str(database), "--decisions", str(decisions), "--start-date", "2026-12-22"]
            with patch("sys.argv", args), self.assertRaises(SystemExit):
                main()
            with closing(sqlite3.connect(database)) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM daily_challenge_difficulty_reviews").fetchone()[0], 0)
            with patch("sys.argv", args + ["--apply"]):
                main()
            with closing(sqlite3.connect(database)) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM daily_challenge_difficulty_reviews").fetchone()[0], 8)
                stored = json.loads(db.execute("SELECT questions_json FROM daily_challenge_days WHERE game_date=?",
                                               ("2026-12-21",)).fetchone()[0])
                self.assertEqual(stored, snapshot)
