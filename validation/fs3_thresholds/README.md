# Action cut points for the FEATURE_SET=3 measurement (2026-12-08)

**Question.** Under measurement version `fs3` (FEATURE_SET=3, off by default,
used for a score only when every past paper carries it, ADR-014), papers by
the same writer read a higher `deviation_score` than under `v1`: about
0.56-0.62 against 0.51-0.54 in a local backfill check. The product's cut
points (`ACTION_THRESHOLDS`: monitor 0.40, worth a conversation 0.60, very
differently 0.75) were set on `v1` scores. Which cut points give an `fs3`
score the false-alarm level the product already has under `v1`, and do they
hold on writers they were not chosen on?

This study does not choose a new false-alarm level. It carries the level `v1`
gives with `ACTION_THRESHOLDS` over to `fs3`, on the same trials.

## Writing

`validation/scholarly/` texts are not restored in this checkout (the cache
`validation/scholarly/cache/humanities/texts` does not exist), so this study
uses `validation/corpus/`, split by author as
`validation/habit_accuracy/sample.py` splits it:

* **calibration**: the `dev` authors (`burke`, `douglass`, `paine`,
  `fed_hamilton`, `fed_jay`, `seminary_01`, `02`, `04`, `05`, `06`, `08`,
  `09`, `11`). The `fs3` bounds (`original/data/norm_bounds_fs3.json`) were
  also calibrated on these authors.
* **hold-out**: the `holdout` authors (`HOLDOUT_AUTHORS`: `lincoln`,
  `fed_madison`, `seminary_03`, `seminary_07`, `seminary_10`).

Published 18th and 19th century prose and synthetic seminary papers. **Not
student writing.** `validation/adversarial/corpus/riddell_juola` is reserved
for a habit check and is not read.

## Design (fixed before the first run)

* **Trials.** One author is one pseudo-student. The author's files, in name
  order, are joined; the first 4 x B words are 4 past papers of B words, the
  rest is cut into new papers of L words (at most 10 per author, evenly
  spaced), no word on both sides. Other-writer probes: the first 5 new papers
  of every other author **in the same partition**, scored against this
  author's past papers. An author without 4 x B + 2 x L words is skipped for
  that cell (counted in the report, never partially used).
* **Cells** (past B words, new L words): same length (300, 300) and
  (600, 600); mismatched length (1200, 300).
* **Arms.** Every trial is scored twice through `quantum.scoring.score()`,
  on the same text:
  * `v1`: features measured under `v1`, `ScoringConfig()` defaults
    (`OPPORTUNITY_MASK` off, as in production).
  * `fs3`: features measured under `fs3`, past papers carrying `fs3`
    `extra_vectors` with their stored unmeasured habits and today's rules
    stamp, served through `original/measurement.py`'s `plan_for` view (past
    papers' unmeasured habits left out of mean and spread), and
    `opportunity_mask="on"` with the new paper's `unmeasured_mask`: what
    `students_scoring.py` does for an `fs3` measurement.
  * `NULL_MODEL` none, typicality off, `LENGTH_MATCHED_BASELINE` off: the
    pilot's deviation-only action path. sentence-transformers is blocked, as
    in the pilot's lockfile.
* **Band.** The action is read from `deviation_score` against a set of cut
  points (`lo <= d < hi`, as `scoring._recommend` does). "Flagged" means worth
  a conversation or higher.

### Cut points, chosen on calibration

Pool the calibration trials of the two **same-length** cells. For each level
L (monitor, worth a conversation, very differently) with product cut point
c_L:

1. `r_L` = share of honest trials whose `v1` score is at or above c_L. If at
   least 10 honest trials are (MIN_EVENTS), the `fs3` cut point t_L is the
   smallest value on a 0.001 grid whose share of honest `fs3` scores at or
   above it is at most `r_L`.
2. Otherwise (too few honest events to pin a rate), match the other-writer
   share instead: `q_L` = share of other-writer trials with `v1` at or above
   c_L; t_L is the smallest grid value whose other-writer `fs3` share at or
   above it is at most `q_L`, provided at least 10 other-writer `v1` trials
   reach c_L.
3. If neither has 10 events, t_L = c_L plus the shift chosen one level below
   (t_lower minus c_lower).

The three must come out strictly increasing and below 1.0; otherwise the
derivation FAILS and nothing is tested. The mismatched cell is not used to
choose anything.

### Hold-out criteria (fixed before the first run)

Hold-out trials are scored once. Rates are read from `deviation_score`; every
rate is reported with its 95% Wilson interval, fs3 against v1, at each level,
for honest and other-writer trials, per cell and pooled.

* **E, enough evidence.** At least 5 authors, 80 honest and 200
  other-writer same-length trials, and action agreement of at least 99% (the
  code's own `recommendation.action` equals the band read from
  `deviation_score`: product cut points for `v1`, the new cut points for
  `fs3`, which checks the wiring). Otherwise the verdict is UNINFORMATIVE.
* **H1, honest flagged** (same-length, worth a conversation or higher): the
  Wilson upper bound of the `fs3` rate with the new cut points is at most the
  `v1` rate with the product cut points plus 0.10.
* **H2, honest "very differently"** (same-length): the same with margin 0.05.
* **C, other writers caught** (same-length, worth a conversation or higher):
  the `fs3` rate with the new cut points is at least the `v1` rate with the
  product cut points minus 0.05 (point estimates).
* **D, mismatched cell** (1200/300, honest, worth a conversation or higher):
  the `fs3` rate with the new cut points is at most the `v1` rate with the
  product cut points plus 0.05 (point estimates). Lengths this far apart are
  `LENGTH_MATCHED_BASELINE`'s problem; D only asks that the new cut points do
  not make it worse.

H1 and H2 each pass when the bound holds. When it does not: the criterion
FAILS if the `fs3` point rate itself is above the `v1` rate plus the margin;
otherwise it is UNREACHABLE when an `fs3` rate exactly equal to the `v1` rate
would also miss the bound at this n (the evidence cannot settle it), and FAILS
if not.

**Verdict.** FAIL if H1, H2, C or D fails. Otherwise UNINFORMATIVE if E fails
or H1 or H2 is unreachable. Otherwise PASS. Monitor rates and per-author rates
are reported, not judged.

A PASS supports reading `fs3` scores against these cut points while `fs3`
stays off by default; it is not evidence about students. Margins are loose
because the hold-out is 5 authors.

## Wiring and precedence

`original/quantum/fs3_thresholds.py:FS3_ACTION_THRESHOLDS` holds the cut
points. `students_scoring.py` passes the measurement the score actually used
(`plan.used`) as `ScoringConfig.measurement`; `score()` reads the action
against the `fs3` cut points whenever that is an `fs3` id. Precedence, in
`action_thresholds_for()`:

1. `fs3` measurement **and** an applied length match: the higher of the two
   cut points at each level. Neither set was derived for the combination, and
   both raise the bar over `ACTION_THRESHOLDS`, so the higher one keeps false
   alarms at or below what either study measured. Not measured.
2. `fs3` only: `FS3_ACTION_THRESHOLDS`, ahead of an admin-tuned set (tuned
   sets are made on `v1` scores).
3. Length match only: `LENGTH_MATCHED_ACTION_THRESHOLDS`, unchanged.
4. Otherwise the admin-tuned set or `ACTION_THRESHOLDS`, unchanged: `v1` and
   `fs2` are byte-identical.

## Rerun

```bash
.venv/bin/python -m validation.fs3_thresholds.run derive --jobs 3
.venv/bin/python -m validation.fs3_thresholds.run holdout --jobs 3   # once
```

The hold-out refuses a second run once its report exists, and every opening
is logged in `OPENINGS.tsv`.

## Results

(filled in after the runs, below this line; nothing above was changed after
the first run)

**Cut points** (`derived_cut_points.json`, calibration, 12 authors in the
same-length cells, 178 honest and 932 other-writer trials; `seminary_01` is
too short for any cell): monitor **0.479**, worth a conversation **0.672**,
very differently **0.820**. Monitor and worth a conversation matched `v1`'s
honest rates (94.4% and 14.6%); `v1` flagged no honest paper at very
differently, so that level matched `v1`'s other-writer rate (2.5%, rule 2).
On calibration, `fs3` with the product cut points flagged 47.8% of honest
papers at worth a conversation or higher, against 14.6% for `v1`.

**Hold-out: UNINFORMATIVE** (`report_2026-12-08.json`, run once,
`OPENINGS.tsv`). Criterion E failed: 148 other-writer same-length trials
against the 200 required. With 5 hold-out authors each new paper has only 4
other writers to be probed by, so 200 was not reachable by this design; that
is a fault of the pre-registration, recorded as it is, not re-run. H1, H2, C
and D all passed. Action agreement was 100% (the wiring reads `fs3` against
the new cut points).

Same-length cells (82 honest, 148 other-writer trials, 5 authors; 95% Wilson
intervals):

| | v1, product cut points | fs3, product cut points | fs3, new cut points |
|---|---|---|---|
| Honest at monitor or higher | 87.8% (79.0-93.2) | 98.8% (93.4-99.8) | 81.7% (72.0-88.6) |
| Honest at worth a conversation or higher | 6.1% (2.6-13.5) | 25.6% (17.4-36.0) | **2.4%** (0.7-8.5) |
| Honest at very differently | 0.0% (0.0-4.5) | 0.0% (0.0-4.5) | 0.0% (0.0-4.5) |
| Other writers at monitor or higher | 98.6% (95.2-99.6) | 100% (97.5-100) | 98.6% (95.2-99.6) |
| Other writers at worth a conversation or higher | 61.5% (53.5-68.9) | 85.8% (79.3-90.5) | **62.8%** (54.8-70.2) |
| Other writers at very differently | 1.4% (0.4-4.8) | 21.6% (15.8-28.9) | 0.7% (0.1-3.7) |

AUC 0.885 (`v1`) and 0.893 (`fs3`). Mean honest deviation 0.483 (`v1`)
against 0.549 (`fs3`).

Mismatched cell, 1200/300 (40 honest, 60 other-writer trials, 4 authors):
honest at worth a conversation or higher 85.0% (`v1`, product) against 67.5%
(`fs3`, new cut points; 92.5% with the product's); other writers 98.3%
against 96.7%. AUC 0.893 and 0.885.

**How to read it.**

* Read against the product's cut points, `fs3` would quadruple honest false
  alarms (6.1% to 25.6% on the hold-out). With the new cut points it flags
  about as many honest papers as `v1` does today (2.4% against 6.1%, both
  within each other's intervals) and catches about as many other writers
  (62.8% against 61.5%). That is all these cut points claim: they keep the
  product's present behaviour under the new measurement. They do not add
  detection.
* The verdict is UNINFORMATIVE, not a pass, and must not be quoted as one. The
  hold-out is 5 authors, 2 of whom (`seminary_03`, 2 honest trials) barely
  enter it; intervals are wide.
* The monitor cut point matches a `v1` rate of 94% honest papers at monitor or
  higher: the product's monitor band already catches nearly every honest
  paper on this corpus, and these cut points keep that, they do not fix it.
* The very-differently cut point rests on 23 other-writer events, not honest
  ones.

**Caveats a quote must carry.**

* Not student writing: 18th and 19th century published prose (Burke,
  Douglass, Paine, Federalist authors, Lincoln) and synthetic seminary papers.
  Past and new papers are consecutive slices of one body of text per author,
  not separate assignments.
* `validation/corpus/` has been used throughout this repository, and the
  hold-out authors were read once before, for the 2026-12-07 habit accuracy
  report (`validation/habit_accuracy/`), which did not involve cut points. The
  `fs3` bounds were calibrated on the calibration authors.
* Tested: 4 past papers, `NULL_MODEL` none, typicality off,
  `LENGTH_MATCHED_BASELINE` off, `fs3` only (not `fs3+matter`, `fs3+para`).
  The fs3-plus-length-match precedence (the higher cut point at each level) is
  reasoned, not measured. `/score/blend` windows and the admin playground do
  not pass the measurement and read `ACTION_THRESHOLDS`; the preliminary chip's
  band words (`evidence.BAND_WORDS`), the narrative and the report verdict keep
  their own fixed bands, as with the length-match cut points.

## Re-run 2026-12-10, after the habit-audit counting fixes

The habit audit of 2026-12-10 changed what several fs3 habits count (dashes,
commands, every linking use, subordinate clauses per 100 words, 250-word
pieces for new words and repeat spacing, sentence-length variation set
aside, and others) and re-ran the fs3 bounds
(`original/data/norm_bounds_fs3.json`). The cut points above were chosen on
the old measurement, so the study was run again as a second study,
`fs3-thresholds-2026-12-10`, with the design and criteria above unchanged
(only `STUDY_ID` and the report name differ, so `criteria_hash` differs).

**The hold-out was opened a second time** (`OPENINGS.tsv`, second line). Its
5 authors were read once already, for the 2026-12-08 study, and its results
were seen before this run. Treat the hold-out below as a re-check on authors
used before, not as an untouched test.

**Cut points** (`derived_cut_points.json`, calibration, same 12 authors, 178
honest and 932 other-writer same-length trials): monitor **0.488** (was
0.479), worth a conversation **0.681** (was 0.672), very differently
**0.835** (was 0.820). Same rules: the first two match `v1`'s honest rates
(94.4%, 14.6%; fs3 gives 94.4% and 13.5% at the new points), the third
`v1`'s other-writer rate (2.5%; fs3 2.2%). With the product's cut points,
fs3 flagged 50.0% of calibration honest papers at worth a conversation or
higher (47.8% before the fixes).

**Hold-out: UNINFORMATIVE** (`report_2026-12-10.json`). Criterion E failed as
before (148 other-writer same-length trials against 200 required, which this
design cannot reach with 5 authors). H1, H2, C and D passed. Action
agreement 100%.

| Same-length, 82 honest / 148 other-writer | v1, product | fs3, product | fs3, new |
|---|---|---|---|
| Honest at monitor or higher | 87.8% | 98.8% | 79.3% |
| Honest at worth a conversation or higher | 6.1% (2.6-13.5) | 35.4% | **2.4%** (0.7-8.5) |
| Honest at very differently | 0.0% | 0.0% | 0.0% |
| Other writers at worth a conversation or higher | 61.5% (53.4-68.9) | 87.8% | **63.5%** (55.5-70.8) |
| Other writers at very differently | 1.4% | 27.0% | 0.0% |

AUC 0.885 (`v1`) and 0.896 (`fs3`; 0.893 before the fixes). Mean honest
deviation 0.483 (`v1`) against 0.561 (`fs3`; 0.549 before). Mismatched cell
(1200/300): honest at worth a conversation or higher 85.0% (`v1`, product)
against 65.0% (`fs3`, new); other writers 98.3% against 98.3%.

All caveats above apply unchanged. The cut points moved by 0.009 to 0.015;
they still only carry the product's present behaviour over to fs3.

## Re-run 2026-12-10, family weighting

Later the same day fs3 began counting the sentence-length family once in the
score (`original/quantum/families_fs3.py`): `mean_sentence_length` and
`clause_depth_mean`, the two fs3 habits whose within-writer correlation with
mean sentence length is at least 0.5 (r = 1.0 and +0.66 over 432 documents by
43 writers), each take `1/sqrt(2)` of their weight when both are compared,
and every compared weight is rescaled so the sum of squared weights is
unchanged. That changes fs3 scores, so the study was run a third time,
`fs3-thresholds-2026-12-10-families`, design and criteria unchanged (only
`STUDY_ID` and the report name differ).

**The hold-out was opened a third time** (`OPENINGS.tsv`, third line), and
the results of both earlier openings were seen before this run. It is a
re-check on authors used twice before, not a test.

**Cut points** (`derived_cut_points.json`, calibration, same 12 authors, 178
honest and 932 other-writer same-length trials): monitor **0.484** (was
0.488), worth a conversation **0.682** (was 0.681), very differently
**0.835** (unchanged). Same rules as before; fs3 at the new points flags
94.4% and 14.6% of honest papers (matching `v1`) and catches 2.5% of other
writers at very differently. Calibration AUC 0.837 (0.841 before this change),
mean honest deviation 0.601 (0.602).

**Hold-out: UNINFORMATIVE** (`report_2026-12-10-families.json`), criterion E
failed as before (148 other-writer same-length trials against 200). H1, H2,
C and D passed. Action agreement 100%.

| Same-length, 82 honest / 148 other-writer | v1, product | fs3, new (before family weighting) | fs3, new (now) |
|---|---|---|---|
| Honest at monitor or higher | 87.8% | 79.3% | 84.1% |
| Honest at worth a conversation or higher | 6.1% (2.6-13.5) | 2.4% (0.7-8.5) | **2.4%** (0.7-8.5) |
| Honest at very differently | 0.0% | 0.0% | 0.0% |
| Other writers at worth a conversation or higher | 61.5% (53.4-68.9) | 63.5% (55.5-70.8) | **62.2%** (54.1-69.6) |
| Other writers at very differently | 1.4% | 0.0% | 0.0% |

AUC 0.885 (`v1`) and 0.899 (`fs3`; 0.896 before this change). Mismatched
cell (1200/300): honest at worth a conversation or higher 85.0% (`v1`,
product) against 65.0% (`fs3`, new), other writers 98.3% against 98.3%, as
before.

The change is small on this corpus: these trials are consecutive slices of
one text per author, so sentence length rarely moves far between a writer's
own papers. It targets the case the habit audit found, a short-sentence paper
against long-sentence past papers, where one signal entered the score through
several habits. All caveats above apply unchanged.

## Re-derived 2026-12-10, new bounds (calibration only, hold-out not run)

After the family weighting, #398's owner decision changed what
`source_integration_style` counts under fs3 (the share of sentences that quote
or name a source), and a score-integrity review found that the fs3 bounds gave
`appeal_to_authority_density` hi = 0.0034: 588 of 619 dev papers read 0, so
P95 landed below the smallest non-zero value and any paper with one appeal
read 1.0. `scripts/calibrate_fs3_bounds.py` gained a rule for such
zero-heavy habits (ZERO_HEAVY: the upper percentile is taken over the
non-zero papers) and was re-run. Bounds that changed: `appeal_to_authority_density`
(0, 0.0034) to (0, 0.5746); `source_integration_style` and
`comma_splice_rate` get fs3 bounds for the first time, (0, 0.1074) and
(0, 0.2333), both (0, 1) before. Every other bound is unchanged.

That changes fs3 scores, so the cut points were derived again, as a fourth
study `fs3-thresholds-2026-12-10-bounds`, design and rules unchanged.
**Only the `derive` phase was run (calibration authors).** The hold-out had
been opened three times already (`OPENINGS.tsv`), and it was **not opened a
fourth time**: there is no hold-out result for these cut points, and none of
the hold-out numbers above describe them.

**Cut points** (`derived_cut_points.json`, calibration, same 12 authors, 178
honest and 932 other-writer same-length trials): monitor **0.484**
(unchanged), worth a conversation **0.680** (was 0.682), very differently
**0.835** (unchanged). At the new points fs3 flags 94.4% and 13.5% of honest
papers (`v1`: 94.4% and 14.6%), catches 64.2% of other writers at worth a
conversation or higher (63.9% in the previous derivation), and 2.5% at very
differently, matching `v1`'s other-writer rate there. With the product's cut points fs3 flags 50.0% of
honest papers at worth a conversation or higher. Calibration AUC 0.836 (0.837
before), mean honest deviation 0.600 (0.601). Mismatched cell (1200/300):
honest at worth a conversation or higher 56.8% (fs3, new) against 77.8%
(`v1`, product), other writers 92.8% against 95.8%.

The move is one grid step at one level on this corpus, which has almost no
citations or appeals to authority; the bounds change matters for papers that
do have them. All caveats above apply unchanged, and the last hold-out
verdict (UNINFORMATIVE) belongs to the third study's cut points, not these.


## Re-derived 2026-12-23, counting rules 3 to 5 (calibration only, hold-out not run)

The list-style fix (rules 3), the dialogue and quotation fixes (rules 4) and the
answer-key repairs (rules 5, `validation/answer_key/`) changed what many habits
count, so the fs3 bounds were rebuilt (`scripts/calibrate_fs3_bounds.py`, 619 dev
papers) and the cut points derived a fifth time,
`fs3-thresholds-2026-12-23-rules5`, design and rules unchanged. **Only the
`derive` phase was run**: the hold-out has been opened three times already, so no
hold-out number above describes these cut points.

**Cut points** (same 12 calibration authors, 178 honest and 932 other-writer
same-length trials): monitor **0.470** (was 0.484), worth a conversation **0.678**
(was 0.680), very differently **0.832** (was 0.835). At these points fs3 flags
94.4% and 14.6% of honest papers, the same as `v1` by design, and 64.6% of other
writers at worth a conversation or higher against `v1`'s 60.7%. Same-length AUC
0.838 (`v1` 0.823). Mismatched cell (1200/300): honest 58.0% against 77.8% (`v1`),
other writers 93.6% against 95.8%.

The calibration authors are published and synthetic seminary writers, not
students, and the cut points were chosen on the same trials these rates come from.


## Re-derived 2026-12-23, six habits dropped (calibration only, hold-out not run)

Six more habits stopped being compared under fs3
(`docs/research/2026-12-23-habits-no-longer-compared.md`), and counting rules 6
stopped people named Grace or Christian from counting as theology words. The
bounds were rebuilt: no value changed, and the three dropped habits that had
bounds no longer do. The cut points were derived a sixth time,
`fs3-thresholds-2026-12-23-rules6`, design and rules unchanged. **Only the
`derive` phase was run**; the hold-out was not opened again.

**Cut points** (same 12 calibration authors, 178 honest and 932 other-writer
same-length trials): monitor **0.467** (was 0.470), worth a conversation **0.679**
(was 0.678), very differently **0.834** (was 0.832). fs3 flags 94.4% and 14.6% of
honest papers, the same as `v1` by design, and 63.5% of other writers at worth a
conversation or higher (64.6% before the drop, `v1` 60.7%). Same-length AUC 0.830
(0.838 before, `v1` 0.823). Mismatched cell (1200/300): honest 56.8%, other
writers 92.8%.

So on these trials dropping the habits cost a little separation. On the
habit-weights study's writers it went the other way (same-source AUC 0.862 to
0.867). Neither change was tested for significance; read them as no clear effect.
The habits were dropped because their explanations are not reliable, not to catch
more. All caveats above apply.


## Re-derived 2026-12-24, counting rules 7 (calibration only, hold-out not run)

Counting rules 7 fixed a few places that three more hand-marked papers found
(`validation/habit_answer_key/README.md`). One bound moved (0.714 to 0.722).
The seventh derivation, `fs3-thresholds-2026-12-24-rules7`, design and rules
unchanged, gave the same three cut points: **0.467 / 0.679 / 0.834**. Same-length
AUC 0.830 as before. Only `derive` was run; the hold-out was not opened again.
All caveats above apply.


## Re-derived 2026-12-24, counting rules 8 (calibration only, hold-out not run)

Counting rules 8 repaired many of the whole-paper habits and the citation
habits, and four more habits stopped being compared
(`docs/research/2026-12-24-every-habit-checked.md`). The bounds were rebuilt.
The cut points were derived an eighth time, `fs3-thresholds-2026-12-24-rules8`,
design and rules unchanged. Only `derive` was run; the hold-out was not opened.

**Cut points** (same 12 calibration authors, 178 honest and 932 other-writer
same-length trials): monitor **0.467** (unchanged), worth a conversation
**0.694** (was 0.679), very differently **0.850** (was 0.834). fs3 flags 94.4%
and 14.6% of honest papers, the same as `v1` by design, and 62.7% of other
writers at worth a conversation or higher (63.5% before, `v1` 60.7%).
Same-length AUC 0.828 (0.830 before, `v1` 0.823).

So the repairs make the explanations true; on these trials they do not help tell
writers apart. All caveats above apply.


## Re-derived 2026-12-24, counting rules 9 (calibration only, hold-out not run)

Counting rules 9 repaired "quotes and cites sources"
(`docs/research/2026-12-24-quotes-and-cites-sources.md`), and its bounds are now set
from marked school papers. The cut points were derived a ninth time,
`fs3-thresholds-2026-12-24-rules9`, design and rules unchanged: **0.467 / 0.694 /
0.849** (the last was 0.850). fs3 flags 94.4% and 14.6% of honest papers, the same as
`v1` by design, and 62.7% of other writers at worth a conversation or higher.
Same-length AUC 0.828, as before. Only `derive` was run; the hold-out was not opened.
All caveats above apply.

## Re-derived 2026-12-25, counting rules 10 (calibration only, hold-out not run)

Counting rules 10 fixed seven counting slips
(`docs/research/2026-12-25-seven-counting-slips.md`), and the bounds were rebuilt. The cut
points were derived a tenth time, `fs3-thresholds-2026-12-25-rules10`, design and rules
unchanged: **0.474 / 0.692 / 0.848**. fs3 flags the same share of honest papers as `v1` by
design, and 63.5% of other writers at worth a conversation or higher (62.7% before).
Same-length AUC 0.824 (0.828 before), so the fixes make the counts right without a measurable
change in telling writers apart. Only `derive` was run; the hold-out was not opened. All
caveats above apply.

## Re-derived 2026-12-25, counting rules 11 (calibration only, hold-out not run)

Counting rules 11 read words, links, sources and quotation marks as school students type them
(`docs/research/2026-12-25-student-essays.md`), and the bounds were rebuilt
(zero-heavy share 0.20 instead of 0.10, which touches outside sources and comma splices only). The cut points
were derived an eleventh time, `fs3-thresholds-2026-12-25-rules11`, design and rules
unchanged: **0.480 / 0.695 / 0.846**. fs3 flags the same share of honest papers as `v1` by
design, and 62.5% of other writers at worth a conversation or higher. Same-length AUC 0.826
(`v1` 0.823). A second round of the same repairs moved two bounds (outside sources, comma
splices); derived again on them, the cut points and these rates came out the same. Only
`derive` was run; the hold-out was not opened. All caveats above apply.
