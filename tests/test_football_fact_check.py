import sqlite3
import unittest
from contextlib import closing
from unittest.mock import patch

import daily_challenge
from tools.draft_daily_challenge import approve, make_football_draft, reviewable
from tools.football_facts import (WINNER_SOURCES, backup_boot_rows, cached_page, published_fa_cup_question,
                                  published_finalists_question, published_results_question, season_rows, verify_football)
from tools.football_results import scoped_results_question
from tools.maintain_challenge_bank import check_football_draft


class FootballFactCheckTests(unittest.TestCase):
    def setUp(self):
        mocked = patch("tools.draft_daily_challenge.assess_difficulty",
                       side_effect=lambda q, request: {"level": daily_challenge.LEVELS[q["level"]],
                                                       "reason": "Test assessment"})
        mocked.start()
        self.addCleanup(mocked.stop)

    def test_achievement_requires_matching_clubs_and_complete_list(self):
        from tools.football_achievements import UEFA, UEFA_SCORERS, question_from_source
        from tools.draft_daily_challenge import verified_trial_draft
        topic = "champions-different-clubs"
        page = ("<h3>Which player has scored most goals in Champions League finals?</h3>"
                "<p>UEFA Champions League<br>4 Cristiano Ronaldo (Man United, Real Madrid)"
                "<br>2 Mario Mandžukić (Bayern, Juventus)<br>2 Kai Havertz (Chelsea, Arsenal)</p>")
        scorers = ("one of only three players for two different clubs "
                   "Cristiano Ronaldo (Manchester United 2007/08, Real Madrid 2013/14, 2016/17) "
                   "Mario Mandžukić (Bayern München 2012/13, Juventus 2016/17) "
                   "Kai Havertz (Chelsea 2020/21, Arsenal 2025/26)")
        pages = {UEFA: page, UEFA_SCORERS: scorers}
        question, evidence = question_from_source(topic, pages)
        self.assertIn("Arsenal 2025/26", evidence[-1]["sources"][1]["excerpt"])
        self.assertEqual(question["answers"][0]["aliases"], [])
        def writer(role, prompt, schema):
            if role == "generate":
                return {"prompt": question["prompt"]}
            return {"passed": True, "reason": "The supplied records confirm the achievement."}
        draft = verified_trial_draft(2, (topic,), writer, pages)
        self.assertTrue(reviewable(draft))
        self.assertTrue(draft["factCheck"]["passed"])
        for bad_pages in ({UEFA: page.replace("Chelsea, Arsenal", "Chelsea"), UEFA_SCORERS: scorers},
                          {UEFA: page, UEFA_SCORERS: scorers.replace("Arsenal 2025/26", "")}):
            with self.assertRaises(ValueError):
                verify_football(draft["question"], bad_pages)
        with self.assertRaises(ValueError):
            verify_football(dict(draft["question"], scopeNote="All European Cup finals."), pages)

    def test_former_club_hat_trick_proves_current_player_as_well_as_predecessors(self):
        from tools.football_achievements import RECORDS, question_from_source
        topic = "premier-former-club-hat-tricks"
        source = RECORDS[topic][0]
        page = ("Chris Wood made a devastating return, scoring a hat-trick against his former club. "
                "He was the fourth player to score a hat-trick against a former club after "
                "Andy Cole against Newcastle, Marcus Bent against Blackburn Rovers and Josh King against Everton.")
        question, evidence = question_from_source(topic, {source: page})
        self.assertEqual(question["required"], 4)
        self.assertIn("Chris Wood made", evidence[-1]["sources"][0]["excerpt"])
        with self.assertRaises(ValueError):
            question_from_source(topic, {source: page.replace("his former club", "a different club")})

    def test_first_world_cup_winners_count_countries_not_editions(self):
        from tools.football_results import first_world_cup_winners
        question, _ = first_world_cup_winners(5, 1)
        question["id"] = "ai-" + question["id"]
        page = ("<h3>Palmares</h3><pre>1930 Uruguay\n1934 Italy\n1938 Italy\n1942 not held\n"
                "1946 not held\n1950 Uruguay\n1954 West Germany\n1958 Brazil\n1962 Brazil\n"
                "1966 England\n1970 Brazil\n1974 West Germany\n1978 Argentina</pre>")
        source = "https://www.rsssf.org/tablesw/worldcup.html"
        checked = verify_football(question, {source: page})
        self.assertEqual(max(checked["records"]), 1966)
        self.assertEqual({a["name"] for a in question["answers"]}, {"Germany", "England", "Italy", "Uruguay", "Brazil"})
        self.assertIn("West Germany", next(a for a in question["answers"] if a["name"] == "Germany")["aliases"])
        for broken in (page.replace("1950 Uruguay", ""), page.replace("1966 England", "1966 Argentina"),
                       page.replace("1962 Brazil", "1962 Brazil\n1962 Brazil")):
            with self.assertRaises(ValueError):
                verify_football(question, {source: broken})
        with self.assertRaises(ValueError):
            verify_football(dict(question, prompt=question["prompt"].replace("first", "last")), {source: page})

    def test_reviewing_several_finals_as_easy_keeps_the_original_scope(self):
        from tools.draft_daily_challenge import review_football_list_difficulty
        question, evidence = scoped_results_question(2, 'fa-cup-finalists', 2023, 2024)
        def writer(role, prompt, schema):
            return {"prompt": question["prompt"]} if role == "generate" else {"passed": True, "reason": "Correct final."}
        draft = make_football_draft(question, evidence, writer)
        page = ('2023 Manchester City 2 Manchester United 1\n'
                '2024 Manchester United 2 Manchester City 1\n')
        pages = {question['source']: page}
        check_football_draft(draft, pages)
        revised = review_football_list_difficulty(draft, 0, 'The Wembley final is widely remembered in the UK.')
        self.assertEqual(revised['question']['level'], 0)
        self.assertTrue(reviewable(revised))
        self.assertEqual(verify_football(revised['question'], pages)['records'],
                         {2023: ['Manchester City', 'Manchester United'], 2024: ['Manchester United', 'Manchester City']})

    def test_winner_questions_compare_each_season_with_independent_results(self):
        pages = {
            'premier': ('<h2>FA Premier League Champions 1993-now</h2><pre>'
                        '2021 Manchester City\n2022 Manchester City\n2023 Manchester City\n'
                        '2024 -Manchester City\n2025 -Liverpool\n</pre>'),
            'champions': ('<h4>Palmares</h4><pre>2018/19 Liverpool\n2019/20 Bayern München\n'
                          '2020/21 Chelsea\n2021/22 Real Madrid\n</pre>'),
            'fa-cup': ('2022 Liverpool 0 Chelsea 0* 6-5 pen\n2023 Manchester City 2 Manchester United 1\n'
                       '2024 Manchester United 2 Manchester City 1\n'),
            'scottish-cup': ('2022 Rangers 2 Heart Of Midlothian 0*\n2023 Celtic 3 Inverness Caled.Thistle 1\n'
                             '2024 Celtic 1 Rangers 0\n2025 Aberdeen 1 Celtic 1* (4-3 pen)\n'),
            'europa': ('<h4>Palmares</h4><pre>2020/21 Villarreal\n2021/22 Eintracht Frankfurt\n'
                       '2022/23 Sevilla\n2023/24 Atalanta\n</pre>'),
        }
        ranges = {'premier': (2021, 2025), 'champions': (2019, 2022), 'fa-cup': (2022, 2024),
                  'scottish-cup': (2022, 2025), 'europa': (2021, 2024)}
        for topic, (start, end) in ranges.items():
            with self.subTest(topic=topic):
                question, _ = scoped_results_question(0, topic, start, end)
                question['id'] = 'ai-' + question['id']
                checked = verify_football(question, {WINNER_SOURCES[topic]: pages[topic]})
                self.assertEqual(len(checked['records']), end - start + 1)
                self.assertEqual(checked['source'], WINNER_SOURCES[topic])
                ending = f"{end - 1}/{end % 100:02}" if topic in {'champions', 'europa'} else str(end)
                with self.assertRaises(ValueError):
                    verify_football(question, {WINNER_SOURCES[topic]: pages[topic].replace(ending, '1900', 1)})

    def test_winner_checks_hold_duplicate_swapped_or_unresolved_results(self):
        question, _ = scoped_results_question(0, 'fa-cup', 2022, 2024)
        question['id'] = 'ai-' + question['id']
        source = WINNER_SOURCES['fa-cup']
        page = ('2022 Liverpool 0 Chelsea 0* 6-5 pen\n2023 Manchester City 2 Manchester United 1\n'
                '2024 Manchester United 2 Manchester City 1\n')
        for altered in (page.replace('6-5 pen', ''), page + '2023 Arsenal 2 Chelsea 1\n',
                        page.replace('2023 Manchester City 2 Manchester United 1', '2023 Manchester United 2 Manchester City 1')):
            with self.subTest(altered=altered), self.assertRaises(ValueError):
                verify_football(question, {source: altered})

    def test_winner_and_finalist_wording_cannot_reverse_the_fact(self):
        from tools.draft_daily_challenge import validate_football_scope
        question, _ = scoped_results_question(0, 'premier', 2021, 2025)
        question['id'] = 'ai-' + question['id']
        for change in ('won twice', 'won every season', 'won consecutively'):
            altered = dict(question, prompt=question['prompt'].replace('won', change))
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'achievement'):
                verify_football(altered, {})
        question['prompt'] = question['prompt'].replace('won', 'never won')
        with self.assertRaisesRegex(ValueError, 'negation'):
            verify_football(question, {WINNER_SOURCES['premier']: '<h2>FA Premier League Champions 1993-now</h2><pre></pre>'})
        finalist = "Name as many clubs that won the men's FA Cup final as you can in 2022–23."
        with self.assertRaisesRegex(ValueError, 'both finalists'):
            validate_football_scope(finalist, 'fa-cup-finalists', finalist)
        relegation = "Name as many clubs that avoided relegation from the English Premier League as you can in 2022–23."
        with self.assertRaisesRegex(ValueError, 'negation'):
            validate_football_scope(relegation, 'premier-relegation', relegation)

    def test_scottish_cup_finalists_are_built_and_checked_from_results(self):
        page = ("2021  St. Johnstone  1  Hibernian  0\n"
                "2022  Rangers  2  Heart Of Midlothian  0*\n"
                "2023  Celtic  3  Inverness Caled.Thistle  1\n")
        question, evidence = published_results_question("scottish-cup-finalists", 1, 2021, 2023, page)
        names = {answer["name"] for answer in question["answers"]}
        self.assertEqual(names, {"St Johnstone", "Hibernian", "Rangers", "Heart of Midlothian",
                                 "Celtic", "Inverness Caledonian Thistle"})
        hibernian = next(a for a in question["answers"] if a["name"] == "Hibernian")
        self.assertEqual(hibernian["aliases"].count("Hibs"), 1)
        def writer(role, prompt, schema):
            return {"prompt": prompt.splitlines()[-1]} if role == "generate" else {"passed": True, "reason": "ok"}
        draft = make_football_draft(question, evidence, writer)
        self.assertTrue(verify_football(draft["question"], {question["source"]: page})["passed"])
        with self.assertRaises(ValueError):
            verify_football(draft["question"], {question["source"]: page.replace("Hibernian", "Dundee")})
        with self.assertRaises(ValueError):
            published_results_question("scottish-cup-finalists", 1, 2021, 2023, page.replace("2022", "2020"))

    def test_new_relegation_seasons_are_checked_and_accept_common_club_names(self):
        page = ("<p>2024-25: Southampton, Leicester City, Ipswich Town<br>"
                "2025-26: Wolverhampton Wanderers, Burnley, West Ham United</p>")
        question, evidence = published_results_question("premier-relegation", 2, 2025, 2026, page)
        def writer(role, prompt, schema):
            return {"prompt": prompt.splitlines()[-1]} if role == "generate" else {"passed": True, "reason": "ok"}
        draft = make_football_draft(question, evidence, writer)
        self.assertTrue(verify_football(draft["question"], {question["source"]: page})["passed"])
        wolves = next(answer for answer in question["answers"] if answer["name"] == "Wolverhampton Wanderers")
        self.assertIn("Wolves", wolves["aliases"])
        with self.assertRaises(ValueError):
            verify_football(draft["question"], {question["source"]: page.replace(", West Ham United", "")})

    def test_unavailable_source_is_retried_on_next_pass_not_for_each_question(self):
        url = "https://example.com/results"
        with patch("tools.football_facts.published_page", side_effect=[OSError("unavailable"), "results"]) as fetch:
            pages = {}
            for _ in range(2):
                with self.assertRaises(OSError):
                    cached_page(url, pages)
            self.assertEqual(fetch.call_count, 1)
            self.assertEqual(cached_page(url, {}), "results")

    def test_approval_requires_published_results_check(self):
        question, evidence = scoped_results_question(3, "premier-relegation", 2016, 2016)
        def writer(role, prompt, schema):
            return {"prompt": prompt.splitlines()[-1]} if role == "generate" else {"passed": True, "reason": "ok"}
        draft = make_football_draft(question, evidence, writer)
        with closing(sqlite3.connect(":memory:")) as conn:
            daily_challenge.initialize_database(conn)
            with self.assertRaisesRegex(ValueError, "published-results"):
                approve(draft, conn)
            check_football_draft(draft, {draft["question"]["source"]:
                                 "<p>2015-16: Newcastle United, Norwich City, Aston Villa</p>"})
            approve(draft, conn)
            self.assertEqual(len(daily_challenge.approved_questions(conn)), 1)

    def test_champions_league_finalists_match_archive(self):
        page = ("2024  Real Madrid  2  Borussia Dortmund  0\n"
                "2025  Paris Saint-Germain  5  Internazionale  0\n")
        question, evidence = published_finalists_question("champions-finalists", 2, 2024, 2025, page)
        def writer(role, prompt, schema):
            return {"prompt": prompt.splitlines()[-1]} if role == "generate" else {"passed": True, "reason": "ok"}
        draft = make_football_draft(question, evidence, writer)
        self.assertTrue(verify_football(draft["question"], {question["source"]: page})["passed"])
        self.assertIn("Inter Milan", [item["name"] for item in question["answers"]])
        with self.assertRaises(ValueError):
            verify_football(draft["question"], {question["source"]: page.replace("Internazionale", "Arsenal")})

    def test_live_fa_cup_question_detects_missing_or_changed_results(self):
        page = ("<pre>2024  Manchester United  2  Manchester City  1\n"
                "2025  Crystal Palace  1  Manchester City  0</pre>")
        question, evidence = published_fa_cup_question(3, 2025, 2025, page)
        def writer(role, prompt, schema):
            return {"prompt": prompt.splitlines()[-1]} if role == "generate" else {"passed": True, "reason": "ok"}
        draft = make_football_draft(question, evidence, writer)
        source = question["source"]
        self.assertTrue(verify_football(draft["question"], {source: page})["passed"])
        with self.assertRaises(ValueError):
            verify_football(draft["question"], {source: page.replace("Manchester City  0", "Chelsea  0")})
        with self.assertRaises(ValueError):
            published_fa_cup_question(3, 2023, 2025, page)

    def test_backup_table_checks_each_tied_winner(self):
        page = ('<table><caption>Premier League Golden Boot winners</caption>'
                '<tr><td rowspan="2"><a href="/season">2010–11</a></td>'
                '<th scope="row"><span class="fn">Carlos Tevez</span></th></tr>'
                '<tr><th scope="row"><span class="fn">Dimitar Berbatov</span></th></tr></table>')
        self.assertEqual(backup_boot_rows(page)[2011], ["Carlos Tevez", "Dimitar Berbatov"])
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            backup_boot_rows(page.replace('<tr><th scope="row"><span class="fn">Dimitar Berbatov</span></th></tr>', ''))

    def test_shared_golden_boot_winners_are_all_read(self):
        page = ('<tr><th rowspan="2">2010/11</th><td>Carlos Tevez</td><td>MCI</td><td>20</td></tr>'
                '<tr><td>Dimitar Berbatov</td><td>MUN</td><td>20</td></tr>')
        self.assertEqual(season_rows("premier-boot", page)[2011], ["Carlos Tevez", "Dimitar Berbatov"])
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            season_rows("premier-boot", page.split('</tr>')[0] + '</tr>')

    def test_missing_or_incorrect_source_results_block_draft(self):
        question, evidence = scoped_results_question(3, "premier-relegation", 2016, 2016)
        def writer(role, prompt, schema):
            return {"prompt": prompt.splitlines()[-1]} if role == "generate" else {"passed": True, "reason": "ok"}
        draft = make_football_draft(question, evidence, writer)
        source = draft["question"]["source"]
        check_football_draft(draft, {source: '<p>2015-16: Newcastle United, Norwich City, Aston Villa</p>'})
        self.assertTrue(reviewable(draft))
        for page in ('<p>2015-16: Newcastle United, Norwich City</p>', '<p>2014-15: Hull City</p>'):
            with self.subTest(page=page):
                with self.assertRaises(ValueError):
                    verify_football(draft["question"], {source: page})
        with patch("tools.maintain_challenge_bank.verify_football", side_effect=OSError("unavailable")):
            draft.pop("factCheck")
            from tools.draft_daily_challenge import digest
            draft["digest"] = digest(draft)
            check_football_draft(draft, {})
        self.assertFalse(reviewable(draft))


if __name__ == "__main__":
    unittest.main()
