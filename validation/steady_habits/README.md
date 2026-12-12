# Steady habits: which habits hold up on a short paper or a new genre

## The question

Original compares a new paper with a student's past papers on 90 writing
habits. Two things are known to make an honest student's paper look
different from their past papers: the new paper is much **shorter**, or it
is in a **different kind of writing** (a story after essays, a description
after an argument). Some habits move with length or genre by how they are
counted (how many words are used only once, the variety of argument moves);
others should not (how long the words are, how often commas appear).

This study asks, for every compared habit:

1. **Genre**: how far does the same writer move on it when the kind of
   writing changes, compared with how far apart two writers usually are?
2. **Short paper**: on a 250- or 400-word excerpt of a paper, how far is it
   from the value on the whole paper, both a steady push in one direction
   (bias) and extra wobble (noise), again compared with how far apart two
   writers usually are?
3. **Telling writers apart**: how much do writers differ on it compared with
   how much one writer's own papers differ (the same measure as
   `HABIT_WEIGHTS`)?

A habit that is steady on all three is one a teacher can lean on for a short
paper or a paper in a new genre. **None of the writing here is student
writing.**

## Writers and papers (`pools.py`)

Only writers the calibration-set hold-out (`validation/proxy_bands/`, gate
G9P) never uses are read here, and the fs3 hold-out authors are left out too:

* **Crowd-sourced modern writers** (`riddell_juola/baselines/`): the 35 ids
  with an even sha256 (the same rule `habit_weights/pools.py` uses; the odd
  ids are the G9P hold-out and are never opened). Their past writing is
  academic papers. 13 of them also wrote a "describe your neighbourhood"
  essay (`riddell_juola/control/`): that is their **second genre**.
* **Published writers** with a second genre:
  * Chesterton: essays (*Heretics*, *Orthodoxy*, *What's Wrong with the
    World*) and a novel (*The Man Who Was Thursday*).
  * Douglass: autobiography (`validation/corpus/douglass_*`, the narrative
    chapters) and speeches (the speeches appended to the same book, and
    *What to the Slave Is the Fourth of July?*).
  * Thoreau: essays and lectures (`public_authors/corpus/thoreau`, *Walden*)
    and travel writing (*Cape Cod*, *The Maine Woods*, *A Week on the
    Concord and Merrimack Rivers*).
* **Published writers in one genre** (for telling writers apart and for the
  short-paper measure): Emerson, Mill, Dickens, Christie, the eight
  `genre_2026-08` authors, Augustine, Boethius, James, Newman, Burke,
  Hamilton.
* **Theology writers**: the public-domain preachers seminary_06, 08, 09, 11,
  plus Edwards (sermons) and Kempis. seminary_07 and 10 (G9P hold-out) and
  the synthetic seminary_01 to 05 are not read. No AI-written paper is read.

Paper size: published and theology texts are cut into consecutive pieces of
about 1,500 words at paragraph breaks, inside one work; a crowd-sourced
paper is one file (about 500 words). At most 8 papers per writer and genre,
spread evenly through the writer's texts.

Writers are split in two halves by `sha256("steady:" + writer) % 2`:
half 0 is the **fit** half, half 1 the **confirm** half.

## What is measured (`study.py`), on each half separately

All on the engine's 0-1 scale, for the 90 habits the evidence page counts
(`evidence.feature_info()` kind `measured`). Writers are grouped into
cohorts of one source and one kind of writing (crowd-sourced academic,
published essay/argument, published narrative, theology); a class writing
one assignment is one cohort.

* `within_var`, `between_var`, `r = between_var / within_var`: from each
  writer's **home-genre** papers only, with the between-writer variance
  measured inside each cohort and pooled (`habit_weights.fit_reference` with
  cohorts). `sd_between = sqrt(between_var)`.
* **Genre shift** `g`: for each writer with two genres, the squared
  difference of their two genre means, less the part their own paper-to-
  paper spread explains (`within_w * (1/n_a + 1/n_b)`, `within_w` the
  writer's own home-genre variance); averaged over writers, floored at 0,
  square-rooted, divided by `sd_between`.
* **Short paper** at 250 and 400 words: each published or theology paper of
  at least 1,000 words also measured on its opening excerpt (whole
  paragraphs, the last one cut at the first sentence end after the word
  count). `bias = mean(excerpt - whole) / sd_between`,
  `noise = sd(excerpt - whole) / sd_between`.
* **Effective separation** under each condition, the same likelihood
  reasoning as `HABIT_WEIGHTS` with the writer's own spread widened by what
  the condition adds:
  `r_genre = between_var / (within_var + (g*sd_between)^2)`,
  `r_short = between_var / (within_var + (bias^2 + noise^2) * between_var)`
  at 250 words, and `r_steady = min(r_genre, r_short)`, used for the ranking.

## Pre-registered criteria (written before any number was computed)

A habit is **steady** when, on the fit half:

* **S, tells writers apart**: `r >= 0.5`;
* **G, holds across genres**: `g <= 0.5` (the same writer moves less than
  half the usual gap between two writers);
* **L, holds on a short paper**: at 250 words `|bias| <= 0.5` and
  `noise <= 1.0`;

and it meets the same three on the confirm half. The shipped steady list is
the habits that pass on both halves. Because the confirm half is used as a
filter, the honest test of the list is step 3 below, on the G9P hold-out,
which this study never reads.

A habit is **not safe on short or genre-shifted papers** when, on both
halves, at least one of: `g > 1.0`, `|bias_250| > 1.0`, `noise_250 > 2.0`.
Its reason is the first that applies, in that order (moves with genre,
pushed one way on short papers, too noisy on short papers). A habit with
`r < 0.1` on both halves is reported separately as **does not tell writers
apart here**, whatever its steadiness.

Reported, not used for selection: the same numbers at 400 words, the genre
shift for crowd-sourced and published writers separately, the shift between
two works of the same genre (Emerson, Mill, Dickens, Christie, Austen, Doyle,
Twain), and how often each habit had nothing to measure in a 250-word
excerpt.

## Step 3: does leaning on steady habits help? (`evaluate.py`)

On the G9P **hold-out** writers only (30 crowd-sourced writers with odd
ids, seminary_07 and 10), 3 past papers each as in G9P, three cells:

* **same length**: the G9P trials (own: another paper by the writer; other:
  a paper by another writer of the same pool);
* **short**: the same new papers cut to their opening 250 words;
* **new genre**: the 8 hold-out writers with a neighbourhood essay; own =
  their essay, other = another hold-out writer's essay (same genre shift,
  different person).

Arms, each scored with the engine (`quantum.scoring.score`, the pilot's
settings, typicality off) or counted from the vectors:

1. **today**: every habit, tier weights;
2. **count steady only**: "habits outside the range" counted over the steady
   habits only (reading only, the score is unchanged);
3. **weight by steadiness**: tier weights times
   `sqrt(r_steady / (1 + r_steady))`, median 1, clipped to [0.25, 2], with
   the sum of squared weights over compared habits kept (the
   `HABIT_WEIGHTS` rule), fitted on both halves of this study.

Reported for each: own papers at "worth a conversation" or higher, other
writers' papers at that level, the AUC separating own from other (deviation,
or share of habits outside), and for the counts the share of own and other
papers at or under the "consistent" bar (90% of 2/(n+1) of the habits
counted). Arm 3 is called a help only if, in the short or new-genre cell,
own papers at "worth a conversation" or higher fall and the AUC does not
drop by more than 0.02, with the same-length cell not worse by more than
2 points on own papers. Arm 2 is called a help if the AUC of the share
outside rises in at least two of the three cells and falls by no more than
0.02 in the third.

## Addendum (2026-12-12, after the study ran, before the hold-out evaluation)

**The pre-registered rule found no steady habit.** On the fit half 2
habits passed all three tests, and neither passed again on the confirm half
(`report_v1.json`, `summary`). The short-paper test is the one almost
nothing passes: at 250 words only 10 habits (fit) and 4 (confirm) of 90
stay within half a writer-gap of bias and one writer-gap of wobble. The
genre test passes about half the habits, telling writers apart about 35.
So, read plainly: **no single habit is steady enough to trust on its own on
a 250-word paper, and about half move with genre** (13 of the 16 two-genre
writers here go from academic papers to an informal description of their
neighbourhood, a large change of register).

The steadiness ranking itself is reproducible: its rank correlation between
the two halves of writers is 0.72. So two things were added **after** seeing
the fit and confirm numbers, and **before** the G9P hold-out evaluation was
run (it had not been opened by this study):

* **Steadiest habits (post hoc).** Habits whose `r_steady` is in the top
  quarter on both halves, that are not on the not-safe list, and whose
  genre shift was actually tested. `theological_register_score` is left out
  on the last point: no genre pair here moves to or from a religious
  subject, so its genre shift of 0 is untested, not steady. 12 habits.
  Arm 2 of the evaluation counts these instead of the (empty) steady list.
* Arm 3 (weight by steadiness) is unchanged: it never used the list.

A pass of either arm on the hold-out is evidence for this post hoc list, not
for the pre-registered one, which stays a negative result.

## Re-running

```bash
.venv/bin/python -m validation.steady_habits.extract --jobs 4   # writes vectors.npz (not committed)
.venv/bin/python -m validation.steady_habits.study              # report_v1.json, original/data/steady_habits_v1.json
.venv/bin/python -m validation.steady_habits.evaluate --jobs 4  # evaluation_v1.json
```
