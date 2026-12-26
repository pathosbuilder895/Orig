# Habit weights: which habits tell writers apart

## In plain words

Original compares a new paper with a student's past papers on about 90
writing habits. Until now every habit in a group counted the same. Some
habits are good evidence of who wrote a paper: they differ a lot from one
writer to the next and stay steady across one writer's papers (how long the
paragraphs are, how long the words are, how often commas appear). Others are
weak evidence: one writer's papers already vary on them about as much as
different writers do (how often citations sit at the start of a sentence,
how often a sentence mirrors itself).

This study measured that for every habit, on 66 writers and 617 papers, and
turned it into a weight. Strong habits count up to twice as much, weak ones
as little as a quarter. The overall size of the score is kept the same: the
weights move importance between habits, they do not make every paper look
more or less suspicious.

It also keeps three reference groups, so a teacher can see where a paper
sits on the best habits: nearer this student's own papers, nearer the usual
values of writers in general, nearer theology writers, or nearer
AI-written papers. That reading is shown to staff only and never changes a
score.

All of it is behind `HABIT_WEIGHTS` (default `off`). None of the text is
student writing.

## Results (`report_v1.json`)

Writers were split in two halves by a hash of their name. Weights were
fitted on one half and tested on the other, then the halves swapped, so
every number below comes from writers the weights never saw. Each test
writer: 3 past papers, up to 3 of their other papers (honest), 3 papers by
other writers from the same source (the classroom case), 3 by writers of a
different source, up to 3 AI papers from the AI papers not used in fitting.

| | today's weights | habit weights |
|---|---|---|
| Other writer, same source: AUC | 0.874 | 0.887 (gain +0.001 to +0.027, 95%, writer bootstrap) |
| AI paper: AUC | 0.935 | 0.945 (+0.002 to +0.020) |
| Honest papers at "have a conversation" or higher | 6.6% | 4.4% |
| Honest papers at "monitor" or higher | 84.6% | 75.3% |
| Other writers (same source) caught at "have a conversation" or higher | 50.5% | 54.7% |

Theology writers alone (8 writers, 20 honest trials) showed no measurable
gain: too few writers, and 4 of the 8 are synthetic.

The reading (staff-only): on the 20 best habits, honest papers sat nearest
the student on 50% of them, papers by another writer of the same source on
34%, papers from another source on 22%, AI papers on 28%. "Not nearest the
student" separates honest papers from another writer of the same source
with AUC 0.78, from another source with 0.93, and from AI papers with 0.85.
"Nearest AI" alone is weaker (AUC 0.74 against AI papers). It is a reading
to show a teacher, not a verdict.

## What did not work

* **Weighting each student by how far they sit from their genre's norm**
  (arm `genre`): every measure got worse (same-source AUC 0.874 → 0.855,
  honest papers at "have a conversation" or higher 6.6% → 13.7%). Not wired.
* **Pooling all sources together** to measure how much writers differ
  (arm `fisher`) gave a similar gain but rewards habits that differ between
  whole sources of writing (19th-century authors vs crowd-sourced essays),
  not between writers in one class. The shipped weights measure the
  difference inside each source and pool it (arm `fisher_cohort`).

## What the brief guessed, and what the data says

The brief guessed that passive voice, modal verbs, function words,
vocabulary range and word length are "genre-driven" and should count less.
Inside one source of writers, passive voice (1.03) and modal verbs (1.00)
land at the median weight, and function words (1.29), vocabulary range
(1.07) and word length (1.50) at or above it: writers of the same kind of
writing do differ on them. That is measured on published and crowd-sourced
prose, not on a class of theology students; with a real class of students
the answer could differ, and the build script can be re-run on it.

## Caveats

* Not student writing. Writers: 35 crowd-sourced modern writers
  (riddell_juola), 23 published writers, 8 theology writers (4 synthetic,
  4 public-domain preachers). The AI group is 47 papers from one generator
  (Claude), and AI test papers share sources with the AI fit papers.
* There are two references: `habit_reference_v1.json` for the default
  measurement and `habit_reference_fs3_v1.json` for `FEATURE_SET=3` (see
  "fs3 results" below). A measurement id reads its feature set's reference;
  `FEATURE_SET=2` ids have none and the flag abstains there.
* Writer lists are fixed in `pools.py` and were sent to the calibration-set
  study, which keeps its hold-out to writers never read here.

## fs3 study (pre-registered 2026-12-17, before the first run)

Question: does the same weighting help under the newer measurement
(`FEATURE_SET=3`, ids `fs3`, `fs3+matter+para`, `fs3+...+quote`)?

Set-up, fixed before the first run:

* Same writers (`pools.py`), same two-fold writer split, same trials per
  test writer as the v1 study (3 past papers; up to 3 honest, 3 same-source
  other-writer, 3 other-source, 3 AI papers).
* Every document measured under `fs3` (`extract.py --measurement fs3`), with
  each paper's list of habits it gave nothing to measure. The fit leaves
  those placeholders out (`fit_reference(..., unmeasured=...)`), as the
  score route leaves them out of a student's past papers.
* Scores go through the real flag path exactly as the score route runs an
  fs3 measurement: past papers' unmeasured habits left out, the new paper's
  left out (opportunity mask), sentence-length family counted once, then
  `HABIT_WEIGHTS` off or on with the fold's reference. Actions are read
  against `FS3_ACTION_THRESHOLDS`.
* Writer-bootstrap (1,000 resamples of test writers, seed 20261217) 95%
  intervals for every on-minus-off difference.

Criteria (`study_fs3.verdict`):

* C1 (gain): same-source other-writer AUC, on minus off, interval lower
  bound above 0.
* C2 (no AI loss): AI AUC, on minus off, interval lower bound above -0.01.
* C3 (no more false alarms): honest papers at schedule_conversation or
  higher, on at most 1 point above off (point estimate).
* Verdict: **PASS** if C1, C2 and C3 hold. **HARM** if the C1 interval is
  wholly below 0, or C2 or C3 fails. **NO_HARM_NO_GAIN** if neither, with
  the C1 point gain at or above 0; **UNINFORMATIVE** otherwise.
* Wiring rule: the fs3 reference is used for fs3 ids on PASS or
  NO_HARM_NO_GAIN (it does no harm, and the v1 study found a gain); on HARM
  or UNINFORMATIVE the flag keeps abstaining under fs3 and the reference is
  committed for the record only.
* Quote (`fs3+quote`, if its vectors are measured): the same three criteria
  on fs3+quote scores with the **fs3** reference (the mapping rule: a
  `+quote`, `+matter` or `+para` id reads its feature set's reference). A
  separate quote reference is called for only if one fitted on fs3+quote
  vectors beats the fs3 one on C1 by more than 0.01 (interval lower bound).
  `+matter` and `+para` cannot be tested here: the corpora are plain text
  with no title pages, page markers or Word pastes, so those bits measure
  them exactly as `fs3` does.

## fs3 results (`report_fs3.json`, 2026-12-17)

Verdict for `fs3`: **PASS** (C1, C2, C3 all hold). Verdict for `fs3+quote`
with the fs3 reference: **PASS**. A separate quote reference is not needed.
So the flag now uses `habit_reference_fs3_v1.json` for every
`FEATURE_SET=3` id.

65 test writers; 182 honest, 192 same-source other-writer, 195 other-source
and 195 AI trials (the same trials as the v1 study). Papers left on average
14.3 habits unmeasured under fs3. Intervals are writer-bootstrap 95%.

| fs3 | off | on |
|---|---|---|
| Other writer, same source: AUC | 0.867 | 0.880 (gain +0.001 to +0.025) |
| Other source: AUC | 0.942 | 0.955 (+0.005 to +0.022) |
| AI paper: AUC | 0.941 | 0.953 (+0.005 to +0.019) |
| Honest papers at "have a conversation" or higher | 8.8% | 7.1% (change -3.8 to 0.0 points) |
| Honest papers at "monitor" or higher | 79.1% | 73.6% |
| Other writers (same source) caught at "have a conversation" or higher | 59.4% | 57.3% |

| fs3+quote | off | on (fs3 reference) | on (own reference) |
|---|---|---|---|
| Other writer, same source: AUC | 0.860 | 0.874 (+0.003 to +0.025) | 0.874 |
| AI paper: AUC | 0.940 | 0.951 (+0.004 to +0.019) | 0.951 |
| Honest papers at "have a conversation" or higher | 8.8% | 7.1% | 7.1% |

Own reference minus fs3 reference, same-source AUC: -0.003 to +0.001.

By source of writers (same-source AUC off to on; honest at "have a
conversation" or higher off to on): crowd-sourced 0.831 to 0.840, 11.0% to
9.0% (100 honest trials); published 0.911 to 0.928, 6.5% to 6.5% (62);
theology 0.907 to 0.900, 5.0% to 0.0% (20, too few to read; 4 of the 8
writers are synthetic).

Read with care:

* The gain is the same size as under v1 (+0.013 on same-source AUC) and the
  interval only just clears 0. It is a small, consistent improvement, not a
  new detector. At the fs3 cut points it lowers flags on every kind of
  paper: fewer honest papers flagged, and slightly fewer other writers
  caught (59.4% to 57.3%), because the cut points were set without it.
* The habits that count most under fs3 differ from v1 (fold 0, top:
  `source_loyalty_index`, `avg_paragraph_length`, `list_marker_preference`,
  `metric_flatness_score`; bottom: `signal_verb_assertiveness`,
  `signal_verb_entropy`, `conclusion_strategy_score`,
  `paraphrase_density`). That is why the fs3 reference is fitted on fs3
  measurements rather than reusing the v1 one; the v1 reference was not
  tested under fs3.
* `+matter` and `+para` were not tested (the corpora have nothing those
  bits act on). They read the fs3 reference on the reasoning that they
  change which words are measured, not what a habit counts; the quote bit,
  which does the same, needed no reference of its own. The same reasoning
  sends the v1-based ids (`matter`, `para`, `quote` and their combinations)
  to the v1 reference; those were not measured either.
* The fs3 cut points (`FS3_ACTION_THRESHOLDS`) were chosen on
  `validation/corpus/` dev authors, some of whom (burke, douglass, paine,
  fed_hamilton, seminary dev writers) are also writers here.
* Not student writing. Same caveats as the v1 study.

## fs3 re-run on counting rules 5 (2026-12-23)

Rules 3 to 5 and new fs3 bounds made the reference stale, so every document was
measured again and the same study run again, criteria and writers unchanged
(`report_fs3.json` now holds this run; the 2026-12-17 one is in git). `fs3`:
**PASS**. `fs3+quote` with the fs3 reference: **PASS**, still no reason for a
reference of its own.

| fs3 | off | on |
|---|---|---|
| Other writer, same source: AUC | 0.862 | 0.877 (gain +0.002 to +0.028) |
| Other source: AUC | 0.933 | 0.949 (+0.008 to +0.028) |
| AI paper: AUC | 0.938 | 0.952 (+0.006 to +0.023) |
| Honest papers at "have a conversation" or higher | 9.3% | 7.1% (change -5.0 to 0.0 points) |
| Honest papers at "monitor" or higher | 87.4% | 80.2% |
| Other writers (same source) caught at "have a conversation" or higher | 58.9% | 58.9% |

With the weights off, these figures are no better than on rules 2 (0.867, 0.942,
0.941): the counting repairs make the explanations true, not the detection better.
All the cautions above still apply.

### Re-run 2026-12-24 (counting rules 7)

Same study after the small fixes of `validation/habit_answer_key/`. `fs3`:
**PASS**, same-source AUC 0.867 to 0.884, AI papers 0.936 to 0.951, honest papers
at "have a conversation" or higher 10.4% to 8.2%. `fs3+quote` with the fs3
reference: **PASS** (0.863 to 0.877). In effect the same as the run below.

### Re-run 2026-12-23, six habits dropped (counting rules 6)

Six more habits stopped being compared under fs3, so the vectors were measured
again, the reference rebuilt and the same study run again. `fs3`: **PASS**.
`fs3+quote` with the fs3 reference: **PASS** (0.863 to 0.877, gain +0.002 to
+0.026), still no reason for a reference of its own.

| fs3 | off | on |
|---|---|---|
| Other writer, same source: AUC | 0.867 | 0.884 (gain +0.004 to +0.030) |
| Other source: AUC | 0.935 | 0.950 (+0.006 to +0.025) |
| AI paper: AUC | 0.936 | 0.951 (+0.007 to +0.024) |
| Honest papers at "have a conversation" or higher | 10.4% | 8.2% (change -5.0 to 0.0 points) |
| Honest papers at "monitor" or higher | 85.2% | 81.3% |
| Other writers (same source) caught at "have a conversation" or higher | 59.4% | 59.9% |

### Re-run 2026-12-24, whole-paper habits repaired, four more dropped (counting rules 8)

Vectors measured again, the reference rebuilt, the same study run again. `fs3`:
**NO_HARM_NO_GAIN**, no longer PASS: the same-source gain is +0.008 but its interval
now includes zero. `fs3+quote` with the fs3 reference: the same verdict (0.873 to
0.883, gain -0.0004 to +0.020). The pre-registered rule still allows the reference to
be wired (no harm on AI papers or honest flags); it stays off by default.

| fs3 | off | on |
|---|---|---|
| Other writer, same source: AUC | 0.884 | 0.892 (gain -0.002 to +0.018) |
| Other source: AUC | 0.945 | 0.953 (+0.001 to +0.015) |
| AI paper: AUC | 0.947 | 0.955 (+0.002 to +0.015) |
| Honest papers at "have a conversation" or higher | 6.0% | 5.5% (change -1.7 to 0.0 points) |
| Honest papers at "monitor" or higher | 84.6% | 80.8% |
| Other writers (same source) caught at "have a conversation" or higher | 55.7% | 52.1% |

### Re-run 2026-12-24, "quotes and cites sources" repaired (counting rules 9)

The same study on the rebuilt reference. `fs3`: **NO_HARM_NO_GAIN** again (same-source
AUC gain +0.008, interval includes zero). `fs3+quote`: PASS this time (+0.011), a
borderline result that has now fallen on both sides, so read it as no clear gain.
Numbers in `report_fs3.json`. It stays off by default.

### Re-run 2026-12-25, seven counting slips fixed (counting rules 10)

The same study on the rebuilt reference. `fs3`: **NO_HARM_NO_GAIN** again (same-source
AUC 0.883 to 0.888, gain -0.004 to +0.015; AI papers 0.948 to 0.954). `fs3+quote`: the
same verdict (gain -0.005 to +0.016). Numbers in `report_fs3.json`. It stays off by default.

## Re-running

```bash
.venv/bin/python -m validation.habit_weights.extract --jobs 4   # ~10 min, writes vectors_v1.npz (not committed)
.venv/bin/python -m validation.habit_weights.study              # report_v1.json
.venv/bin/python -m validation.habit_weights.build              # original/data/habit_reference_v1.json

# fs3
.venv/bin/python -m validation.habit_weights.extract --jobs 4 --measurement fs3        # vectors_fs3.npz
.venv/bin/python -m validation.habit_weights.extract --jobs 4 --measurement fs3+quote  # vectors_fs3_quote.npz
.venv/bin/python -m validation.habit_weights.study_fs3                                 # report_fs3.json
.venv/bin/python -m validation.habit_weights.build --measurement fs3                   # original/data/habit_reference_fs3_v1.json
```
