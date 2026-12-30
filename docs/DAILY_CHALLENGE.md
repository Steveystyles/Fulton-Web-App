# Name as Many

Play Name as Many at `/challenge` and the Daily Quiz at `/quiz`.

## Playing and scoring

- Each UK calendar day has two independent football questions, one Easy and one Hard. The heading gives the subject and the line beneath gives the season, dates or other boundaries. An occasional Hard question asks for a single verified record holder.
- Difficulty reflects how familiar the achievement is to football fans. Former Medium questions play as Easy and former Expert questions play as Hard.
- Each distinct answer earns 1 point on Easy or 2 on Hard. Divide the total earned by the total available across both lists and multiply by 10 for the league score. Round once to the nearest hundredth.
- Play in any order. Switching levels keeps progress and does not reveal any answers. Correct answers save immediately, including partial scores. Aliases count once. Guess as often as you like until midnight UK time.
- Finding the whole list closes the level. Finish & Reveal closes it early after confirmation and keeps the points earned. Only closed levels reveal answers and sources.
- Existing snapshots keep the scoring and level order they started with.

The separate Daily Quiz at `/quiz` offers six cards. Pick four to play. The local preview uses sample boards drawn from existing records. Numbers is parked.

## Question selection

Easy and Hard each have a shared order. Players see the same questions in that order at their own pace. The first valid guess, even a wrong one, or Finish & Reveal marks that level as tried. At the next visit on a later UK date, only tried levels move forward by one question. Opening a question leaves its position unchanged. Missed days never skip questions.

The selector adds a pair when a player reaches the end of the available questions. It prioritises unused lists, uses two different football topics per pair, allows at most one cup-winners list per pair and spaces unique records at least seven positions apart. It gives Hard player records priority after seven positions without one. When fresh combinations run short, it favours the least recently used verified lists with at least 30 positions between repeats.

Production enables `CHALLENGE_FOOTBALL_BANK=1` and `CHALLENGE_BANK_MAINTENANCE=1` in Compose. At startup, the app validates and installs `deploy/name-as-many.json` in one transaction. The release contains 40 Easy and 80 Hard questions. The worker checks coverage at startup and every 24 hours, aiming for 30 fresh days plus a ten-day reserve. The game draws from SQLite even during a provider outage.

The worker uses complete results from football-data.co.uk and OpenFootball. It reconstructs the answers, asks Gemini for concise wording, then runs separate accuracy and difficulty checks. It rebuilds the list from the source again before publication. Only matching, distinct multi-answer lists with passing checks can publish automatically. Unique records and uncertain drafts require human review. Check `data/challenge-status.json` for the forecast, approvals and failures, and `data/challenge-review-queue.json` for held items. The home server monitor alerts below 21 and 14 fresh days, after two consecutive failures, for held items and for a stale report.

## Local preview

Run `npm run build` from the app directory, then `python tests/challenge_preview.py`. Open [the local challenge](http://127.0.0.1:8785/challenge) with the disposable player `preview` and password `QuizPreview2026`. Stop the process to discard its progress.

To preview AI questions, append `--drafts data/football-many-trial.json` or the path to a new trial file. Passing, unchanged drafts can appear in seven test rounds. The preview uses a temporary database and leaves the approved bank empty.

For a browser test, run `node tests/challenge_browser.cjs` with Playwright Core available. Pass a trial file as the first argument to exercise the AI questions. Set `CHALLENGE_CHROMIUM` to a local Chromium executable if needed.

## Drafting additional questions

The drafting tool reuses the challenge's dedicated Gemini configuration when `CHALLENGE_GEMINI_API_KEY` is present in its process environment. It uses `CHALLENGE_GEMINI_MODEL` (default `gemini-3.5-flash-lite`) and `CHALLENGE_GEMINI_CRITIC_MODEL` (defaulting to the generator model). Otherwise it uses the existing Quiz AI provider configuration. This choice only affects the challenge drafting tool. Python does not load `.env.local` automatically. The tool searches for evidence for each proposed answer and a critic checks the evidence and scope. Search results and model judgements can be wrong, so a person must review the draft before importing it. Generation makes external requests and uses the configured provider's quota or billing.

The football generator uses season records in `tools/football_results.py` and player achievements in `tools/football_achievements.py`. The latter checks the full set of names against the published record and includes the relevant match details for the critic. The AI writes the prompt. The program builds the answer list, aliases, evidence and counts directly from the records. A separate critic checks the prompt against the original scope. Review the wording and difficulty yourself before approving.

Golden Boot player answers accept full names and a curated set of surnames checked for uniqueness across the recorded Golden Boot winners. Known ambiguous surnames and nicknames are excluded. Case, accents and punctuation are ignored; some full-name order variants are accepted. This is a conservative list, not a search across every footballer. If an existing draft's aliases are narrowed after its AI review, the review report flags that change and preserves the original review provenance.

Use `--variety` for all five core topics at a level. Use `--competition` for a single topic or `--count` to request a batch. Title lists are available only when there are enough distinct winners. The legacy option `euro-quarterfinals` covers different knockout stages by level.

```powershell
python -m tools.draft_daily_challenge generate --category football --level easy --variety --output data/variety-easy.json
python -m tools.draft_daily_challenge generate --category football --level hard --competition premier-substitute-hat-tricks --output data/hard-substitutes.json
```

For general knowledge, the tool searches Wikipedia articles and their references first. If the search is unavailable or no HTTPS result mentions the answer, it falls back to Bing. A name match alone does not establish the claim. Check the linked pages against the question and its full answer list before approval.

Run the trial from the app directory to try five football drafts at each of the two levels. The trial covers tournament results, first winners, player records and specialist achievements. The passing report requires a successful source check, a passing critic and a suitable difficulty. A single final with two teams is excluded.

```powershell
python -m tools.draft_daily_challenge trial --output data/football-trial.json
```

The output records passing and held drafts, errors and counts. The trial saves each attempt and stops on a provider failure. Use a new filename for each run. The trial can make three model requests per question, plus retries. The adjacent .passing.md file shows the questions that passed and their answers for review.

From the app directory, with the existing AI environment variables configured, create a draft file.

```powershell
python -m tools.draft_daily_challenge generate --level easy --category football --count 1 --output data/challenge-drafts.json
```

Inspect the prompt, every answer and alias, source excerpts, and critic result in the file. Import only an unchanged draft whose evidence you have checked. The database must be an existing, initialised app database.

```powershell
python -m tools.draft_daily_challenge approve --input data/challenge-drafts.json --database data/fultons.db --id ai-QUESTION_ID
```

Repeat `--id` to approve multiple reviewed drafts. Failed or edited drafts cannot be imported. Approved questions become eligible for future dates. Existing daily snapshots remain unchanged.

## Manual review tools

The manual tools can preview candidate drafts and forecast their effect on the schedule. Use the review queue for human decisions on player lists, unique records and other research. The production worker uses the verified match archives described above.

The CLI uses `CHALLENGE_GEMINI_API_KEY` when available, then `GEMINI_API_KEY`, from the process or local `.env.local`; it does not change the file. It reuses the app's Gemini JSON-schema request path and defaults to `gemini-3.5-flash-lite`, or the configured challenge model. `--model` and `--critic-model` can override these. OpenAI is available only with `--provider openai`. Each candidate uses up to three model calls. The default run attempts at most eight drafts. A provider error stops the run and records a short diagnostic in the queue.

```powershell
python -m tools.maintain_challenge_bank status
python -m tools.maintain_challenge_bank seed-trial --trial data/football-many-trial.json
python -m tools.maintain_challenge_bank verify
python -m tools.maintain_challenge_bank replenish --max-drafts 8
python -m tools.maintain_challenge_bank review
```

The queue is `data/challenge-review-queue.json`. The `review` command writes `data/challenge-passing-review.md` for the passing questions and `data/challenge-review.md` for the whole queue. Each report includes the prompt, answer pool, aliases, source, and critic reason. The JSON queue also retains evidence excerpts and errors. Writes from the CLI and server worker use one lock so simultaneous runs cannot replace each other's drafts. The `seed-trial` command can add a file of unchanged, critic-passing football trial drafts without approving them; repeating it does not duplicate them. Run `verify` to check seeded football drafts against published results before approval. Review each prompt, all answers and aliases, the source page, evidence excerpts, and the critic result in the queue. Then use the existing approval command with this queue as `--input` and the chosen question ID. Approval affects future snapshots only.

For a local preview of the packaged launch bank, set `CHALLENGE_FOOTBALL_BANK=1` and run the preview server with a temporary database. The manual review tools can run separately with their own queue and database paths.

The broad single-answer discovery experiment is paused and its earlier review queue is retained as research. Manual review can prepare an occasional Hard unique-answer question from a bounded, source-checked record. Two experimental list sources add AI-worded questions to the review queue: under-19 World Cup scorers through 2022 are reconstructed from a ranked table with a 19-year-old boundary, and repeat Champions League final scorers through 2025/26 are checked against a nine-player source snapshot cross-checked with UEFA. Both recheck their source during verification and checkpoint AI stages after provider failures. A person must check completeness and independent sources. Neither imports automatically. A separate experimental research stage searches a bounded football-publisher index and allowed public references, screens up to six sources per pass for dated lists or named player sections, then asks AI to propose a question and identify an answer in each list item. Named sections are restricted to a recognised article body and checked against any explicit player count in the headline; these checks do not prove completeness. It stores results in `data/challenge-list-research.json` and `data/challenge-list-research.md`, separate from the importable queue. It requires human verification of scope and completeness even when its AI critic passes. It cannot import a question. A separate human review workflow can prepare a draft for the normal review queue, as described below.



A bounded trial can target five preliminary candidates per difficulty without forcing the model's independent difficulty assessment:

```sh
python -m tools.trial_list_discovery --directory data/challenge-football-list-trial --max-attempts 40 --per-level 5
```

The trial writes `research.json`, `trial-summary.json` and `trial-review.md` inside that directory, never a live database. It records the selected source before an AI call, resumes saved candidates and partial AI stages, defers temporarily unreachable sources for a later search pass, and stops on provider failure or repeated source failures, and groups only intact, distinct AI-critic-passing candidates by the independently suggested level. The report explicitly marks all of them as needing human verification. New candidates must specify men’s or women’s competition, retain a stated source-year range, avoid relative season windows and distinguish pre-1993 European Cup records from Champions League records; these are conservative checks, not proof of completeness. Requested levels are hints, not enforced tags; if the target is not met, the report shows the shortfall. The attempt limit bounds source passes rather than individual provider calls: each candidate can require generation, critique and difficulty calls.

To review a list discovery, use the full candidate digest shown in the research report. Check the original article and a genuinely independent publisher for the exact competition, dates, every answer and whether the list is exhaustive. The tooling requires a second allowed publisher and checks that its page text contains every player name; **that name check does not establish the football claim or completeness**. The reviewer must verify both and record the reasoning. Then prepare a new draft file:

```sh
python -m tools.review_list_research --queue data/challenge-list-research.json --candidate-digest FULL_DIGEST --output data/reviewed-list-draft.json --corroboration https://www.bbc.com/sport/football/EXAMPLE --level hard --fact-reason "Explain the scope and completeness checks" --difficulty-reason "Explain the content difficulty"
python -m tools.resolve_list_research --queue data/challenge-list-research.json --candidate-digest FULL_DIGEST --decision reviewed --reason "Record the review decision" --draft data/reviewed-list-draft.json
python -m tools.maintain_challenge_bank seed-trial --trial data/reviewed-list-draft.json
python -m tools.maintain_challenge_bank verify
python -m tools.maintain_challenge_bank review
```

The URL and review notes above are placeholders, not evidence. To accept a surname, optionally supply `--aliases` with a JSON object mapping each exact player name to `{"surname": "...", "reason": "..."}`; review each name's ambiguity in context. Leave a name out to accept its full displayed name only. If a question needs clearer scope or cutoff wording, write the revised prompt and optional visible scope note to UTF-8 files and pass `--prompt-file`, `--scope-note-file` and `--wording-reason`; the report retains the original AI prompt and makes clear that the AI critique covered the original wording only. A reviewer can instead record `--decision dismissed` with a reason and no draft. Decisions retain the original research and release queue capacity. Preparing, resolving, seeding and verifying do not import any question; the passing report still needs to be shown for review before any separately authorised import.


The question can use a concise main prompt and a separate visible `scopeNote` for the competition or record date. A cutoff can be today when a current, complete source supports it; an old article’s publication date does not establish that its list is still complete today. The prototype does not yet automatically refresh every existing record daily, so do not label an older source as current without rechecking it. Historical bounded questions may retain their original cutoff.

A verified chronological first-N milestone is fixed once those players have reached it, so it need not show an as-of date. The extractor accepts a first-N title or a counted title with the final player's section explicitly identifying them as the Nth. Either is only a discovery signal: the source must establish the complete first N and resolve any ties, and the answers still need independent review. First by date is different from youngest or fastest: those rankings and claims that someone is the only player can change and need current evidence or a supported cutoff.

The research worker also searches for independent-source leads. It records short excerpts and which answers they mention; those leads do not establish source independence, the claim, or completeness, and never approve a question. Competition-winner drafts from the existing dataset can be checked season by season against separate published archives.

The same opt-in pass suggests content-based difficulty for up to four existing built-in questions. Results are checkpointed in `data/challenge-builtin-difficulty-assessments.json` and shown in `data/challenge-builtin-difficulty-review.md`, interleaving levels and categories. Each assessment is tied to a digest of the exact original question. These are suggestions for review: they do not change a question's tag or any published snapshot.

Once a person has reviewed enough tags, `tools.preview_builtin_difficulty` can test the reviewed built-in bank against an existing challenge database without writing to it. The separate `tools.activate_builtin_difficulty --apply` command requires explicit decisions and checks at least 30 days of new-question coverage before storing them. It appends decisions without altering any published snapshot. New days use the reviewed built-ins only when `CHALLENGE_REVIEWED_BUILTINS=1` is explicitly configured after a successful coverage check. In that mode, previously approved AI questions without a new difficulty-review marker are excluded; the maintenance forecast uses the same eligible bank as the game. Existing snapshots retain their original questions and scoring.

Player lists accept full names and only reviewed surnames that are unambiguous in context. The two list trials propose only curated surnames when each is unique within its answer pool; the reviewer must also consider ambiguity in context. Nicknames are not added as aliases. Any new list-discovery workflow must retain the full evidence and alias decisions for review.
