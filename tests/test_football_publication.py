import json
import sqlite3
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import daily_challenge as game
from tools import football_archive as archive
from tools import football_publication as publication
from tools import player_archive, scottish_records


class FootballPublicationTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.database = Path(folder.name) / "game.db"
        self.queue = Path(folder.name) / "queue.json"
        self.db = sqlite3.connect(self.database)
        self.addCleanup(self.db.close)
        game.initialize_database(self.db)

    def test_release_is_idempotent_and_has_forty_fresh_days(self):
        self.assertEqual(publication.install_launch(self.db), 120)
        self.assertEqual(publication.install_launch(self.db), 0)
        questions = game.approved_questions(self.db)
        self.assertEqual(publication.fresh_counts(questions, {}), {0: 40, 2: 80})
        former_expert = {q["id"] for q in questions if q["level"] == 3}
        played_expert = set()
        player_days = []
        recent = {}
        start = date(2026, 12, 29)
        for offset in range(100):
            day = (start + timedelta(days=offset)).isoformat()
            items = game.select_questions(day, recent, questions, builtins=[])
            self.assertEqual([item["level"] for item in items], [0, 1])
            self.assertEqual(len({game.topic_family(item["topic"]) for item in items}), 2)
            if items[1]["id"] in former_expert:
                played_expert.add(items[1]["id"])
            if game.player_record(items[1]):
                player_days.append(offset)
            if offset < 14:
                self.assertLess(game.hard_result_priority(items[1]), 2)
            self.assertLessEqual(sum(map(game.cup_winners, items)), 1)
            for item in items:
                if item.get("format") == "single" and "last-single" in recent:
                    self.assertGreaterEqual((date.fromisoformat(day) - date.fromisoformat(recent["last-single"])).days, 7)
                for key in (item["id"], game.answer_set(item)):
                    if key in recent:
                        self.assertGreaterEqual(offset, 40)
                        self.assertGreaterEqual((date.fromisoformat(day) - date.fromisoformat(recent[key])).days, 30)
            game.remember_round(recent, day, items)
        self.assertEqual(played_expert, former_expert)
        self.assertEqual(sum(day < 40 for day in player_days), 8)

    def test_launch_rolls_back_on_conflicting_id(self):
        item = publication.bank_from_file(publication.LAUNCH)[-1]["question"]
        game.store_approved(self.db, dict(item, scopeNote="Different scope"))
        with self.assertRaisesRegex(ValueError, "already uses this ID"):
            publication.install_launch(self.db)
        self.assertEqual(len(game.approved_questions(self.db)), 1)

    def test_existing_round_reveals_verified_facts_only_after_finishing(self):
        drafts = publication.bank_from_file(publication.LAUNCH)
        saved = {d["question"]["id"]: dict(d["question"], difficultyReviewed=True) for d in drafts}
        for item in saved.values():
            game.store_approved(self.db, item)
        day = "2026-12-30"
        easy = saved["ai-archive-E0-2024-beat-manchester-city"]
        hard = saved["ai-pool-single-vasovic-losing-finals"]
        original = json.dumps([dict(easy, level=0, scoring="per-answer"), dict(hard, level=1, scoring="per-answer")])
        self.db.execute("INSERT INTO daily_challenge_days VALUES (?, ?)", (day, original))
        self.assertEqual(publication.install_launch(self.db), 0)
        self.assertEqual(self.db.execute("SELECT questions_json FROM daily_challenge_days").fetchone()[0], original)
        before = game.payload(self.db, 1, day)
        self.assertNotIn("Vasović", json.dumps(before, ensure_ascii=False))
        self.assertNotIn("solutions", before)
        result = game.finish(self.db, 1, day, before["questions"][1]["id"])
        self.assertEqual(len(result["solutions"]), 1)
        explanation = result["solutions"][0]["explanation"]
        self.assertIn("Partizan", explanation)
        self.assertIn("Real Madrid came back to win 2–1", explanation)
        self.assertIn("Ajax, who lost 4–1 to AC Milan", explanation)
        self.assertNotIn("solutions", game.payload(self.db, 2, day))
        result = game.finish(self.db, 1, day, before["questions"][0]["id"])
        self.assertIn("Arsenal 5–1 Manchester City", result["solutions"][0]["explanation"])
        approved = {q["id"]: q for q in game.approved_questions(self.db)}
        self.assertTrue(all(q.get("explanation") for q in approved.values()))
        self.assertEqual(approved["ai-archive-CL-2023-away"]["explanation"].splitlines(),
                         ["Paris Saint-Germain 2–3 Barcelona", "Barcelona 1–4 Paris Saint-Germain"])

    def test_shootout_winner_and_clean_sheets_are_separate(self):
        rows = ["World Cup 2022", "▪ Round of 16",
                "18:00 Morocco 0-0 a.e.t. (0-0), 3-0 pen. Spain @ Stadium",
                "18:00 England 1-3 pen. 0-0 a.e.t. (0-0) Portugal @ Stadium"]
        for i in range(2, 16):
            if i in (8, 12):
                rows.append("▪ Quarter-finals" if i == 8 else "▪ Semi-finals")
            first = (i - 2) % 6
            rows.append(f"18:00 Club {first} 2-1 Club {first + 6} @ Stadium")
        matches = archive.tournament_matches("WC", 2022, "\n".join(rows))
        lists = {key: names for key, _, names in archive.tournament_lists("WC", matches)}
        self.assertEqual(lists["shootouts"], {"Morocco", "Portugal"})
        self.assertEqual(lists["clean-sheets"], {"Morocco", "Spain", "Portugal", "England"})

    def test_shared_clubs_require_a_match_appearance_for_each_club(self):
        seasons, lineups = player_archive.source_urls("PL", 1992, career=True)
        matches = player_archive.PL_HISTORY + "matches.csv"
        pages = {
            seasons: "season,player_id,player,club,appearances\n",
            lineups: "match_id,player_id,side\n",
            matches: "match_id,season,home,away\n",
        }
        clubs = ["Arsenal", "Tottenham Hotspur", *[f"Club {i}" for i in range(20)]]
        for home in clubs:
            for away in clubs:
                if home != away:
                    pages[matches] += f"{home}-{away},1992–93,{home},{away}\n"
        for player, name in (("1", "Alex Smith"), ("2", "Jack Smith"), ("3", "David Jones")):
            for club in clubs[:2]:
                played = player != "3" or club == "Arsenal"
                pages[seasons] += f"1992–93,{player},{name},{club},{int(played)}\n"
                if played:
                    pages[lineups] += f"{club}-Club 0,{player},H\n"
        with patch.object(player_archive, "PL_LAST_SEASON", 1992):
            rows, names = player_archive.club_appearances(1992, pages)
            self.assertEqual(set(rows["Arsenal"]) & set(rows["Tottenham Hotspur"]), {"1", "2"})
            self.assertEqual(names["3"], "David Jones")
            with self.assertRaisesRegex(ValueError, "disagree"):
                player_archive.club_appearances(1992, {**pages, lineups: pages[lineups].rsplit("\n", 2)[0]})
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                player_archive.club_appearances(1992, {**pages, lineups: pages[lineups] + "Arsenal-Club 0,1,H\n"})

    def test_career_records_check_every_edition_and_exclude_shootouts(self):
        goals, results = player_archive.source_urls("WC", 2022)
        pages = {results: "date,home_team,away_team,home_score,away_score,tournament\n",
                 goals: "date,home_team,away_team,team,scorer,minute,own_goal,penalty\n"}
        for year in (2018, 2022):
            match = f"{year}-07-15,Home,Away"
            pages[results] += f"{match},2,1,FIFA World Cup\n"
            pages[goals] += f"{match},Home,Alex Smith,12,FALSE,FALSE\n"
            pages[goals] += f"{match},Home,Robin Jones,45,FALSE,FALSE\n"
            pages[goals] += f"{match},Away,Alex Smith,68,TRUE,FALSE\n"
        with patch.dict(player_archive.EDITION_SIZES, {"WC": {2018: 1, 2022: 1}}):
            records = player_archive.candidates("WC", 2022, pages, career=True)
            item, check = records["ai-player-WC-2022-career-two-finals"]
            self.assertEqual(item["required"], 2)
            self.assertIn("2018", check["records"]["Alex Smith"])
            self.assertIn("2022", check["records"]["Alex Smith"])
            single, _ = records["ai-player-WC-2022-career-both-ends-final"]
            self.assertEqual(single["format"], "single")
            self.assertEqual(single["answers"][0]["name"], "Alex Smith")
            self.assertEqual(game.question_text(single)["prompt"],
                             "The only player who scored a goal and an own goal in a men’s World Cup final")
            self.assertIn("a goal and an own goal in the same match",
                          records["ai-player-WC-2022-career-both-ends"][0]["prompt"])
            with self.assertRaisesRegex(ValueError, "Incomplete tournament"):
                player_archive.candidates("WC", 2022, {results: pages[results].split("2022")[0],
                                                      goals: pages[goals]}, career=True)

    def test_st_mirren_europe_counts_both_legs_and_excludes_winning_ties(self):
        def match(club, venue, score):
            cells = ["01/08/2024", venue, "UEFA Conference League", club, "Country", "L", score]
            return "<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>"

        rows = [match(f"Club {i}", venue, score) for i in range(9)
                for venue, score in (("Home", "1-0"), ("Away", "0-2" if i == 0 else "0-0"))]
        results = scottish_records.european_opponents({scottish_records.EUROPE: "".join(rows)})
        self.assertEqual(results, {"Club 0": "2024 · Club 0 won 2–1 on aggregate"})
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            scottish_records.european_opponents({scottish_records.EUROPE: "".join(rows[:-1])})

    def test_player_questions_are_reconstructed_and_held_for_review(self):
        goals, results = player_archive.source_urls("EU", 2012)
        pages = {results: "date,home_team,away_team,home_score,away_score,tournament\n",
                 goals: "date,home_team,away_team,team,scorer,minute,own_goal,penalty\n"}
        for i in range(31):
            match = f"2012-06-{i+1:02},Club {i},Away {i}"
            pages[results] += f"{match},{2 if i < 2 else 0},0,UEFA Euro\n"
            if i < 2:
                for minute in (25, 65):
                    pages[goals] += f"{match},Club {i},Player {i} Smith,{minute},FALSE,FALSE\n"
        item, check = player_archive.candidates("EU", 2012, pages)["ai-player-EU-2012-brace"]
        self.assertEqual([a["aliases"] for a in item["answers"]], [[], []])
        self.assertEqual(player_archive.player_names(["Alice Jones"], ["Alice Jones", "Sam Smith"])[0]["aliases"],
                         ["Jones"])
        with self.assertRaisesRegex(ValueError, "changed"):
            player_archive.reconstruct(dict(item, answers=item["answers"][:1]), pages)
        with self.assertRaisesRegex(ValueError, "scores"):
            player_archive.reconstruct(item, {results: pages[results], goals: pages[goals].rsplit("\n", 2)[0]})

        def writer(role, prompt, schema):
            if role == "generate":
                return {"items": [{"id": "1", "prompt": item["prompt"]}]}
            if "passed" in schema["properties"]["items"]["items"]["properties"]:
                return {"items": [{"id": "1", "passed": True, "reason": "The goals match the question."}]}
            return {"items": [{"id": "1", "level": "Hard", "reason": "Unfamiliar tournament scorers."}]}

        with patch.object(publication, "fresh_counts", return_value={0: 40, 2: 40}), \
                patch.object(scottish_records, "candidates", return_value={}), \
                patch.object(publication, "player_batch", return_value=[item]), \
                patch.object(player_archive, "reconstruct", return_value=check), \
                patch.object(publication, "coverage", return_value=40):
            self.assertIsNone(publication.maintain(self.database, self.queue, writer, review_players=True))
        queue = publication.load_queue(self.queue)
        draft, = queue["drafts"]
        self.assertIsNone(publication.queue_issue(draft))
        self.assertIn("Club 0 2–0 Away 0", draft["question"]["explanation"])
        self.assertEqual(publication.publish(self.db, [draft], pages), 0)
        self.assertEqual(game.approved_questions(self.db), [])
        status = json.loads(self.queue.with_name("challenge-status.json").read_text())
        self.assertEqual(status["players"], {"fresh": 0, "awaitingReview": 1, "target": 40})

    def test_worker_retries_without_rewriting_or_publishing_unchecked_drafts(self):
        rows = ["Div,Date,HomeTeam,AwayTeam,FTHG,FTAG,FTR,Odds"]
        for home in range(20):
            for away in range(20):
                if home == away:
                    continue
                score = "3,3,D" if (home, away) == (0, 1) else "1,0,H"
                rows.append(f"E0,01/01/2024,Club {home},Club {away},{score},1.2")
        page = "\n".join(rows)
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            archive.league_matches("E0", 2023, "\n".join(rows[:-1]))
        pages = {archive.source_url("E0", 2023): page}
        item = next(q for q in archive.candidates("E0", 2023, pages) if q["id"].endswith("high-draw"))
        calls = []

        def writer(role, prompt, schema):
            calls.append(role)
            if len(calls) == 2:
                raise RuntimeError("Service unavailable")
            if role == "generate":
                return {"items": [{"id": "1", "prompt": item["prompt"]}]}
            if len(calls) == 3:
                return {"items": [{"id": "1", "passed": True, "reason": "The scores match."}]}
            return {"items": [{"id": "1", "level": "Hard", "reason": "An obscure league draw."}]}

        with patch.object(publication, "next_batch", return_value=[item]), \
                patch.object(archive, "pages_for", return_value=page), \
                patch.object(publication, "coverage", return_value=0):
            self.assertEqual(publication.maintain(self.database, self.queue, writer)["failures"], 1)
            self.assertEqual(game.approved_questions(self.db), [])
            self.assertIsNone(publication.maintain(self.database, self.queue, writer))
            self.assertEqual(calls, ["generate", "critic", "critic", "critic"])
            self.assertEqual([q["id"] for q in game.approved_questions(self.db)], [item["id"]])
            self.assertEqual(game.approved_questions(self.db)[0]["explanation"], "Club 0 3–3 Club 1")
            status = json.loads(self.queue.with_name("challenge-status.json").read_text())
            self.assertEqual(status["failures"], 0)
            self.assertEqual(status["recentApprovals"], [item["id"]])
