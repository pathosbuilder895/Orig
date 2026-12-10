# Usual range: lowest-to-highest vs a 90% prediction interval

`python -m validation.baseline_intervals.run --out validation/baseline_intervals/report_2026-12-10.json`

Writing State counts the habits of a new paper that sit outside the writer's
usual range (`original/evidence.py:range_counts`). Off, that range is the
lowest to highest of the past papers. With `BASELINE_INTERVALS=on` it is a
90% prediction interval for one new paper by the same writer,
mean +/- t(0.95, n-1) * s * sqrt(1 + 1/n), with s floored at the score's own
spread floor max(0.005, 0.15/sqrt(n)). This study asks how each count behaves.

Design (fixed before the run; see the docstring of `run.py`): `validation/corpus/`,
13 pseudo-students (7 published authors, 6 synthetic seminary writers; not
student writing), **3 past papers**, new papers the same length as the past
papers (600 or 1200 words), at most 10 honest papers per writer and 3 papers
from every other writer. 90 measured habits. AUC = chance that another
writer's paper shows a larger share outside than an honest paper. Descriptive
only; no criterion is passed or failed.

## Results (2026-12-10)

| Cell | Rule | Honest: habits outside (of 90) | Other writer: habits outside | AUC |
|---|---|---|---|---|
| 600 words (124 honest, 468 other, 13 writers) | lowest to highest | 33.2 (36.9%) | 42.2 (46.9%) | 0.848 |
| | 90% interval, score floor (shipped) | 2.7 (3.0%) | 5.2 (5.8%) | 0.757 |
| | 90% interval, floor 0.005 only (diagnostic) | 10.0 (11.1%) | 16.5 (18.3%) | 0.815 |
| 1200 words (80 honest, 330 other, 11 writers) | lowest to highest | 34.6 (38.5%) | 42.8 (47.6%) | 0.802 |
| | 90% interval, score floor (shipped) | 2.5 (2.8%) | 3.8 (4.2%) | 0.669 |
| | 90% interval, floor 0.005 only (diagnostic) | 9.5 (10.6%) | 15.7 (17.5%) | 0.794 |

## What this says, plainly

* **The expectation was only half right.** Honest papers fell outside the
  lowest-to-highest range on about 37% of habits, not the 50% the 2/(n+1)
  rule predicts (ties and values pinned at the ends of the engine's scale
  keep some habits inside). Still, a third of the habits outside is normal
  for a paper the student wrote, so "outside the range on 46 of 90" is not by
  itself a sign of another writer. Here other writers averaged about 42 to 43,
  so 46 sits at the other-writer end, but the two groups overlap heavily.
* **The interval as shipped (score floor) is nearly silent.** Honest papers
  show about 3% outside, not 10%: the floor 0.15/sqrt(3) = 0.087 makes the
  interval at least 0.58 of the whole 0 to 1 scale wide, so almost nothing
  falls outside it, other writers included. It separates honest from other
  writers worse than the plain count (AUC 0.76 / 0.67 vs 0.85 / 0.80). The
  thin-baseline note therefore says "up to about 9", a ceiling, not a
  prediction.
* **Without the score floor the interval is calibrated.** With a 0.005 floor
  honest papers show 10.6 to 11.1% outside, the 10% the interval promises,
  and the count keeps most of its power (AUC 0.79 / 0.81). If the interval is
  kept, this floor is the better choice for the display; it is one argument
  (`prediction_interval(..., floor=0.005)`) and was not shipped because the
  brief asked for the score's floor.
* **Neither count is a verdict.** As a ranking, the plain count was the most
  separating of the three on this corpus; as an absolute number it misleads,
  because its honest level is high and depends on how many past papers there
  are. Published prose and synthetic papers, one corpus, equal lengths, no
  hold-out: not evidence about students.
