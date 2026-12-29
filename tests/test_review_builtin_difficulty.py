from copy import deepcopy
import json
import tempfile
import unittest
from pathlib import Path

from tools.reassess_builtin_bank import question_digest
from tools.review_builtin_difficulty import decision_digest, make_decision, save_decision


class BuiltInDifficultyDecisionTests(unittest.TestCase):
    def test_decision_preserves_original_question_and_allows_human_override(self):
        question = {"id": "question-one", "level": 3, "prompt": "Who?", "answers": [{"name": "A"}]}
        assessment = {"id": question["id"], "questionDigest": question_digest(question),
                      "previousLevel": 3, "assessment": {"level": "Hard", "reason": "Specific"}}
        original = deepcopy(question)
        decision = make_decision(question, assessment, 3, "Considered this specialist knowledge")
        self.assertEqual(question, original)
        self.assertEqual(decision["assessment"]["level"], "Hard")
        self.assertEqual(decision["level"], 3)
        self.assertEqual(decision["digest"], decision_digest(decision))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "decisions.json"
            save_decision(path, decision)
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved["decisions"], [decision])
            with self.assertRaisesRegex(ValueError, "already has"):
                save_decision(path, decision)
        question["prompt"] = "Changed?"
        with self.assertRaisesRegex(ValueError, "does not match"):
            make_decision(question, assessment, 3, "Checked")

    def test_decision_needs_an_explicit_level_reason_and_valid_suggestion(self):
        question = {"id": "one", "level": 0, "prompt": "Who?", "answers": [{"name": "A"}]}
        assessment = {"id": "one", "questionDigest": question_digest(question), "previousLevel": 0,
                      "assessment": {"level": "Unsure", "reason": "Not enough information"}}
        with self.assertRaises(ValueError):
            make_decision(question, assessment, 2, " ")
        with self.assertRaises(ValueError):
            make_decision(question, assessment, True, "Checked")
