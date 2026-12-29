import json
import tempfile
import unittest
from copy import deepcopy
from html import escape
from pathlib import Path

from tools.champions_final_scorers_pool import (EXPECTED, REFERENCE, SOURCE, draft, player_answers,
                                                prepare_review_draft, source_records, validate_prompt)
from tools.maintain_discovery_bank import maintain_champions_list


def page():
    rows = []
    for name, seasons in EXPECTED.items():
        details = ', '.join('Club ' + year for year in seasons)
        rows.append(f'<li>{escape(name)} &#8211; {len(seasons)} ({details})</li>')
    return '<h2><strong>Every player to score in multiple Champions League finals:</strong></h2><ul>' + ''.join(rows) + '</ul>'


def writer(role, prompt, schema):
    if role == 'generate':
        return {'prompt': REFERENCE}
    if 'level' in schema['properties']:
        return {'level': 'Hard', 'reason': 'Specific Champions League history.'}
    return {'passed': True, 'reason': 'The scope matches.'}


class ChampionsFinalScorersTests(unittest.TestCase):
    def test_complete_snapshot_and_unambiguous_curated_names(self):
        rows = source_records(page())
        self.assertEqual(len(rows), 9)
        answers = {answer['name']: answer['aliases'] for answer in player_answers(rows)}
        self.assertEqual(answers['Lionel Messi'], ['Messi'])
        self.assertEqual(answers['Cristiano Ronaldo'], [])
        rows.append({'name': 'Another Messi'})
        self.assertEqual(player_answers(rows)[3]['aliases'], [])

    def test_truncated_changed_or_duplicated_source_is_held(self):
        p = page()
        for altered in (p.replace('2025/26', '2024/25'), p.replace('<li>Kai Havertz', '<li>Other Person'),
                        p.replace('2016/17', '2016/18', 1), p.replace('</ul>', '<li>Unexpected</li></ul>'),
                        p.replace('Every player to score', 'Some players to score')):
            with self.subTest(altered=altered[:100]), self.assertRaises(ValueError):
                source_records(altered)

    def test_wording_requires_full_bounded_scope(self):
        self.assertEqual(validate_prompt(REFERENCE), REFERENCE)
        for altered in (REFERENCE.replace('two separate', 'one'), REFERENCE.replace("men's", "women's"),
                        REFERENCE.replace('for their own team', 'against their own team'),
                        REFERENCE.replace('2025/26', '2024/25'), REFERENCE.replace('excluding own goals', 'including own goals'),
                        REFERENCE.replace('who scored', 'who never scored')):
            with self.subTest(altered=altered), self.assertRaises(ValueError):
                validate_prompt(altered)

    def test_review_rebuilds_list_and_rejects_tampering(self):
        from tools.draft_daily_challenge import reviewable
        from tools.football_facts import verify_football
        from tools.maintain_challenge_bank import queue_issue
        entry = prepare_review_draft(draft(page(), writer), page())
        self.assertTrue(reviewable(entry))
        self.assertIsNone(queue_issue(entry))
        self.assertEqual(entry['question']['level'], 2)
        self.assertEqual(verify_football(entry['question'], {SOURCE: page()})['checkedAnswers'], 9)
        altered = deepcopy(entry['question'])
        altered['answers'].pop()
        altered['required'] -= 1
        with self.assertRaisesRegex(ValueError, 'pool differs'):
            verify_football(altered, {SOURCE: page()})

    def test_queue_resumes_after_quota_and_never_creates_database(self):
        def interrupted(role, prompt, schema):
            if role == 'generate':
                return {'prompt': REFERENCE}
            raise RuntimeError('Gemini request failed (HTTP 429)')
        with tempfile.TemporaryDirectory() as directory:
            queue = Path(directory) / 'queue.json'
            database = Path(directory) / 'missing.db'
            issue = maintain_champions_list(queue, database, interrupted, fetch=lambda _: page())
            self.assertEqual(issue['kind'], 'service')
            self.assertIn('championsListPending', json.loads(queue.read_text(encoding='utf-8')))
            def resume(role, prompt, schema):
                self.assertNotEqual(role, 'generate')
                return writer(role, prompt, schema)
            self.assertIsNone(maintain_champions_list(queue, database, resume, fetch=lambda _: page()))
            saved = json.loads(queue.read_text(encoding='utf-8'))
            self.assertEqual(len(saved['drafts']), 1)
            self.assertFalse(database.exists())
            self.assertIsNone(maintain_champions_list(queue, database, self.fail, fetch=self.fail))


if __name__ == '__main__':
    unittest.main()
