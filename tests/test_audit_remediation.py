"""Regressions from observed production content, with no live model calls."""
import json
import sqlite3
import unittest

import daily_quiz
import server
from test_daily_quiz import valid_question


class QuizEditorialTests(unittest.TestCase):
    def test_entities_are_normalized_before_validating_choices(self):
        q = valid_question()
        q['choices'] = ['Johannes M&uuml;ller', 'Helmholtz', 'Weber', 'Fechner']
        q['correct_answer'] = 'Johannes M&uuml;ller'
        result = daily_quiz.validate_question(q)
        self.assertTrue(result.passed, result.reason)
        self.assertEqual(result.question['correct_answer'], 'Johannes Müller')
        self.assertEqual(q['correct_answer'], 'Johannes M&uuml;ller')

    def test_sanfrecce_name_matching_is_rejected(self):
        q = valid_question('football')
        q.update(question="Which Japanese club uses the name 'Sanfrecce', meaning three arrows?",
                 choices=['Sanfrecce Hiroshima', 'Urawa Red Diamonds', 'Kashima Antlers', 'Gamba Osaka'],
                 correct_answer='Sanfrecce Hiroshima')
        self.assertIn('gives away', daily_quiz.validate_question(q).reason)

    def test_shared_quoted_word_is_not_a_giveaway(self):
        self.assertFalse(daily_quiz.answer_is_given_away("Which 'United' club won the competition?", ['Manchester United', 'Leeds United', 'West Ham United', 'Newcastle United'], 'Leeds United'))

    def test_stadium_themes_cannot_fill_one_round(self):
        first = valid_question('football')
        first.update(question='Which stadium hosted the deciding match in this tournament?', correct_answer='Maracana')
        second = valid_question('football', 'medium')
        second.update(question="Which club plays at the stadium nicknamed the Marakana?", correct_answer='Red Star Belgrade')
        self.assertFalse(daily_quiz.check_repetition(second, [first], reject_any_repeated_answer=True).passed)
        second['subject'] = 'general_knowledge'
        self.assertTrue(daily_quiz.check_repetition(second, [first], reject_any_repeated_answer=True).passed)

    def test_completed_result_decodes_text_and_exposes_verified_payoff(self):
        q = {**valid_question(), 'id': 77, 'choices': ['M&uuml;ller', 'Weber', 'Fechner', 'Helmholtz'], 'correct_answer': 'M&uuml;ller', 'interesting_reason': 'A verified memorable payoff.'}
        before = server.quiz_content_version([q])
        answers = [{'questionId': daily_quiz.public_question_id(77), 'choiceId': daily_quiz.public_choice_id(77, 0)}]
        _, results, scores = server.adjudicate_quiz_answers([q], answers)
        self.assertEqual(results[0]['correctAnswer'], 'Müller')
        self.assertEqual(results[0]['interestingReason'], q['interesting_reason'])
        self.assertTrue(results[0]['correct'])
        self.assertEqual(before, server.quiz_content_version([q]))

    def test_failed_ideas_survive_short_feedback_window(self):
        conn = sqlite3.connect(':memory:')
        self.addCleanup(conn.close)
        conn.row_factory = sqlite3.Row
        daily_quiz.initialize_database(conn)
        for index in range(20):
            daily_quiz.save_attempt(conn, quiz_date='2026-09-20', subject='football', difficulty='easy', attempt_number=index+1, provider='fixture', generated={'correct_answer': f'Club {index}'}, critic=None, passed=False, failure_reason='Unsupported premise.')
        self.assertEqual(len(daily_quiz.failed_answer_blocklist(conn, '2026-09-20', 'football')), 20)
