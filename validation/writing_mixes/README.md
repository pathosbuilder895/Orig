# Small everyday words and grammar pairs, tested in the real score

**Not student writing.** Adults who took part in a study, published writers
and theology papers (some of them synthetic).

## The question

A research round on 2026-12-24 looked for habits in the older authorship
papers that could stand in for the ones that do not work. Two did better than
any single habit in a rebuilt copy of the score formula: the balance of small
everyday words (Mosteller and Wallace 1963) and the balance of grammar pairs
(Kjetsaa's project, 1983). This study asks whether they still help inside the
product's own `score()`, behind the `WRITING_MIXES` switch
(`original/quantum/writing_mixes.py`).

## Rules, written and committed before the first run

**Writers.** Only the 66 already open for development
(`validation/habit_weights/pools.py`). No hold-out writer is opened, so
nothing here is a final test. The two mixes were picked on these same
writers, so the gain is expected to flatter them.

**Two halves.** Writers are split by a hash of their name. Everything fitted
(word-group averages and spreads, the 60 commonest grammar pairs, the joining
formula, every cut point) is fitted on one half and tested on the other.

**Trials.** 3 past papers of about 600 words (first three by file name). New
papers: up to 6 later ones by the same writer ("own"), and 3 each by every
writer of the same source and half ("other"). Each writer counts once,
whatever their number of trials. Intervals resample writers, 2,000 draws.

**Settings compared**, all through `score()` with the pilot's settings (no
peer model, typicality off):

* `v1`, today's live counting; `fs3`, the repaired counting (rules 7);
* `v1+pattern`, today's counting with `PATTERN_DISTANCE=on`. Its reference
  was built on some of these writers, which flatters that arm;
* each with `WRITING_MIXES` off and on.

**Cut points** for off and on alike: the "worth a conversation" cut is the
lowest that flags at most 5% of own papers on the fitting half; monitor 20%,
escalate 1%.

**Cases**: (1) usual, about 600 words; (2) the same new papers cut near 300
words; (3) AI-written papers; (4) **everyone on one topic**: development
writers who also wrote the study's set essay, that essay as the new paper,
classmates' set essays as the others, averaged over 20 draws of 3 past
papers; (5) theology writers alone (one broad subject).

**Verdict for v1 and for fs3.** PASS needs all of:

1. usual case: the 95% interval of the AUC gain is above 0;
2. usual case: at the 5% cut, other writers caught rise, interval above 0;
3. usual case: own papers flagged at that cut are at most 7%, and at most 1
   point more than with the switch off;
4. 300 words: AUC does not fall; AI papers: lower end of the change above -0.01;
5. one topic: AUC does not fall by more than 0.02.

**Do they add anything to `PATTERN_DISTANCE`?** Only if the interval of the
AUC gain over `v1+pattern` is above 0.

**Do they add anything to a shorter list of habits?** The thread choosing
habits found 41 lines (13 combined, 28 single) that match all 79 under fs3.
`score()` cannot combine habits, so this is read in that thread's own
distance, not in `score()`: the gain of adding both mixes, same halves.

A PASS allows the switch to exist and to be run in `shadow`. It does not
allow `on`, and it licenses no rate shown to a teacher.

# Results (2026-12-24, `report_v1.json`, `shorter_list_v1.json`)

66 writers; 328 own and 2,610 other-writer comparisons in the usual case.
"Picking" is the chance that a random other-writer paper reads further from
the past papers than the writer's own paper (AUC). "Caught" and "own flagged"
are at the 5% cut fitted on the other half, each writer counting once.
Brackets: 95% interval of the change.

| Starting score | Picking, off to on | Other writers caught | Own papers flagged | Verdict |
|---|---|---|---|---|
| `v1`, live counting | 0.798 to 0.877 (+0.053 to +0.105) | 30% to 44% (+10 to +17 points) | 8.0% to 6.7% | **PASS** |
| `fs3`, repaired counting | 0.811 to 0.881 (+0.045 to +0.097) | 37% to 46% (+4 to +14) | 5.1% to 7.7% | **FAIL**, rule 3 |
| `v1` with `PATTERN_DISTANCE` | 0.861 to 0.887 (+0.001 to +0.053) | 40% to 45% (+1 to +9) | 8.1% to 6.8% | adds, narrowly |

Counted by paper instead of by writer, own papers flagged under `v1` were 28
of 328 off and 25 of 328 on (7.6%, 95% interval 5.2% to 11.0%), so the true
rate may be above 7%.

| Other cases, `v1` | Picking, off to on | Caught | Own flagged |
|---|---|---|---|
| About 300 words | 0.776 to 0.865 | 48% to 53% | 17% to 11% |
| AI papers | 0.866 to 0.917 | 46% to 61% | (usual case) |
| **Everyone on one topic** (13 writers) | 0.625 to 0.715 (+0.003 to +0.177) | 26% to 51% | **20% to 29%** (+3 to +15 points) |
| Theology alone (8 writers) | 0.924 to 0.939 | 48% to 55% | 0% to 0% |

**The one-topic case is the reason not to turn this on.** The mixes rank
papers better there, but the cut made on ordinary papers then flags about 3 in
10 honest writers, up from 2 in 10. The rules above did not name that number,
so `v1` still passes them; it should have been a rule. A class that writes on
one set topic is the normal school case. With only 13 writers the size is
uncertain, but the increase is not (interval above 0).

With `PATTERN_DISTANCE` on, the mixes did not help on one topic: 0.784 to
0.748 (-0.160 to +0.076). The pattern distance alone picked best there, and
flagged 36% of honest papers at its cut.

**The shorter list of habits** (that thread's own distance, fs3, 64 writers;
330 comparisons with a paper too short for the mixes left out):

| Case | 79 habits | 41 lines | 79 + mixes | 41 lines + mixes |
|---|---|---|---|---|
| Usual | 0.865 | 0.854 | 0.899 (+0.016 to +0.054) | 0.893 (+0.020 to +0.060) |
| About 300 words | 0.839 | 0.825 | 0.889 | 0.881 (+0.035 to +0.077) |
| One topic (13) | 0.672 | 0.662 | 0.729 (-0.038 to +0.146) | 0.707 (-0.043 to +0.137) |

So the mixes add about as much to the shorter list as to all 79, and the
shorter list alone is slightly behind on these trials (-0.010, -0.022 to
-0.0002). The first run of `shorter_list.py` counted the too-short papers as
mistakes; that bug was fixed after seeing its output, the rules did not change.

## What was built from this

`original/data/writing_mixes_v1.json` is fitted on all 66 writers (632
papers) and holds one formula, for `v1`, the only starting score that met the
rules. `score()` therefore steps aside (exactly off) under `fs3`, every other
measurement, `PATTERN_DISTANCE=on` and an applied length match. The final
formula has no test of its own: the table above tests its two half-fits.

## Known limits

* Not student writing, and no fresh writers: the mixes were chosen on these
  same people. The gain is probably flattered.
* The formula was fitted on the plain score. Habit, topic, characteristic,
  length or context-adaptive weights change the score it starts from, and
  those combinations were not measured. Demo mode uses adaptive weights.
* A paper under 200 words after cleaning (15 of 1,005 here) falls back to the
  plain score, read against the product's own bands.
* The AI papers come from one generator.
