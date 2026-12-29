import unittest
import json
import tempfile
from pathlib import Path
from copy import deepcopy

from tests.test_discover_football_lists import PAGE, writer
from tools.discover_football_lists import discover
from tools.draft_daily_challenge import digest, reviewable
from tools.football_facts import verify_football
from tools.maintain_list_research import EXAMPLE_SOURCE
from tools.maintain_challenge_bank import queue_issue
from tools.review_list_research import prepare

CORROBORATION = 'https://www.bbc.com/sport/football/example'
SECONDARY = '<p>Alex Example and Bea Sample scored in separate finals.</p>'
FACT_NOTE = 'I checked both sources for scope and completeness.'
DIFFICULTY_NOTE = 'This requires specialist football knowledge.'


def candidate():
    return discover(PAGE, EXAMPLE_SOURCE, writer)


def build(item=None, **kwargs):
    return prepare(item or candidate(), PAGE, CORROBORATION, SECONDARY, level=2,
                   fact_reason=FACT_NOTE, difficulty_reason=DIFFICULTY_NOTE, **kwargs)


class ReviewListResearchTests(unittest.TestCase):
    def test_reviewed_list_becomes_reviewable_but_not_imported(self):
        draft = build(aliases={'Alex Example': {'surname': 'Example', 'reason': 'Unique within this source pool.'}})
        self.assertTrue(reviewable(draft))
        self.assertIsNone(queue_issue(draft))
        self.assertEqual(draft['question']['answers'][0]['aliases'], ['Example'])
        self.assertEqual(draft['question']['answers'][1]['aliases'], [])
        self.assertEqual(draft['factCheck']['kind'], 'human-reviewed-source-list')
        pages = {EXAMPLE_SOURCE: PAGE, CORROBORATION: SECONDARY}
        self.assertEqual(verify_football(draft['question'], pages)['checkedAnswers'], 2)

    def test_human_decisions_are_required_and_bound_to_the_draft(self):
        with self.assertRaisesRegex(ValueError, 'substantive'):
            prepare(candidate(), PAGE, CORROBORATION, SECONDARY, level=2, fact_reason='', difficulty_reason=DIFFICULTY_NOTE)
        changed = build()
        changed['discoveryReview']['verified'] = False
        changed['digest'] = digest(changed)
        self.assertFalse(reviewable(changed))
        changed = build(aliases={'Alex Example': {'surname': 'Example', 'reason': 'Unique within this source pool.'}})
        changed['discoveryReview']['aliasReviews'].clear()
        changed['digest'] = digest(changed)
        self.assertFalse(reviewable(changed))

    def test_changed_primary_and_incomplete_or_same_host_corroboration_fail(self):
        item = candidate()
        with self.assertRaisesRegex(ValueError, 'changed'):
            prepare(item, PAGE.replace('2005 and 2009', '2006 and 2009'), CORROBORATION, SECONDARY,
                    level=2, fact_reason=FACT_NOTE, difficulty_reason=DIFFICULTY_NOTE)
        with self.assertRaisesRegex(ValueError, 'every player'):
            prepare(item, PAGE, CORROBORATION, '<p>Alex Example only.</p>', level=2,
                    fact_reason=FACT_NOTE, difficulty_reason=DIFFICULTY_NOTE)
        with self.assertRaisesRegex(ValueError, 'every player'):
            prepare(item, PAGE, CORROBORATION, '<script>Alex Example Bea Sample</script>', level=2,
                    fact_reason=FACT_NOTE, difficulty_reason=DIFFICULTY_NOTE)
        with self.assertRaisesRegex(ValueError, 'every player'):
            prepare(item, PAGE, CORROBORATION, '<span hidden>Alex Example Bea Sample</span>', level=2,
                    fact_reason=FACT_NOTE, difficulty_reason=DIFFICULTY_NOTE)
        with self.assertRaisesRegex(ValueError, 'different publisher'):
            prepare(item, PAGE, EXAMPLE_SOURCE, SECONDARY, level=2,
                    fact_reason=FACT_NOTE, difficulty_reason=DIFFICULTY_NOTE)

    def test_two_hosts_of_the_same_publisher_are_not_independent(self):
        from tools.review_list_evidence import validate_metadata
        item = build()['question']
        item['source'] = 'https://www.bbc.com/sport/football/primary'
        item['corroborationSource'] = 'https://www.bbc.co.uk/sport/football/secondary'
        with self.assertRaisesRegex(ValueError, 'different publisher'):
            validate_metadata(item)

    def test_human_wording_revision_preserves_original_and_requires_reason(self):
        from tools.discover_football_lists import digest as research_digest
        from tools.maintain_list_research import resolve
        from tools.maintain_challenge_bank import write_review_report
        original = candidate()
        original['question']['prompt'] = 'Name as many players as you can who scored in World Cup finals as of 30 May 2026.'
        original['digest'] = research_digest(original)
        with self.assertRaisesRegex(ValueError, 'men.s or women.s'):
            prepare(original, PAGE, CORROBORATION, SECONDARY, level=2, fact_reason=FACT_NOTE,
                    difficulty_reason=DIFFICULTY_NOTE)
        revised = "Name as many players as you can who scored in men's World Cup finals as of 30 May 2026."
        with self.assertRaisesRegex(ValueError, 'wording review'):
            prepare(original, PAGE, CORROBORATION, SECONDARY, level=2, fact_reason=FACT_NOTE,
                    difficulty_reason=DIFFICULTY_NOTE, revised_prompt=revised)
        draft = prepare(original, PAGE, CORROBORATION, SECONDARY, level=2, fact_reason=FACT_NOTE,
                        difficulty_reason=DIFFICULTY_NOTE, revised_prompt=revised,
                        wording_reason='Clarified the men\'s competition scope.')
        self.assertTrue(reviewable(draft))
        self.assertEqual(draft['wordingRevision']['originalPrompt'], original['question']['prompt'])
        altered = deepcopy(draft)
        altered['wordingRevision']['reason'] = ''
        altered['digest'] = digest(altered)
        self.assertFalse(reviewable(altered))
        stripped = deepcopy(draft)
        stripped.pop('wordingRevision')
        stripped['digest'] = digest(stripped)
        self.assertFalse(reviewable(stripped))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'research.json'
            path.write_text(json.dumps({'kind':'football-list-research','candidates':[original]}), encoding='utf-8')
            resolve(path, original['digest'], 'reviewed', FACT_NOTE, reviewed_draft=draft)
            report = Path(directory) / 'passing.md'
            write_review_report(report, {'drafts':[draft]}, only_ready=True)
            text = report.read_text(encoding='utf-8')
            self.assertIn('AI critic of original wording', text)
            self.assertIn('Human wording review', text)
            self.assertIn(original['question']['prompt'], text)

    def test_reviewer_can_move_cutoff_into_a_visible_scope_note(self):
        item = candidate()
        revised = 'Name the two players who scored in Example League finals.'
        note = 'Example League record as of 30 May 2026.'
        draft = prepare(item, PAGE, CORROBORATION, SECONDARY, level=2, fact_reason=FACT_NOTE,
                        difficulty_reason=DIFFICULTY_NOTE, revised_prompt=revised, revised_scope_note=note,
                        wording_reason='Shortened the question and kept the cutoff visible.')
        self.assertEqual(draft['question']['prompt'], revised)
        self.assertEqual(draft['question']['scopeNote'], note)
        self.assertTrue(reviewable(draft))
        changed = deepcopy(draft)
        changed['question']['scopeNote'] = 'Record as of 30 May 2027.'
        changed['digest'] = digest(changed)
        self.assertFalse(reviewable(changed))

    def test_unreviewed_or_invented_aliases_are_rejected(self):
        for aliases in ({'Alex Example': {'surname': 'Ace', 'reason': 'A familiar nickname.'}},
                        {'Alex Example': {'surname': 'Example', 'reason': ''}},
                        {'Imaginary Player': {'surname': 'Player', 'reason': 'No ambiguity exists here.'}}):
            with self.subTest(aliases=aliases), self.assertRaises(ValueError):
                build(aliases=aliases)

    def test_review_decision_opens_capacity_and_prepares_review_queue_without_import(self):
        from tools.maintain_list_research import maintain, resolve
        from tools.maintain_challenge_bank import add_trial_drafts
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'research.json'
            maintain(path, writer, fetch=lambda _: PAGE, search=lambda *a, **k: [], max_pending=1)
            data = json.loads(path.read_text(encoding='utf-8'))
            item = data['candidates'][0]
            draft = build(item)
            with self.assertRaisesRegex(ValueError, 'matching'):
                resolve(path, item['digest'], 'reviewed', FACT_NOTE)
            decision = resolve(path, item['digest'], 'reviewed', FACT_NOTE, reviewed_draft=draft)
            self.assertEqual(decision['draftDigest'], draft['digest'])
            review_queue = {'drafts': []}
            self.assertEqual(add_trial_drafts(review_queue, {'version': 1, 'drafts': [draft]}), 1)
            self.assertIsNone(queue_issue(review_queue['drafts'][0]))
            from tools.maintain_challenge_bank import write_review_report
            report = Path(directory) / 'passing.md'
            write_review_report(report, review_queue, only_ready=True)
            self.assertIn(FACT_NOTE, report.read_text(encoding='utf-8'))
            self.assertIn('player names in page text', report.read_text(encoding='utf-8'))
            self.assertFalse((Path(directory) / 'fultons.db').exists())
            source = 'https://www.bbc.com/sport/football/new-example'
            self.assertIsNone(maintain(path, writer, fetch=lambda _: PAGE,
                                       search=lambda *a, **k: [source], max_pending=1))
            data = json.loads(path.read_text(encoding='utf-8'))
            self.assertEqual(len(data['candidates']), 2)
            self.assertEqual(data['decisions'][item['digest']]['status'], 'reviewed')

    def test_decision_rejects_wrong_draft_and_dismissal_preserves_evidence(self):
        from tools.maintain_list_research import maintain, resolve
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'research.json'
            maintain(path, writer, fetch=lambda _: PAGE, search=lambda *a, **k: [])
            item = json.loads(path.read_text(encoding='utf-8'))['candidates'][0]
            wrong = build()
            wrong['question']['researchDigest'] = 'a' * 64
            wrong['digest'] = digest(wrong)
            with self.assertRaisesRegex(ValueError, 'does not match'):
                resolve(path, item['digest'], 'reviewed', FACT_NOTE, reviewed_draft=wrong)
            resolve(path, item['digest'], 'dismissed', 'Source does not prove completeness.')
            data = json.loads(path.read_text(encoding='utf-8'))
            self.assertEqual(data['candidates'][0]['digest'], item['digest'])
            self.assertEqual(data['decisions'][item['digest']]['status'], 'dismissed')
            with self.assertRaisesRegex(ValueError, 'already resolved'):
                resolve(path, item['digest'], 'dismissed', 'Second review is not allowed.')

    def test_verification_detects_removed_or_changed_evidence(self):
        item = build()['question']
        with self.assertRaisesRegex(ValueError, 'changed'):
            verify_football(item, {EXAMPLE_SOURCE: PAGE.replace('2005 and 2009', '2005 and 2008'),
                                   CORROBORATION: SECONDARY})
        with self.assertRaisesRegex(ValueError, 'every player'):
            verify_football(item, {EXAMPLE_SOURCE: PAGE, CORROBORATION: '<p>Bea Sample</p>'})
        altered = deepcopy(item)
        altered['answers'][0]['name'] = 'Imaginary Player'
        with self.assertRaises(ValueError):
            verify_football(altered, {EXAMPLE_SOURCE: PAGE, CORROBORATION: SECONDARY})


if __name__ == '__main__':
    unittest.main()
