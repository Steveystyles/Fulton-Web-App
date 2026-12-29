import unittest
from copy import deepcopy

from tools.discover_football_lists import digest, discover, source_lists, validate_question


PAGE = '''<meta property="article:published_time" content="2026-05-31T10:00:00Z">
<h2>Players to score in multiple finals</h2><ul>
<li>Alex Example — 2005 and 2009</li><li>Bea Sample — 2010 and 2016</li>
</ul>'''
QUESTION = 'Name as many players as you can who scored in two Example League finals as of 30 May 2026.'
RAW = {'listIndex': 0, 'prompt': QUESTION,
       'answers': [{'itemIndex': 0, 'name': 'Alex Example'}, {'itemIndex': 1, 'name': 'Bea Sample'}]}


def writer(role, prompt, schema):
    if role == 'generate':
        return RAW
    if 'level' in schema['properties']:
        return {'level': 'Hard', 'reason': 'Specific football knowledge.'}
    return {'passed': True, 'reason': 'The list and scope match.'}


class ListDiscoveryTests(unittest.TestCase):
    def test_extracts_heading_and_complete_visible_list(self):
        self.assertEqual(source_lists(PAGE)[0]['items'], ['Alex Example — 2005 and 2009', 'Bea Sample — 2010 and 2016'])
        self.assertEqual(source_lists(PAGE.replace('<li>Bea Sample', '<li><ul><li>nested</li></ul>Bea Sample')), [])
        self.assertEqual(source_lists(PAGE.replace('Players to score in multiple finals', 'Advertisement')), [])

    def test_extracts_counted_named_sections_only_from_the_article_body(self):
        article = ("<h1>The two players to score in finals</h1>"
                   "<div><h4>Unrelated Person</h4><p>Outside the article body entirely.</p></div>"
                   "<article class='ff-article'><div class='ff-article__body'>"
                   "<h4>Alex Example</h4><p>Alex Example scored twice in separate finals.</p>"
                   "<p><strong>Bea Sample</strong></p><p>Bea Sample scored twice in separate finals.</p>"
                   "<h4>Follow the Football Social Media</h4><p>Subscribe to the newsletter.</p>"
                   "</div></article>")
        groups = source_lists(article)
        self.assertEqual(len(groups), 1)
        self.assertEqual([item.split(':')[0] for item in groups[0]['items']], ['Alex Example', 'Bea Sample'])
        self.assertEqual(source_lists(article.replace('two players', 'three players')), [])
        self.assertEqual(source_lists(article.replace('The two players', 'The two best players')), [])
        self.assertEqual(source_lists(article.replace("class='ff-article__body'", "class='other'")), [])

    def test_named_sections_can_include_country_and_tournament_year(self):
        article = ("<h1>The two players to win the World Cup for Example United</h1>"
                   "<article class='ff-article'><div class='ff-article__body'>"
                   "<h3>Alex Example (England – 1966)</h3><p>Alex won the tournament as a club player.</p>"
                   "<h3>Bea Sample (France – 2018)</h3><p>Bea won the tournament as a club player.</p>"
                   "</div></article>")
        groups = source_lists(article)
        self.assertEqual(len(groups), 1)
        self.assertTrue(groups[0]['items'][0].startswith('Alex Example (England – 1966):'))
        clubs = source_lists(article.replace('England – 1966', 'Example United').replace('France – 2018', 'Sample City'))
        self.assertEqual(len(clubs), 1)
        self.assertTrue(clubs[0]['items'][0].startswith('Alex Example (Example United):'))
        pairs = article.replace('(England – 1966)', '– Example United and Sample City').replace(
            '(France – 2018)', '– Sample City and Example United')
        self.assertEqual(len(source_lists(pairs)), 1)
        self.assertEqual(source_lists(pairs.replace('<h3>Bea', '<p><strong>Read also: links</strong></p><h3>Bea')),
                         source_lists(pairs))
        self.assertEqual(source_lists(article.replace('England – 1966', 'England 1966')), [])
        self.assertEqual(source_lists(article.replace('Alex Example (England – 1966)', 'Ten Players (England – 1966)')), [])

    def test_requires_each_verbatim_answer_and_date(self):
        groups = source_lists(PAGE)
        self.assertEqual(len(validate_question(RAW, groups, '2026-05-31')['answers']), 2)
        for change in ('missing', 'invented', 'reordered', 'late', 'vague', 'spoiler'):
            raw = deepcopy(RAW)
            if change == 'missing': raw['answers'].pop()
            if change == 'invented': raw['answers'][0]['name'] = 'Invented Player'
            if change == 'reordered': raw['answers'].reverse()
            if change == 'late': raw['prompt'] = raw['prompt'].replace('30 May', '30 June')
            if change == 'vague': raw['prompt'] = raw['prompt'].replace('30 May ', '')
            if change == 'spoiler': raw['prompt'] = raw['prompt'].replace('who scored', 'including Alex Example who scored')
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_question(raw, groups, '2026-05-31')

    def test_competition_scope_date_ranges_and_relative_seasons_are_checked(self):
        groups = source_lists(PAGE)
        def check(prompt, data=None):
            raw = deepcopy(RAW)
            raw['prompt'] = prompt
            return validate_question(raw, data or groups, '2026-05-31')
        with self.assertRaisesRegex(ValueError, 'men.s or women.s'):
            check('Name as many players as you can who scored at the World Cup as of 30 May 2026.')
        with self.assertRaisesRegex(ValueError, 'minimum'):
            check("Name as many players as you can who scored in four different men's World Cups as of 30 May 2026.")
        with self.assertRaisesRegex(ValueError, 'relative seasons'):
            check("Name as many players as you can who scored in the last four men's Premier League seasons as of 30 May 2026.")
        dated = deepcopy(groups)
        dated[0]['heading'] = '1992 – 2020: Players to score in finals'
        with self.assertRaisesRegex(ValueError, 'year range'):
            check("Name as many players as you can who scored in men's Premier League finals as of 30 May 2026.", dated)
        historical = deepcopy(groups)
        historical[0]['items'][0] += ' In 1960 he scored.'
        with self.assertRaisesRegex(ValueError, 'European Cup'):
            check("Name as many players as you can who scored in men's Champions League finals as of 30 May 2026.", historical)
        self.assertEqual(len(check("Name as many players as you can who scored in at least four different men's World Cups as of 30 May 2026.")['answers']), 2)

    def test_conversational_ranked_prompt_keeps_cutoff_in_visible_note(self):
        raw = deepcopy(RAW)
        raw['prompt'] = 'Name the two youngest players to reach 300 EPL appearances.'
        raw['scopeNote'] = "Men's Premier League record as of 30 May 2026."
        question = validate_question(raw, source_lists(PAGE), '2026-05-31')
        self.assertEqual(question['prompt'], raw['prompt'])
        self.assertEqual(question['scopeNote'], raw['scopeNote'])
        abbreviated = deepcopy(raw)
        abbreviated['scopeNote'] = abbreviated['scopeNote'].replace('30 May', '30 Apr')
        self.assertEqual(validate_question(abbreviated, source_lists(PAGE), '2026-05-31')['scopeNote'], abbreviated['scopeNote'])
        changed = deepcopy(raw)
        changed['prompt'] = changed['prompt'].replace('two', 'five')
        with self.assertRaisesRegex(ValueError, 'ranked set'):
            validate_question(changed, source_lists(PAGE), '2026-05-31')
        changed = deepcopy(raw)
        changed['scopeNote'] += ' Alex Example is one.'
        with self.assertRaisesRegex(ValueError, 'reveals an answer'):
            validate_question(changed, source_lists(PAGE), '2026-05-31')

    def test_chronological_first_list_can_omit_cutoff_when_source_names_complete_set(self):
        raw = deepcopy(RAW)
        raw['prompt'] = 'Name the first 2 players to reach 300 EPL appearances.'
        raw['scopeNote'] = "Men's Premier League."
        groups = source_lists(PAGE)
        groups[0]['heading'] = 'The first two players to reach 300 Premier League appearances'
        self.assertEqual(validate_question(raw, groups, '2026-05-31')['prompt'], raw['prompt'])
        for prompt, heading in [
            ('Name the 2 youngest players to reach 300 EPL appearances.', groups[0]['heading']),
            ('Name the first 2 youngest players to reach 300 EPL appearances.', groups[0]['heading']),
            (raw['prompt'], 'The two youngest players to reach 300 Premier League appearances'),
            (raw['prompt'], 'The first three players to reach 300 Premier League appearances'),
        ]:
            with self.subTest(prompt=prompt, heading=heading), self.assertRaisesRegex(ValueError, 'as-of date'):
                other = deepcopy(raw)
                other['prompt'] = prompt
                changed = deepcopy(groups)
                changed[0]['heading'] = heading
                validate_question(other, changed, '2026-05-31')
        other = deepcopy(raw)
        other['prompt'] = other['prompt'].replace('first 2', 'first 5')
        with self.assertRaisesRegex(ValueError, 'ranked set'):
            validate_question(other, groups, '2026-05-31')
        with self.assertRaisesRegex(ValueError, 'as-of date'):
            validate_question(raw, groups, None)

    def test_first_list_can_use_final_ordinal_in_source_item(self):
        groups = source_lists(PAGE)
        groups[0]['heading'] = 'The two players to reach 300 Premier League appearances'
        groups[0]['items'][1] += ' Bea Sample became the second player to reach the milestone.'
        raw = deepcopy(RAW)
        raw['prompt'] = 'Name the first 2 players to reach 300 EPL appearances.'
        raw['scopeNote'] = "Men's Premier League."
        self.assertEqual(len(validate_question(raw, groups, '2026-05-31')['answers']), 2)
        for altered in ('Name the first 2 players to reach 300 La Liga appearances.',
                        'Name the first 2 players to reach 300 EPL starts.',
                        'Name the first 2 players to reach 300 EPL appearances for Liverpool.'):
            with self.subTest(altered=altered), self.assertRaises(ValueError):
                validate_question(dict(raw, prompt=altered), groups, '2026-05-31')
        for heading, tail in [
            ('The two youngest players to reach 300 Premier League appearances', groups[0]['items'][1]),
            (groups[0]['heading'], groups[0]['items'][1].replace('second player', 'third player')),
            (groups[0]['heading'], groups[0]['items'][1].replace('became the second player', 'was not the second player')),
        ]:
            with self.subTest(heading=heading, tail=tail), self.assertRaisesRegex(ValueError, 'as-of date'):
                changed = deepcopy(groups)
                changed[0]['heading'], changed[0]['items'][1] = heading, tail
                validate_question(raw, changed, '2026-05-31')

    def test_checkpoint_resumes_without_redrafting_and_detects_changed_evidence(self):
        checkpoints = []
        def interrupted(role, prompt, schema):
            if role == 'generate': return RAW
            raise RuntimeError('quota')
        with self.assertRaises(RuntimeError):
            discover(PAGE, 'source', interrupted, lambda item: checkpoints.append(deepcopy(item)))
        pending = checkpoints[-1]
        self.assertEqual(pending['digest'], digest(pending))
        def finish(role, prompt, schema):
            self.assertNotEqual(role, 'generate')
            return writer(role, prompt, schema)
        result = discover(PAGE, 'source', finish, previous=pending)
        self.assertEqual(result['status'], 'needs-human-verification')
        self.assertEqual(result['difficultyAssessment']['level'], 'Hard')
        self.assertEqual(result['question']['answers'][0]['aliases'], [])
        with self.assertRaisesRegex(ValueError, 'changed'):
            discover(PAGE.replace('2005 and 2009', '2005 and 2008'), 'source', finish, previous=pending)

    def test_model_gets_one_corrective_retry_for_format_error(self):
        calls = []
        def request(role, prompt, schema):
            calls.append((role, prompt))
            if role == 'generate' and sum(call[0] == 'generate' for call in calls) == 1:
                invalid = deepcopy(RAW)
                invalid['prompt'] = 'Name every player to score in multiple finals as of 30 May 2026.'
                return invalid
            return writer(role, prompt, schema)
        result = discover(PAGE, 'source', request)
        self.assertEqual(result['question']['prompt'], QUESTION)
        generation_calls = [call for call in calls if call[0] == 'generate']
        self.assertEqual(len(generation_calls), 2)
        self.assertIn('previous response failed', generation_calls[1][1])
        self.assertIn('Name the players', generation_calls[1][1])

    def test_no_suitable_list_does_not_trigger_corrective_retry(self):
        calls = []
        def reject(role, prompt, schema):
            calls.append(role)
            return {'listIndex': -1, 'prompt': '', 'answers': []}
        with self.assertRaisesRegex(ValueError, 'no suitable'):
            discover(PAGE, 'source', reject)
        self.assertEqual(calls, ['generate'])

    def test_critic_failure_is_not_assessed(self):
        def reject(role, prompt, schema):
            if role == 'generate': return RAW
            if 'level' in schema['properties']: self.fail('Should not assess')
            return {'passed': False, 'reason': 'Not a complete list.'}
        result = discover(PAGE, 'source', reject)
        self.assertIsNone(result['difficultyAssessment'])
        self.assertFalse(result['critique']['passed'])


if __name__ == '__main__':
    unittest.main()
