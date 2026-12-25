# Sentences that quote or cite a source

A check for one habit, "quotes and cites sources" (`source_integration_style`,
`FEATURE_SET=3`). Readers marked every such sentence before the counter ran.

- `DEFINITION.md`: what the readers were told.
- `dev_1.json`, `dev_2.json`: the citing papers of `../habit_answer_key` (47), one reader each.
- `testA` to `testD`: 42 papers written for this check by writers who did not see
  the rules. `test?_r1.json` and `test?_r2.json` are two independent readers;
  `test?.json` keeps the sentences both marked. They disagreed on 4 of about 175.
- `real_places.md`: 119 marks in 150 essays by adult study writers, with two
  readers' verdicts in `real_r1.json` and `real_r2.json`.
- `run.py`: the comparison.

Writers and readers were Claude agents. The papers are made up, except `real_places.md`.

Every set has been used for repairs. A fresh score needs new papers. The first
looks are in `docs/research/2026-12-24-quotes-and-cites-sources.md`.

One point was settled after the readers marked the papers: a character's words from
a book, quoted with no page, cite no one (the older hand key says so).
Two development sentences marked "yes" are therefore missed on purpose.
