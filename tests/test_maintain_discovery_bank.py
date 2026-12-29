from copy import deepcopy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.maintain_discovery_bank import (choose_discovery_level, maintain_combined_pass, maintain_discovery_queue,
                                           maintain_young_list, resolve_discovery)
from tools.review_discovery_candidate import main as review_main, prepare_reviewed_candidate
from tools.resolve_discovery import main as resolve_main


PAGE = ('<meta property="article:published_time" content="2005-12-31T10:00:00Z">'
        '<p>In 2005, Paolo Maldini became the oldest player to score in a Champions League final.</p>')
QUOTE = "In 2005, Paolo Maldini became the oldest player to score in a Champions League final."


def writer(role, prompt, schema):
    if role == "generate":
        return {"question": "Which player was the oldest Champions League final scorer as of 2005?",
                "answer": "Paolo Maldini", "excerptIndex": 0}
    if "level" in schema["properties"]:
        return {"level": "Hard", "reason": "Specific football history"}
    return {"passed": True, "reason": "The passage supports the question."}


class DiscoveryMaintenanceTests(unittest.TestCase):
    def test_young_list_is_queued_once_without_creating_or_importing_a_database(self):
        from tests.test_young_world_cup_pool import ROWS, table
        from tools.young_world_cup_pool import QUESTION_ID, REFERENCE
        def list_writer(role, prompt, schema):
            if role == "generate":
                return {"prompt": REFERENCE}
            if "level" in schema["properties"]:
                return {"level": "Hard", "reason": "Specific football history"}
            return {"passed": True, "reason": "Scope matches."}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "queue.json"
            database = Path(directory) / "missing.db"
            self.assertIsNone(maintain_young_list(path, database, list_writer, fetch=lambda _: table(ROWS)))
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual([x["question"]["id"] for x in saved["drafts"]], [QUESTION_ID])
            self.assertTrue(saved["drafts"][0]["factCheck"]["passed"])
            self.assertFalse(database.exists())
            self.assertIsNone(maintain_young_list(path, database, self.fail, fetch=self.fail))
            self.assertIn("Name as many", (path.parent / "challenge-passing-review.md").read_text(encoding="utf-8"))

    def test_young_list_resumes_after_quota_without_regenerating(self):
        from tests.test_young_world_cup_pool import ROWS, table
        from tools.young_world_cup_pool import REFERENCE
        calls = []
        def interrupted(role, prompt, schema):
            calls.append(role)
            if role == "generate":
                return {"prompt": REFERENCE}
            if "level" in schema["properties"]:
                raise RuntimeError("Gemini request failed (HTTP 429)")
            return {"passed": True, "reason": "Scope matches."}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "queue.json"
            database = Path(directory) / "missing.db"
            issue = maintain_young_list(path, database, interrupted, fetch=lambda _: table(ROWS))
            self.assertEqual(issue["kind"], "service")
            pending = json.loads(path.read_text(encoding="utf-8"))["youngListPending"]
            self.assertTrue(pending["critique"]["passed"])
            self.assertIsNone(pending["difficultyAssessment"])
            def finish(role, prompt, schema):
                self.assertEqual(role, "critic")
                self.assertIn("level", schema["properties"])
                return {"level": "Hard", "reason": "Specific football history"}
            self.assertIsNone(maintain_young_list(path, database, finish, fetch=lambda _: table(ROWS)))
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertNotIn("youngListPending", saved)
            self.assertEqual(len(saved["drafts"]), 1)
            self.assertEqual(saved["drafts"][0]["poolTrial"]["source"], pending["source"])

    def test_changed_source_does_not_resume_stale_young_list(self):
        from tests.test_young_world_cup_pool import ROWS, table
        from tools.young_world_cup_pool import REFERENCE
        def interrupted(role, prompt, schema):
            if role == "generate":
                return {"prompt": REFERENCE}
            raise RuntimeError("Temporary failure")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "queue.json"
            database = Path(directory) / "missing.db"
            maintain_young_list(path, database, interrupted, fetch=lambda _: table(ROWS))
            changed_rows = list(ROWS)
            changed_rows[1] = (2, "Different Player", "18y 93d", "Mexico", "Argentina", 1930)
            issue = maintain_young_list(path, database, self.fail, fetch=lambda _: table(changed_rows))
            self.assertEqual(issue["kind"], "candidate")
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved["drafts"], [])
            self.assertNotIn("youngListPending", saved)
            self.assertEqual(len(saved["youngListHistory"]), 1)

    def test_discovery_targets_gaps_without_counting_legacy_or_failed_questions(self):
        queue = {"drafts": []}
        discovery = {"candidates": [], "decisions": {}, "sourceAttempts": {}}
        builtins = [{"id": f"b{i}", "level": i, "category": "football", "mode": "pool",
                     "prompt": "Name as many answers as you can."} for i in (0, 2)]
        legacy = [{"id": "legacy", "level": 3, "category": "football", "mode": "pool"}]
        self.assertEqual(choose_discovery_level(queue, discovery, builtins, legacy), "Expert")
        discovery["candidates"] = [{"id": "failed", "critique": {"passed": False},
                                    "difficultyAssessment": {"level": "Expert"}}]
        self.assertEqual(choose_discovery_level(queue, discovery, builtins, legacy), "Expert")
        discovery["candidates"].append({"id": "review", "critique": {"passed": True},
                                        "difficultyAssessment": {"level": "Expert"}})
        self.assertEqual(choose_discovery_level(queue, discovery, builtins, legacy), "Easy")
        discovery["decisions"]["review"] = {"status": "dismissed"}
        self.assertEqual(choose_discovery_level(queue, discovery, builtins, legacy), "Expert")

    def test_failed_critic_is_not_assessed_or_resumed(self):
        calls = []
        def rejected(role, prompt, schema):
            calls.append(role)
            if role == "generate":
                if "excerptIndex" in schema["properties"]:
                    self.assertIn("Avoid birthdays", prompt)
                return writer(role, prompt, schema)
            self.assertNotIn("level", schema["properties"])
            self.assertIn("not a team", prompt)
            self.assertIn("other players could also satisfy", prompt)
            self.assertIn("explicit source statement", prompt)
            return {"passed": False, "reason": "The quote does not support the question."}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "discoveries.json"
            data, _, error = maintain_discovery_queue(path, rejected, max_pending=1, fetch=lambda _: PAGE)
            self.assertIsNone(error)
            self.assertEqual(calls, ["generate", "critic", "generate"])
            self.assertIsNone(data["candidates"][0]["difficultyAssessment"])
            self.assertIn("Critic:** Failed", (path.parent / "challenge-discovery-review.md").read_text(encoding="utf-8"))
            report = (path.parent / "challenge-discovery-review.md").read_text(encoding="utf-8")
            self.assertIn("Rejected by critic", report)
            def next_writer(role, prompt, schema):
                if role == "generate":
                    return {"question": "Which player held the oldest Champions League final scorer record in 2005?",
                            "answer": "Paolo Maldini", "excerptIndex": 0}
                return writer(role, prompt, schema)
            data, attempts, error = maintain_discovery_queue(path, next_writer, max_pending=1, fetch=lambda _: PAGE)
            self.assertEqual(attempts, 1)
            self.assertIsNone(error)
            self.assertEqual(len(data["candidates"]), 2)
            self.assertFalse(data["candidates"][0]["critique"]["passed"])
            self.assertTrue(data["candidates"][1]["critique"]["passed"])
            _, attempts, error = maintain_discovery_queue(path, self.fail, max_pending=1, fetch=self.fail)
            self.assertEqual(attempts, 0)
            self.assertIsNone(error)

    def test_repaired_question_is_independently_reviewed_and_rejected_original_retained(self):
        critic_calls = 0
        def revising(role, prompt, schema):
            nonlocal critic_calls
            if role == "generate" and "excerptIndex" not in schema["properties"]:
                self.assertIn("unsupported detail", prompt)
                return {"question": "Which footballer was the oldest Champions League final scorer in 2005?"}
            if role == "critic" and "passed" in schema["properties"]:
                critic_calls += 1
                return {"passed": critic_calls == 2, "reason": "unsupported detail" if critic_calls == 1 else "Supported"}
            return writer(role, prompt, schema)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "discoveries.json"
            data, _, error = maintain_discovery_queue(path, revising, max_pending=1, fetch=lambda _: PAGE)
            self.assertIsNone(error)
            self.assertEqual(len(data["candidates"]), 2)
            self.assertFalse(data["candidates"][0]["critique"]["passed"])
            self.assertTrue(data["candidates"][1]["critique"]["passed"])
            self.assertEqual(data["candidates"][1]["difficultyAssessment"]["level"], "Hard")
            self.assertEqual(critic_calls, 2)

    def test_maintains_a_separate_review_queue_without_import(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "discoveries.json"
            data, attempts, error = maintain_discovery_queue(path, writer, max_pending=1, fetch=lambda _: PAGE)
            self.assertEqual(attempts, 1)
            self.assertIsNone(error)
            self.assertEqual(data["candidates"][0]["status"], "needs-human-verification")
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), data)
            self.assertIn("Paolo Maldini", (path.parent / "challenge-discovery-review.md").read_text(encoding="utf-8"))
            _, attempts, error = maintain_discovery_queue(path, self.fail, max_pending=1, fetch=self.fail)
            self.assertEqual(attempts, 0)
            self.assertIsNone(error)

    def test_quota_failure_checkpoints_and_next_pass_resumes_without_regeneration(self):
        calls = []
        def interrupted(role, prompt, schema):
            calls.append(role)
            if "level" in schema["properties"]:
                raise RuntimeError("Gemini request failed (HTTP 429), daily quota exceeded.")
            return writer(role, prompt, schema)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "discoveries.json"
            data, attempts, error = maintain_discovery_queue(path, interrupted, fetch=lambda _: PAGE)
            self.assertEqual(attempts, 1)
            self.assertEqual(error["kind"], "service")
            partial = deepcopy(data["candidates"][0])
            self.assertTrue(partial["critique"]["passed"])
            self.assertIsNone(partial["difficultyAssessment"])
            def resume_writer(role, prompt, schema):
                self.assertEqual(role, "critic")
                self.assertIn("level", schema["properties"])
                return {"level": "Hard", "reason": "Specific football history"}
            data, _, error = maintain_discovery_queue(path, resume_writer, fetch=lambda _: PAGE)
            self.assertIsNone(error)
            self.assertEqual(len(data["candidates"]), 1)
            self.assertEqual(data["candidates"][0]["id"], partial["id"])
            self.assertEqual(data["candidates"][0]["difficultyAssessment"]["level"], "Hard")

    def test_existing_question_is_not_added_again(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "discoveries.json"
            existing = ["Which player was the oldest Champions League final scorer as of 2005?"]
            data, _, error = maintain_discovery_queue(path, writer, fetch=lambda _: PAGE, previous=existing)
            self.assertEqual(data["candidates"], [])
            self.assertEqual(error["kind"], "candidate")

    def test_small_rewording_of_existing_question_is_not_added(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "discoveries.json"
            existing = ["Which player was the oldest Champions League final scorer as of 2005?"]
            def reworded(role, prompt, schema):
                if role == "generate":
                    return {"question": "Who was the oldest Champions League final scorer as of 2005?",
                            "answer": "Paolo Maldini", "excerptIndex": 0}
                self.fail("A near duplicate must not reach the critic")
            data, _, error = maintain_discovery_queue(path, reworded, fetch=lambda _: PAGE, previous=existing)
            self.assertEqual(data["candidates"], [])
            self.assertEqual(error["kind"], "candidate")

    def test_unavailable_source_rotates_to_another_on_next_pass(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "discoveries.json"
            attempted = []
            def fetch(url):
                attempted.append(url)
                if len(attempted) == 1:
                    raise OSError("unavailable")
                return PAGE
            _, _, issue = maintain_discovery_queue(path, writer, fetch=fetch)
            self.assertEqual(issue["kind"], "source")
            data, _, issue = maintain_discovery_queue(path, writer, fetch=fetch)
            self.assertIsNone(issue)
            self.assertNotEqual(attempted[0], attempted[1])
            self.assertEqual(len(data["candidates"]), 1)

    def test_periodic_search_adds_only_a_trusted_source_to_review_queue(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "discoveries.json"
            data = {"version": 1, "kind": "football-discovery-queue", "candidates": [], "errors": [],
                    "decisions": {}, "sourceAttempts": {"uefa-oldest": 3}}
            path.write_text(json.dumps(data), encoding="utf-8")
            fetched = []
            def fetch(url):
                fetched.append(url)
                return PAGE
            def search(query, *, offset):
                return ["https://www.uefa.com.evil.example/private", "https://www.uefa.com/news/new-record"]
            result, _, error = maintain_discovery_queue(path, writer, fetch=fetch, search=search)
            self.assertIsNone(error)
            self.assertEqual(fetched, ["https://www.uefa.com/news/new-record"])
            self.assertTrue(result["candidates"][0]["sourceId"].startswith("search-"))
            self.assertEqual(result["candidates"][0]["status"], "needs-human-verification")

    def test_reviewed_candidate_releases_capacity_without_deleting_history(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "discoveries.json"
            data, _, _ = maintain_discovery_queue(path, writer, max_pending=1, fetch=lambda _: PAGE)
            candidate = data["candidates"][0]
            with self.assertRaisesRegex(ValueError, "matching reviewed draft"):
                resolve_discovery(path, candidate["id"], "reviewed", "Checked")
            draft = prepare_reviewed_candidate(candidate, "uefa-oldest", PAGE, 3, "Checked source and scope")
            decision = resolve_discovery(path, candidate["id"], "reviewed", "Checked", reviewed_draft=draft)
            self.assertEqual(decision["draftDigest"], draft["digest"])
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(len(saved["candidates"]), 1)
            self.assertEqual(saved["decisions"][candidate["id"]]["status"], "reviewed")
            self.assertIn("reviewed", (path.parent / "challenge-discovery-review.md").read_text(encoding="utf-8"))
            with self.assertRaisesRegex(ValueError, "already resolved"):
                resolve_discovery(path, candidate["id"], "dismissed", "Again")
            _, attempts, error = maintain_discovery_queue(path, writer, max_pending=1, fetch=lambda _: PAGE)
            self.assertEqual(attempts, 1)
            self.assertEqual(error["kind"], "candidate")  # Duplicate remains blocked after resolution.

    def test_review_and_resolve_commands_work_directly_from_the_queue(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "discoveries.json"
            data, _, _ = maintain_discovery_queue(path, writer, fetch=lambda _: PAGE)
            candidate_id = data["candidates"][0]["id"]
            output = Path(directory) / "reviewed.json"
            args = ["review", "--queue", str(path), "--id", candidate_id, "--output", str(output),
                    "--level", "hard", "--reason", "Checked the source"]
            with patch("sys.argv", args), patch("tools.review_discovery_candidate.published_page", return_value=PAGE):
                review_main()
            args = ["resolve", "--queue", str(path), "--id", candidate_id, "--decision", "reviewed",
                    "--reason", "Checked the source", "--draft", str(output)]
            with patch("sys.argv", args):
                resolve_main()
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved["decisions"][candidate_id]["status"], "reviewed")
            self.assertTrue(output.is_file())

    def test_combined_pass_does_not_generate_single_answer_questions(self):
        queue = {"drafts": [{"question": {"prompt": "An existing draft"}}], "errors": []}
        service_issue = {"kind": "service", "reason": "Gemini request failed (HTTP 429), daily quota exceeded."}
        source_issue = {"kind": "source", "reason": "Source unavailable (OSError)."}
        with patch("tools.maintain_discovery_bank.load_queue", return_value=queue), \
             patch("tools.maintain_discovery_bank.pool_bank", return_value=[{"prompt": "A live question"}]), \
             patch("tools.maintain_discovery_bank.approved", return_value=[]), \
             patch("tools.maintain_discovery_bank.maintain_discovery_queue") as discovery, \
             patch("tools.maintain_discovery_bank.maintain_young_list", return_value=None), \
             patch("tools.maintain_discovery_bank.maintain_champions_list", return_value=None), \
             patch("tools.maintain_discovery_bank.maintain_list_research", return_value=None), \
             patch("tools.reassess_builtin_bank.assess_file", return_value=(0, None)), \
             patch("tools.maintain_discovery_bank.replenish_queue", return_value=(queue, 0, 0)) as replenish:
            self.assertIsNone(maintain_combined_pass(Path("d"), Path("q"), Path("db"), writer))
            replenish.assert_called_once()
            discovery.assert_not_called()

    def test_combined_pass_stops_if_builtin_assessment_hits_quota(self):
        queue = {"drafts": [], "errors": []}
        issue = {"kind": "service", "reason": "Assessment stopped (RuntimeError, HTTP 429, daily quota exceeded)."}
        with patch("tools.maintain_discovery_bank.load_queue", return_value=queue), \
             patch("tools.maintain_discovery_bank.pool_bank", return_value=[]), \
             patch("tools.maintain_discovery_bank.approved", return_value=[]), \
             patch("tools.maintain_discovery_bank.maintain_discovery_queue", return_value=({}, 1, None)), \
             patch("tools.maintain_discovery_bank.maintain_young_list", return_value=None), \
             patch("tools.maintain_discovery_bank.maintain_champions_list", return_value=None), \
             patch("tools.maintain_discovery_bank.maintain_list_research", return_value=None), \
             patch("tools.reassess_builtin_bank.assess_file", return_value=(0, issue)), \
             patch("tools.maintain_discovery_bank.replenish_queue") as replenish:
            self.assertEqual(maintain_combined_pass(Path("d"), Path("q"), Path("db"), writer), issue)
            replenish.assert_not_called()

    def test_combined_pass_stops_on_young_list_service_failure_but_continues_on_source_failure(self):
        service = {"kind": "service", "reason": "HTTP 429"}
        source = {"kind": "source", "reason": "Source unavailable"}
        with patch("tools.maintain_discovery_bank.maintain_young_list", side_effect=[service, source]), \
             patch("tools.maintain_discovery_bank.maintain_champions_list", return_value=None), \
             patch("tools.maintain_discovery_bank.maintain_list_research", return_value=None), \
             patch("tools.reassess_builtin_bank.assess_file", return_value=(0, None)) as assess, \
             patch("tools.maintain_discovery_bank.replenish_queue", return_value=({"errors": []}, 0, 0)) as replenish:
            self.assertEqual(maintain_combined_pass(Path("d"), Path("q"), Path("db"), writer), service)
            assess.assert_not_called()
            replenish.assert_not_called()
            self.assertEqual(maintain_combined_pass(Path("d"), Path("q"), Path("db"), writer), source)
            assess.assert_called_once()
            replenish.assert_called_once()
