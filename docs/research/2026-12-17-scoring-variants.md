# Reading the pattern of a student's habits instead of adding up differences

*2026-12-17. Tool: Claude Code. Question: do the fixes the authorship
research recommends, and Original has not yet tried, lower honest flags
without losing other writers? Informs: step 4 of the research plan in
"Stylometry false flags and fixes"; whether to offer `PATTERN_DISTANCE` for a
shadow run. Study: `validation/scoring_variants/` (README, `run.py`,
`derivation_v1.json`, `report_v1.json`).*

**None of this is student writing.** The papers are writing samples from
adult volunteers in the Riddell-Juola study, sermons and devotional books by
published preachers, and theology essays written by Claude. They are about
500 words each, and each new paper is compared with 3 past papers, as in
the pilot.

## The short answer

One change helped clearly: comparing the **pattern** of a paper's habits
(which habits it uses more than most writers and which less) instead of
adding up how far each habit moved, with steadier habits counting more.
With cut points set so that about 1 in 20 of a writer's own papers would be
flagged, it flagged 2 of 94 own papers in the test and caught 29% of other
writers' papers. Today's score, set to flag the same share of own papers,
catches 6%. On 250-word papers it did about as well (2.6% and 30%).

That is a real improvement in telling writers apart, but it is not enough
for the product's goal: at a 5% honest flag rate it misses about 7 in 10
other writers' papers. Today's settings catch about half, but only by
flagging 1 honest paper in 6.

The new reading is built behind a switch, `PATTERN_DISTANCE`, which is
**off**. Nothing changes for teachers.

## What was tried

Original compares a new paper with the student's past papers on up to 90
writing habits and turns the differences into one number. A paper reads
"worth a conversation" when that number passes a cut point. Research on
telling writers apart (Evert and colleagues, 2017) suggests three things
Original had not tried, and an earlier study here suggested a fourth:

| Arm | What it does, in plain words |
|---|---|
| A, today | Adds up how far each habit moved, in units of the student's own usual spread. |
| B, pattern | Describes each paper by which habits it uses more or less than most writers, and asks whether the new paper leans the same way as the past papers. How strongly it differs overall does not count. (Called "cosine Delta" in the research.) |
| C, above / near / below | The same, but each habit is only "above average", "near average" or "below average". |
| D, leave out noisy habits | Today's number without 32 habits that hardly tell writers apart (for example citation position and chiasmus). |
| E, steady habits count more | Today's number, with habits that stay steady on short papers and across kinds of writing weighted up (from the 2026-12-12 steady-habits study). |
| F, pattern with steady habits | B and E together. |

## How it was tested

The papers come from the proxy set used for gate G9P
(`validation/proxy_bands/`), which is already split into two groups of
writers: 39 **derivation** writers and 32 **hold-out** writers.

1. Every choice was made on the derivation writers only: which form of C,
   how many habits D leaves out, which combination F is, and every arm's
   cut points. Each arm's "worth a conversation" cut point was set so that
   at most 5% of the derivation writers' own papers reach it (G9's honest
   bar).
2. The plan, the choices and the pass rule were written down and committed
   before the hold-out writers were scored.
3. The hold-out writers were then scored **once**. (This set had been
   opened before by G9P itself and by the steady-habits study; this is one
   more opening.)

The pass rule, fixed in advance: on the hold-out, (1) no more than 5% of
own papers flagged, (2) at least as many other writers caught as today's
score set to the same 5%, (3) a clear gain in telling own papers from other
writers' papers (the 95% range of the gain above zero), and (4) on
250-word papers, no real loss.

## Results on the hold-out writers

Same-length papers: 94 of the writers' own papers, 96 by other writers, 20
AI essays. "Separation" is the chance that a random other writer's paper
reads further away than a random own paper (0.5 is a coin flip). Ranges are
95% intervals.

| Arm | Separation | Own papers flagged | Other writers caught | Verdict |
|---|---|---|---|---|
| A today, set to 5% | 0.73 | 7.4% (7 of 94) | 6% | |
| B pattern | 0.80 | 6.4% (6 of 94) | 27% | fail (just over 5% honest) |
| C above / near / below | 0.76 | 4.3% | 20% | fail (gain not clear) |
| D leave out noisy habits | 0.74 | 3.2% | 9% | fail (gain not clear) |
| E steady habits count more | 0.79 | 1.1% (1 of 94) | 11% | pass |
| F pattern with steady habits | 0.82 (0.76 to 0.88) | 2.1% (2 of 94; 0.6% to 7.4%) | 29% (21% to 39%) | pass |

Today's product, at its usual cut points, on the same papers: 16% of own
papers flagged, 48% of other writers caught, separation 0.73.

On the same new papers cut to 250 words (76 own, 81 other): F flagged 2.6%
of own papers and caught 30% of other writers (separation 0.82), against
1.3% and 21% for today's score set to 5% (separation 0.73). Today's product
cut points there flag 29% of own papers.

If instead the cut points are set to flag as many own papers as today does
(about 17%), F catches 65% of other writers against today's 47%.

All AI essays were caught at "monitor" or above by every arm; at "worth a
conversation" between 80% and 100%. The product makes no claim about AI
writing, and these essays differ from the preachers in era and topic too.

## What this means

* **The research was right about the pattern.** Comparing the pattern of
  habits separated own papers from other writers' papers better than
  today's sum, on full-length and on 250-word papers. Leaning on steady
  habits added to that.
* **Removing noisy habits did little.** They were not what drove false
  flags.
* **The trade-off remains.** At an honest flag rate near 5%, even the best
  reading catches only about 3 in 10 other writers' short papers. A
  separation of 0.82 still leaves a wide overlap between one writer's own
  papers and another writer's. This is the same picture the length and
  short-paper studies gave: with 3 past papers of about 500 words, the
  signal is thin.

## Caveats

* Not student writing. The pilot's students may differ in ways no proxy
  shows.
* The population of writers the pattern is measured against comes from the
  derivation writers here (adult volunteers and preachers). A real class's
  writers would form a different population; that has not been tested.
* The steady-habit weights and the noisy-habit list were fitted partly on
  other papers by the derivation writers, so the derivation numbers
  flattered E, D and F. The hold-out numbers do not have that problem.
* 32 hold-out writers; the intervals are wide.
* The AI essays come from one model (Claude).
* The study used the pilot's settings (no comparison with classmates,
  typicality off). How the new reading combines with other switches
  (`HABIT_WEIGHTS`, `LENGTH_MATCHED_BASELINE`, the classmate model) was not
  measured; under a length match it switches itself off.

## What was built

`PATTERN_DISTANCE` (`off`, `shadow`, `on`), default `off`, byte-identical
when off. `shadow` changes nothing and records, for staff only, the pattern
distance and the result `on` would have given, plus one log line per
scored paper. `on` replaces the score with the pattern distance placed on
the product's usual scale, so the bands and words teachers see keep their
meaning. On all 387 hold-out trials the wired `on` gave exactly the study's
action for arm F.

Suggested next step, if Andrew agrees: run `shadow` on the pilot to see how
often the reading would change a band on real papers, alongside the
length-matching shadow run. Turning `on` on is Andrew's decision and should
wait for evidence on real student writing (gate G9).
