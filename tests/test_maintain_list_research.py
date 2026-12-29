import json
import tempfile
import unittest
from pathlib import Path

from tests.test_discover_football_lists import PAGE, RAW, writer
from tools.maintain_list_research import EXAMPLE_SOURCE, maintain
from tools.search_football_sources import LIST_QUERIES, search_list_sources


class ListResearchMaintenanceTests(unittest.TestCase):
    def test_resume_human_only_queue_without_creating_live_bank(self):
        with tempfile.TemporaryDirectory() as directory:
            queue = Path(directory) / 'research.json'
            calls = []
            def interrupted(role, prompt, schema):
                calls.append(role)
                if role == 'generate': return RAW
                raise RuntimeError('Gemini request failed (HTTP 429)')
            issue = maintain(queue, interrupted, search=lambda *a, **k: [], fetch=lambda _: PAGE)
            self.assertEqual(issue['kind'], 'service')
            self.assertIn('pending', json.loads(queue.read_text(encoding='utf-8')))
            def finish(role, prompt, schema):
                self.assertNotEqual(role, 'generate')
                return writer(role, prompt, schema)
            self.assertIsNone(maintain(queue, finish, search=self.fail, fetch=lambda _: PAGE))
            result = json.loads(queue.read_text(encoding='utf-8'))
            self.assertNotIn('pending', result)
            self.assertEqual(len(result['candidates']), 1)
            self.assertEqual(result['candidates'][0]['status'], 'needs-human-verification')
            self.assertNotIn('drafts', result)
            self.assertEqual(set(p.name for p in Path(directory).iterdir()),
                             {'research.json', 'research.json.lock', 'challenge-list-research.md'})
            self.assertIn('cannot be imported', (Path(directory) / 'challenge-list-research.md').read_text(encoding='utf-8'))
            self.assertEqual(result['candidates'][0]['source'], EXAMPLE_SOURCE)

    def test_service_failure_before_first_checkpoint_retries_same_source_and_target(self):
        with tempfile.TemporaryDirectory() as directory:
            queue = Path(directory) / 'research.json'
            def interrupted(role, prompt, schema):
                raise RuntimeError('Gemini request failed (HTTP 429).')
            issue = maintain(queue, interrupted, search=lambda *a, **k: [], fetch=lambda _: PAGE, target_level='Easy')
            self.assertEqual(issue['kind'], 'service')
            data = json.loads(queue.read_text(encoding='utf-8'))
            self.assertNotIn('pending', data)
            self.assertEqual(data['inFlightSource'], EXAMPLE_SOURCE)
            self.assertEqual(data['inFlightTarget'], 'Easy')
            self.assertNotIn(EXAMPLE_SOURCE, data['attemptedSources'])
            self.assertIsNone(maintain(queue, writer, search=self.fail, fetch=lambda _: PAGE, target_level='Expert'))
            saved = json.loads(queue.read_text(encoding='utf-8'))
            self.assertEqual(saved['candidates'][0]['requestedLevel'], 'Easy')
            self.assertEqual(saved['candidates'][0]['difficultyAssessment']['level'], 'Hard')
            self.assertIn(EXAMPLE_SOURCE, saved['attemptedSources'])
            self.assertNotIn('inFlightSource', saved)

    def test_transient_fetch_failure_is_deferred_and_retried_after_fresh_search(self):
        with tempfile.TemporaryDirectory() as directory:
            queue = Path(directory) / 'research.json'
            source = 'https://www.bbc.com/sport/football/retry-source'
            calls = []
            def fetch(url):
                calls.append(url)
                if url == source and calls.count(source) == 1:
                    raise OSError('temporary timeout')
                return PAGE
            self.assertIsNone(maintain(queue, writer, search=lambda *a, **k: [source], fetch=fetch))
            data = json.loads(queue.read_text(encoding='utf-8'))
            self.assertIn(source, data['deferredSources'])
            self.assertNotIn(source, data['attemptedSources'])
            self.assertIsNone(maintain(queue, writer, search=lambda *a, **k: [], fetch=fetch))
            data = json.loads(queue.read_text(encoding='utf-8'))
            self.assertEqual(calls.count(source), 2)
            self.assertIn(source, data['attemptedSources'])
            self.assertEqual(len(data['candidates']), 2)

    def test_inconsistent_saved_source_and_candidate_are_held(self):
        with tempfile.TemporaryDirectory() as directory:
            queue = Path(directory) / 'research.json'
            def interrupted(role, prompt, schema):
                if role == 'generate': return RAW
                raise RuntimeError('quota')
            maintain(queue, interrupted, search=lambda *a, **k: [], fetch=lambda _: PAGE)
            data = json.loads(queue.read_text(encoding='utf-8'))
            data['inFlightSource'] = 'https://www.bbc.com/sport/football/other'
            queue.write_text(json.dumps(data), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'differ'):
                maintain(queue, self.fail, search=self.fail, fetch=self.fail)

    def test_screens_unsuitable_sources_before_using_model(self):
        with tempfile.TemporaryDirectory() as directory:
            queue = Path(directory) / 'research.json'
            source = 'https://www.bbc.com/sport/football/unsuitable'
            fetched = []
            def fetch(url):
                fetched.append(url)
                return '<p>No source list.</p>' if url == source else PAGE
            self.assertIsNone(maintain(queue, writer, search=lambda *a, **k: [source], fetch=fetch))
            self.assertEqual(fetched, [source, EXAMPLE_SOURCE])
            self.assertEqual(len(json.loads(queue.read_text(encoding='utf-8'))['candidates']), 1)

    def test_remaining_search_results_are_screened_on_the_next_pass(self):
        with tempfile.TemporaryDirectory() as directory:
            queue = Path(directory) / 'research.json'
            sources = [f'https://www.bbc.com/sport/football/article-{i}' for i in range(8)]
            fetched = []
            def fetch(source):
                fetched.append(source)
                return '<p>No list.</p>'
            self.assertEqual(maintain(queue, self.fail, search=lambda *a, **k: sources, fetch=fetch)['kind'], 'source')
            self.assertEqual(len(fetched), 6)
            self.assertEqual(maintain(queue, self.fail, search=self.fail, fetch=fetch)['kind'], 'source')
            self.assertEqual(len(fetched), 9)
            self.assertEqual(len(set(fetched)), 9)

    def test_bad_or_unavailable_sources_never_reach_the_writer(self):
        with tempfile.TemporaryDirectory() as directory:
            queue = Path(directory) / 'research.json'
            seen = []
            def fetch(source):
                seen.append(source)
                raise OSError('unavailable')
            issue = maintain(queue, self.fail, search=lambda *a, **k: ['https://localhost/x', 'http://evil.example/'], fetch=fetch)
            self.assertEqual(issue['kind'], 'source')
            self.assertEqual(seen, [EXAMPLE_SOURCE])

    def test_search_finds_allowed_citations_from_record_pages(self):
        def api(params, timeout_sec):
            if params['action'] == 'query':
                return {'query': {'search': [{'title': 'FIFA World Cup records', 'snippet': 'Football records'}]}}
            return {'parse': {'externallinks': ['https://example.com/private',
                'https://www.bbc.com/sport/football/example?tracking=1']}}
        self.assertEqual(search_list_sources(LIST_QUERIES[0], api=api), ['https://www.bbc.com/sport/football/example'])
        with self.assertRaises(ValueError):
            search_list_sources('arbitrary query', api=api)


if __name__ == '__main__':
    unittest.main()
