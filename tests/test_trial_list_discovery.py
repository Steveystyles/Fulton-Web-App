import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from tests.test_discover_football_lists import PAGE, RAW, writer
from tools.discover_football_lists import discover
from tools.maintain_list_research import EXAMPLE_SOURCE
from tools.trial_list_discovery import counts_for, preliminary, run, save_json


def make_candidate(index, level, requested=None):
    first = 'Alex Example' + chr(ord('A') + index)
    second = 'Bea Sample' + chr(ord('A') + index)
    page = PAGE.replace('Alex Example', first).replace('Bea Sample', second)
    raw = deepcopy(RAW)
    raw['answers'][0]['name'] = first
    raw['answers'][1]['name'] = second
    raw['prompt'] = raw['prompt'].replace('Example League', 'Example League ' + chr(ord('A') + index))
    def request(role, prompt, schema):
        if role == 'generate': return raw
        if 'level' in schema['properties']: return {'level': level, 'reason': 'Content difficulty.'}
        return {'passed': True, 'reason': 'Preliminary critique only.'}
    return discover(page, EXAMPLE_SOURCE, request, target_level=requested)


class ListTrialTests(unittest.TestCase):
    def test_requested_difficulty_does_not_override_independent_assessment(self):
        candidate = make_candidate(0, 'Expert', requested='Easy')
        self.assertEqual(candidate['requestedLevel'], 'Easy')
        self.assertEqual(candidate['difficultyAssessment']['level'], 'Expert')
        self.assertEqual(counts_for(preliminary({'candidates': [candidate]}))['Expert'], 1)

    def test_resume_groups_by_assessed_level_and_never_imports(self):
        levels = ['Expert', 'Medium', 'Hard']
        targets = []
        def fake_maintain(path, request, *, max_pending, target_level):
            targets.append(target_level)
            data = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'kind': 'football-list-research', 'candidates': []}
            index = len(data['candidates'])
            data['candidates'].append(make_candidate(index, levels[index], requested=target_level))
            save_json(path, data)
            return None
        with tempfile.TemporaryDirectory() as directory:
            partial = run(directory, writer, max_attempts=2, per_level=1, maintain_fn=fake_maintain)
            self.assertEqual(partial['stopReason'], 'attempt-limit')
            self.assertEqual(partial['counts'], {'Easy': 1, 'Hard': 0, 'Expert': 1})
            complete = run(directory, writer, max_attempts=5, per_level=1, maintain_fn=fake_maintain)
            self.assertEqual(complete['stopReason'], 'preliminary-targets-met')
            self.assertEqual(complete['attemptsTotal'], 3)
            self.assertTrue(complete['needsHumanVerification'])
            self.assertFalse(complete['imported'])
            self.assertFalse((Path(directory) / 'fultons.db').exists())
            report = (Path(directory) / 'trial-review.md').read_text(encoding='utf-8')
            self.assertIn('AI critique only', report)
            self.assertIn('## Expert (1/1)', report)
            self.assertEqual(len(targets), 3)

    def test_quota_stops_and_preserves_model_checkpoint(self):
        def interrupted(path, request, *, max_pending, target_level):
            save_json(path, {'kind': 'football-list-research', 'candidates': [], 'pending': {'stage': 'critic'}})
            return {'kind': 'service', 'reason': 'Gemini request failed (HTTP 429).'}
        with tempfile.TemporaryDirectory() as directory:
            snapshots = []
            result = run(directory, writer, max_attempts=10, maintain_fn=interrupted,
                         on_progress=lambda manifest, data: snapshots.append((manifest, data)))
            self.assertEqual(snapshots[-1][1]['pending']['stage'], 'critic')
            self.assertEqual(result['stopReason'], 'provider-unavailable')
            self.assertEqual(result['attemptsTotal'], 1)
            self.assertTrue(result['pendingModelStage'])
            self.assertIn('429', result['lastIssue']['reason'])
            self.assertEqual(json.loads((Path(directory) / 'research.json').read_text())['pending']['stage'], 'critic')

    def test_resume_when_quota_fails_before_first_model_checkpoint(self):
        from tools.maintain_list_research import maintain
        search_calls = []
        def search(*args, **kwargs):
            search_calls.append(1)
            return []
        def maintain_with_fixture(path, request, **kwargs):
            return maintain(path, request, fetch=lambda _: PAGE, search=search, **kwargs)
        def interrupted(role, prompt, schema):
            raise RuntimeError('Gemini request failed (HTTP 429).')
        with tempfile.TemporaryDirectory() as directory:
            result = run(directory, interrupted, max_attempts=1, maintain_fn=maintain_with_fixture)
            self.assertEqual(result['stopReason'], 'provider-unavailable')
            self.assertTrue(result['sourceAwaitingRetry'])
            self.assertFalse(result['pendingModelStage'])
            result = run(directory, writer, max_attempts=1, maintain_fn=maintain_with_fixture)
            self.assertEqual(result['counts']['Hard'], 1)
            data = json.loads((Path(directory) / 'research.json').read_text(encoding='utf-8'))
            self.assertEqual(data['candidates'][0]['requestedLevel'], 'Easy')
            self.assertEqual(len(search_calls), 1)
            self.assertFalse(result['sourceAwaitingRetry'])

    def test_duplicate_or_modified_candidates_do_not_count(self):
        first = make_candidate(0, 'Easy')
        duplicate = deepcopy(first)
        changed = make_candidate(1, 'Hard')
        changed['question']['answers'][0]['name'] = 'Modified Player'
        eligible = preliminary({'candidates': [first, duplicate, changed]})
        self.assertEqual(len(eligible), 1)
        self.assertEqual(counts_for(eligible)['Easy'], 1)
        self.assertEqual(counts_for(eligible)['Hard'], 0)

    def test_three_source_failures_stop_without_claiming_success(self):
        def unavailable(path, request, *, max_pending, target_level):
            return {'kind': 'source', 'reason': 'No usable source.'}
        with tempfile.TemporaryDirectory() as directory:
            result = run(directory, writer, max_attempts=30, maintain_fn=unavailable)
            self.assertEqual(result['stopReason'], 'source-unavailable')
            self.assertEqual(result['attemptsTotal'], 3)
            self.assertEqual(sum(result['counts'].values()), 0)


if __name__ == '__main__':
    unittest.main()
