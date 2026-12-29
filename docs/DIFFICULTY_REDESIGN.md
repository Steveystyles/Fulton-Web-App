# Difficulty redesign prototype

Difficulty describes knowledge, not the number of valid answers. Keep a practical
1–20 answer limit for every level. Most questions ask players to name a list of answers in natural language; Expert may occasionally ask for the only answer to a
verified unique fact. Select a distinct topic for each level, with no
requirement that their answer pools shrink. Everyone can still play in any order.

The prototype asks a separate model pass to suggest a difficulty and explain why,
without telling it the existing tag. The prompt considers familiarity, age and
specificity, and explicitly says that the number of answers alone is not a
difficulty measure. An uncertain or mismatched assessment holds the draft for
human review. A model suggestion is subjective and does not prove the facts.
The separate football results check remains necessary.

The former broad single-answer discovery experiment and its review files are retained
for reference but are not run by maintenance. The worker can use a limited set of
source-checked unique Expert records, and prefers lists overall. Existing saved
snapshots are preserved. The experimental young World Cup scorer list parser
requires a ranked source with a 19-year-old boundary and drafts a bounded list for
the existing human review queue. Its AI stages checkpoint and resume after a
provider failure, and the separate source-verification command can rebuild the list
before approval. A second experimental list checks a Champions League final-scorer source
against a bounded, UEFA-cross-checked snapshot and uses the same checkpointed review pipeline.
Neither imports automatically. Source completeness, names, aliases and difficulty still need
review. An experimental search stage also scans additional dated articles for complete-looking player lists and
named article sections; a targeted publisher index supplements public-reference search,
but its separate research queue is not importable: each candidate still needs human verification.
A human can record fact, independent-source, difficulty and surname reviews to prepare a separate
draft for the normal review queue; this does not import it. The automated independent-source check
confirms player names in page text only, not the football claim or completeness.

The prototype also prepares up to four difficulty suggestions per pass for the
built-in bank, interleaving levels and categories and binding each suggestion to
the exact question digest. Suggestions never alter tags or published snapshots.
A person can record a difficulty decision with `tools.review_builtin_difficulty`;
`tools.preview_builtin_difficulty` checks the decisions against the current bank
and runs a read-only rotation forecast using an existing challenge database. It
rejects stale decisions, and includes existing snapshots when forecasting. These
tools do not apply changes. The built-in bank still needs a separate reviewed
application process before release. `tools.activate_builtin_difficulty --apply`
can append explicit human-reviewed decisions only after it verifies 30 days of
new-question coverage without relying on already-published future snapshots. It
preserves review history and published snapshots. New days use that reviewed bank
only when `CHALLENGE_REVIEWED_BUILTINS=1` is explicitly configured; until then,
the prototype continues to use the old built-in tags. Legacy approved AI drafts
without a new difficulty-review marker are excluded when the reviewed bank is
enabled. This switch must not be enabled until decisions have been reviewed and
coverage has passed.

The prototype can also draft Scottish Cup finalist lists from the RSSSF results
archive for seasons ending in 2011 or later. It checks that each season contains
both finalists and independently rebuilds the answer list before review. An
isolated live trial found all ten finalists from 2010–11 through 2024–25; its
Medium target and Hard difficulty suggestion disagreed, so it remains held.

The existing 1/2/3/4 points per answer and daily normalisation are unchanged in
the prototype. This respects the previously chosen scoring rule, but the user
should see its consequences when pool sizes vary: for pools of 2, 8, 15 and 4,
the raw maximum is 79. Two Easy answers earn 2 raw points (0.25/10), and two
Hard answers earn 6 (0.76/10); all 15 Hard answers earn 45 (5.70/10). Thus a
large Hard list can dominate the day's score. Equal fixed maxima per level would
avoid that domination but make each individual answer on a longer list worth less.

This is isolated work, not a release candidate yet. Existing AI drafts have no
independent difficulty assessment and are held. The built-in bank also needs its
historical, size-derived tags reviewed before the new selection policy can be
released. A reviewed reassessment workflow must preserve source verification,
review provenance, stable snapshots and question identities. The real model
assessment, user review flow, client presentation, bank forecast, production
tests and security gate still need end-to-end verification. Do not import or
deploy the prototype in its current state.
