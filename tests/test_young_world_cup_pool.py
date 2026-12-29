import unittest

from tools.young_world_cup_pool import REFERENCE, SOURCE, draft, player_answers, prepare_review_draft, youngest_scorers, validate_prompt


def table(rows):
    body = "".join("<tr>" + "".join(f"<td>{value}</td>" for value in row) + "</tr>" for row in rows)
    return "<h2>Youngest Goal Scorers</h2><table>" + body + "</table>"


ROWS = [
    (1, "Pelé", "17y 239d", "Brazil", "Wales", 1958),
    (2, "Manuel Rosas", "18y 93d", "Mexico", "Argentina", 1930),
    (3, "Future Player", "18y 110d", "Example", "Example", 2026),
    (4, "Another Player", "19y 25d", "Example", "Example", 2014),
]


class YoungWorldCupPoolTests(unittest.TestCase):
    def test_only_curated_unambiguous_surnames_are_offered(self):
        rows = [{"name": "Michael Owen"}, {"name": "Lionel Messi"}, {"name": "Pelé"}, {"name": "Manuel Rosas"}]
        answers = {entry["name"]: entry["aliases"] for entry in player_answers(rows)}
        self.assertEqual(answers["Michael Owen"], ["Owen"])
        self.assertEqual(answers["Lionel Messi"], ["Messi"])
        self.assertEqual(answers["Pelé"], [])
        self.assertEqual(answers["Manuel Rosas"], [])
        rows.append({"name": "Another Owen"})
        self.assertEqual(player_answers(rows)[0]["aliases"], [])

    def test_complete_boundary_and_cutoff_produce_a_list(self):
        self.assertEqual([row["name"] for row in youngest_scorers(table(ROWS))], ["Pelé", "Manuel Rosas"])

    def test_incomplete_or_disordered_rankings_are_held(self):
        with self.assertRaisesRegex(ValueError, "boundary"):
            youngest_scorers(table(ROWS[:3]))
        with self.assertRaisesRegex(ValueError, "ranking"):
            youngest_scorers(table([ROWS[0], ROWS[2], ROWS[3]]))
        with self.assertRaisesRegex(ValueError, "ordered"):
            youngest_scorers(table([ROWS[0], (2, "Another Player", "16y 2d", "A", "B", 1950)]))

    def test_question_must_preserve_the_list_scope(self):
        self.assertEqual(validate_prompt(REFERENCE), REFERENCE)
        for altered in (REFERENCE.replace("men's", "women's"), REFERENCE.replace("19th", "18th"),
                        REFERENCE.replace("excluding own goals", "including own goals"),
                        REFERENCE.replace("who scored", "who did not score"),
                        REFERENCE.replace("FIFA World Cup", "FIFA World Cup qualifiers"),
                        REFERENCE.replace("before their 19th", "after their 19th")):
            with self.subTest(altered=altered), self.assertRaises(ValueError):
                validate_prompt(altered)

    def test_ai_writes_list_wording_and_does_not_choose_its_own_answers(self):
        def writer(role, prompt, schema):
            if role == "generate":
                return {"prompt": REFERENCE}
            if "level" in schema["properties"]:
                return {"level": "Hard", "reason": "Specific historical football knowledge."}
            return {"passed": True, "reason": "The wording preserves the brief."}
        result = draft(table(ROWS), writer)
        self.assertEqual([answer["name"] for answer in result["question"]["answers"]], ["Pelé", "Manuel Rosas"])
        self.assertTrue(result["critique"]["passed"])
        self.assertEqual(result["difficultyAssessment"]["level"], "Hard")
        self.assertEqual(result["status"], "needs-human-verification")

    def test_review_entry_reconstructs_the_pool_and_rejects_tampering(self):
        from copy import deepcopy
        from tools.draft_daily_challenge import reviewable
        from tools.football_facts import verify_football
        def writer(role, prompt, schema):
            if role == "generate":
                return {"prompt": REFERENCE}
            if "level" in schema["properties"]:
                return {"level": "Hard", "reason": "Specific historical knowledge."}
            return {"passed": True, "reason": "Scope matches."}
        page = table(ROWS)
        entry = prepare_review_draft(draft(page, writer), page)
        self.assertTrue(reviewable(entry))
        self.assertEqual(entry["question"]["level"], 2)
        self.assertEqual(verify_football(entry["question"], {SOURCE: page})["checkedAnswers"], 2)
        changed = deepcopy(entry["question"])
        changed["answers"].pop()
        changed["required"] -= 1
        with self.assertRaisesRegex(ValueError, "answer pool"):
            verify_football(changed, {SOURCE: page})


if __name__ == "__main__":
    unittest.main()
