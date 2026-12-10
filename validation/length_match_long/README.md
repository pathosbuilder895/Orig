# Length-matched submission study (`LENGTH_MATCHED_SUBMISSION`)

Question: when a new paper is much **longer** than the student's past papers
and it is compared through the mean of its own pieces (each about a past
paper's length, `original/quantum/length_match.py:build_length_matched_submission`),
are honest writers flagged less often, and can other writers still be told
apart?

    python -m validation.length_match_long.run --out validation/length_match_long/report_2026-12-10.json

Design and criteria are in the docstring of `run.py`, committed before the
first run (the first launch stopped in the dry run before scoring anything;
the fix is its own commit). Dev authors of `validation/corpus/` (the 13 of
`validation/opportunity_mask/`), 4 past papers of 1,200 words, new papers of
3,600 and 6,000 words, flag = recommendation at schedule_conversation or
higher under `ScoringConfig()` defaults.

## Result (2026-12-10): **FAIL**

| cell (past / new) | genuine / other | honest flagged off -> on | others caught off -> on | AUC off -> on |
|---|---|---|---|---|
| 1200 / 3600 | 113 / 198 | 10.6% -> 10.6% | 32.8% -> 21.7% | 0.761 -> 0.788 |
| 1200 / 6000 | 93 / 90 | 12.9% -> 11.8% | 17.8% -> 6.7% | 0.721 -> 0.762 |
| pooled | 206 / 288 | 11.7% -> 11.2% | 28.1% -> 17.0% | 0.745 -> 0.781 |
| 1200 / 1200 (reference, nothing cut) | 137 / 408 | 15.3% -> 15.3% | 45.6% -> 45.6% | 0.771 -> 0.771 |

* E (engagement): met. Applied on 100% of 206 genuine trials, 10 claimed
  authors, off flags 11.7% of honest papers.
* H (honest): **not met.** Flag rate drop 0.5 points, 95% interval by author
  0.0 to 1.5 points.
* C1 (separation): met. AUC +0.036, 95% interval by author +0.014 to +0.055.
* C2 (catch at a matched bar): **not met.** At on's honest rate, off catches
  22.2% of other writers and on 17.0% (5.2 points fewer; limit 5).

## What this says

* **The fault this was built for is not there on this corpus.** Honest long
  papers were not flagged more than honest papers of the past papers' own
  length (11.7% against 15.3% in the reference cell), so there was nothing
  for the piece mean to repair. Long papers read as *closer* to every
  writer: mean distance of other writers' papers falls from 0.587 (1,200
  words) to 0.547 (6,000 words) with the flag off.
* **At the product's cut points `on` makes that worse.** It lowers every
  distance (honest 0.487 -> 0.431, other writers 0.557 -> 0.522 pooled), so
  it catches fewer other writers: 6.7% at 6,000 words. The case that
  prompted this work, another student's 9,321-word paper read as "Reads
  like their own writing", is the under-flagging side, and `on` does not
  help it.
* The ranking does improve (AUC +0.036, interval excludes zero), so a
  long-paper reference could separate writers better with its own cut
  points. That would be a new study with its own pre-registered criteria and
  a held-out partition, not a reading of this one.

Do not enable `on`. `shadow` is harmless (report-only) but has nothing to
soak for until a cut-point study exists.

## Caveats

Published authors and synthetic seminary papers, not student writing; new
and past papers are slices of one continuous text per author; one corpus, no
held-out lock; the seminary authors are too short to give a 3,600-word paper
after four past papers except in three cases, and none at 6,000 words, so the
6,000-word cell is 6 published authors. Run where `sentence-transformers`
could not be downloaded, so tier 10 used its TF-IDF fallback (as on a fresh
checkout).
