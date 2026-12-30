from copy import deepcopy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.reassess_builtin_bank import balanced_order, main, question_digest, reassess, write_report


def item(identifier, level):
    return {"id": identifier, "level": level, "category": "football", "topic": "finals",
            "prompt": "Name as many finalists as you can.", "required": 2, "mode": "pool",
            "answers": [{"name": "Team A", "aliases": []}, {"name": "Team B", "aliases": []}],
            "source": "https://example.org/finals"}


class BuiltInReassessmentTests(unittest.TestCase):
    def test_early_assessments_interleave_levels_and_categories(self):
        questions = []
        for level in range(4):
            for category in ("football", "general"):
                for index in range(2):
                    question = item(f"{level}-{category}-{index}", level)
                    question["category"] = category
                    questions.append(question)
        first = balanced_order(questions)[:4]
        self.assertEqual(len({(q["level"], q["category"]) for q in first}), 4)
        self.assertEqual(len(balanced_order(questions)), len(questions))

    def test_checkpoint_resume_and_changed_question_gets_new_assessment(self):
        questions = [item("one", 0), item("two", 3)]
        before = deepcopy(questions)
        data = {"version": 1, "kind": "built-in-difficulty-review", "assessments": [], "errors": []}
        saved = []
        def writer(role, prompt, schema):
            self.assertEqual(role, "critic")
            self.assertNotIn('"level": 3', prompt)
            return {"level": "Medium", "reason": "Requires regular interest"}
        self.assertEqual(reassess(questions, data, writer, 1, lambda value: saved.append(deepcopy(value))), 1)
        self.assertEqual(reassess(questions, data, writer, 2, lambda value: saved.append(deepcopy(value))), 1)
        self.assertEqual(reassess(questions, data, writer, 2, lambda value: saved.append(deepcopy(value))), 0)
        self.assertEqual(questions, before)
        self.assertEqual(len(saved), 2)
        questions[0]["prompt"] += " Updated."
        self.assertEqual(reassess(questions, data, writer, 1, lambda value: None), 1)
        self.assertNotEqual(data["assessments"][-1]["questionDigest"], question_digest(before[0]))
        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory) / "review.md"
            write_report(report, questions, data)
            rendered = report.read_text(encoding="utf-8")
            self.assertIn("Suggested tag:** Easy", rendered)
            self.assertIn("do not change the live bank", rendered)

    def test_failure_records_no_sensitive_provider_detail(self):
        data = {"version": 1, "kind": "built-in-difficulty-review", "assessments": [], "errors": []}
        def writer(*args):
            raise RuntimeError("provider credentials and other details")
        self.assertEqual(reassess([item("one", 0)], data, writer, 1, lambda value: None), 0)
        self.assertEqual(data["assessments"], [])
        self.assertNotIn("credentials", json.dumps(data))

    def test_cli_reports_quota_failure_and_keeps_review_report(self):
        def failed(*args):
            raise RuntimeError("Gemini request failed (HTTP 429), daily quota exceeded. secret")
        with tempfile.TemporaryDirectory() as directory:
            output, report = Path(directory) / "assessments.json", Path(directory) / "review.md"
            args = ["reassess", "assess", "--output", str(output), "--report", str(report)]
            with patch("sys.argv", args), patch("tools.reassess_builtin_bank.pool_bank", return_value=[item("one", 0)]), \
                 patch("tools.reassess_builtin_bank.configured_writer", return_value=failed), self.assertRaises(SystemExit) as error:
                main()
            self.assertEqual(error.exception.code, 1)
            saved = json.loads(output.read_text(encoding="utf-8"))
            self.assertIn("HTTP 429, daily quota exceeded", saved["errors"][-1]["reason"])
            self.assertNotIn("secret", json.dumps(saved))
            self.assertIn("Awaiting assessment", report.read_text(encoding="utf-8"))
