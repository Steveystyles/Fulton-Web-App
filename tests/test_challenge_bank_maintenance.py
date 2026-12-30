import tempfile
import unittest
import os
import json
import sqlite3
from contextlib import closing
from io import BytesIO
from collections import Counter
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request

import daily_challenge
from tools.football_results import VARIETY, scoped_results_question
from tools.general_records import reference_questions
from tools.draft_daily_challenge import digest, make_general_reference_draft, reviewable
from tools.maintain_challenge_bank import (
    GeminiWriter, NoRedirect, OpenAIWriter, add_trial_drafts, answer_signature, choose_gap,
    configured_writer, forecast, game_today, inventory, load_queue, maintenance_delay, queue_lock,
    narrow_existing_player_aliases, read_snapshots, replenish, replenish_queue, save_queue, select_football_candidate, write_review_report,
)


def review_writer(role, prompt, schema):
    if role == "generate":
        return {"prompt": prompt.splitlines()[-1]}
    return {"passed": True, "reason": "Question and answer list match the supplied records."}


def football_replenish(queue, count, checkpoint):
    with patch("tools.maintain_challenge_bank.forecast",
               return_value={"byLevelCategory": Counter({(0, "football"): 1})}), \
         patch("tools.maintain_challenge_bank.cached_page", return_value=""), \
         patch("tools.maintain_challenge_bank.verify_football",
               side_effect=lambda item, pages: {"passed": True, "source": item["source"],
                                                 "checkedAnswers": len(item["answers"])}):
        return replenish(queue, [], review_writer, count, checkpoint, pages={})


class BankMaintenanceTests(unittest.TestCase):
    def test_hard_unique_answer_candidates_remain_occasional(self):
        from tools.maintain_challenge_bank import football_candidates
        unique, _ = next(football_candidates(2, set(), set(), allow_single=True))
        self.assertEqual(unique["format"], "single")
        self.assertTrue(unique["prompt"].startswith("Name the only "))
        with patch("tools.maintain_challenge_bank.football_candidates", return_value=iter(())) as candidates:
            select_football_candidate(2, [], set(), set())
            self.assertTrue(candidates.call_args.kwargs["allow_single"])
        peers = [{"level": 3, "category": "football", "topic": f"t{i}",
                  "format": "single" if i == 0 else "list"} for i in range(4)]
        with patch("tools.maintain_challenge_bank.football_candidates", return_value=iter(())) as candidates:
            select_football_candidate(2, peers, set(), set())
            self.assertFalse(candidates.call_args.kwargs["allow_single"])

    def setUp(self):
        mocked = patch("tools.draft_daily_challenge.assess_difficulty",
                       side_effect=lambda q, request: {"level": daily_challenge.LEVELS[q["level"]],
                                                       "reason": "Test assessment"})
        mocked.start()
        self.addCleanup(mocked.stop)

    def test_scottish_results_can_supply_a_football_candidate(self):
        from tools.football_facts import PUBLISHED_SOURCES
        pages = {url: "" for url in PUBLISHED_SOURCES.values()}
        pages[PUBLISHED_SOURCES["scottish-cup-finalists"]] = (
            "2024  Celtic  1  Rangers  0\n2025  Aberdeen  1  Celtic  1* (4-3 pen)\n")
        with patch("tools.maintain_challenge_bank.football_candidates", return_value=iter(())):
            candidate = select_football_candidate(1, [], set(), set(), pages=pages)
        self.assertIsNotNone(candidate)
        self.assertEqual(candidate[0]["topic"], "scottish-cup-finalists")
        self.assertTrue(candidate[0]["source"].endswith("/tabless/scotcuphist.html"))

    def test_narrowing_aliases_preserves_provenance_and_rejects_tampering(self):
        from copy import deepcopy
        from tools.draft_daily_challenge import make_draft
        from tools.football_results import TOPICS
        draft = make_draft(0, "football", review_writer, self.fail, index=TOPICS.index("premier-boot"))
        ronaldo = next(a for a in draft["question"]["answers"] if a["name"] == "Cristiano Ronaldo")
        ronaldo["aliases"].extend(["Ronaldo", "CR7"])
        draft["digest"] = digest(draft)
        original_digest = draft["digest"]
        tampered = deepcopy(draft)
        tampered["question"]["prompt"] += " changed"
        self.assertFalse(narrow_existing_player_aliases(tampered))
        self.assertTrue(narrow_existing_player_aliases(draft))
        self.assertEqual(ronaldo["aliases"], ["Ronaldo", "CR7"])
        self.assertEqual(draft["aliasRevision"]["originalDigest"], original_digest)
        self.assertEqual(draft["aliasRevision"]["removed"]["Cristiano Ronaldo"], ["Ronaldo", "CR7"])
        self.assertTrue(reviewable(draft))
        self.assertFalse(narrow_existing_player_aliases(draft))
        draft["aliasRevision"]["note"] = "changed"
        self.assertFalse(reviewable(draft))

    def test_daily_quota_retries_after_pacific_reset(self):
        from datetime import datetime, timedelta, timezone
        error = {"kind": "service", "reason": "Gemini request failed (HTTP 429), daily quota exceeded."}
        pacific = timezone(timedelta(hours=-8))
        now = datetime(2026, 12, 26, 2, 0, tzinfo=timezone.utc)
        with patch("tools.maintain_challenge_bank.ZoneInfo", return_value=pacific):
            self.assertEqual(maintenance_delay(error, now=now), 6 * 3600 + 15 * 60)
            self.assertEqual(maintenance_delay({"kind": "service", "reason": "HTTP 503"}, now=now), 86400)
            self.assertEqual(maintenance_delay(None, now=now), 86400)

    def test_scoped_records_check_every_season_and_answer_count(self):
        question, evidence = scoped_results_question(0, "premier-relegation", 2020, 2025)
        self.assertEqual(question["required"], len(question["answers"]))
        self.assertEqual(len(evidence), question["required"])
        self.assertIn("2019–20", question["prompt"])
        self.assertIn("2024–25", question["prompt"])
        self.assertFalse(any(alias == f"{answer['name']} Football Club"
                             for answer in question["answers"] for alias in answer["aliases"]))
        daily_challenge.validate_bank([question])
        with patch.dict(VARIETY["premier-relegation"][3], {2020: ""}):
            with self.assertRaisesRegex(ValueError, "Incomplete"):
                scoped_results_question(0, "premier-relegation", 2020, 2025)

    def test_replenishment_rotates_subjects_and_keeps_live_bank_untouched(self):
        queue = {"version": 1, "kind": "challenge-review-queue", "drafts": [], "errors": []}
        count = football_replenish(queue, 4, lambda document: None)
        self.assertEqual(count, 4)
        self.assertEqual(len({draft["question"]["topic"] for draft in queue["drafts"]}), 4)
        self.assertEqual(len({answer_signature(draft["question"]) for draft in queue["drafts"]}), 4)
        _, _, live, pending = inventory([], queue)
        self.assertEqual(live[0, "football"], 28)
        self.assertEqual(pending[0, "football"], 4)

    def test_replenishment_avoids_another_levels_golden_boot_question(self):
        from tools.draft_daily_challenge import make_football_draft
        question, evidence = scoped_results_question(1, "premier-boot", 2017, 2021)
        existing = make_football_draft(question, evidence, review_writer)
        existing["factCheck"] = {"passed": True, "source": question["source"], "checkedAnswers": len(question["answers"])}
        existing["digest"] = digest(existing)
        queue = {"version": 1, "kind": "challenge-review-queue", "drafts": [existing], "errors": []}
        with patch("tools.maintain_challenge_bank.football_candidates",
                   return_value=iter([scoped_results_question(0, "premier-boot", 2022, 2024),
                                      scoped_results_question(0, "fa-cup-finalists", 2022, 2025)])):
            football_replenish(queue, 1, lambda doc: None)
        self.assertEqual(queue["drafts"][-1]["question"]["topic"], "fa-cup-finalists")

    def test_queue_can_resume_without_repeating_candidates(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "queue.json"
            queue = load_queue(path)
            football_replenish(queue, 2, lambda doc: save_queue(path, doc))
            first_ids = {draft["question"]["id"] for draft in queue["drafts"]}
            resumed = load_queue(path)
            football_replenish(resumed, 2, lambda doc: save_queue(path, doc))
            self.assertEqual(len(resumed["drafts"]), 4)
            self.assertTrue(first_ids < {draft["question"]["id"] for draft in resumed["drafts"]})
            self.assertEqual(resumed["errors"], [])

    def test_worker_refreshes_reports_after_updating_queue(self):
        with tempfile.TemporaryDirectory() as directory:
            queue_path = Path(directory) / "challenge-review-queue.json"
            database = Path(directory) / "missing.db"
            def add_draft(document, approved_items, writer, maximum, checkpoint, *, pages, snapshots, builtins):
                return football_replenish(document, 1, checkpoint)
            with patch("tools.maintain_challenge_bank.replenish", side_effect=add_draft):
                document, attempted, errors = replenish_queue(queue_path, database, review_writer, 1)
            report = queue_path.with_name("challenge-passing-review.md").read_text(encoding="utf-8")
            self.assertEqual((attempted, errors), (1, 0))
            self.assertIn(document["drafts"][0]["question"]["prompt"], report)
            self.assertTrue(queue_path.with_name("challenge-review.md").is_file())

    def test_passing_trial_drafts_merge_once_without_approval(self):
        queue = {"version": 1, "kind": "challenge-review-queue", "drafts": [], "errors": []}
        football_replenish(queue, 1, lambda doc: None)
        trial = {"version": 1, "drafts": list(queue["drafts"])}
        another = {"version": 1, "kind": "challenge-review-queue", "drafts": [], "errors": []}
        self.assertEqual(add_trial_drafts(another, trial), 1)
        self.assertEqual(add_trial_drafts(another, trial), 0)
        self.assertEqual(inventory([], another)[2][0, "football"], 28)

    def test_unchecked_football_draft_is_not_counted_or_listed_as_passing(self):
        queue = {"version": 1, "kind": "challenge-review-queue", "drafts": [], "errors": []}
        football_replenish(queue, 1, lambda document: None)
        draft = queue["drafts"][0]
        del draft["factCheck"]
        draft["digest"] = digest(draft)
        self.assertEqual(inventory([], queue)[3][0, "football"], 0)
        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory) / "review.md"
            self.assertEqual(write_review_report(report, queue, only_ready=True), 0)
            self.assertNotIn(draft["question"]["prompt"], report.read_text(encoding="utf-8"))

    def test_forecast_exposes_repeats_even_when_pending_drafts_exist(self):
        queue = {"version": 1, "kind": "challenge-review-queue", "drafts": [], "errors": []}
        football_replenish(queue, 4, lambda doc: None)
        live = forecast([], start="2026-12-25", days=30)
        potential = forecast([], [entry["question"] for entry in queue["drafts"]],
                             start="2026-12-25", days=30)
        self.assertGreater(live["repeats"], 0)
        self.assertIsNotNone(live["firstRepeat"])
        self.assertGreater(potential["repeats"], 0)
        self.assertEqual(sum(live["byLevelCategory"].values()), live["repeats"])

    def test_forecast_uses_published_snapshots_and_previous_30_days(self):
        from datetime import date
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "app.db"
            with closing(sqlite3.connect(path)) as conn:
                daily_challenge.initialize_database(conn)
                historical = [{"id": "old", "level": 0, "category": "football"}]
                scheduled = [{"id": "scheduled", "level": 0, "category": "football"}]
                conn.execute("INSERT INTO daily_challenge_days VALUES (?,?)",
                             ("2026-12-24", json.dumps(historical)))
                conn.execute("INSERT INTO daily_challenge_days VALUES (?,?)",
                             ("2026-12-25", json.dumps(scheduled)))
                conn.commit()
            snapshots = read_snapshots(path, date(2026, 12, 25), 2)
            observed = []
            def select(day, recent, extra):
                observed.append((day, dict(recent)))
                return scheduled
            with patch("tools.maintain_challenge_bank.challenge.select_questions",
                       side_effect=select) as selector:
                result = forecast([], start="2026-12-25", days=2, snapshots=snapshots)
            self.assertEqual(selector.call_count, 1)
            self.assertEqual(observed, [("2026-12-26", {"old": "2026-12-24", "scheduled": "2026-12-25"})])
            self.assertEqual(result["repeats"], 1)

    def test_forecast_uses_configured_game_timezone(self):
        from datetime import datetime, timedelta, timezone
        instant = datetime(2026, 7, 1, 23, 30, tzinfo=timezone.utc)
        with patch.dict(os.environ, {"FULTONS_TIMEZONE": "Europe/London"}), \
             patch("tools.maintain_challenge_bank.datetime") as clock, \
             patch("tools.maintain_challenge_bank.ZoneInfo", return_value=timezone(timedelta(hours=1))) as zone:
            clock.now.side_effect = lambda zone: instant.astimezone(zone)
            self.assertEqual(game_today().isoformat(), "2026-07-02")
            zone.assert_called_once_with("Europe/London")

    def test_review_queue_rejects_a_second_writer(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "queue.json"
            with queue_lock(path):
                with self.assertRaisesRegex(RuntimeError, "already being updated"):
                    with queue_lock(path):
                        pass

    def test_replenishment_prioritizes_actual_repeat_pressure(self):
        counts = Counter({(0, "football"): 3, (0, "general"): 2})
        repeats = Counter({(0, "general"): 5, (0, "football"): 2})
        self.assertEqual(choose_gap(counts, Counter(), repeats, set())[2:], (0, "football"))
        self.assertEqual(choose_gap(counts, Counter(), repeats, {(0, "general")})[2:],
                         (0, "football"))

    def test_general_reference_has_complete_pool_before_model_wording(self):
        for level in range(4):
            for item, evidence, _ in reference_questions(level):
                daily_challenge.validate_bank([item])
                self.assertEqual(len(evidence), item["required"])
                self.assertIn("not retrieved source text", evidence[0]["sources"][0]["title"])
                self.assertIn("not a source quotation", evidence[0]["sources"][0]["excerpt"])
        queue = {"version": 1, "kind": "challenge-review-queue", "drafts": [], "errors": []}
        with patch("tools.maintain_challenge_bank.TARGET", {"general": 10}), patch("tools.maintain_challenge_bank.forecast",
                   return_value={"byLevelCategory": Counter({(2, "general"): 1})}):
            self.assertEqual(replenish(queue, [], review_writer, 1, lambda doc: None), 1)
        self.assertEqual(queue["drafts"][0]["question"]["topic"], "great-lakes")
        self.assertEqual(queue["drafts"][0]["question"]["required"], 5)
        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory) / "review.md"
            write_review_report(report, queue, only_ready=True)
            self.assertIn("answer list is a curated summary", report.read_text(encoding="utf-8"))
            self.assertIn("did not independently verify the linked page", report.read_text(encoding="utf-8"))

    def test_replenishment_resumes_after_a_held_general_draft(self):
        queue = {"version": 1, "kind": "challenge-review-queue", "drafts": [], "errors": []}
        with patch("tools.maintain_challenge_bank.TARGET", {"general": 10}), patch("tools.maintain_challenge_bank.forecast",
                   return_value={"byLevelCategory": Counter({(2, "general"): 1})}), \
             patch("tools.draft_daily_challenge.assess_difficulty",
                   return_value={"level": "Easy", "reason": "Familiar school geography."}):
            replenish(queue, [], review_writer, 1, lambda doc: None)
            original = queue["drafts"][0]["digest"]
            replenish(queue, [], review_writer, 1, lambda doc: None)
        self.assertEqual(queue["drafts"][0]["digest"], original)
        self.assertEqual([draft["question"]["topic"] for draft in queue["drafts"]],
                         ["great-lakes", "galilean-moons"])

    def test_general_scope_and_answers_must_match_curated_reference(self):
        question, evidence, anchors = next(
            entry for entry in reference_questions(1) if entry[0]["topic"] == "australian-regions")
        draft = make_general_reference_draft(question, evidence, anchors, review_writer)
        self.assertTrue(reviewable(draft))
        draft["question"]["prompt"] = draft["question"]["prompt"].replace("self-governing mainland ", "")
        draft["digest"] = digest(draft)
        self.assertFalse(reviewable(draft))

    def test_replenish_writes_and_verifies_new_published_finalists(self):
        queue = {"version": 1, "kind": "challenge-review-queue", "drafts": [], "errors": []}
        cup_source = VARIETY["fa-cup-finalists"][1]
        champions_source = VARIETY["champions-finalists"][1]
        pages = {
            "https://www.rsssf.org/tabless/scotcuphist.html": "",
            cup_source: "",
            VARIETY["premier-relegation"][1]: "",
            champions_source: ("2024  Real Madrid  2  Borussia Dortmund  0\n"
                               "2025  Paris Saint-Germain  5  Internazionale  0\n"),
        }
        with patch("tools.maintain_challenge_bank.forecast",
                   return_value={"byLevelCategory": Counter({(2, "football"): 1})}), \
             patch("tools.maintain_challenge_bank.football_candidates", return_value=iter(())), \
             patch("tools.football_achievements.cached_page", return_value=""):
            attempted = replenish(queue, [], review_writer, 1, lambda document: None, pages=pages)
        self.assertEqual(attempted, 1)
        draft = queue["drafts"][0]
        self.assertEqual(draft["question"]["topic"], "champions-finalists")
        self.assertTrue(draft["factCheck"]["passed"])
        self.assertEqual({answer["name"] for answer in draft["question"]["answers"]},
                         {"Paris Saint-Germain", "Inter Milan", "Real Madrid", "Borussia Dortmund"})
        self.assertEqual(queue["errors"], [])

    def test_exhausted_football_scope_does_not_consume_draft_budget(self):
        queue = {"version": 1, "kind": "challenge-review-queue", "drafts": [], "errors": []}
        with patch("tools.maintain_challenge_bank.forecast",
                   return_value={"byLevelCategory": Counter({(0, "football"): 2,
                                                               (0, "general"): 1})}), \
                patch("tools.maintain_challenge_bank.select_football_candidate", return_value=None):
            self.assertEqual(replenish(queue, [], review_writer, 1, lambda doc: None), 0)
        self.assertEqual(queue["drafts"], [])
        self.assertEqual(queue["errors"], [])

    def test_openai_error_reports_only_safe_code(self):
        body = BytesIO(b'{"error":{"code":"credit_balance_exhausted","message":"private detail"}}')
        error = HTTPError("https://api.openai.com/v1/responses", 429, "Too Many Requests", {}, body)
        with patch("tools.maintain_challenge_bank.build_opener") as opener:
            opener.return_value.open.side_effect = error
            with self.assertRaisesRegex(RuntimeError, "HTTP 429, credit_balance_exhausted") as result:
                OpenAIWriter("secret-key", "gpt-4.1-mini")("generate", "Brief", {"type": "object"})
        self.assertNotIn("secret-key", str(result.exception))
        self.assertNotIn("private detail", str(result.exception))

    def test_openai_redirect_is_not_followed_with_credentials(self):
        request = Request("https://api.openai.com/v1/responses",
                          headers={"Authorization": "Bearer example"})
        result = NoRedirect().redirect_request(request, None, 302, "Found", {},
                                               "https://other.example/collect")
        self.assertIsNone(result)

    def test_gemini_is_default_and_keeps_generator_and_critic_separate(self):
        with patch.dict(os.environ, {"CHALLENGE_GEMINI_API_KEY": "challenge-test-key", "GEMINI_API_KEY": "quiz-test-key",
                                     "CHALLENGE_GEMINI_MODEL": "challenge-writer", "CHALLENGE_GEMINI_CRITIC_MODEL": "challenge-critic"}, clear=True):
            writer = configured_writer()
        self.assertIsInstance(writer, GeminiWriter)
        self.assertEqual(writer.provider.config.gemini_api_key, "challenge-test-key")
        with patch.object(writer.provider, "_request", return_value={"prompt": "Question"}) as request:
            writer("generate", "brief", {"type": "object"})
            writer("critic", "review", {"type": "object"})
        self.assertEqual([call.args[0] for call in request.call_args_list], ["challenge-writer", "challenge-critic"])


if __name__ == "__main__":
    unittest.main()
