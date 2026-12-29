import json
import sqlite3
import unittest
from contextlib import closing
from unittest.mock import patch

import daily_challenge
from tools.draft_daily_challenge import approve, make_single_football_draft, review_single_difficulty, reviewable
from tools.football_facts import verify_football
from tools.maintain_challenge_bank import check_football_draft
from tools.single_football_records import RECORDS


def writer(role, prompt, schema):
    if role == "generate":
        return {"prompt": prompt.splitlines()[-1]}
    return {"passed": True, "reason": "Consistent with the record"}


class SingleFootballRecordTests(unittest.TestCase):
    def setUp(self):
        mocked = patch("tools.draft_daily_challenge.assess_difficulty",
                       return_value={"level": "Expert", "reason": "Specific career detail"})
        mocked.start()
        self.addCleanup(mocked.stop)

    def test_records_need_all_uniqueness_claim_anchors_and_fact_check(self):
        for key, record in RECORDS.items():
            with self.subTest(key=key), closing(sqlite3.connect(":memory:")) as db:
                daily_challenge.initialize_database(db)
                draft = make_single_football_draft(key, writer)
                self.assertTrue(reviewable(draft))
                self.assertEqual(draft["question"]["required"], 1)
                with self.assertRaisesRegex(ValueError, "published-results"):
                    approve(draft, db)
                source = draft["question"]["source"]
                page = " ".join(record["sourceAnchors"])
                check = verify_football(draft["question"], {source: page})
                self.assertTrue(check["passed"])
                with self.assertRaisesRegex(ValueError, "uniqueness"):
                    verify_football(draft["question"], {source: record["sourceAnchors"][0]})

    def test_scope_change_is_rejected_and_a_single_answer_scores(self):
        def changing_writer(role, prompt, schema):
            if role == "generate":
                return {"prompt": prompt.splitlines()[-1].replace("2018", "2021")}
            return {"passed": True, "reason": "ok"}
        with self.assertRaisesRegex(ValueError, "dates or numbers"):
            make_single_football_draft("finnan-career", changing_writer)
        def negating_writer(role, prompt, schema):
            return {"prompt": prompt.splitlines()[-1].replace("player who", "player who did not")}
        with self.assertRaisesRegex(ValueError, "negation"):
            make_single_football_draft("finnan-career", negating_writer)
        draft = make_single_football_draft("giggs-first-21", writer)
        question = draft["question"]
        questions = daily_challenge.select_questions("2026-12-21", {})
        questions[2] = dict(question, level=2, scoring="per-answer")
        self.assertEqual(daily_challenge.daily_units(questions, [0, 0, 1], {}),
                         (1000 * 3 + daily_challenge.weighted_points(q["required"] for q in questions) // 2)
                         // daily_challenge.weighted_points(q["required"] for q in questions))
        with closing(sqlite3.connect(":memory:")) as db:
            daily_challenge.initialize_database(db)
            db.execute("INSERT INTO daily_challenge_days VALUES (?, ?)",
                       ("2026-12-21", json.dumps(questions)))
            response = daily_challenge.submit(db, 1, "2026-12-21",
                                              daily_challenge.public_id("2026-12-21", questions[2]),
                                              "Ryan Giggs")
            self.assertEqual(response["feedback"], "correct")
            self.assertEqual(response["levels"][2]["status"], "completed")
            self.assertEqual(response["solutions"][0]["answers"], ["Ryan Giggs"])

    def test_difficulty_mismatch_still_gets_source_checked_but_cannot_be_imported(self):
        with patch("tools.draft_daily_challenge.assess_difficulty",
                   return_value={"level": "Hard", "reason": "Specific football history"}):
            draft = make_single_football_draft("finnan-career", writer)
        source = draft["question"]["source"]
        page = " ".join(RECORDS["finnan-career"]["sourceAnchors"])
        check_football_draft(draft, {source: page})
        self.assertTrue(draft["factCheck"]["passed"])
        self.assertFalse(reviewable(draft))
        with closing(sqlite3.connect(":memory:")) as db:
            daily_challenge.initialize_database(db)
            with self.assertRaises(ValueError):
                approve(draft, db)
            self.assertEqual(daily_challenge.approved_questions(db), [])

    def test_explicit_difficulty_review_preserves_the_original_and_record(self):
        with patch("tools.draft_daily_challenge.assess_difficulty",
                   return_value={"level": "Hard", "reason": "Specific football history"}):
            draft = make_single_football_draft("finnan-career", writer)
        source = draft["question"]["source"]
        check_football_draft(draft, {source: " ".join(RECORDS["finnan-career"]["sourceAnchors"])})
        original_digest = draft["digest"]
        revised = review_single_difficulty(draft, 3, "Reviewed as specialist knowledge")
        self.assertFalse(reviewable(draft))
        self.assertTrue(reviewable(revised))
        self.assertEqual(revised["difficultyDecision"]["originalDigest"], original_digest)
        self.assertEqual(revised["difficultyAssessment"]["level"], "Hard")
        self.assertEqual(revised["factCheck"], draft["factCheck"])
        revised["difficultyDecision"]["reason"] = "Changed after review"
        self.assertFalse(reviewable(revised))

    def test_difficulty_mismatch_does_not_hide_a_changed_scope(self):
        with patch("tools.draft_daily_challenge.assess_difficulty",
                   return_value={"level": "Hard", "reason": "Specific football history"}):
            draft = make_single_football_draft("finnan-career", writer)
        from tools.draft_daily_challenge import digest, review_issue
        draft["question"]["prompt"] = draft["question"]["prompt"].replace("2018", "2019")
        draft["digest"] = digest(draft)
        self.assertIn("dates or numbers", review_issue(draft, ignore_difficulty=True))
        check_football_draft(draft, {})
        self.assertNotIn("factCheck", draft)
