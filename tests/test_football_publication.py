import json
import sqlite3
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import daily_challenge as game
from tools import football_archive as archive
from tools import football_publication as publication


class FootballPublicationTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.database = Path(folder.name) / "game.db"
        self.queue = Path(folder.name) / "queue.json"
        self.db = sqlite3.connect(self.database)
        self.addCleanup(self.db.close)
        game.initialize_database(self.db)

    def test_release_is_idempotent_and_has_forty_fresh_days(self):
        self.assertEqual(publication.install_launch(self.db), 120)
        self.assertEqual(publication.install_launch(self.db), 0)
        questions = game.approved_questions(self.db)
        self.assertEqual(publication.fresh_counts(questions, {}), {0: 40, 2: 80})
        former_expert = {q["id"] for q in questions if q["level"] == 3}
        played_expert = set()
        player_days = []
        recent = {}
        start = date(2026, 12, 29)
        for offset in range(100):
            day = (start + timedelta(days=offset)).isoformat()
            items = game.select_questions(day, recent, questions, builtins=[])
            self.assertEqual([item["level"] for item in items], [0, 1])
            self.assertEqual(len({game.topic_family(item["topic"]) for item in items}), 2)
            if items[1]["id"] in former_expert:
                played_expert.add(items[1]["id"])
            if game.player_record(items[1]):
                player_days.append(offset)
            if offset < 14:
                self.assertLess(game.hard_result_priority(items[1]), 2)
            self.assertLessEqual(sum(map(game.cup_winners, items)), 1)
            for item in items:
                if item.get("format") == "single" and "last-single" in recent:
                    self.assertGreaterEqual((date.fromisoformat(day) - date.fromisoformat(recent["last-single"])).days, 7)
                for key in (item["id"], game.answer_set(item)):
                    if key in recent:
                        self.assertGreaterEqual(offset, 40)
                        self.assertGreaterEqual((date.fromisoformat(day) - date.fromisoformat(recent[key])).days, 30)
            game.remember_round(recent, day, items)
        self.assertEqual(played_expert, former_expert)
        self.assertEqual(sum(day < 40 for day in player_days), 8)

    def test_launch_rolls_back_on_conflicting_id(self):
        item = publication.bank_from_file(publication.LAUNCH)[-1]["question"]
        game.store_approved(self.db, dict(item, scopeNote="Different scope"))
        with self.assertRaisesRegex(ValueError, "already uses this ID"):
            publication.install_launch(self.db)
        self.assertEqual(len(game.approved_questions(self.db)), 1)

    def test_existing_round_reveals_verified_facts_only_after_finishing(self):
        drafts = publication.bank_from_file(publication.LAUNCH)
        saved = {d["question"]["id"]: dict(d["question"], difficultyReviewed=True) for d in drafts}
        for item in saved.values():
            game.store_approved(self.db, item)
        day = "2026-12-30"
        easy = saved["ai-archive-E0-2024-beat-manchester-city"]
        hard = saved["ai-pool-single-vasovic-losing-finals"]
        original = json.dumps([dict(easy, level=0, scoring="per-answer"), dict(hard, level=1, scoring="per-answer")])
        self.db.execute("INSERT INTO daily_challenge_days VALUES (?, ?)", (day, original))
        self.assertEqual(publication.install_launch(self.db), 0)
        self.assertEqual(self.db.execute("SELECT questions_json FROM daily_challenge_days").fetchone()[0], original)
        before = game.payload(self.db, 1, day)
        self.assertNotIn("Vasović", json.dumps(before, ensure_ascii=False))
        self.assertNotIn("solutions", before)
        result = game.finish(self.db, 1, day, before["questions"][1]["id"])
        self.assertEqual(len(result["solutions"]), 1)
        explanation = result["solutions"][0]["explanation"]
        self.assertIn("Partizan", explanation)
        self.assertIn("Real Madrid came back to win 2–1", explanation)
        self.assertIn("Ajax, who lost 4–1 to AC Milan", explanation)
        self.assertNotIn("solutions", game.payload(self.db, 2, day))
        result = game.finish(self.db, 1, day, before["questions"][0]["id"])
        self.assertIn("Arsenal 5–1 Manchester City", result["solutions"][0]["explanation"])
        approved = {q["id"]: q for q in game.approved_questions(self.db)}
        self.assertTrue(all(q.get("explanation") for q in approved.values()))
        self.assertEqual(approved["ai-archive-CL-2023-away"]["explanation"].splitlines(),
                         ["Paris Saint-Germain 2–3 Barcelona", "Barcelona 1–4 Paris Saint-Germain"])

    def test_shootout_winner_and_clean_sheets_are_separate(self):
        rows = ["World Cup 2022", "▪ Round of 16",
                "18:00 Morocco 0-0 a.e.t. (0-0), 3-0 pen. Spain @ Stadium",
                "18:00 England 1-3 pen. 0-0 a.e.t. (0-0) Portugal @ Stadium"]
        for i in range(2, 16):
            if i in (8, 12):
                rows.append("▪ Quarter-finals" if i == 8 else "▪ Semi-finals")
            first = (i - 2) % 6
            rows.append(f"18:00 Club {first} 2-1 Club {first + 6} @ Stadium")
        matches = archive.tournament_matches("WC", 2022, "\n".join(rows))
        lists = {key: names for key, _, names in archive.tournament_lists("WC", matches)}
        self.assertEqual(lists["shootouts"], {"Morocco", "Portugal"})
        self.assertEqual(lists["clean-sheets"], {"Morocco", "Spain", "Portugal", "England"})

    def test_worker_retries_without_rewriting_or_publishing_unchecked_drafts(self):
        rows = ["Div,Date,HomeTeam,AwayTeam,FTHG,FTAG,FTR,Odds"]
        for home in range(20):
            for away in range(20):
                if home == away:
                    continue
                score = "3,3,D" if (home, away) == (0, 1) else "1,0,H"
                rows.append(f"E0,01/01/2024,Club {home},Club {away},{score},1.2")
        page = "\n".join(rows)
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            archive.league_matches("E0", 2023, "\n".join(rows[:-1]))
        pages = {archive.source_url("E0", 2023): page}
        item = next(q for q in archive.candidates("E0", 2023, pages) if q["id"].endswith("high-draw"))
        calls = []

        def writer(role, prompt, schema):
            calls.append(role)
            if len(calls) == 2:
                raise RuntimeError("Service unavailable")
            if role == "generate":
                return {"items": [{"id": "1", "prompt": item["prompt"]}]}
            if len(calls) == 3:
                return {"items": [{"id": "1", "passed": True, "reason": "The scores match."}]}
            return {"items": [{"id": "1", "level": "Hard", "reason": "An obscure league draw."}]}

        with patch.object(publication, "next_batch", return_value=[item]), \
                patch.object(archive, "pages_for", return_value=page), \
                patch.object(publication, "coverage", return_value=0):
            self.assertEqual(publication.maintain(self.database, self.queue, writer)["failures"], 1)
            self.assertEqual(game.approved_questions(self.db), [])
            self.assertIsNone(publication.maintain(self.database, self.queue, writer))
            self.assertEqual(calls, ["generate", "critic", "critic", "critic"])
            self.assertEqual([q["id"] for q in game.approved_questions(self.db)], [item["id"]])
            self.assertEqual(game.approved_questions(self.db)[0]["explanation"], "Club 0 3–3 Club 1")
            status = json.loads(self.queue.with_name("challenge-status.json").read_text())
            self.assertEqual(status["failures"], 0)
            self.assertEqual(status["recentApprovals"], [item["id"]])
