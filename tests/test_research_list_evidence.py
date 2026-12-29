import unittest
import json
import tempfile
from pathlib import Path
from copy import deepcopy

from tests.test_review_list_research import candidate
from tools.research_list_evidence import enrich_one, research, select_evidence


class IndependentListEvidenceTests(unittest.TestCase):
    def test_selects_matching_reference_without_claiming_completeness(self):
        item = candidate()
        results = [
            {'source_url': item['source'], 'title':'same', 'excerpt':'Alex Example Bea Sample scored.'},
            {'source_url': 'https://example.org/related', 'title':'reference',
             'excerpt':'Alex Example and Bea Sample scored in football league finals in different years.'},
            {'source_url': 'https://example.org/duplicate', 'title':'duplicate', 'excerpt':'Alex Example and Bea Sample.'},
            {'source_url': 'https://user@evil.example/article', 'title':'bad', 'excerpt':'Alex Example Bea Sample'},
            {'source_url': 'https://another.example/unrelated', 'title':'unrelated', 'excerpt':'Alex Example is famous around the world.'},
        ]
        hits = select_evidence(item, results)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]['mentionedAnswers'], ['Alex Example', 'Bea Sample'])
        self.assertIn('does not establish', hits[0]['note'])
        self.assertLessEqual(len(hits[0]['excerpt'].split()), 25)

    def test_queue_enrichment_preserves_candidate_and_retries_unavailable_search(self):
        item = candidate()
        with tempfile.TemporaryDirectory() as directory:
            queue = Path(directory) / 'research.json'
            queue.write_text(json.dumps({'kind':'football-list-research','candidates':[item]}), encoding='utf-8')
            def unavailable(*args, **kwargs): raise OSError('offline')
            self.assertEqual(enrich_one(queue, collect=unavailable)['status'], 'search-unavailable')
            def collect(*args, **kwargs):
                return [{'source_url':'https://example.org/article','title':'reference',
                         'excerpt':'Alex Example and Bea Sample scored football league goals in finals.'}]
            self.assertEqual(enrich_one(queue, collect=collect)['status'], 'sources-to-review')
            saved = json.loads(queue.read_text(encoding='utf-8'))
            self.assertEqual(saved['candidates'][0], item)
            self.assertEqual(saved['evidenceLeads'][item['digest']]['status'], 'sources-to-review')
            report = (Path(directory) / 'challenge-list-research.md').read_text(encoding='utf-8')
            self.assertIn('not proof', report)
            self.assertIn('https://example.org/article', report)
            self.assertIsNone(enrich_one(queue, collect=self.fail))
            self.assertFalse((Path(directory) / 'fultons.db').exists())

    def test_search_uses_candidate_and_reports_unavailable_without_fabrication(self):
        item = candidate()
        def collect(probe, **kwargs):
            self.assertIn('Alex Example', probe['evidence_query'])
            self.assertEqual(probe['correct_answer'], 'Alex Example')
            return [{'source_url':'https://example.org/article','title':'reference',
                     'excerpt':'Alex Example and Bea Sample scored football league goals in finals.'}]
        result = research(item, collect=collect)
        self.assertEqual(result['status'], 'sources-to-review')
        self.assertEqual(result['candidateDigest'], item['digest'])
        self.assertNotIn('passed', result)
        def unavailable(*args, **kwargs): raise OSError('offline')
        result = research(item, collect=unavailable)
        self.assertEqual(result['status'], 'search-unavailable')
        self.assertEqual(result['sources'], [])
        changed = deepcopy(item)
        changed['question']['answers'][0]['name'] = 'Changed Player'
        with self.assertRaisesRegex(ValueError, 'changed'):
            research(changed, collect=collect)


if __name__ == '__main__':
    unittest.main()
