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
* The reference is for the default measurement (`v1`). Under fs3 or any
  other measurement the flag abstains.
* Writer lists are fixed in `pools.py` and were sent to the calibration-set
  study, which keeps its hold-out to writers never read here.

## Re-running

```bash
.venv/bin/python -m validation.habit_weights.extract --jobs 4   # ~10 min, writes vectors_v1.npz (not committed)
.venv/bin/python -m validation.habit_weights.study              # report_v1.json
.venv/bin/python -m validation.habit_weights.build              # original/data/habit_reference_v1.json
```
