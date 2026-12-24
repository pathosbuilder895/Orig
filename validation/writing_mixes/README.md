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
