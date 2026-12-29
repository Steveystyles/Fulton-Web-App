import json
import tempfile
import unittest
from pathlib import Path

from tools.draft_daily_challenge import digest
from tools.reassess_challenge_difficulty import apply_assessments, reassess


def draft(identifier):
    item = {"question": {"id": identifier, "level": 3, "category": "football",
                          "prompt": "Name the finalists.", "answers": [{"name": "A"}, {"name": "B"}]},
            "evidence": [], "critique": {"passed": True, "reason": "OK"}, "factCheck": {"passed": True}}
    item["digest"] = digest(item)
    return item


class ReassessmentTests(unittest.TestCase):
    def test_replay_only_attaches_assessments_to_intact_matching_drafts(self):
        queue = {"drafts": [draft("one"), draft("two")]}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "assessments.json"
            reassess(queue, path, lambda *args: {"level": "Easy", "reason": "A familiar final."}, 2)
            saved = json.loads(path.read_text(encoding="utf-8"))["assessments"]
            queue["drafts"][1]["question"]["prompt"] = "Name the winners."
            self.assertEqual(apply_assessments(queue, saved), 1)
            self.assertEqual(queue["drafts"][0]["question"]["level"], 3)
            self.assertEqual(queue["drafts"][0]["difficultyAssessment"]["level"], "Easy")
            self.assertNotIn("difficultyAssessment", queue["drafts"][1])
            self.assertEqual(apply_assessments(queue, saved), 0)

    def test_checkpoints_without_mutating_queue_and_resumes(self):
        queue = {"drafts": [draft("one"), draft("two")]}
        before = json.dumps(queue, sort_keys=True)
        calls = []
        def request(role, prompt, schema):
            calls.append(prompt)
            return {"level": "Easy", "reason": "Widely known final"}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "review.json"
            self.assertEqual(reassess(queue, path, request, 1), 1)
            self.assertEqual(reassess(queue, path, request, 2), 1)
            self.assertEqual(reassess(queue, path, request, 2), 0)
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual([item["id"] for item in saved["assessments"]], ["one", "two"])
            self.assertEqual(saved["assessments"][0]["draftDigest"], queue["drafts"][0]["digest"])
            self.assertEqual(len(calls), 2)
            self.assertEqual(json.dumps(queue, sort_keys=True), before)

    def test_service_error_is_checkpointed_and_no_draft_is_imported(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "review.json"
            def failed(*args):
                raise RuntimeError("provider details must not leak")
            self.assertEqual(reassess({"drafts": [draft("one")]}, path, failed, 1), 0)
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved["assessments"], [])
            self.assertNotIn("provider details", saved["lastError"])
