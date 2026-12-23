# How close can the funnel get to 9 in 10?

**Not student writing.** Research only; nothing in the product changed. Everything above
"Final check" was committed before `final.pkl` was read by any scorer.

Goal (Andrew, 2026-12-23): catch 90 in 100 papers by other writers. Read here as: at about 5 in 100
of a writer's own papers wrongly flagged. Adult writers count.

## Where the project was already near 90

`docs/research/2026-11-12-scholarly-rule-d-locked-test-results.md`: rule D, on 149 academic writers
it had never seen, with 4 past papers. New and past papers of 1,200 words: own 4.7%, others caught
94.8% (random), 87.2% (same subfield), 88.2% (same journal) in humanities. A 300-word new paper
against 300-word past papers: 79.5%, 66.7%, 68.2%. Later tests used about 500 words and 3 past
papers by crowd writers. That is the main difference: less writing to read, not a worse
rule. Rule D has only ever been a report-only observation; the score teachers see is another one.

## Writers

* **Building**: 65 Riddell-Juola writers (both halves, all used before), 14 book authors, 12 fan-fiction writers.
* **Final**: 67 authors of `validation/habit_accuracy/corpus_fresh8` to `12` (public-domain books,
  1825 to 1929; 32 novelists, 35 essayists). No writer-recognition study here has read them. They
  were read in December 2026 to check whether habit *counters* point at the right words under
  `FEATURE_SET=3`; this study uses the live counters. 15 of them have more than one book.
* Everything is retyped one way first (`books.plain`: quotes, dashes, accents, headings, page
  marks), so an edition cannot give its author away.

## Building results, tried on building writers only

Catch at 5% own flagged, one paper, 500 words, 3 past papers, 63 crowd writers; the equations fitted
on one half of the writers and tested on the other, both ways. Cells: random past papers / same
theme / other theme / the other writers' papers closest in subject to the past papers.

| calculation, on the same habits and small words | alone | what the project already had |
|---|---|---|
| today's idea: own average, own spread | 52 / 85 / 37 / 17 | `score()` |
| 1. ratio against everyone else, per habit | 50 / 80 / 35 / 17 | yes: `llr_deviation_score` (`NULL_MODEL=impostor`), and the class grid does the same job |
| 3. own spread pooled with everybody's | 57 / 84 / 32 / 14 | partly: a floor of 0.15/sqrt(papers) |
| 1 + 3 together | 62 / 89 / 43 / 16 | no |
| 2. linked habits counted once (shrunken covariance), pattern | 65 / 84 / 51 / 24 | no |
| 1 + 2 + 3 (two-covariance model, PLDA) | 55 / 66 / 33 / 16 | no |
| habits alone, pattern (reference) | 62 / 80 / 49 / 26 | `PATTERN_DISTANCE` + class grid |

Every row is read through the class grid. Averaged over 13 set-ups (three sets of writers, 500 to
2,000 words, 3 to 8 past papers):

| mix | random | same | other theme | subject twin | mean |
|---|---|---|---|---|---|
| funnel (4 channels) | 87.5 | 93.6 | 63.5 | 21.9 | 66.6 |
| without letters | 82.0 | 86.6 | 60.1 | 30.0 | 64.7 |
| funnel + the two best equations | 87.6 | 91.6 | 64.1 | 24.7 | 67.0 |
| 4. trained mix (logistic, tested on sets it was not trained on) | 86.0 | 88.1 | 60.8 | 24.4 | 64.8 |

**The equations add less than 1 point on average.** They help on writers like those they were fitted on
and not on books or fan fiction. The amount of writing does far more (`ninety_dev.json`).

**Classmates closest to the paper only** (adaptive cohort, from speaker recognition): +1 to +3 on
subject twins at half the class, worse at a quarter. Not used.

**Neural style model (LUAR).** Not tested: `huggingface.co` is refused by this environment. Apache
2.0, trained on Reddit, 82.5 million numbers, so about 330 MB before the software to run it: too
big beside the app on a 512 MB machine.

## The rule for the final check

* **Version named: `no_letters`** (shapes, small words, habits; class grid; plain mean). The goal is 90 in
  every case, so the choice is the version with the best *worst* case on building writers:
  49.1 against 39.6 on subject twins, for 1 to 6 points less in the other cells. The four-channel
  `funnel` is reported beside it and cannot replace it.
* **Cut-off**: the 5th percentile of the *other* writers' own papers in the same situation. This is what a
  class could do with papers the teacher has approved. The writer being judged never sets it.
* **Main set-up**: 1,000-word papers, 5 past papers. Also reported: 500 and 2,000 words, 3 past papers.
* **Cases**: same theme (same book); different theme (past papers from another book; 15 writers at most);
  mixed (past papers from all their books); impostor (the 6 other writers in the group whose
  papers are closest in subject to the past papers, against own papers on a *different* theme).
* **1, 2 and 3 papers judged together**: the mean of their readings, one answer per set. The cut is set on
  sets of the same size, so papers by one person are not treated as independent.
* **A case reaches the goal** if at least 90% of others are caught and at most 7.5% of own are flagged
  (the cut aims at 5% and is set on other writers, so it lands a little to either side).
* Ranges: writers resampled, 2,000 draws, cut held fixed, so they are a little too narrow.
* Run once. Whatever it says is reported.

---
