# Proxy calibration set (gate G9P)

**Not student writing.** This set lets the project measure, on fixed papers
anyone can rerun, how often each kind of paper lands in each band. It is the
yardstick until gate G9 can run on real pilot papers. Its numbers are never
shown to teachers as a rate (NORTH_STAR rule 2).

## Why G9 says "0 papers from 0 students"

G9 is the gate behind the percentage the teacher page may one day quote
("in our tests, N% of papers students wrote themselves read this far").
Rule 2 says that rate must come from **real student writing**, each paper
confirmed by its teacher. Rule 7 says student writing never leaves the
deployment. So G9's corpus (`validation/student_bands/`) can only exist
inside the pilot, and the repo will never hold it. Nothing has been
assembled there yet, so every run reads "0 papers from 0 students,
uninformative". The 0 is the size of that corpus, not anyone's baseline.

On 2026-12-10 G9 was also changed to score students with **3** approved
past papers (it needed 5), because 3 is the pilot's own floor: the rate
must describe the readings teachers actually see.

## What is in this set

`manifest.json` copies no text. It names files already committed in the
repo, each with its sha256, and is rebuilt exactly by
`.venv/bin/python -m validation.proxy_bands.build_manifest`.

| Pool | Writers | Source | Licence |
|------|---------|--------|---------|
| modern_everyday | 65 | `validation/adversarial/corpus/riddell_juola/baselines/` (writing samples from the Riddell-Juola study participants) | CC0 1.0 (see that folder's PROVENANCE.md) |
| theology | 6 | `validation/corpus/seminary_06`-`11` (Moody, Torrey, Murray, Drummond, Spurgeon, Brooks, via Project Gutenberg) | public domain |
| AI papers | 20 essays | `validation/corpus/ai_001`-`020` (Claude-written theology essays) | written for this repo |

The synthetic seminary writers (`seminary_01`-`05`) are left out: their
"own papers" would not be a person's writing.

Each trial is one new paper scored against one writer's **3 past papers**:

- **own**: another paper by the same writer (up to 3 per writer)
- **other**: a paper by a different writer from the same pool (3 per writer;
  in the theology pool that is the "another student's paper read like their
  own" case: same subject, different person)
- **ai**: an AI theology essay scored against a theology writer (5 each)

482 trials: 209 own, 213 other, 60 AI (10 per theology writer). Writers are tagged `derivation` or
`holdout` (modern writers by a hash of their id; theology hold-out is
seminary_07 and 10; AI hold-out essays are ai_011-020), the same split the
habit-weights work uses. **Anything fitted on this set (habit
weights, cut points) must be fitted on `derivation` writers only**, so
`holdout` stays a fair test.

## How it is scored

`python -m validation.calibration_gate --only G9P --write-proxy-band-rates`
scores each trial in a fresh student on the pilot's own scoring path (the
same as G9: deviation bands, typicality off, no peer model) and writes
`validation/proxy_band_rates.json` with the verdict, the band tables and
every trial's band and distance.

## The bar (fixed before the first run)

- **Honest leg:** no more than 5% of a writer's own papers at
  "worth a conversation" or above (G9's bar).
- **Catch leg:** at least 50% of other writers' papers at "worth a
  conversation" or above.

Each must be clear of its bar on a 95% interval. AI papers are reported but
have no bar: the product makes no AI claim.

## Limits

- Not student writing, and not one class: published preachers and adult
  study participants. A pass here does not license quoting a rate.
- Theology "papers" are excerpts of one book per preacher, so own-paper
  pairs share a book; real student assignments differ more.
- The theology writers are in `validation/corpus/`, which earlier work used
  to set the product's cut points, so the theology rows are not untouched.
  The 65 modern writers were used to check habit counting, not cut points.
- The AI papers come from one model (Claude) and were not asked to imitate
  anyone.
- Past papers are short (about 400-600 words each).

## First result (2026-12-10): FAIL

Hold-out writers (30 modern, 2 theology), each new paper scored against 3
past papers on the pilot's settings. "Worth a conversation" means
schedule_conversation or escalate.

| Paper | n | Reads like their own | Mostly like their own | Worth a conversation or more |
|-------|---|------|------|------|
| The writer's own new paper | 94 | 5% | 79% | **16%** (95% range 10-25%) |
| Another writer's paper | 96 | 1% | 51% | **48%** (95% range 38-58%) |
| AI theology essay | 20 | 0% | 0% | 100% |

- **Honest leg fails:** about one honest paper in six reaches "worth a
  conversation", against a 5% bar.
- **Catch leg undecided:** about half of other writers' papers reach it.
- Another writer's paper almost never got "Reads like their own" here (1 of
  96), but half the time it got "Mostly like their own", the band a teacher
  is likely to read the same way. Own and other papers overlap: a randomly
  chosen other-writer paper reads further away than a randomly chosen own
  paper 73% of the time (50% would be no separation).
- The derivation writers give the same picture (own 17%, other 53%).
- AI essays all landed high, but they differ from the preachers in era and
  topic as well as in who wrote them, so this says nothing about catching
  AI in a student's paper.
- These papers are short (about 400-600 words). The pilot case that
  prompted this (a 9,321-word paper against shorter past papers) is not
  represented; length is its own open problem.

## With the 2026-12-10 fixes switched on

After PRs 403-406 merged, the same hold-out trials were scored three ways
(`validation/proxy_band_rates.json` is the default run;
`runs/2026-12-10-*.json` hold the others). Every switch is still off in
the product; these runs set them only for the measurement.

| Settings | Own papers at "worth a conversation"+ (bar 5%) | Other writers at "worth a conversation"+ (bar 50%) | Own papers read "consistent" | Other writers read "consistent" | Separation (0.5 = none) |
|---|---|---|---|---|---|
| Default | 16.0% (15/94, 95% range 10-25%) | 47.9% (46/96) | 5 of 94 | 1 of 96 | 0.73 |
| `HABIT_WEIGHTS=on`, `BASELINE_INTERVALS=on` | 13.8% (13/94, 8-22%) | 50.0% (48/96) | 9 of 94 | 1 of 96 | 0.75 |
| `QUOTE_STRIP_ENABLED=1`, `BASELINE_INTERVALS=on` | 18.1% (17/94, 12-27%) | 44.8% (43/96) | 4 of 94 | 1 of 96 | 0.72 |

All three FAIL the honest leg. The three-way reading (PR 404, always on)
called a paper "different" exactly when its band was "worth a conversation"
or above, in every run, so it moves no paper out of that count.
`BASELINE_INTERVALS` changes only the displayed habit counts, not the band
or the reading. Habit weights and quote removal cannot run together yet:
habit weights abstain under any measurement other than `v1`, and quote
removal is the `quote` measurement. `LENGTH_MATCHED_SUBMISSION` stayed off
(negative result).
