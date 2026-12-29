import unittest

from tools.challenge_difficulty import RUBRIC, assess_difficulty, validate_assessment


class DifficultyAssessmentTests(unittest.TestCase):
    def test_assessment_records_reason_and_allows_uncertainty(self):
        self.assertEqual(validate_assessment({"level": "Unsure", "reason": "  Not enough context  "}),
                         {"level": "Unsure", "reason": "Not enough context"})
        self.assertIn("number of possible answers alone does not determine", RUBRIC)

    def test_invalid_or_unexplained_assessment_is_rejected(self):
        for value in ({"level": "Very hard", "reason": "Specific"},
                      {"level": "Hard", "reason": " "}, None):
            with self.assertRaises(ValueError):
                validate_assessment(value)

    def test_pool_size_rationale_gets_one_correction_then_is_held(self):
        question = {'category':'football', 'prompt':'Name the clubs that won.', 'mode':'pool',
                    'answers':[{'name':'A'},{'name':'B'}]}
        calls = []
        def writer(role, prompt, schema):
            calls.append(prompt)
            if len(calls) == 1:
                return {'level':'Easy', 'reason':'Only two clubs makes it straightforward.'}
            return {'level':'Easy', 'reason':'Recent champions are familiar to most football fans.'}
        result = assess_difficulty(question, writer)
        self.assertEqual(result['level'], 'Easy')
        self.assertEqual(len(calls), 2)
        self.assertIn('relied on the number', calls[1])
        implicit = dict(question)
        implicit.pop('mode')
        calls.clear()
        self.assertEqual(assess_difficulty(implicit, writer)['level'], 'Easy')
        self.assertEqual(len(calls), 2)
        from tools.challenge_difficulty import count_based_reason
        self.assertTrue(count_based_reason('Recalling every player requires detailed knowledge.'))
        self.assertTrue(count_based_reason('Recalling all eight quarter-finalists is hard.'))
        self.assertFalse(count_based_reason('Recent champions are familiar to most fans.'))
        with self.assertRaisesRegex(ValueError, 'answer count'):
            assess_difficulty(question, lambda *args: {'level':'Easy', 'reason':'Only two clubs makes it easy.'})

    def test_assessment_does_not_include_the_existing_difficulty_tag(self):
        def writer(role, prompt, schema):
            self.assertEqual(role, "critic")
            self.assertNotIn('"level": 3', prompt)
            return {"level": "Easy", "reason": "Recent well-known final."}
        question = {"category": "football", "prompt": "Who reached the final?",
                    "answers": [{"name": "Team A"}, {"name": "Team B"}], "level": 3}
        self.assertEqual(assess_difficulty(question, writer)["level"], "Easy")
