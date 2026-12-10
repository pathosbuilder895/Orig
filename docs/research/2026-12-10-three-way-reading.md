# The three-way reading on Writing State (2026-12-10)

## What went wrong

On the pilot, another student's paper was analysed against one student's 3-paper
baseline. The page said **"Reads like their own writing"** while also showing
a distance of 40 out of 100 and **46 of 90 habits outside the range** of his
past papers.

Confirmed in the code: the headline came only from the engine's action band
(`recommendation.action`, cut points in `ACTION_THRESHOLDS`). A distance just
under 0.40 is the lowest band, and the lowest band's words were "Reads like
their own writing". The habit count was printed underneath but never used.

## What the page says now

Three outcomes, and each must be earned (`original/evidence.py`,
`reading_verdict`):

| Reading | When |
|---|---|
| **Consistent with their past writing** | Lowest band **and** no more habits outside the past range than the student's own papers usually show, and the distance itself under 40 (a step down from another check never earns it) |
| **Different from their past writing in several habits** | "Worth a conversation" band or higher **and** at least 5 habits well outside the range (more than the range's own width beyond it), from at least 3 different groups of habits |
| **Inconclusive: not clearly like or unlike their past writing** | Everything else, including a thin baseline |

Why "usually show": if a student writes a new paper, it will land outside the
lowest-to-highest range of their 3 past papers on about half of the habits by
chance alone (with n past papers, 2 in n+1). So "consistent" allows 90% of
that: about 40 of 90 habits with 3 past papers, 27 with 5. The pilot case had
46, so it now reads **inconclusive**, with the reason in one sentence.

"Well outside" uses how far, not just whether: a habit counts only when it
sits beyond the range by more than the range's own width. Each such habit
counts 1 for now; `range_detail(..., habit_weights=...)` is where a measured
per-habit weight plugs in when the weighting work lands.

The reading is display only. It never changes `deviation_score` or the
recommended action that the dashboards and seals use.

## Baseline "Ready"

"Ready" counted papers only (3 approved papers). It now reads **"Enough to
compare"** until the calibration check (gate G9, `validation/band_rates.json`)
has passed; only then does a page say "Ready". `GET /students/{id}/readiness`
sends `calibration` and `checked`, and adds a recommendation saying the
readings have not been checked on student writing yet.

## What the numbers rest on

One measurement run on the development authors of `validation/corpus/`
(published 18th and 19th century prose and synthetic seminary papers; **not
student writing**; the hold-out authors were not read), v1 measurement,
3 past papers, 879 trials:

| Past / new words | Own papers in lowest band | Other writers in lowest band | Own papers, middle band | Other writers, middle band |
|---|---|---|---|---|
| 1200 / 1200 | 12.7% | 0.4% | 69.1% | 55.0% |
| 1200 / 3000 | 15.0% | 1.7% | 67.5% | 80.0% |
| 600 / 600 | 4.8% | 0.3% | 76.2% | 40.6% |

* Every own paper in the lowest band had at most 45% of habits outside the
  range, so the "consistent" bar costs nothing on this corpus, and it would
  have stopped the pilot case.
* The habit count on its own separates writers only modestly (AUC 0.79 to
  0.82, against 0.74 to 0.79 for the distance), and both fail when the new
  paper is much longer than the past papers (AUC about 0.53 at 1200 / 3000).
  No count-only rule could call a paper "different" without flagging many
  papers students wrote themselves, so "different" still needs the engine's
  high band.
* Most papers, own and other, land in the middle band with 3 past papers. So
  **"inconclusive" is the common reading now**. That is the honest answer
  with 3 past papers; more approved papers, length matching and per-habit
  weights (other work) are what can narrow it.

No rate here is a measured accuracy on student writing.
