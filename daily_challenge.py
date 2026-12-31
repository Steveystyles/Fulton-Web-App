"""Daily typed-answer challenge with private, persistent per-player progress."""
from collections import Counter
from datetime import date, timedelta
import hashlib
import json
import os
import random
import re
import unicodedata
from urllib.parse import urlsplit

from daily_challenge_bank import bank, pool_bank

LEVELS = ("Easy", "Medium", "Hard", "Expert")
# Stored record IDs use the original difficulty codes. Only the round uses
# consecutive positions, so old records still resolve to their original facts.
ACTIVE_TIERS = (0, 2)
PLAY_LEVELS = tuple(LEVELS[tier] for tier in ACTIVE_TIERS)


def play_tier(tier):
    return 0 if tier in (0, 1) else 2


def play_label(label):
    return {"Medium": "Easy", "Expert": "Hard"}.get(label, label)


REQUIRED = (5, 3, 1, 1)
POINTS = (1, 2, 3, 4)
# Pool size bounds playability, not how difficult the knowledge is.
POOL_RANGES = ((1, 20),) * 4


def initialize_database(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS daily_challenge_days (
        game_date TEXT PRIMARY KEY, questions_json TEXT NOT NULL)""")
    # Each queue entry supplies one question per level. Its date identifies the
    # published pair, independently of the date a player gets to either one.
    conn.execute("""CREATE TABLE IF NOT EXISTS daily_challenge_queue (
        game_date TEXT PRIMARY KEY REFERENCES daily_challenge_days(game_date))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS daily_challenge_player_days (
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        game_date TEXT NOT NULL, level INTEGER NOT NULL CHECK(level IN (0, 1)),
        question_date TEXT NOT NULL REFERENCES daily_challenge_queue(game_date),
        started INTEGER NOT NULL DEFAULT 0 CHECK(started IN (0, 1)),
        PRIMARY KEY(user_id, game_date, level))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS daily_challenge_levels (
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        game_date TEXT NOT NULL, level INTEGER NOT NULL CHECK(level BETWEEN 0 AND 3),
        status TEXT NOT NULL CHECK(status IN ('completed', 'skipped')),
        PRIMARY KEY(user_id, game_date, level))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS daily_challenge_answers (
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        game_date TEXT NOT NULL, level INTEGER NOT NULL, answer_index INTEGER NOT NULL,
        PRIMARY KEY(user_id, game_date, level, answer_index))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS daily_challenge_approved (
        question_id TEXT PRIMARY KEY, question_json TEXT NOT NULL)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS daily_challenge_difficulty_reviews (
        sequence INTEGER PRIMARY KEY AUTOINCREMENT, question_id TEXT NOT NULL,
        decision_digest TEXT NOT NULL UNIQUE, decision_json TEXT NOT NULL)""")


def normalize(value):
    value = unicodedata.normalize("NFKD", value.casefold())
    return "".join(char for char in value if char.isascii() and char.isalnum())


LIST_COUNT_WORDS = {name: index for index, name in enumerate((
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
    "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty"))}


def stated_list_count(prompt):
    """Extract a count only when it defines 'the five ...', not a target like 'name five'."""
    if not isinstance(prompt, str):
        return None
    match = re.match(r"^name\s+the\s+(?:first\s+)?(\d{1,2}|" + "|".join(LIST_COUNT_WORDS) + r")\b", prompt.strip(), re.I)
    if not match:
        return None
    return int(match[1]) if match[1].isdigit() else LIST_COUNT_WORDS[match[1].casefold()]


def validate_bank(questions):
    ids = set()
    for item in questions:
        level = item["level"]
        if (not isinstance(item["id"], str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", item["id"])
                or item["id"] in ids or type(level) is not int or level not in range(4) or item["required"] != (
                    len(item["answers"]) if item.get("mode") == "pool" else REQUIRED[level])):
            raise ValueError("Invalid challenge question identity or level.")
        low, high = POOL_RANGES[level]
        stated = stated_list_count(item.get("prompt")) if item.get("mode") == "pool" else None
        if stated is not None and stated != len(item["answers"]):
            raise ValueError("The named ranked set does not match the answer pool.")
        if item.get("mode") == "pool" and not low <= item["required"] <= high:
            raise ValueError("Invalid challenge question identity or level.")
        if item.get("format") == "single" and (item.get("mode") != "pool" or item["required"] != 1):
            raise ValueError("Single-answer questions must have exactly one answer.")
        ids.add(item["id"])
        if (item["category"] not in {"football", "general"} or not item["topic"] or not item["prompt"]
                or len(item["answers"]) < item["required"] or not valid_source(item["source"])):
            raise ValueError("Challenge questions need enough answers and a source.")
        if "scopeNote" in item and (not isinstance(item["scopeNote"], str)
                or not 1 <= len(item["scopeNote"].strip()) <= 160):
            raise ValueError("Invalid challenge scope note.")
        if "sources" in item and (not isinstance(item["sources"], list)
                or any(not isinstance(s, dict) or not valid_source(s.get("url"))
                       or s.get("answer") not in {a["name"] for a in item["answers"]} for s in item["sources"])):
            raise ValueError("Invalid challenge answer sources.")
        seen = set()
        for answer in item["answers"]:
            forms = {normalize(text) for text in [answer["name"], *answer["aliases"]]}
            if "" in forms or forms & seen:
                raise ValueError("Ambiguous challenge answer aliases.")
            seen.update(forms)


def valid_source(value):
    if not isinstance(value, str):
        return False
    try:
        url = urlsplit(value)
        return url.scheme == "https" and bool(url.hostname) and not url.username and not url.password
    except ValueError:
        return False


def approved_questions(conn):
    return [json.loads(row[0]) for row in conn.execute("SELECT question_json FROM daily_challenge_approved ORDER BY question_id")]


def latest_builtin_decisions(conn):
    latest = {}
    for identifier, recorded_digest, serialized in conn.execute(
            "SELECT question_id, decision_digest, decision_json FROM daily_challenge_difficulty_reviews ORDER BY sequence"):
        decision = json.loads(serialized)
        if (not isinstance(decision, dict) or decision.get("id") != identifier
                or decision.get("digest") != recorded_digest):
            raise ValueError("A stored difficulty decision has an invalid identity.")
        latest[identifier] = decision
    return list(latest.values())


def reviewed_builtin_bank(conn):
    from tools.preview_builtin_difficulty import reviewed_bank
    return reviewed_bank(pool_bank(), latest_builtin_decisions(conn))


def store_approved(conn, item, *, previous=None):
    validate_bank([item])
    if not is_challenge_question(item):
        raise ValueError("New questions must be lists or Hard unique-answer questions.")
    if item["id"] in {q["id"] for q in [*bank(), *pool_bank()]}:
        raise ValueError("This question already exists in the curated bank.")
    existing = conn.execute("SELECT question_json FROM daily_challenge_approved WHERE question_id=?", (item["id"],)).fetchone()
    if existing and previous is not None and json.loads(existing[0]) == previous:
        if dict(previous, explanation=item.get("explanation")) != item:
            raise ValueError("Only the explanation can be updated.")
        conn.execute("UPDATE daily_challenge_approved SET question_json=? WHERE question_id=? AND question_json=?",
                     (json.dumps(item, ensure_ascii=False), item["id"], existing[0]))
        return
    if existing and json.loads(existing[0]) != item:
        raise ValueError("A different question already uses this ID.")
    conn.execute("INSERT INTO daily_challenge_approved VALUES (?, ?) ON CONFLICT DO NOTHING",
                 (item["id"], json.dumps(item, ensure_ascii=False)))


def topic_family(topic):
    if topic.startswith("english-championship"):
        return "english-championship"
    if topic.startswith("euro-"):
        return "euros"
    if topic.startswith("scottish-league-"):
        return "scottish-league"
    if topic == "scottish-league":
        return topic
    if topic.startswith("scottish-"):
        return "scottish-cup"
    if topic.startswith(("english-cup", "fa-cup", "fa-window")):
        return "fa-cup"
    if topic.startswith(("champions", "european-cup", "uefa-window")):
        return "european-cup"
    if topic.startswith("world-"):
        return "world-cup"
    if topic.startswith("premier") or topic == "football-list-discovery":
        return "premier"
    return topic


def is_list_prompt(prompt):
    """Accept natural plural list prompts without treating single answers as lists."""
    if not isinstance(prompt, str):
        return False
    text = prompt.strip().casefold()
    if text.startswith("name as many "):
        return "as you can" in text and not re.match(r"name as many\s+as you can\b", text)
    if not re.match(r"^name\s+(?:the|all(?:\s+of\s+the)?)\s+(?!only\b)", text):
        return False
    return bool(re.search(r"\b(?:players|footballers|clubs|teams|countries|nations|champions|winners|"
                          r"finalists|scorers|people|cities|capitals|places|answers|films|songs|books|"
                          r"planets|rivers|mountains|states|islands|years|seasons)\b", text))


def is_list_question(item):
    """Allow a natural list question at any level, including a named ranked set."""
    return item.get("mode") == "pool" and item.get("format") != "single" and is_list_prompt(item.get("prompt"))


def is_challenge_question(item):
    """Allow lists at both levels, with explicit unique-answer prompts on Hard."""
    if is_list_question(item):
        return True
    prompt = item.get("prompt")
    return (item.get("mode") == "pool" and item.get("format") == "single" and item.get("level") in (2, 3)
            and item.get("required") == 1 and isinstance(prompt, str)
            and prompt.casefold().startswith("name the only "))


def answer_set(item):
    return tuple(sorted(normalize(answer["name"]) for answer in item["answers"]))


def cup_winners(item):
    return topic_family(item["topic"]) in {"scottish-cup", "fa-cup", "european-cup"} and bool(
        re.search(r"\b(?:won (?:the |a )?|winners of (?:the )?)(?:men's )?(?:UEFA )?"
                  r"(?:Scottish Cup|FA Cup|Champions League|European Cup|Europa League)\b", item["prompt"], re.I))


def player_record(item):
    return bool(re.search(r"\b(?:players?|footballers?|scorers?)\b", item.get("prompt", ""), re.I))


def hard_result_priority(item):
    """Prefer decisive moments and unusual feats over routine league results."""
    topic = item["topic"]
    if topic.endswith(("-shootouts", "-both", "-away", "-high-draw")) or "-double" in topic:
        return 0
    if ("-beat-" in topic or ("-away-" in topic and not topic.endswith("-away-thrashing"))
            or topic.endswith(("-losses", "-points", "-last16", "-relegation",
                               "league-goals", "championship-goals", "premier-goals"))):
        return 2
    return 1


def remember_round(recent, day, questions):
    for item in questions:
        recent[item["id"]] = day
        if item.get("answers"):
            recent[answer_set(item)] = day
        if item.get("format") == "single":
            recent["last-single"] = day
        if item.get("level") in (1, 2, 3):
            if player_record(item):
                recent["last-player-record"] = day
            if item.get("topic"):
                recent["hard-family:" + topic_family(item["topic"])] = day
        if item.get("topic"):
            recent["topic:" + item["topic"]] = day


def select_questions(day, recent, extra=(), *, builtins=None):
    """Choose two football topics, using the least recently played lists as reserve."""
    pool = [q for q in [*(pool_bank() if builtins is None else builtins), *extra]
            if q["category"] == "football" and is_challenge_question(q)]
    validate_bank(pool)
    rng = random.Random("daily-challenge-v1:" + day)
    single_cutoff = (date.fromisoformat(day) - timedelta(days=7)).isoformat()
    recent_single = recent.get("last-single", "") > single_cutoff
    record_cutoff = (date.fromisoformat(day) - timedelta(days=5)).isoformat()
    record_due = recent.get("last-player-record", "") <= record_cutoff
    cutoff = (date.fromisoformat(day) - timedelta(days=30)).isoformat()
    def last_used(item):
        return max(recent.get(item["id"], ""), recent.get(answer_set(item), ""))

    unused = [q for q in pool if not last_used(q)]
    remaining = Counter(play_tier(q["level"]) for q in unused)
    families = Counter(topic_family(q["topic"]) for q in unused)
    # A family can appear at most once a day. Reserve a place for it when
    # skipping it would make the rest of a balanced bank impossible to use.
    horizon = min(remaining[t] for t in ACTIVE_TIERS)
    due = {family for family, count in families.items() if count >= horizon} if horizon else set()
    choices = {}
    for level, tier in enumerate(ACTIVE_TIERS):
        options = [q for q in pool if play_tier(q["level"]) == tier
                   and not (recent_single and q.get("format") == "single")]
        rng.shuffle(options)
        # Space player records and rotate competitions before revisiting routine results.
        def priority(item):
            family = topic_family(item["topic"])
            hard = tier == 2
            return (last_used(item), hard and player_record(item) != record_due,
                    hard_result_priority(item) if hard else 0,
                    recent.get("hard-family:" + family, "") if hard else "",
                    recent.get("topic:" + item["topic"], ""), -families[family])
        options.sort(key=priority)
        choices[level] = options

    # Choose the most constrained levels first so a broad question cannot block
    # a later level from using a different subject.
    order = sorted(choices, key=lambda level: len(choices[level]))
    selected = {}
    def choose(position, used, answers, has_cup, fresh, required, enforce_gap=True, require_record=False):
        if position == len(order):
            return required <= used
        level = order[position]
        for item in choices[level]:
            family = topic_family(item["topic"])
            signature = answer_set(item)
            if require_record and level == 1 and not player_record(item):
                continue
            if (enforce_gap and last_used(item) > cutoff) or (fresh and last_used(item)):
                continue
            cup = cup_winners(item)
            if family in used or signature in answers or (cup and has_cup):
                continue
            selected[level] = item
            if choose(position + 1, used | {family}, answers | {signature}, has_cup or cup,
                      fresh, required, enforce_gap, require_record):
                return True
            del selected[level]
        return False
    # Use every available fresh pairing before repeating a rested player record.
    if not any(choose(0, set(), set(), False, fresh, required, require_record=record)
               for fresh, required, record in ((True, due, False), (True, set(), record_due),
                                               (True, set(), False), (False, set(), record_due),
                                               (False, set(), False))):
        # Small preview fixtures and the legacy offline bank can have fewer
        # than 30 questions per level. Production uses the verified bank only.
        if builtins == [] or not choose(0, set(), set(), False, False, set(), False):
            raise ValueError("Not enough independent challenge questions.")
    return [dict(selected[level], level=level, scoring="per-answer") for level in range(len(order))]


def queue_history(conn, day):
    """Measure spacing by published positions even if nobody plays for a while."""
    today = date.fromisoformat(day)
    rows = conn.execute(
        "SELECT questions_json FROM daily_challenge_days WHERE game_date < ? "
        "ORDER BY game_date DESC LIMIT 365", (day,))
    return {(today - timedelta(days=offset)).isoformat(): json.loads(raw)
            for offset, (raw,) in enumerate(rows, 1)}


def current_questions(conn, day):
    """Read or publish one shared pair for the queue, independent of player progress."""
    date.fromisoformat(day)
    row = conn.execute("SELECT questions_json FROM daily_challenge_days WHERE game_date=?", (day,)).fetchone()
    if row:
        return json.loads(row[0])
    recent = {}
    for previous_day, snapshot in sorted(queue_history(conn, day).items()):
        remember_round(recent, previous_day, snapshot)
    approved = approved_questions(conn)
    if os.environ.get("CHALLENGE_REVIEWED_BUILTINS", "").strip() == "1":
        approved = [item for item in approved if item.get("difficultyReviewed") is True]
        questions = select_questions(day, recent, approved, builtins=reviewed_builtin_bank(conn))
    else:
        # A deployed launch bank replaces the old cup-heavy fallback bank.
        questions = select_questions(day, recent, approved, builtins=[] if os.environ.get("CHALLENGE_FOOTBALL_BANK") == "1" else None)
    # Keep one immutable snapshot even when two players arrive together.
    conn.execute("INSERT OR IGNORE INTO daily_challenge_days VALUES (?, ?)",
                 (day, json.dumps(questions, ensure_ascii=False)))
    return json.loads(conn.execute("SELECT questions_json FROM daily_challenge_days WHERE game_date=?",
                                   (day,)).fetchone()[0])


def _player_round(conn, user_id, day):
    rows = conn.execute(
        """SELECT p.level, d.questions_json FROM daily_challenge_player_days p
           JOIN daily_challenge_days d ON d.game_date = p.question_date
           WHERE p.user_id = ? AND p.game_date = ? ORDER BY p.level""", (user_id, day))
    return [json.loads(raw)[level] for level, raw in rows]


def _queue_start(conn, day):
    first = conn.execute("SELECT MIN(game_date) FROM daily_challenge_queue").fetchone()[0]
    if first:
        return first
    # Start with the last published two-level round. Older formats keep their
    # original scoring and are never split into queue entries.
    previous = conn.execute(
        "SELECT game_date, questions_json FROM daily_challenge_days WHERE game_date <= ? "
        "ORDER BY game_date DESC LIMIT 1", (day,)).fetchone()
    if previous and len(json.loads(previous[1])) == len(ACTIVE_TIERS):
        first = previous[0]
    elif previous and previous[0] == day:
        return None
    else:
        current_questions(conn, day)
        first = day
    conn.execute("INSERT INTO daily_challenge_queue VALUES (?)", (first,))
    return first


def player_questions(conn, user_id, day):
    """Resolve both positions once per UK day. Only a tried level moves forward."""
    date.fromisoformat(day)
    items = _player_round(conn, user_id, day)
    if items:
        return items
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
        items = _player_round(conn, user_id, day)
        if items:
            return items
    first = _queue_start(conn, day)
    if first is None or day < first:
        return current_questions(conn, day)
    previous = conn.execute(
        """SELECT level, question_date, started FROM daily_challenge_player_days
           WHERE user_id = ? AND game_date = (
               SELECT MAX(game_date) FROM daily_challenge_player_days
               WHERE user_id = ? AND game_date < ?) ORDER BY level""", (user_id, user_id, day)).fetchall()
    tried = set()
    if not previous:
        # Before started flags existed, correct answers and finished levels
        # were the two durable signs of an attempt.
        tried = {row[0] for row in conn.execute(
            """SELECT level FROM daily_challenge_answers WHERE user_id = ? AND game_date = ?
               UNION SELECT level FROM daily_challenge_levels WHERE user_id = ? AND game_date = ?""",
            (user_id, first, user_id, first))}
        previous = [(level, first, level in tried and day > first) for level in range(len(ACTIVE_TIERS))]
    positions = []
    for level, question_date, started in previous:
        if started:
            following = conn.execute(
                "SELECT MIN(game_date) FROM daily_challenge_queue WHERE game_date > ? AND game_date <= ?",
                (question_date, day)).fetchone()[0]
            if following is None:
                current_questions(conn, day)
                conn.execute("INSERT INTO daily_challenge_queue VALUES (?)", (day,))
                following = day
            question_date = following
        positions.append((user_id, day, level, question_date, int(day == first and level in tried)))
    conn.executemany(
        "INSERT INTO daily_challenge_player_days (user_id, game_date, level, question_date, started) "
        "VALUES (?, ?, ?, ?, ?)",
        positions)
    return _player_round(conn, user_id, day)


def mark_started(conn, user_id, day, level):
    conn.execute("UPDATE daily_challenge_player_days SET started = 1 "
                 "WHERE user_id = ? AND game_date = ? AND level = ? AND started = 0",
                 (user_id, day, level))


def public_id(day, item):
    # Bank identifiers can contain answers, so expose an opaque daily identifier.
    return hashlib.sha256(f"daily-challenge-v1:{day}:{item['id']}".encode()).hexdigest()[:24]


def weighted_points(counts):
    return sum(value * count for value, count in zip(POINTS, counts))


def daily_units(questions, counts, statuses):
    """Convert raw points to league hundredths once per day."""
    if questions[0].get("scoring") == "per-answer":
        total = weighted_points(q["required"] for q in questions)
        found = weighted_points(counts)
        return (1000 * found + total // 2) // total
    return sum(score_units(q, counts[i], statuses.get(i)) for i, q in enumerate(questions))


def score_units(item, count, status):
    maximum = POINTS[item["level"]] * 100
    if item.get("mode") != "pool":
        return maximum if status == "completed" else 0
    total = len(item["answers"])
    return (min(count, total) * maximum + total // 2) // total


def period_scores(conn, start, end):
    """Yield player scores in hundredths, including unfinished rounds."""
    progress = {}
    for uid, day, level, count, status in conn.execute("""
        SELECT a.user_id, a.game_date, a.level, COUNT(*), l.status
        FROM daily_challenge_answers a LEFT JOIN daily_challenge_levels l USING(user_id, game_date, level)
        WHERE a.game_date BETWEEN ? AND ? GROUP BY a.user_id, a.game_date, a.level
    """, (start, end)):
        if (uid, day) not in progress:
            questions = _player_round(conn, uid, day)
            if not questions:
                # Historical rounds predate individual queue positions.
                raw = conn.execute("SELECT questions_json FROM daily_challenge_days WHERE game_date = ?",
                                   (day,)).fetchone()[0]
                questions = json.loads(raw)
            progress[uid, day] = (questions, [0] * len(questions), {})
        _, counts, statuses = progress[uid, day]
        counts[level] = count
        statuses[level] = status
    for (uid, day), (questions, counts, statuses) in progress.items():
        yield uid, daily_units(questions, counts, statuses)


def _checked_brief(item):
    """Present a checked football brief without changing the stored record."""
    prompt = item["prompt"]
    result = {"prompt": prompt}
    if item.get("scopeNote"):
        result["scopeNote"] = item["scopeNote"]
    if (item.get("category") != "football" or not item.get("id", "").startswith("ai-pool-")
            or item.get("scopeNote")):
        return result
    # Keep the whole qualification visible. Only abbreviate recognised briefs.
    brief = re.sub(r"^Name as many (?:of the )?", "Name the ", prompt)
    brief = brief.replace(" as you can ", " ").replace(" inclusive.", ".")
    brief = brief.replace(" tournament inclusive,", " tournament,")
    if item.get("topic") == "world-cup-young-scorers" and re.fullmatch(
            r"Name the players who scored for their own team at the men's FIFA World Cup before their 19th birthday, "
            r"through the 2022 tournament, excluding own goals\.", brief):
        return {"prompt": "Name the players who scored at a men's World Cup before turning 19.",
                "scopeNote": "Through the 2022 tournament. Own goals don't count."}
    if item.get("topic") == "champions-repeat-final-scorers" and re.fullmatch(
            r"Name the players who scored for their own team in at least two separate men's UEFA Champions League "
            r"finals, from 1992/93 through 2025/26 inclusive, excluding own goals\.", brief):
        return {"prompt": "Name the players who scored in two or more men's Champions League finals.",
                "scopeNote": "1992/93 to 2025/26. Own goals don't count."}
    if item.get("topic") == "world-cup-round16" and re.fullmatch(
            r"Name the countries that played in the men's FIFA World Cup round of 16 in \d{4}\.", brief):
        year = re.search(r"\d{4}", brief)[0]
        return {"prompt": f"Name the countries that reached the last 16 at the {year} men's World Cup."}
    if item.get("topic") == "euro-quarterfinals" and re.fullmatch(
            r"Name the countries that played in the men's quarter-finals at UEFA EURO \d{4}\.", brief):
        year = re.search(r"\d{4}", brief)[0]
        return {"prompt": f"Name the countries that reached the men's Euro {year} quarter-finals."}
    period = re.fullmatch(r"(.+) from (\d{4}[–-]\d{2}) to (\d{4}[–-]\d{2})\.", brief)
    if period:
        subject = period[1]
        subject = subject.replace("the men's UEFA Champions League", "the men's Champions League")
        subject = subject.replace("the men's English Premier League", "the men's Premier League")
        subject = subject.replace("the English Premier League", "the Premier League")
        if item.get("topic", "").endswith("-finalists"):
            subject = re.sub(r" final$", " finals", subject)
        if item.get("topic") == "premier-boot":
            subject = subject.replace("won or shared", "won")
            return {"prompt": subject + ".", "scopeNote": f"{period[2]} to {period[3]}. Joint winners count."}
        return {"prompt": subject + ".", "scopeNote": f"{period[2]} to {period[3]}"}
    return result


def question_text(item):
    """Turn a checked prompt into a round heading and a separate scope line."""
    display = _checked_brief(item)
    if item.get("mode") != "pool":
        return display
    if item.get("id") == "ai-pool-premier-substitute-hat-tricks":
        # The published first seven cover every qualifying player through 2022–23.
        return {"prompt": "Substitutes who scored a Premier League hat-trick",
                "scopeNote": "1992–93 to 2022–23"}
    prompt = display["prompt"].strip()
    heading = re.sub(r"^Name as many (?:of the )?(.+?) as you can\b", r"\1", prompt, flags=re.I)
    if heading == prompt:
        heading = re.sub(r"^Name (?:all (?:of )?)?", "", prompt, flags=re.I)
        if not re.match(r"^the (?:only|first)\b", heading, re.I):
            heading = re.sub(r"^the ", "", heading, flags=re.I)
    heading = heading.rstrip(".")
    note = display.get("scopeNote", "")
    period = re.fullmatch(r"(.+?) from (\d{4}(?:[–-]\d{2,4})?) (?:to|through) "
                          r"(\d{4}(?:[–-]\d{2,4})?)(?: inclusive)?", heading, re.I)
    if period and not note:
        heading = period[1]
        note = f"{period[2]} to {period[3]}"
    cutoff = re.fullmatch(r"the only (player|man|woman) who, (as of \d{4}|by \d{4}), had (.+)", heading, re.I)
    if cutoff and not note:
        heading = f"The only {cutoff[1]} to have {cutoff[3]}"
        note = cutoff[2].capitalize()
        if cutoff[3].startswith("played in ") and ", " in cutoff[3]:
            heading = f"The only {cutoff[1]} to play in all of these"
            note += " · " + cutoff[3].removeprefix("played in the ")
    if heading == "host cities of the Summer Olympics":
        heading = "Summer Olympic host cities"
    if heading == "planets in our Solar System, as classified by the IAU":
        heading, note = "Planets in our Solar System", "IAU classification"
    if item.get("topic") == "elements" and " with atomic numbers " in heading and not note:
        heading, numbers = heading.split(" with atomic numbers ", 1)
        note = "Atomic numbers " + numbers.removesuffix(" inclusive")
    heading = heading.replace("the men's English Premier League", "the Premier League")
    heading = heading.replace("the men's Premier League", "the Premier League")
    heading = heading.replace("the English Premier League", "the Premier League")
    heading = heading.replace("the UEFA Champions League", "the Champions League")
    tournament = re.fullmatch(r"countries that reached the last 16 at the (\d{4}) men's World Cup", heading)
    if tournament and not note:
        heading, note = "Countries that reached the last 16 of the men's World Cup", tournament[1]
    if not heading:
        return display
    result = {"prompt": heading[0].upper() + heading[1:]}
    if note:
        result["scopeNote"] = note
    return result


def solution_explanation(conn, item):
    """A player's queue may still point at an immutable pre-upgrade round."""
    from tools.single_football_records import LEGACY_EXPLANATION
    explanation = item.get("explanation")
    if explanation and explanation != LEGACY_EXPLANATION:
        return explanation
    row = conn.execute("SELECT question_json FROM daily_challenge_approved WHERE question_id=?",
                       (item["id"],)).fetchone()
    if row:
        approved = json.loads(row[0])
        if all(approved.get(key) == item.get(key) for key in ("answers", "source", "prompt", "scopeNote")):
            explanation = approved.get("explanation")
    return explanation if explanation != LEGACY_EXPLANATION else None


def solution(conn, item, level, found):
    result = {"level": level, **question_text(item), "source": item["source"],
              "answers": [answer["name"] for answer in item["answers"]],
              "found": [item["answers"][index]["name"] for index in found]}
    if item.get("sources"):
        result["sources"] = item["sources"]
    explanation = solution_explanation(conn, item)
    if explanation:
        result["explanation"] = explanation
    return result


def previous_solutions(conn, user_id, day, questions):
    """Use each level's last attempt, even if the player never pressed Finish."""
    rows = conn.execute(
        """WITH attempts AS (
               SELECT level, MAX(game_date) AS played
               FROM daily_challenge_player_days
               WHERE user_id = ? AND started = 1 AND game_date < ?
               GROUP BY level
           )
           SELECT p.level, p.game_date, d.questions_json
           FROM attempts a
           JOIN daily_challenge_player_days p ON p.level = a.level AND p.game_date = a.played
           JOIN daily_challenge_days d ON d.game_date = p.question_date
           WHERE p.user_id = ? ORDER BY p.level""", (user_id, day, user_id))
    previous = []
    current_answers = {answer_set(item) for item in questions}
    for level, played, raw in rows:
        item = json.loads(raw)[level]
        # A small bank can repeat a question. Never reveal a current answer pool.
        if answer_set(item) in current_answers or any(item["id"] == current["id"] for current in questions):
            continue
        found = [row[0] for row in conn.execute(
            """SELECT answer_index FROM daily_challenge_answers
               WHERE user_id = ? AND game_date = ? AND level = ? ORDER BY rowid""",
            (user_id, played, level))]
        previous.append(dict(solution(conn, item, level, found), date=played))
    return previous


def payload(conn, user_id, day):
    questions = player_questions(conn, user_id, day)
    started = {row[0] for row in conn.execute(
        "SELECT level FROM daily_challenge_player_days WHERE user_id = ? AND game_date = ? AND started = 1",
        (user_id, day))}
    statuses = dict(conn.execute("SELECT level, status FROM daily_challenge_levels WHERE user_id=? AND game_date=?",
                                (user_id, day)).fetchall())
    found = {level: [] for level in range(len(questions))}
    for level, index in conn.execute(
        "SELECT level, answer_index FROM daily_challenge_answers WHERE user_id=? AND game_date=? ORDER BY rowid",
        (user_id, day)
    ):
        found[level].append(index)
    active = next((i for i in range(len(questions)) if i not in statuses), None)
    counts = [len(found[i]) for i in range(len(questions))]
    per_answer = questions[0].get("scoring") == "per-answer"
    # Three-level snapshots keep their original labels and points.
    titles = {2: PLAY_LEVELS, 3: ("Easy", "Hard", "Expert")}.get(len(questions), LEVELS)
    levels = [{"title": titles[i], "required": q["required"], "points": POINTS[i],
               "started": i in started or bool(found[i]) or i in statuses,
               "earned": counts[i] * POINTS[i] if per_answer else score_units(q, counts[i], statuses.get(i)) / 100,
               "status": statuses.get(i, "active" if i == active else "available" if per_answer else "locked"),
               "count": counts[i]} for i, q in enumerate(questions)]
    league = daily_units(questions, counts, statuses) / 100
    result = {"date": day, "levels": levels, "completed": active is None,
              "score": weighted_points(counts) if per_answer else league, "leagueScore": league,
              "maxScore": weighted_points(q["required"] for q in questions) if per_answer else 10,
              "scoring": "per-answer" if per_answer else "per-level"}
    available = [{"id": public_id(day, item), **question_text(item), "level": i,
                  "category": item["category"], "required": item["required"], "mode": item.get("mode", "target"),
                  "accepted": [item["answers"][j]["name"] for j in found[i]]}
                 for i, item in enumerate(questions) if i not in statuses and (per_answer or i == active)]
    result["questions"] = available
    result["question"] = available[0] if available else None
    if active is None or any(questions[i].get("mode") == "pool" for i in statuses):
        result["solutions"] = [dict(solution(conn, q, i, found[i]), status=statuses[i])
                               for i, q in enumerate(questions) if i in statuses]
    if per_answer and len(questions) == len(ACTIVE_TIERS):
        previous = previous_solutions(conn, user_id, day, questions)
        if previous:
            result["previousSolutions"] = previous
    return result


def active_question(conn, user_id, day, question_id):
    state = payload(conn, user_id, day)
    for item in state["questions"]:
        if item["id"] == question_id:
            level = item["level"]
            return level, player_questions(conn, user_id, day)[level]
    raise ValueError("This level is no longer available.")


def submit(conn, user_id, day, question_id, guess):
    if not isinstance(guess, str) or not 1 <= len(guess.strip()) <= 100 or not normalize(guess):
        raise ValueError("Enter an answer of up to 100 characters.")
    level, item = active_question(conn, user_id, day, question_id)
    mark_started(conn, user_id, day, level)
    value = normalize(guess)
    index = next((i for i, answer in enumerate(item["answers"])
                  if value in {normalize(text) for text in [answer["name"], *answer["aliases"]]}), None)
    feedback = "incorrect"
    if index is not None:
        inserted = conn.execute("INSERT OR IGNORE INTO daily_challenge_answers VALUES (?, ?, ?, ?)",
                                (user_id, day, level, index)).rowcount
        feedback = "correct" if inserted else "duplicate"
        count = conn.execute("SELECT COUNT(*) FROM daily_challenge_answers WHERE user_id=? AND game_date=? AND level=?",
                             (user_id, day, level)).fetchone()[0]
        if count >= item["required"]:
            conn.execute("INSERT OR IGNORE INTO daily_challenge_levels VALUES (?, ?, ?, 'completed')",
                         (user_id, day, level))
    return {**payload(conn, user_id, day), "feedback": feedback}


def skip(conn, user_id, day, question_id):
    level, item = active_question(conn, user_id, day, question_id)
    if item.get("mode") == "pool":
        return finish(conn, user_id, day, question_id)
    mark_started(conn, user_id, day, level)
    conn.execute("INSERT OR IGNORE INTO daily_challenge_levels VALUES (?, ?, ?, 'skipped')", (user_id, day, level))
    return payload(conn, user_id, day)

def finish(conn, user_id, day, question_id):
    level, item = active_question(conn, user_id, day, question_id)
    if item.get("mode") != "pool":
        raise ValueError("This round uses the original skip rule.")
    mark_started(conn, user_id, day, level)
    conn.execute("INSERT OR IGNORE INTO daily_challenge_levels VALUES (?, ?, ?, 'completed')", (user_id, day, level))
    return payload(conn, user_id, day)
