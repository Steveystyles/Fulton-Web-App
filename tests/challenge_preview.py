"""Run the built app on loopback with disposable player data and optional trial fixtures."""
import argparse
import gc
from contextlib import closing
from datetime import date, timedelta
import json
import os
import random
from pathlib import Path
import sys
import tempfile
import threading

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import daily_challenge as challenge
from daily_challenge_bank import bank
import server
from tools.maintain_challenge_bank import queue_issue


def prepare_daily_quiz(conn):
    """Provide seven local boards using existing, single-answer question records."""
    now = server.utc_now()
    today = date.fromisoformat(server.today_game_date())
    rng = random.Random("preview-board")
    pools = {"football": [], "general_knowledge": []}
    for item in bank():
        if len(item["answers"]) != 1:
            continue
        if item["category"] == "general":
            pools["general_knowledge"].append(item)
        elif item["level"] == 2 and item["id"].endswith("-2"):
            pools["football"].append(item)
    for items in pools.values():
        rng.shuffle(items)
    for offset in range(7):
        day = (today - timedelta(days=offset)).isoformat()
        quiz_id = conn.execute(
            "INSERT INTO daily_quiz_sets (quiz_date,status,published_at) VALUES (?,'published',?)",
            (day, now)).lastrowid
        for subject, items in pools.items():
            for index, difficulty in enumerate(("easy", "medium", "hard")):
                item = items[offset * 3 + index]
                answer = item["answers"][0]["name"]
                alternatives = sorted({x["answers"][0]["name"] for x in items
                                       if x["topic"] == item["topic"]} - {answer})
                choices = [answer, *rng.sample(alternatives, 3)]
                rng.shuffle(choices)
                conn.execute(
                    "INSERT INTO daily_quiz_questions (quiz_set_id,subject,difficulty,question,choices_json,"
                    "correct_answer,explanation,interesting_reason,tags_json,normalized_question,created_at) "
                    "VALUES (?,?,?,?,?,?,?,'','[]',?,?)",
                    (quiz_id, subject, difficulty, item["prompt"], json.dumps(choices), answer,
                     item.get("explanation") or answer, item["prompt"].casefold(), now))


def prepare_rounds(conn, path):
    """Create test-day snapshots only. Never write to the approved question table."""
    drafts = json.loads(path.read_text(encoding="utf-8"))["drafts"]
    items = []
    for draft in drafts:
        if queue_issue(draft):
            continue
        items.append(draft["question"])
    challenge.validate_bank(items)
    if not items:
        raise ValueError("No passing drafts in this file.")
    today = date.fromisoformat(server.today_game_date())
    draft_ids = {q["id"] for q in items}
    # Prioritise the trial's football questions.
    recent = {q["id"]: "9999-12-31" for q in challenge.pool_bank() if q["category"] == "football"}
    for offset in range(7):
        day = (today + timedelta(days=offset)).isoformat()
        questions = challenge.select_questions(day, recent, items)
        conn.execute("INSERT INTO daily_challenge_days VALUES (?,?)", (day, json.dumps(questions)))
        recent.update({q["id"]: day for q in questions if q["id"] in draft_ids})


def prepare_reviewed_demo(conn):
    """Install synthetic reviewed tags only in the disposable preview database."""
    from tools.activate_builtin_difficulty import apply_reviewed_decisions
    from tools.reassess_builtin_bank import question_digest
    from tools.review_builtin_difficulty import make_decision
    items, decisions = [], []
    for target in range(4):
        for category in ("football", "general"):
            source_level = 3 - target
            item = {"id": f"demo-{source_level}-{category}", "level": source_level, "category": category,
                    "topic": f"demo-topic-{target}", "prompt": f"Name as many demo {target} {category} clubs as you can.",
                    "mode": "pool", "required": 2, "source": "https://example.org/finals",
                    "answers": [{"name": f"Demo club {target} {i}", "aliases": []} for i in range(2)]}
            assessment = {"id": item["id"], "questionDigest": question_digest(item),
                          "previousLevel": source_level,
                          "assessment": {"level": challenge.LEVELS[target], "reason": "Preview fixture"}}
            items.append(item)
            decisions.append(make_decision(item, assessment, target, "Reviewed preview fixture"))
    challenge.pool_bank = lambda: items
    conn.commit()
    apply_reviewed_decisions(conn, decisions, server.today_game_date(), days=30)
    os.environ["CHALLENGE_REVIEWED_BUILTINS"] = "1"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--drafts", type=Path)
    parser.add_argument("--port", type=int, default=8785)
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--single-demo", action="store_true")
    parser.add_argument("--reviewed-demo", action="store_true")
    parser.add_argument("--wording-demo", action="store_true")
    args = parser.parse_args()
    if sum(bool(value) for value in (args.drafts, args.single_demo, args.reviewed_demo, args.wording_demo)) > 1:
        parser.error("Choose one preview fixture.")
    if not (server.DIST_DIR / "index.html").is_file():
        parser.error("Build the client with npm run build first.")
    with tempfile.TemporaryDirectory() as tmp:
        server.DATA_DIR = Path(tmp)
        server.DB_PATH = server.DATA_DIR / "preview.db"
        server.SESSION_COOKIE = "fultons_freeplay_preview"
        server.BOOTSTRAP_ADMIN_USERNAME = server.BOOTSTRAP_ADMIN_PASSWORD = ""
        server.SEED_DEMO_USERS = server.COOKIE_SECURE = server.NEWS_MONITOR_ENABLED = False
        if args.test:
            server.safe_log = lambda *args: None
        server.initialize_database()
        with closing(server.connect_db()) as db, db:
            if args.test:
                for i in (1, 2):
                    server.seed_user(db, f"user{i}", f"user{i}user1234", "user")
            else:
                server.seed_user(db, "preview", "QuizPreview2026", "user")
            prepare_daily_quiz(db)
            if args.drafts:
                prepare_rounds(db, args.drafts)
            if args.reviewed_demo:
                prepare_reviewed_demo(db)
            items = challenge.current_questions(db, server.today_game_date())
            if args.wording_demo:
                names = ("Wayne Rooney", "James Milner", "Gareth Barry", "Raheem Sterling", "Declan Rice")
                items[0] = dict(items[0], prompt="Name the 5 youngest players to reach 300 Premier League appearances.",
                                scopeNote="Men's Premier League record as of 31 January 2026.", mode="pool", required=5,
                                answers=[{"name": name, "aliases": []} for name in names])
                db.execute("UPDATE daily_challenge_days SET questions_json=? WHERE game_date=?",
                           (json.dumps(items), server.today_game_date()))
            if args.single_demo:
                from tools.single_football_records import single_reference
                single, _, _ = single_reference("finnan-career")
                items[-1] = dict(single, id="ai-" + single["id"], level=len(items)-1, scoring="per-answer")
                db.execute("UPDATE daily_challenge_days SET questions_json=? WHERE game_date=?",
                           (json.dumps(items), server.today_game_date()))
            if os.environ.get("CHALLENGE_FOOTBALL_BANK") != "1":
                assert not challenge.approved_questions(db)
        with server.BoundedThreadingHTTPServer(("127.0.0.1", args.port), server.FultonsHandler) as http:
            if args.test:
                threading.Thread(target=http.serve_forever, daemon=True).start()
                visible = [dict(item, **challenge.question_text(item)) for item in items]
                print(json.dumps({"port": http.server_port, "items": visible}), flush=True)
                sys.stdin.readline()
                http.shutdown()
            else:
                print(f"Preview at http://127.0.0.1:{http.server_port}/challenge", flush=True)
                http.serve_forever()
        gc.collect()


if __name__ == "__main__":
    main()
