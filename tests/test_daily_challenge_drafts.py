import sqlite3
import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import daily_challenge
import daily_quiz
import quiz_evidence
from tools.football_results import TOPICS, VARIETY, results_question
from tools.draft_daily_challenge import search_evidence
from tools.draft_daily_challenge import approve, challenge_provider_config, digest, main, make_draft, reviewable, run_football_trial, select_approval_drafts


class ChallengeDraftTests(unittest.TestCase):
    def setUp(self):
        mocked = patch("tools.draft_daily_challenge.assess_difficulty",
                       side_effect=lambda q, request: {"level": daily_challenge.LEVELS[q["level"]],
                                                       "reason": "Test assessment"})
        mocked.start()
        self.addCleanup(mocked.stop)

    def test_difficulty_mismatch_blocks_approval(self):
        with patch("tools.draft_daily_challenge.assess_difficulty",
                   return_value={"level": "Easy", "reason": "A well-known final"}):
            draft = make_draft(3, "football", self.request_football, self.fail,
                               index=TOPICS.index("fa-cup-finalists"))
        self.assertFalse(reviewable(draft))
        draft["difficultyAssessment"]["level"] = "Expert"
        self.assertFalse(reviewable(draft))

    def test_football_critic_is_instructed_to_use_recorded_results(self):
        def writer(role, prompt, schema):
            if role == "generate":
                return {"prompt": prompt.splitlines()[-1]}
            self.assertIn("Do not replace a documented result with", prompt)
            self.assertIn("separate published-results check", prompt)
            return {"passed": True, "reason": "Consistent with the supplied record"}
        draft = make_draft(2, "football", writer, self.fail, index=TOPICS.index("fa-cup-finalists"))
        self.assertTrue(reviewable(draft))

    def test_single_final_is_held_even_when_the_critic_passes(self):
        from tools.draft_daily_challenge import review_issue
        for topic in ("fa-cup-finalists", "euro-quarterfinals"):
            with self.subTest(topic=topic):
                draft = make_draft(3, "football", self.request_football, self.fail, index=TOPICS.index(topic))
                self.assertIn("single final", review_issue(draft))

    def test_approval_rejects_ambiguous_or_repeated_ids(self):
        first = {"question": {"id": "one"}}
        second = {"question": {"id": "two"}}
        self.assertEqual(select_approval_drafts({"drafts": [first, second]}, ["two", "one"]),
                         [second, first])
        with self.assertRaisesRegex(ValueError, "duplicate question IDs"):
            select_approval_drafts({"drafts": [first, first]}, ["one"])
        with self.assertRaisesRegex(ValueError, "requested more than once"):
            select_approval_drafts({"drafts": [first]}, ["one", "one"])
        with self.assertRaisesRegex(ValueError, "not found"):
            select_approval_drafts({"drafts": [first]}, ["missing"])

    def test_batch_approval_rolls_back_if_a_later_draft_fails(self):
        valid = make_draft(1, "general", self.request, self.search)
        invalid = json.loads(json.dumps(valid))
        invalid["question"]["id"] = "changed-after-review"
        with tempfile.TemporaryDirectory() as directory:
            database, drafts = Path(directory) / "quiz.db", Path(directory) / "drafts.json"
            with closing(sqlite3.connect(database)) as conn:
                daily_challenge.initialize_database(conn)
                conn.commit()
            drafts.write_text(json.dumps({"version": 1, "drafts": [valid, invalid]}), encoding="utf-8")
            args = ["drafts", "approve", "--input", str(drafts), "--database", str(database),
                    "--id", valid["question"]["id"], "--id", invalid["question"]["id"]]
            with patch("sys.argv", args), self.assertRaises(SystemExit) as error:
                main()
            self.assertEqual(error.exception.code, 1)
            with closing(sqlite3.connect(database)) as conn:
                self.assertEqual(daily_challenge.approved_questions(conn), [])

    def test_ai_writes_only_wording_for_all_twenty_pools(self):
        calls = []
        def writer(role, prompt, schema):
            calls.append(role)
            if role == "generate":
                self.assertEqual(list(schema["properties"]), ["prompt"])
                return {"prompt": prompt.splitlines()[-1].replace("Name as many ", "Name as many of the ", 1),
                        "answers": [{"name": "Invented"}]}
            return {"passed": True, "reason": "Reviewed"}

        with closing(sqlite3.connect(":memory:")) as db:
            db.row_factory = sqlite3.Row
            daily_challenge.initialize_database(db)
            for i, topic in enumerate(VARIETY):
                day = f"2026-12-{i+1:02}"
                questions = []
                for level in range(4):
                    index = TOPICS.index(topic)
                    draft = make_draft(level, "football", writer, self.fail, index=index)
                    q = draft["question"]
                    original, evidence = results_question(level, index)
                    self.assertNotEqual(q["prompt"], original["prompt"])
                    self.assertEqual(q["answers"], original["answers"])
                    self.assertEqual(draft["evidence"], evidence)
                    self.assertEqual(q["required"], len(q["answers"]))
                    questions.append(q)
                db.execute("INSERT INTO daily_challenge_days VALUES (?,?)", (day, json.dumps(questions)))
                for level, q in enumerate(questions):
                    key = daily_challenge.public_id(day, q)
                    for j, answer in enumerate(reversed(q["answers"])):
                        result = daily_challenge.submit(db, 1, day, key, answer["name"])
                        self.assertEqual(result["feedback"], "correct")
                        if j == 0:
                            alias = next(iter(answer["aliases"]), answer["name"].lower())
                            again = daily_challenge.submit(db, 1, day, key, alias)
                            self.assertEqual(again["feedback"], "duplicate")
                    self.assertEqual(result["score"], (1, 3, 6, 10)[level])
        self.assertEqual(calls, ["generate", "critic"] * 20)

    def test_wrong_scope_target_and_spoilers_rejected_before_critic(self):
        for text in ("Name five English teams.", "Name as many clubs as you can in 1901.",
                     "Name as many clubs as you can including Wigan Athletic in 2012–13."):
            with self.assertRaises(ValueError):
                make_draft(3, "football", lambda *args: {"prompt": text}, self.fail, index=TOPICS.index("fa-cup-finalists"))

    def test_same_dates_cannot_change_football_result_type(self):
        original, _ = results_question(2, TOPICS.index("premier-relegation"))
        altered = original["prompt"].replace("relegated", "promoted")
        with self.assertRaisesRegex(ValueError, "competition or result type"):
            make_draft(2, "football", lambda *args: {"prompt": altered}, self.fail,
                       index=TOPICS.index("premier-relegation"))

    def test_critic_pass_does_not_override_deterministic_review_gate(self):
        draft = make_draft(1, "football", self.request_football, self.fail,
                           index=TOPICS.index("fa-cup-finalists"))
        draft["question"]["prompt"] = draft["question"]["prompt"].rstrip(".")
        draft["digest"] = digest(draft)
        self.assertFalse(reviewable(draft))
        with closing(sqlite3.connect(":memory:")) as conn:
            daily_challenge.initialize_database(conn)
            with self.assertRaises(ValueError):
                approve(draft, conn)

    @staticmethod
    def request_football(role, prompt, schema):
        return {"prompt": prompt.splitlines()[-1]} if role == "generate" else {"passed": True, "reason": "Pass"}

    def test_shared_boots_and_duplicate_seasons(self):
        q, _ = results_question(0, TOPICS.index("premier-boot"))
        names = {a["name"]: a["aliases"] for a in q["answers"]}
        self.assertEqual(len(names), 15)
        self.assertTrue({"Son Heung-min", "Sadio Mané", "Pierre-Emerick Aubameyang"} <= names.keys())
        self.assertIn("Salah", names["Mohamed Salah"])
        self.assertNotIn("Mo Salah", names["Mohamed Salah"])
        self.assertEqual(names["Cristiano Ronaldo"], [])
        self.assertEqual(names["Erling Haaland"], [])
        self.assertEqual(names["Son Heung-min"], ["Heung Min Son"])
        self.assertFalse(any("FC" in alias for aliases in names.values() for alias in aliases))

    def test_surname_is_removed_when_record_contains_another_matching_player(self):
        from tools.football_results import player_aliases
        self.assertIn("Kane", player_aliases("Harry Kane"))
        with patch.dict(VARIETY["premier-boot"][3], {2025: "Another Kane"}):
            self.assertNotIn("Kane", player_aliases("Harry Kane"))

    def test_old_player_aliases_cannot_bypass_the_review_gate(self):
        draft = make_draft(0, "football", self.request_football, self.fail,
                           index=TOPICS.index("premier-boot"))
        ronaldo = next(a for a in draft["question"]["answers"] if a["name"] == "Cristiano Ronaldo")
        ronaldo["aliases"].append("Ronaldo")
        draft["factCheck"] = {"passed": True}
        draft["digest"] = digest(draft)
        self.assertFalse(reviewable(draft))
        with closing(sqlite3.connect(":memory:")) as db:
            daily_challenge.initialize_database(db)
            with self.assertRaises(ValueError):
                approve(draft, db)
            self.assertEqual(daily_challenge.approved_questions(db), [])

    def test_player_answers_accept_full_names_and_selected_surnames(self):
        question, _ = results_question(0, TOPICS.index("premier-boot"))
        question["id"] = "ai-" + question["id"]
        with closing(sqlite3.connect(":memory:")) as db:
            daily_challenge.initialize_database(db)
            db.execute("INSERT INTO daily_challenge_days VALUES (?,?)", ("2026-12-01", json.dumps([question])))
            key = daily_challenge.public_id("2026-12-01", question)
            for guess in ("Ronaldo", "CR7", "Haaland", "Mo Salah"):
                self.assertEqual(daily_challenge.submit(db, 1, "2026-12-01", key, guess)["feedback"], "incorrect")
            for guess in ("Cristiano Ronaldo", "Erling Haaland", "Salah", "Luis Suarez", "Heung Min Son"):
                self.assertEqual(daily_challenge.submit(db, 1, "2026-12-01", key, guess)["feedback"], "correct")

    def test_incomplete_tie_or_repeated_finalist_blocks_review(self):
        for topic, year, row in (("premier-boot", 2019, "Mohamed Salah"),
                                 ("fa-cup-finalists", 2020, "Arsenal|Arsenal")):
            with patch.dict(VARIETY[topic][-1], {year: row}):
                with self.assertRaisesRegex(ValueError, "Incomplete"):
                    make_draft(0, "football", self.fail, self.fail, index=TOPICS.index(topic))

    def test_missing_season_stops_before_review(self):
        with patch.dict("tools.football_results.WINNERS", {2014: ()}):
            with self.assertRaisesRegex(ValueError, "Missing winner"):
                make_draft(0, "football", self.fail, self.fail)

    def test_evidence_prefers_matching_article_to_unrelated_web_results(self):
        article = {"source_url": "https://en.wikipedia.org/wiki/Lev_Yashin",
                   "snippet": "Lev Yashin won the award in 1963."}
        with patch.object(quiz_evidence, "collect_wikipedia_question_evidence", return_value=[article]), \
                patch.object(quiz_evidence, "collect_question_evidence") as web:
            self.assertEqual(search_evidence({"correct_answer": "Lev Yashin"}), [article])
            web.assert_not_called()

    def test_evidence_falls_back_on_mismatch_or_unavailable_search(self):
        unrelated = {"source_url": "https://example.org/", "title": "Local exhaust ventilation"}
        with patch.object(quiz_evidence, "collect_wikipedia_question_evidence",
                          side_effect=[[unrelated], quiz_evidence.EvidenceSearchUnavailable("offline")]), \
                patch.object(quiz_evidence, "collect_question_evidence", return_value=[]) as web:
            for _ in range(2):
                self.assertEqual(search_evidence({"correct_answer": "Lev Yashin"}), [])
            self.assertEqual(web.call_count, 2)

    def test_challenge_provider_takes_precedence_without_changing_quiz_settings(self):
        settings = {"CHALLENGE_GEMINI_API_KEY": "challenge-key", "CHALLENGE_GEMINI_MODEL": "challenge-model",
                    "CHALLENGE_GEMINI_CRITIC_MODEL": "challenge-critic", "GEMINI_API_KEY": "quiz-key",
                    "AI_PROVIDER": "gemini", "AI_GENERATOR_MODEL": "quiz-model"}
        with patch.dict("os.environ", settings, clear=True):
            config = challenge_provider_config()
            self.assertEqual((config.gemini_api_key, config.generator_model, config.critic_model),
                             ("challenge-key", "challenge-model", "challenge-critic"))
            self.assertEqual(daily_quiz.QuizConfig.from_env().gemini_api_key, "quiz-key")

    def test_quiz_configuration_is_available_when_challenge_key_missing(self):
        with patch.dict("os.environ", {"GEMINI_API_KEY": "quiz-key"}, clear=True):
            self.assertEqual(challenge_provider_config().gemini_api_key, "quiz-key")

    def test_challenge_critic_defaults_to_the_generator(self):
        with patch.dict("os.environ", {"CHALLENGE_GEMINI_API_KEY": "challenge-key", "CHALLENGE_GEMINI_MODEL": "challenge-model"}, clear=True):
            self.assertEqual(challenge_provider_config().critic_model, "challenge-model")

    def request(self, role, prompt, schema):
        if role == "critic":
            return {"passed": True, "reason": "All answers are supported."}
        return {"prompt": "Name as many planets in our Solar System as you can.", "topic": "planets",
                "explanation": "These planets orbit the Sun.",
                "answers": [{"name": name, "aliases": []} for name in
                            ("Mercury", "Venus", "Earth", "Mars", "Jupiter", "Saturn", "Uranus", "Neptune")]}

    def search(self, probe):
        return [{"source_url": "https://science.nasa.gov/solar-system/", "title": "Solar System",
                 "snippet": probe["correct_answer"], "excerpt": ""}]

    def test_readable_topic_becomes_identifier(self):
        def request(role, prompt, schema):
            result = self.request(role, prompt, schema)
            if role == "generate":
                result["topic"] = " Solar  System History "
            return result

        draft = make_draft(1, "general", request, self.search)
        self.assertEqual(draft["question"]["topic"], "solar-system-history")

    def test_draft_requires_evidence_and_passing_unchanged_review(self):
        draft = make_draft(1, "general", self.request, self.search)
        self.assertEqual(len(draft["evidence"]), 8)
        with closing(sqlite3.connect(":memory:")) as conn:
            daily_challenge.initialize_database(conn)
            approve(draft, conn)
            self.assertEqual(len(daily_challenge.approved_questions(conn)), 1)
            draft["question"]["prompt"] = "Changed after review."
            with self.assertRaises(ValueError):
                approve(draft, conn)

    def test_shared_source_outranks_unrelated_name_match(self):
        def search(probe):
            if probe["correct_answer"] == "Mercury":
                return [{"source_url": "https://example.org/metal", "title": "Mercury"}]
            return [{"source_url": "https://example.org/planets",
                     "snippet": "Solar System planets include Mercury and " + probe["correct_answer"]}]

        draft = make_draft(1, "general", self.request, search)
        self.assertEqual(draft["question"]["source"], "https://example.org/planets")
        self.assertEqual(len(draft["evidence"][0]["sources"]), 2)

    def test_missing_evidence_fails_closed(self):
        with self.assertRaises(ValueError):
            make_draft(1, "general", self.request, lambda probe: [])

    def test_trial_covers_each_level_and_keeps_critic_rejections(self):
        calls = []
        def draft(level, category, request, search, *, index):
            calls.append((level, category))
            return {"question": {"prompt": f"Question {len(calls)}"}, "critique": {"passed": len(calls) != 1}}
        checkpoints = []
        with patch("tools.draft_daily_challenge.make_draft", side_effect=draft):
            result = run_football_trial(self.request, self.search, lambda doc: checkpoints.append(len(doc["drafts"])))
        self.assertEqual(calls, [(level, "football") for level in daily_challenge.ACTIVE_TIERS for _ in range(5)])
        self.assertEqual(result["summary"]["passed"], 9)
        self.assertEqual(result["summary"]["rejected"], 1)
        self.assertFalse(result["summary"]["aborted"])
        self.assertEqual(checkpoints[-1], 10)

    def test_trial_stops_on_service_failure_and_keeps_partial_results(self):
        first = {"question": {"prompt": "First question"}, "critique": {"passed": True}}
        with patch("tools.draft_daily_challenge.make_draft", side_effect=[first, RuntimeError("private details")]):
            result = run_football_trial(self.request, self.search, lambda doc: None)
        self.assertTrue(result["summary"]["aborted"])
        self.assertEqual(result["summary"]["attempted"], 2)
        self.assertEqual(len(result["drafts"]), 1)
        self.assertNotIn("private details", str(result["errors"]))

    def test_trial_rejects_duplicate_prompts(self):
        duplicate = {"question": {"prompt": "Same question"}, "critique": {"passed": True}}
        with patch("tools.draft_daily_challenge.make_draft", return_value=duplicate):
            result = run_football_trial(self.request, self.search, lambda doc: None)
        self.assertEqual(result["summary"]["passed"], 1)
        self.assertEqual(result["summary"]["rejected"], 9)


if __name__ == "__main__":
    unittest.main()
