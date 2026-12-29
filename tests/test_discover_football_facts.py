import unittest
from copy import deepcopy
from contextlib import closing
import json
import sqlite3
import tempfile
from pathlib import Path
from unittest.mock import patch

import daily_challenge
from tools.discover_football_facts import candidate_excerpts, discover, near_duplicate_question, resume, source_passages
from tools.discovery_evidence import contains_player_name, published_source_date, validate_as_of_source_date
from tools.draft_daily_challenge import digest, reviewable
from tools.football_facts import verify_football
from tools.maintain_challenge_bank import verify_queue
from tools.review_discovery_candidate import main, prepare_reviewed_candidate
from tools.search_football_sources import searched_source_id


PAGE = ('<meta property="article:published_time" content="2005-12-31T10:00:00Z">'
        "<p>In 2005, Paolo Maldini became the oldest player to score "
        "in a Champions League final.</p>")
QUOTE = "In 2005, Paolo Maldini became the oldest player to score in a Champions League final."


def writer(role, prompt, schema):
    if role == "generate":
        return {"question": "Which player was the oldest Champions League final scorer as of 2005?",
                "answer": "Paolo Maldini", "excerptIndex": 0}
    if "level" in schema["properties"]:
        return {"level": "Hard", "reason": "A specific final record."}
    return {"passed": True, "reason": "The passage states the record."}


class FootballDiscoveryTests(unittest.TestCase):
    def test_minor_rewording_is_duplicate_but_different_year_or_clue_is_not(self):
        original = "Which player registered six assists at Mexico 1970 to set a record for one World Cup?"
        reworded = "Which player registered six assists at Mexico 1970, setting a record for one World Cup?"
        self.assertTrue(near_duplicate_question(reworded, [original]))
        self.assertFalse(near_duplicate_question(reworded.replace("1970", "1974"), [original]))
        first = "Which player was the first scorer in the 2013 final against Benfica in Amsterdam?"
        last = "Which player was the last scorer in the 2013 final against Benfica in Amsterdam?"
        self.assertFalse(near_duplicate_question(last, [first]))

    def test_source_dates_are_extracted_and_bound_as_of_claims(self):
        self.assertEqual(published_source_date(PAGE), "2005-12-31")
        self.assertEqual(published_source_date('<time class="date" datetime="27 Oct 2017">date</time>'), "2017-10-27")
        self.assertEqual(published_source_date('<meta id="elastic-search" content="{&quot;contentDate&quot;:&quot;2020-06-19T11:40:00&quot;}">'), "2020-06-19")
        validate_as_of_source_date("Who held the record as of October 2017?", "2017-10-27")
        validate_as_of_source_date("Who held the record as of 27 October 2017?", "2017-10-27")
        with self.assertRaisesRegex(ValueError, "later"):
            validate_as_of_source_date("Who held the record as of 28 October 2017?", "2017-10-27")
        with self.assertRaisesRegex(ValueError, "later"):
            validate_as_of_source_date("Who held the record as of November 2017?", "2017-10-27")
        with self.assertRaisesRegex(ValueError, "later"):
            validate_as_of_source_date("Who held the record through 2018?", "2017-10-27")
        with self.assertRaisesRegex(ValueError, "dated publisher"):
            validate_as_of_source_date("Who held the record as of 2017?", None)

    def test_date_changes_invalidate_saved_source_evidence(self):
        candidate = discover("uefa-oldest", PAGE, writer)
        self.assertEqual(candidate["sourceDate"], "2005-12-31")
        with self.assertRaisesRegex(ValueError, "source date has changed"):
            resume(candidate, "uefa-oldest", PAGE.replace("2005-12-31", "2006-01-01"), writer, lambda _: None)

    def test_evidence_name_matching_uses_complete_tokens_and_normalizes_accents(self):
        self.assertTrue(contains_player_name("Branislav Ivanović's winner", "Branislav Ivanovic"))
        self.assertTrue(contains_player_name("A record for Pelé in 1958", "Pele"))
        self.assertFalse(contains_player_name("Cristiano Ronaldo scored", "Ron"))
        self.assertFalse(contains_player_name("The team played", ""))

    def test_requested_level_does_not_override_independent_assessment(self):
        def request(role, prompt, schema):
            if role == "generate":
                self.assertIn("Aim for Expert", prompt)
            if "level" in schema["properties"]:
                self.assertNotIn("Aim for Expert", prompt)
            return writer(role, prompt, schema)
        candidate = discover("uefa-oldest", PAGE, request, target_level="Expert")
        self.assertEqual(candidate["requestedLevel"], "Expert")
        self.assertEqual(candidate["difficultyAssessment"]["level"], "Hard")
        candidate["requestedLevel"] = "Easy"
        with self.assertRaisesRegex(ValueError, "changed"):
            resume(candidate, "uefa-oldest", PAGE, writer, lambda _: None)

    def test_excerpts_are_short_verbatim_windows_with_a_name_and_fact_hint(self):
        paragraph = ("The story begins long ago when the crowd gathered in the stadium to watch football. "
                     "Coach Jose Mourinho knew Leo Messi. In 2003 he made his first senior appearance for Barcelona "
                     "before returning home at the end of the match.")
        excerpts = candidate_excerpts([paragraph])
        self.assertTrue(excerpts)
        self.assertTrue(all(8 <= len(value.split()) <= 24 and value in paragraph for value in excerpts))
        self.assertTrue(any("Leo Messi" in value and "appearance" in value for value in excerpts))
        self.assertEqual(candidate_excerpts(["In 2005 he made his debut in the final for his club."]), [])

    def test_unique_record_window_can_include_name_and_claim(self):
        sentence = ("The only player to have won the UEFA Champions League with three different teams "
                    "– Ajax, Real Madrid and AC Milan – Clarence Seedorf considers himself fortunate.")
        self.assertTrue(any("only player" in value and "Clarence Seedorf" in value
                            for value in candidate_excerpts([sentence])))

    def test_one_invalid_generation_can_be_repaired_before_critique(self):
        calls = []
        def repair(role, prompt, schema):
            calls.append(role)
            if role == "generate" and calls.count("generate") == 1:
                return {"question": "Who was the oldest Champions League final scorer in 2005?",
                        "answer": "Paolo Maldini", "excerptIndex": 999}
            if role == "generate":
                self.assertIn("previous result failed validation", prompt)
                self.assertIn("999", prompt)
                self.assertIn("answer name: [0]", prompt)
            return writer(role, prompt, schema)
        candidate = discover("uefa-oldest", PAGE, repair)
        self.assertEqual(calls, ["generate", "generate", "critic", "critic"])
        self.assertEqual(candidate["sourceQuote"], QUOTE)

    def test_name_mismatch_retry_only_offers_excerpts_containing_that_name(self):
        page = PAGE + "<p>In 2006, Ronaldinho won a Champions League final with Barcelona.</p>"
        calls = 0
        def repair(role, prompt, schema):
            nonlocal calls
            if role == "generate":
                calls += 1
                if calls == 1:
                    return {"question": "Which player was the oldest Champions League final scorer as of 2005?",
                            "answer": "Paolo Maldini", "excerptIndex": 1}
                self.assertIn("Paolo Maldini", prompt)
                self.assertNotIn("Ronaldinho", prompt)
            return writer(role, prompt, schema)
        candidate = discover("uefa-oldest", page, repair)
        self.assertEqual(candidate["sourceQuote"], QUOTE)
        self.assertEqual(calls, 2)

    def test_source_backed_discovery_is_always_held_for_human_review(self):
        result = discover("uefa-oldest", PAGE, writer)
        self.assertEqual(result["status"], "needs-human-verification")
        self.assertEqual(result["question"]["answers"][0]["name"], "Paolo Maldini")
        self.assertEqual(result["sourceQuote"], QUOTE)
        self.assertEqual(result["difficultyAssessment"]["level"], "Hard")
        self.assertNotIn("factCheck", result)

    def test_fabricated_quote_and_unproved_uniqueness_are_rejected(self):
        def fabricated(role, prompt, schema):
            if role == "generate":
                return {"question": "Who was the oldest Champions League final scorer in 2005?",
                        "answer": "Paolo Maldini", "excerptIndex": 999}
            self.fail("Invalid evidence must not reach the critic")
        with self.assertRaisesRegex(ValueError, "index"):
            discover("uefa-oldest", PAGE, fabricated)

        def unsupported(role, prompt, schema):
            if role == "generate":
                return {"question": "Who was the only player to score in a Champions League final in 2005?",
                        "answer": "Paolo Maldini", "excerptIndex": 0}
            self.fail("Unsupported uniqueness must not reach the critic")
        with self.assertRaisesRegex(ValueError, "uniqueness"):
            discover("uefa-oldest", PAGE, unsupported)

    def test_open_ended_record_requires_a_historical_boundary(self):
        def undated(role, prompt, schema):
            if role == "generate":
                return {"question": "Which player is the oldest Champions League final scorer?",
                        "answer": "Paolo Maldini", "excerptIndex": 0}
            self.fail("Undated record must not reach the critic")
        with self.assertRaisesRegex(ValueError, "explicit year"):
            discover("uefa-oldest", PAGE, undated)

    def test_event_year_does_not_date_a_current_record_claim(self):
        def stale(role, prompt, schema):
            if role == "generate":
                return {"question": "Which player holds the oldest Champions League final scorer record from 2005?",
                        "answer": "Paolo Maldini", "excerptIndex": 0}
            self.fail("Current records need an as-of date")
        with self.assertRaisesRegex(ValueError, "event year is not enough"):
            discover("uefa-oldest", PAGE, stale)

    def test_article_trivia_is_not_a_football_fact(self):
        def promotional(role, prompt, schema):
            if role == "generate":
                return {"question": "Which player was featured in a UEFA.com birthday article?",
                        "answer": "Paolo Maldini", "excerptIndex": 0}
            self.fail("Publisher trivia must not reach the critic")
        with self.assertRaisesRegex(ValueError, "not article"):
            discover("uefa-oldest", PAGE, promotional)

    def test_country_reference_requires_a_named_country(self):
        page = "<p>Andrius Skerla was the country's most capped player during his career.</p>"
        def vague(role, prompt, schema):
            if role == "generate":
                return {"question": "Which player was the country's most capped player during his career?",
                        "answer": "Andrius Skerla", "excerptIndex": 0}
            self.fail("A missing country must not reach the critic")
        with self.assertRaisesRegex(ValueError, "name the country"):
            discover("uefa-oldest", page, vague)

    def test_present_day_uniqueness_requires_an_as_of_date(self):
        page = "<p>Paolo Maldini was the only player to achieve this fictional football record.</p>"
        def current(role, prompt, schema):
            if role == "generate":
                return {"question": "Who is the only player to achieve this fictional football record?",
                        "answer": "Paolo Maldini", "excerptIndex": 0}
            self.fail("Undated uniqueness must not reach the critic")
        with self.assertRaisesRegex(ValueError, "as-of year"):
            discover("uefa-oldest", page, current)

    def test_no_usable_record_passages_fails_closed(self):
        self.assertEqual(source_passages("<p>Short and unrelated.</p>"), [])
        with self.assertRaises(ValueError):
            discover("uefa-oldest", "<p>Short and unrelated.</p>", writer)

    def test_source_extraction_also_accepts_career_moments(self):
        page = "<p>A fictional footballer made a debut for three clubs before the age of twenty.</p>"
        self.assertEqual(len(source_passages(page)), 1)

    def test_searched_official_source_can_be_reviewed_and_rechecked(self):
        source = "https://www.uefa.com/news/example-record"
        key = searched_source_id(source)
        candidate = discover(key, PAGE, writer, source_url=source)
        self.assertEqual(candidate["sourceId"], key)
        draft = prepare_reviewed_candidate(candidate, key, PAGE, 3, "Checked source and scope")
        self.assertTrue(reviewable(draft))
        self.assertTrue(verify_football(draft["question"], {source: PAGE})["passed"])
        altered = deepcopy(draft["question"])
        altered["source"] = "https://www.uefa.com.evil.example/news/example-record"
        with self.assertRaises(ValueError):
            verify_football(altered, {})

    def test_human_review_prepares_a_draft_without_importing(self):
        candidate = discover("uefa-oldest", PAGE, writer)
        original = deepcopy(candidate)
        draft = prepare_reviewed_candidate(candidate, "uefa-oldest", PAGE, 3,
                                            "Checked the source, the scope and Expert difficulty")
        self.assertEqual(candidate, original)
        self.assertTrue(reviewable(draft))
        self.assertEqual(draft["difficultyDecision"]["level"], 3)
        self.assertEqual(draft["difficultyAssessment"]["level"], "Hard")
        self.assertEqual(draft["discoveryReview"]["candidateDigest"], original["digest"])
        self.assertEqual(draft["factCheck"]["kind"], "human-reviewed-source-quotation")
        self.assertTrue(verify_football(draft["question"], {draft["question"]["source"]: PAGE})["passed"])
        with closing(sqlite3.connect(":memory:")) as db:
            daily_challenge.initialize_database(db)
            questions = daily_challenge.select_questions("2026-12-21", {})
            questions[2] = dict(draft["question"], level=2, scoring="per-answer")
            db.execute("INSERT INTO daily_challenge_days VALUES (?,?)", ("2026-12-21", json.dumps(questions)))
            public = json.dumps(daily_challenge.payload(db, 1, "2026-12-21"))
            self.assertNotIn("Paolo Maldini", public)
            self.assertNotIn("sourceQuote", public)
        with self.assertRaisesRegex(ValueError, "no longer"):
            verify_football(draft["question"], {draft["question"]["source"]: PAGE.replace("Paolo Maldini", "Someone Else")})
        draft["discoveryReview"]["reason"] = "Changed after review"
        self.assertFalse(reviewable(draft))

    def test_surname_requires_a_separate_human_review_and_works_in_game(self):
        candidate = discover("uefa-oldest", PAGE, writer)
        original = deepcopy(candidate)
        draft = prepare_reviewed_candidate(candidate, "uefa-oldest", PAGE, 3, "Checked the fact",
                                           surname="Maldini", surname_reason="Unambiguous for this final record")
        self.assertEqual(candidate, original)
        self.assertTrue(reviewable(draft))
        self.assertTrue(verify_football(draft["question"], {draft["question"]["source"]: PAGE})["passed"])
        tampered = deepcopy(draft)
        del tampered["discoveryReview"]["surnameReview"]
        tampered["digest"] = digest(tampered)
        self.assertFalse(reviewable(tampered))
        for bad in ("Paolo", "Paolino", "aldini", "Paolo Maldini"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                prepare_reviewed_candidate(candidate, "uefa-oldest", PAGE, 3, "Checked", surname=bad,
                                           surname_reason="Checked")
        with self.assertRaises(ValueError):
            prepare_reviewed_candidate(candidate, "uefa-oldest", PAGE, 3, "Checked", surname="Maldini")
        with closing(sqlite3.connect(":memory:")) as db:
            daily_challenge.initialize_database(db)
            question = dict(draft["question"], scoring="per-answer")
            day = "2026-12-21"
            db.execute("INSERT INTO daily_challenge_days VALUES (?,?)", (day, json.dumps([question])))
            key = daily_challenge.public_id(day, question)
            self.assertEqual(daily_challenge.submit(db, 1, day, key, "Paolino")["feedback"], "incorrect")
            self.assertEqual(daily_challenge.submit(db, 1, day, key, "Maldini")["feedback"], "correct")
            self.assertEqual(daily_challenge.submit(db, 2, day, key, "Paolo Maldini")["feedback"], "correct")

    def test_discovery_without_passing_critic_or_recorded_review_cannot_be_prepared(self):
        candidate = discover("uefa-oldest", PAGE, writer)
        candidate["critique"]["passed"] = False
        with self.assertRaisesRegex(ValueError, "critic"):
            prepare_reviewed_candidate(candidate, "uefa-oldest", PAGE, 3, "Checked")
        candidate = discover("uefa-oldest", PAGE, writer)
        draft = prepare_reviewed_candidate(candidate, "uefa-oldest", PAGE, 3, "Checked")
        del draft["discoveryReview"]
        draft["digest"] = digest(draft)
        self.assertFalse(reviewable(draft))

    def test_refresh_rechecks_a_reviewed_source_without_losing_its_fact_check(self):
        candidate = discover("uefa-oldest", PAGE, writer)
        draft = prepare_reviewed_candidate(candidate, "uefa-oldest", PAGE, 3, "Checked")
        source = draft["question"]["source"]
        queue = {"drafts": [draft]}
        verify_queue(queue, {source: PAGE}, refresh=True)
        self.assertTrue(draft["factCheck"]["passed"])
        self.assertTrue(reviewable(draft))
        verify_queue(queue, {source: PAGE.replace("Paolo Maldini", "Someone Else")}, refresh=True)
        self.assertFalse(draft["factCheck"]["passed"])
        self.assertFalse(reviewable(draft))

    def test_review_command_writes_a_new_draft_file_only(self):
        candidate = discover("uefa-oldest", PAGE, writer)
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "candidate.json"
            output = Path(directory) / "reviewed.json"
            source.write_text(json.dumps(candidate), encoding="utf-8")
            args = ["review", "--source", "uefa-oldest", "--input", str(source), "--output", str(output),
                    "--level", "expert", "--reason", "Checked the source and scope", "--surname", "Maldini",
                    "--surname-reason", "Checked ambiguity for this question"]
            with patch("sys.argv", args), patch("tools.review_discovery_candidate.published_page", return_value=PAGE):
                main()
            prepared = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(len(prepared["drafts"]), 1)
            self.assertTrue(reviewable(prepared["drafts"][0]))
            self.assertEqual(prepared["drafts"][0]["question"]["answers"][0]["aliases"], ["Maldini"])
            self.assertEqual(json.loads(source.read_text(encoding="utf-8")), candidate)

    def test_source_backed_candidate_survives_later_provider_failure(self):
        saved = []
        def interrupted(role, prompt, schema):
            if "level" in schema["properties"]:
                raise RuntimeError("quota exhausted")
            return writer(role, prompt, schema)
        with self.assertRaisesRegex(RuntimeError, "quota exhausted"):
            discover("uefa-oldest", PAGE, interrupted, lambda candidate: saved.append(deepcopy(candidate)))
        self.assertEqual(len(saved), 2)
        self.assertEqual(saved[-1]["status"], "needs-human-verification")
        self.assertTrue(saved[-1]["critique"]["passed"])
        self.assertIsNone(saved[-1]["difficultyAssessment"])
        completed = resume(saved[-1], "uefa-oldest", PAGE, writer, lambda candidate: None)
        self.assertEqual(completed["difficultyAssessment"]["level"], "Hard")
        self.assertEqual(completed["status"], "needs-human-verification")
        tampered = deepcopy(completed)
        tampered["question"]["prompt"] += " changed"
        with self.assertRaisesRegex(ValueError, "changed"):
            resume(tampered, "uefa-oldest", PAGE, writer, lambda candidate: None)
        with self.assertRaisesRegex(ValueError, "source"):
            resume(completed, "uefa-oldest", PAGE.replace("Paolo Maldini", "Someone Else"), writer,
                   lambda candidate: None)
