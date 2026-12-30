import json
import sqlite3
import unittest
from unittest.mock import patch

import daily_challenge as challenge
from daily_challenge_bank import bank


class DailyChallengeTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY)")
        self.db.executemany("INSERT INTO users VALUES (?)", [(1,), (2,)])
        challenge.initialize_database(self.db)
        self.day = "2026-12-21"

    def tearDown(self):
        self.db.close()

    def test_same_daily_questions_and_private_progress(self):
        first = challenge.payload(self.db, 1, self.day)
        self.assertEqual([level["title"] for level in first["levels"]], ["Easy", "Hard"])
        second = challenge.payload(self.db, 2, self.day)
        self.assertEqual(first["question"], second["question"])
        self.assertNotIn("answers", first["question"])
        self.assertNotIn("solutions", first)
        sizes = [level["required"] for level in first["levels"]]
        for size, (low, high) in zip(sizes, challenge.POOL_RANGES):
            self.assertTrue(low <= size <= high)

    def test_natural_list_prompt_and_scope_note_are_visible_without_answers(self):
        self.assertTrue(challenge.is_list_prompt('Name the 5 youngest players to reach 300 EPL appearances.'))
        self.assertTrue(challenge.is_list_prompt('Name the clubs that won the league.'))
        self.assertFalse(challenge.is_list_prompt('Name five players.'))
        self.assertFalse(challenge.is_list_prompt('Name the only player to win.'))
        invalid = {'id':'bad-count', 'level':0, 'category':'football', 'topic':'test',
                   'prompt':'Name the five youngest players.', 'mode':'pool', 'required':2,
                   'answers':[{'name':'A', 'aliases':[]}, {'name':'B', 'aliases':[]}], 'source':'https://example.com'}
        with self.assertRaisesRegex(ValueError, 'ranked set'):
            challenge.validate_bank([invalid])
        items = challenge.select_questions(self.day, {})
        items[0]['prompt'] = f"Name the {items[0]['required']} youngest players to reach 300 EPL appearances."
        items[0]['scopeNote'] = "Men's Premier League record as of 31 January 2026."
        self.db.execute('INSERT INTO daily_challenge_days VALUES (?,?)', (self.day, json.dumps(items)))
        result = challenge.payload(self.db, 1, self.day)
        self.assertEqual(result['question']['scopeNote'], items[0]['scopeNote'])
        self.assertNotIn('answers', result['question'])
        closed = challenge.finish(self.db, 1, self.day, challenge.public_id(self.day, items[0]))
        self.assertEqual(closed['solutions'][0]['scopeNote'], items[0]['scopeNote'])

    def test_short_prompt_keeps_seasons_visible_during_play_and_after_reveal(self):
        from tools.football_results import scoped_results_question
        items = challenge.select_questions(self.day, {})
        question, _ = scoped_results_question(0, "champions", 2019, 2025)
        items[0] = dict(question, id="ai-" + question["id"], scoring="per-answer")
        self.db.execute('INSERT INTO daily_challenge_days VALUES (?,?)', (self.day, json.dumps(items)))
        state = challenge.payload(self.db, 1, self.day)
        self.assertEqual(state["question"]["prompt"], "Clubs that won the men's Champions League")
        self.assertEqual(state["question"]["scopeNote"], "2018–19 to 2024–25")
        closed = challenge.finish(self.db, 1, self.day, state["question"]["id"])
        self.assertEqual(closed["solutions"][0]["scopeNote"], state["question"]["scopeNote"])
        self.assertEqual(closed["solutions"][0]["prompt"], state["question"]["prompt"])
        self.assertEqual(challenge.current_questions(self.db, self.day)[0], items[0])

    def test_round_titles_for_built_in_football_and_general_knowledge(self):
        items = challenge.pool_bank()
        premier = next(item for item in items if item["topic"] == "premier")
        self.assertEqual(challenge.question_text(premier), {
            "prompt": "Clubs that won the Premier League", "scopeNote": "1992–93 to 2020–21"})
        olympics = next(item for item in items if item["topic"] == "summer-games")
        self.assertEqual(challenge.question_text(olympics), {
            "prompt": "Summer Olympic host cities", "scopeNote": "1980 to 2020"})

    def test_substitute_hat_tricks_show_the_season_range_during_play_and_reveal(self):
        from tools.football_achievements import reference
        items = challenge.select_questions(self.day, {})
        record = reference("premier-substitute-hat-tricks")
        items[1] = dict(record, id="ai-" + record["id"], level=1, scoring="per-answer")
        self.db.execute("INSERT INTO daily_challenge_days VALUES (?,?)", (self.day, json.dumps(items)))
        question = challenge.payload(self.db, 1, self.day)["questions"][1]
        self.assertEqual(question["prompt"], "Substitutes who scored a Premier League hat-trick")
        self.assertEqual(question["scopeNote"], "1992–93 to 2022–23")
        result = challenge.finish(self.db, 1, self.day, question["id"])["solutions"][0]
        self.assertEqual(result["prompt"], question["prompt"])
        self.assertEqual(result["scopeNote"], question["scopeNote"])
        self.assertEqual(result["answers"], [answer["name"] for answer in record["answers"]])

    def test_selector_allows_harder_questions_with_larger_answer_pools(self):
        items = []
        for level, size in ((1, 3), (3, 15)):
            category = "football"
            items.append({"id": f"independent-{level}", "level": level, "category": category,
                          "topic": f"topic-{level}", "prompt": "Name as many answers as you can.",
                          "mode": "pool", "required": size,
                          "answers": [{"name": f"answer-{level}-{i}", "aliases": []} for i in range(size)],
                          "source": "https://example.com/records"})
        with patch.object(challenge, "pool_bank", return_value=items):
            selected = challenge.select_questions(self.day, {})
        self.assertEqual([q["required"] for q in selected], [3, 15])

    def test_unique_answer_is_only_eligible_at_hard_and_saved_days_are_preserved(self):
        from tools.single_football_records import single_reference
        single, _, _ = single_reference("giggs-first-21", 3)
        result = challenge.select_questions(self.day, {}, [single])
        self.assertTrue(all(challenge.is_challenge_question(dict(item, level=challenge.ACTIVE_TIERS[item["level"]]))
                            for item in result))
        self.assertTrue(challenge.is_challenge_question(single))
        self.assertTrue(challenge.is_challenge_question(dict(single, level=2)))
        self.assertFalse(challenge.is_challenge_question(dict(single, level=0)))
        self.assertFalse(challenge.is_challenge_question(dict(single, prompt="Who was the player?")))
        challenge.store_approved(self.db, single)
        self.assertEqual(challenge.approved_questions(self.db)[0]["id"], single["id"])
        self.db.execute("INSERT INTO daily_challenge_days VALUES (?,?)", (self.day, json.dumps([single])))
        self.assertEqual(challenge.current_questions(self.db, self.day)[0]["id"], single["id"])

    def test_answers_are_normalized_deduplicated_and_saved(self):
        question = challenge.current_questions(self.db, self.day)[0]
        answer = question["answers"][0]
        result = challenge.submit(self.db, 1, self.day, challenge.public_id(self.day, question), "  " + answer["name"].upper() + "  ")
        self.assertEqual(result["feedback"], "correct")
        self.assertEqual(len(result["question"]["accepted"]), 1)
        again = challenge.submit(self.db, 1, self.day, challenge.public_id(self.day, question), answer["name"])
        self.assertEqual(again["feedback"], "duplicate")
        self.assertEqual(len(again["question"]["accepted"]), 1)
        self.assertEqual(challenge.payload(self.db, 2, self.day)["question"]["accepted"], [])

    def test_wrong_and_stale_answers_do_not_score(self):
        questions = challenge.current_questions(self.db, self.day)
        wrong = challenge.submit(self.db, 1, self.day, challenge.public_id(self.day, questions[0]), "definitely wrong")
        self.assertEqual(wrong["feedback"], "incorrect")
        with self.assertRaises(ValueError):
            challenge.submit(self.db, 1, self.day, "unknown-id", questions[1]["answers"][0]["name"])
        self.assertEqual(challenge.payload(self.db, 1, self.day)["score"], 0)

    def test_full_completion_awards_once_and_reveals_solutions(self):
        for question in challenge.current_questions(self.db, self.day):
            for answer in question["answers"][:question["required"]]:
                result = challenge.submit(self.db, 1, self.day, challenge.public_id(self.day, question), answer["name"])
        self.assertTrue(result["completed"])
        self.assertEqual(result["score"], result["maxScore"])
        self.assertEqual(result["leagueScore"], 10)
        self.assertEqual(len(result["solutions"]), 2)
        self.assertEqual(challenge.payload(self.db, 1, self.day)["score"], result["maxScore"])
        self.assertEqual(challenge.payload(self.db, 1, "2026-12-22")["score"], 0)

    def test_play_any_level_before_finishing_and_only_reveal_closed_lists(self):
        items = challenge.current_questions(self.db, self.day)
        def answer(i, j):
            return challenge.submit(self.db, 1, self.day, challenge.public_id(self.day, items[i]),
                                    items[i]["answers"][j]["name"])
        for i, j in ((1, 0), (0, 0), (0, 1)):
            state = answer(i, j)
            self.assertNotIn("solutions", state)
        self.assertEqual([q["earned"] for q in state["levels"]], [2, 2])
        self.assertEqual(state["score"], 4)
        state = challenge.finish(self.db, 1, self.day, challenge.public_id(self.day, items[1]))
        self.assertEqual([s["level"] for s in state["solutions"]], [1])
        self.assertEqual(state["solutions"][0]["answers"], [a["name"] for a in items[1]["answers"]])
        self.assertEqual([len(q["accepted"]) for q in state["questions"]], [2])
        self.assertTrue(all("answers" not in q for q in state["questions"]))
        with self.assertRaises(ValueError):
            answer(1, 1)
        self.assertEqual(answer(0, 2)["score"], 5)
        self.assertEqual(challenge.weighted_points([12, 0, 0, 0]), 12)
        self.assertEqual(challenge.weighted_points([0, 0, 0, 2]), 8)

    def test_partial_score_reveal_and_lock(self):
        first = challenge.current_questions(self.db, self.day)[0]
        key = challenge.public_id(self.day, first)
        name = first["answers"][0]["name"]
        state = challenge.submit(self.db, 1, self.day, key, name)
        self.assertEqual(state["score"], 1)
        self.assertNotIn("solutions", state)
        done = challenge.finish(self.db, 1, self.day, key)
        self.assertEqual(done["score"], state["score"])
        self.assertEqual(len(done["solutions"]), 1)
        self.assertEqual(done["solutions"][0]["found"], [name])
        self.assertEqual(len(done["solutions"][0]["answers"]), first["required"])
        with self.assertRaises(ValueError):
            challenge.submit(self.db, 1, self.day, key, first["answers"][1]["name"])
        self.assertNotIn("solutions", challenge.payload(self.db, 2, self.day))

    def test_skipping_unlocks_next_level_without_points_or_spoilers(self):
        legacy = [next(q for q in bank() if q["level"] == level) for level in range(4)]
        self.db.execute("INSERT INTO daily_challenge_days VALUES (?, ?)", (self.day, json.dumps(legacy)))
        questions = challenge.current_questions(self.db, self.day)
        result = challenge.skip(self.db, 1, self.day, challenge.public_id(self.day, questions[0]))
        self.assertEqual([level["title"] for level in result["levels"]], ["Easy", "Medium", "Hard", "Expert"])
        self.assertEqual(result["question"]["id"], challenge.public_id(self.day, questions[1]))
        self.assertEqual(result["score"], 0)
        self.assertNotIn("solutions", result)
        with self.assertRaises(ValueError):
            challenge.skip(self.db, 1, self.day, challenge.public_id(self.day, questions[0]))

    def test_bank_is_valid_and_daily_topics_are_independent(self):
        challenge.validate_bank(bank())
        recent = {}
        for day in range(1, 29):
            day_key = f"2026-12-{day:02}"
            questions = challenge.select_questions(day_key, recent)
            self.assertEqual(len({q["topic"] for q in questions}), 2)
            self.assertEqual(len({challenge.topic_family(q["topic"]) for q in questions}), 2)
            self.assertEqual(sum(q["category"] == "football" for q in questions), 2)
            self.assertEqual([q["level"] for q in questions], [0, 1])
            recent.update({q["id"]: day_key for q in questions})

    def test_champions_league_final_sources_use_season_start_year(self):
        questions = {q["id"]: q for q in bank()}
        self.assertTrue(questions["champions-final-2004-2"]["source"].endswith("/seasons/2003/"))
        self.assertTrue(questions["champions-final-2020-2"]["source"].endswith("/seasons/2019/"))

    def test_player_clue_aliases_are_accepted(self):
        item = next(q for q in bank() if q["id"] == "celtic-scottish-2007")
        questions = challenge.select_questions(self.day, {})
        questions.append(item)
        self.db.execute("INSERT INTO daily_challenge_days VALUES (?, ?)",
                        (self.day, json.dumps(questions)))
        for level in range(2):
            challenge.skip(self.db, 1, self.day, challenge.public_id(self.day, questions[level]))
        result = challenge.submit(self.db, 1, self.day, challenge.public_id(self.day, item), "Perrier Doumbe")
        self.assertEqual(result["feedback"], "correct")

    def test_saved_three_level_round_keeps_expert_label_and_points(self):
        items = challenge.select_questions(self.day, {})
        items.append(dict(items[1], id="old-expert", level=2))
        self.db.execute("INSERT INTO daily_challenge_days VALUES (?,?)", (self.day, json.dumps(items)))
        state = challenge.submit(self.db, 1, self.day, challenge.public_id(self.day, items[2]),
                                 items[2]["answers"][0]["name"])
        self.assertEqual([q["title"] for q in state["levels"]], ["Easy", "Hard", "Expert"])
        self.assertEqual(state["score"], 3)
        self.assertEqual(challenge.current_questions(self.db, self.day), items)
        self.assertEqual(len(challenge.current_questions(self.db, "2026-12-22")), 2)

    def test_approved_questions_are_available_to_the_selector(self):
        item = dict(challenge.select_questions(self.day, {})[0], id="reviewed-example")
        challenge.store_approved(self.db, item)
        self.assertEqual(challenge.approved_questions(self.db)[0]["id"], item["id"])
        recent = {q["id"]: "2026-11-20" for q in challenge.pool_bank()}
        selected = challenge.select_questions(self.day, recent, challenge.approved_questions(self.db))
        self.assertIn("reviewed-example", [q["id"] for q in selected])


if __name__ == "__main__":
    unittest.main()
