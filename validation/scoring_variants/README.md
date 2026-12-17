# Scoring variants: untried fixes from the authorship research, tested once

**Not student writing.** Every paper here is from the G9P proxy set
(`validation/proxy_bands/`): crowd-sourced modern writers from the
Riddell-Juola study, published preachers, and Claude-written theology
essays.

## The question

Original turns a new paper's differences from the student's past papers
into one distance. Research on telling writers apart (Evert et al. 2017,
"Understanding and explaining Delta measures for authorship attribution")
found three things that Original has not tried:

1. comparing the **pattern** of a writer's habits, with each paper's
   habit profile scaled to the same overall size (**cosine Delta**), works
   much better than adding up how far each habit moved;
2. reducing each habit to "above, near or below average" (**ternary**)
   does almost as well;
3. rare or noisy habits hurt.

The steady-habits study (`validation/steady_habits/`) also found that
weighting habits by how steady they are raised the separation on the G9P
hold-out but raised honest flags at today's cut points, so it needs cut
points of its own.

This study tests these ideas as one set of arms, with cut points chosen on
the G9P **derivation** writers only, and opens the G9P **hold-out** once.

## Design (fixed before the hold-out was opened)

### Trials

The G9P trials (`validation/proxy_bands/manifest.json`): each new paper is
scored against one writer's 3 past papers, on the pilot's settings (no peer
model, typicality off), in process with `quantum.scoring.score`. Kinds:
**own** (another paper by the same writer), **other** (a paper by another
writer of the same pool), **ai** (a Claude theology essay against a
theology writer). Two cells:

* **same length**: the G9P trials as they are (papers of about 400-600
  words);
* **short**: the same new papers cut to their opening 250 words (whole
  paragraphs, the steady-habits `excerpt` rule), when they hold at least
  375 words. Past papers stay whole, so this is also a length-mismatch cell.

Derivation: 39 writers (115 own, 117 other, 40 AI same-length trials).
Hold-out: 32 writers (94 own, 96 other, 20 AI), split as G9P defines it.
The hold-out had been opened before by G9P itself and by the steady-habits
evaluation; this study opens it **once more**.

### Arms

Each arm uses what `score()` itself builds for the trial: the z-vector
(new paper against the student's past-paper mean and spread), the weight
vector and the active set (captured at `score()`'s one `_rms_z_from_z`
call). They differ only in how that becomes one distance.

* **A, today.** `deviation_score` as the product computes it.
* **B, cosine (cosine Delta).** Applied literally to the student's own
  z-vector, "scale to unit length" leaves nothing (the distance *is* that
  vector's length), so B follows Evert's definition: each paper's habits as
  z-scores against a **population** of writers (per-habit mean and spread
  over every whole paper of a derivation writer, AI essays left out, spread
  floored at 0.005), multiplied by the same weights, over the same active
  set; the distance is 1 minus the cosine between the new paper's profile
  and the mean profile of the 3 past papers. How extreme a paper is overall
  drops out; only the pattern of above- and below-average habits counts.
* **C, ternary.** Two forms were tried on derivation: own-frame (each of
  score()'s z reduced to +1/0/-1 with "near" |z| < b, b in 0.5, 1, 1.5, 2,
  then the same weighted root mean square, i.e. the weighted share of
  habits outside b of the student's spread) and population-frame (Evert's
  discretised Delta: B's population z reduced to +1/0/-1, b in 0.43, 0.75,
  1.0, then the cosine distance). **Chosen on derivation: population-frame,
  b = 1.0** (`C_pop_1.0`).
* **D, drop noisy habits.** Leave out habits whose between-writer over
  within-writer variance ratio in `original/data/habit_reference_v1.json`
  is below a cut (0.05, 0.1, 0.2, 0.3), then today's distance over the
  rest. **Chosen on derivation: 0.3** (32 habits left out; the list is in
  `derivation_v1.json` `noisy_habits`).
* **E, steadiness weighting.** Today's distance with the weights multiplied
  by `original.steady_habits.steadiness_factor()`, sum of squared weights
  over the compared habits kept (the `HABIT_WEIGHTS` rule; the same as the
  steady-habits evaluation's `steady_weight` arm, checked against it).
* **F, best combination.** Candidates: E+B (B with E's weights), E+D,
  E+C (own-frame), B+D. **Chosen on derivation: E+B.**

Every free parameter (C's form and band, D's cut, F's combination) was
chosen by the highest derivation same-length AUC (own against other), ties
broken by the short-cell AUC. All candidates' derivation AUCs are in
`derivation_v1.json` `candidate_auc`.

### Cut points

For each arm, on the **derivation same-length own papers only**:

* **G9 target**: the "worth a conversation" (schedule_conversation) cut is
  the lowest that flags at most **5%** of own papers (G9's honest bar);
* **today's rate**: the same at today's derivation own rate (17.4%, 20 of
  115 at the product's cut points), so arms can be compared with today at
  matched honest flags;
* monitor: the cut that flags today's derivation own share at monitor or
  above (94.8%); escalate: no own derivation paper (today's rate there is
  0%). Only the schedule_conversation cut enters the pass rule.

The short cell is read with the same-length cut points (the product has
one set).

Arm A is re-cut the same way, so "today at 5%" is a fair comparison.

### Pass rule (for each arm B to F, on the hold-out)

At the G9-target cut points:

1. same length: own papers at schedule_conversation or above **at or under
   5%** (point estimate; its Wilson 95% interval is reported);
2. same length: other writers caught **not below arm A's** at its own
   G9-target cut points (difference >= 0);
3. same length: writer-bootstrap 95% interval of the AUC gain over A
   **above 0**;
4. short cell: AUC **not more than 0.02 below** A's.

An arm passes only if all four hold. The G9P gate's own bar (own Wilson
upper bound <= 5% and other Wilson lower bound >= 50%) is reported beside
it; at 94 own papers its honest leg needs 0 flags (1 of 94 has an upper
bound of 5.8%), so it is not expected to be met. Writer bootstrap: hold-out
writers resampled with replacement, 2,000 draws, seed 20261217.

Reported, not used for the verdict: AI papers caught, rates at today's
derivation rate, and other writers caught at the hold-out cut that flags as
many own papers as today's product does (this places a cut using hold-out
papers, so it is descriptive only).

### Derivation results (seen before the hold-out was opened)

Same length, cut for 5% own on derivation:

| Arm | AUC same | AUC short | own flagged | other caught | short own | short other |
|---|---|---|---|---|---|---|
| A today | 0.735 | 0.691 | 4.3% | 14.5% | 15.1% | 33.3% |
| B cosine | 0.803 | 0.790 | 4.3% | 28.2% | 5.4% | 29.2% |
| C ternary (pop, 1.0) | 0.778 | 0.755 | 4.3% | 20.5% | 5.4% | 13.5% |
| D drop noisy (0.3) | 0.757 | 0.732 | 4.3% | 17.1% | 8.6% | 26.0% |
| E steadiness | 0.770 | 0.766 | 4.3% | 22.2% | 5.4% | 34.4% |
| F steadiness + cosine | 0.821 | 0.828 | 4.3% | 35.0% | 6.5% | 39.6% |

Derivation numbers are in-sample: cut points and parameters were chosen on
them, the population reference for B, C and F includes these papers, and
the habit-weights and steady-habits references (D, E, F) were fitted partly
on these writers' other papers. Only the hold-out numbers below test
anything.

## Limits

* Not student writing; short papers (400-600 words); 3 past papers.
* The population reference (B, C, F) is built from these writers (modern
  study participants and preachers). A class's own population would
  differ; wiring B would need a committed reference and its own check.
* B, C and F ignore the trajectory adjustment (`score()` multiplies by 1.15
  for 6 of 501 derivation trials and 1.0 for the rest).
* One generator for the AI papers (Claude).

## Re-running

```bash
HF_HUB_OFFLINE=1 .venv/bin/python -m validation.scoring_variants.extract --jobs 3   # vectors.npz, not committed
HF_HUB_OFFLINE=1 .venv/bin/python -m validation.scoring_variants.run derivation    # derivation_v1.json
HF_HUB_OFFLINE=1 .venv/bin/python -m validation.scoring_variants.run holdout       # report_v1.json
```

The hold-out phase refuses to run unless `derivation_v1.json` and this
README are committed and unchanged.

## Hold-out results (2026-12-17, the one run)

`report_v1.json`. The hold-out was opened once by this study, after the
design above was committed (commit 14e1490e). Checks: today's arm
reproduced the recorded G9P run exactly (210 of 210 same-length trials,
same action and distance), and arm E reproduced the steady-habits
evaluation's `steady_weight` arm (387 trials, largest gap 0.000005).

**Same length**, 32 writers (94 own, 96 other, 20 AI papers), cut points
set on derivation for 5% of own papers. Brackets: 95% intervals (Wilson
for rates, writer bootstrap for AUC and the gains).

| Arm | AUC | Own flagged | Other writers caught | AI caught | Catch gain over A | AUC gain over A | Verdict |
|---|---|---|---|---|---|---|---|
| A today (re-cut) | 0.728 (0.654-0.796) | 7 of 94, 7.4% (3.7-14.6%) | 6.3% (2.9-13.0%) | 85% | | | |
| B cosine | 0.798 (0.733-0.861) | 6 of 94, 6.4% (3.0-13.2%) | 27.1% (19.2-36.7%) | 80% | +20.8 pts (+13.5 to +29.2) | +0.070 (+0.010 to +0.130) | fail (own above 5%) |
| C ternary | 0.761 (0.688-0.830) | 4 of 94, 4.3% (1.7-10.4%) | 19.8% (13.1-28.9%) | 80% | +13.5 pts (+7.3 to +20.8) | +0.034 (-0.030 to +0.104) | fail (AUC gain not clear of 0) |
| D drop noisy | 0.739 (0.671-0.803) | 3 of 94, 3.2% (1.1-9.0%) | 9.4% (5.0-16.9%) | 100% | +3.1 pts (0.0 to +8.3) | +0.011 (-0.017 to +0.041) | fail (AUC gain not clear of 0) |
| E steadiness | 0.794 (0.726-0.860) | 1 of 94, 1.1% (0.2-5.8%) | 11.5% (6.5-19.4%) | 95% | +5.2 pts (-1.0 to +12.5) | +0.066 (+0.031 to +0.104) | **pass** |
| F steadiness + cosine | 0.825 (0.761-0.882) | 2 of 94, 2.1% (0.6-7.4%) | 29.2% (21.0-38.9%) | 85% | +22.9 pts (+13.5 to +32.3) | +0.097 (+0.030 to +0.163) | **pass** |

For comparison, today's product cut points on the same papers: own 16.0%
(15 of 94), other writers 47.9%, AUC 0.728.

**Short cell** (the same new papers cut to 250 words, 76 own, 81 other),
same cut points:

| Arm | AUC | Own flagged | Other writers caught |
|---|---|---|---|
| A today (re-cut) | 0.727 | 1.3% (1 of 76) | 21.0% |
| B | 0.782 | 3.9% | 22.2% |
| C | 0.754 | 9.2% | 21.0% |
| D | 0.741 | 1.3% | 17.3% |
| E | 0.799 | 1.3% | 16.0% |
| F | 0.815 | 2.6% (2 of 76) | 29.6% |

Today's product cut points there: own 28.9%, other writers 65.4%.

**At today's honest rate** (cut on derivation for 17.4% of own papers),
same length: own / other writers caught: A 16.0% / 46.9%, B 14.9% / 54.2%,
C 18.1% / 53.1%, D 16.0% / 44.8%, E 9.6% / 49.0%, F 17.0% / 64.6% (F's
catch gain over A +17.7 points, interval +4.2 to +31.3).

**G9P's own bar** (own upper bound at or under 5% and other writers' lower
bound at or over 50%): no arm meets it. At 5% honest flags the best arm
catches about 3 in 10 other writers' papers.

### Verdicts

* **B (cosine)**: fail, narrowly, on the honest leg (6 of 94 flagged). It
  separates own from other papers clearly better than today.
* **C (ternary)**: fail. Better than today at matched honest rate, but the
  AUC gain is not clear of zero.
* **D (drop noisy habits)**: fail. Close to today on every measure; the
  noisy habits were not doing much harm.
* **E (steadiness weighting)**: pass. Its own cut points fix the problem the
  steady-habits study found (honest flags rising at today's cut points).
* **F (steadiness + cosine)**: pass, and the best on every measure. Wired
  as `PATTERN_DISTANCE` (off by default; see `original/quantum/pattern_distance.py`).
  The wired `on` reproduces this table: on all 387 hold-out trials it gives
  the same action as arm F, distance within 0.0000005.

A pass here is a pass of this study's rule on published and crowd-sourced
writing. It is not a G9 or G9P pass and licenses no rate shown to teachers.
