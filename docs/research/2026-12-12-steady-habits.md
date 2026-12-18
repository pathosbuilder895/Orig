# Steady habits: which habits hold up on a short paper or a new genre

2026-12-12. Study: `validation/steady_habits/` (README, `report_v1.json`,
`evaluation_v1.json`). Data: `original/data/steady_habits_v1.json`, read by
`original/steady_habits.py`.

**None of this is student writing.** The writers are published authors
(18th to 20th century), adults from a crowd-sourced writing study, and
public-domain preachers.

## The question

Andrew asked whether some of Original's habits stay the same for a writer
when the paper is short or in a different kind of writing, while still
telling writers apart. Those would be the habits a teacher could trust most
when a student hands in a short paper or writes in a new genre (a
description after essays, a story after arguments). Short papers and genre
changes are the two biggest reasons an honest student's paper looks
different from their past papers.

## What was measured

For each of the 90 habits Original compares:

1. **Genre**: 16 writers wrote in two genres (13 crowd-sourced adults who
   wrote academic papers and a description of their neighbourhood;
   Chesterton's essays and novel; Douglass's autobiography and speeches;
   Thoreau's essays and travel writing). How far did each writer move?
2. **Short paper**: 226 published papers of 1,000 words or more were also
   measured on their opening 250 and 400 words. Did the habit move one way
   (bias), and how much extra did it wobble?
3. **Telling writers apart**: 62 writers, 453 papers. How much do writers
   differ, compared with how much one writer's own papers differ?

Every movement is measured in "writer gaps": the usual distance between
two writers on that habit. Moving less than half a writer gap is small;
moving more than one writer gap means the change of genre or length alone
can make a writer look like someone else.

The rules for calling a habit steady were written down and committed before
any number was computed, and writers were split in two halves so a result
had to hold on both.

## Finding 1: no habit is steady on its own at 250 words

By the rules set in advance, **no habit passed** (2 passed on the first
half and neither held on the second). The short paper is the hard part: at
250 words almost every habit wobbles by more than one writer gap, just
because there are few words to count. About half the habits also move with
genre by more than half a writer gap.

In plain terms: on a 250-word paper, a difference on any single habit says
little on its own. Only many habits together carry evidence.

## Finding 2: some habits are clearly steadier than others

The ranking of habits by steadiness held up between the two halves of
writers (rank agreement 0.72). After seeing that the strict rule found
nothing, and before testing anything on the hold-out writers, we listed the
habits in the steadiest quarter on both halves that are not on the not-safe
list. These 12 are the habits that hold up best on a short or new-genre
paper:

| Habit | What it counts |
|---|---|
| clause_depth_mean | depth of sentence structure |
| comma_rate | comma usage |
| quote_rate | use of quotation marks |
| signal_verb_entropy | variety of citing verbs |
| punctuation_diversity | punctuation variety |
| mean_sentence_length | typical sentence length |
| latinate_ratio | words with Latin endings (-ous, -ive) |
| function_word_ratio | small everyday words (the, of) |
| stress_entropy_unigram | balance of stressed syllables |
| semicolon_colon_rate | semicolon and colon usage |
| avg_word_length | average word length |
| perplexity_proxy | rarity of word choices |

This matches the published research: punctuation, sentence shape and the
small everyday words are the habits least tied to topic and genre (Stamatatos
2017; Evert et al. 2017). Theological vocabulary also ranked high, but only
because none of the genre pairs here changed subject to or from religion,
so it was left out.

Even these are steadier, not steady: several still move about one writer
gap with genre (average word length 1.9, sentence length 1.4) and wobble
about one writer gap at 250 words.

## Finding 3: habits that are not safe on short or new-genre papers

60 of 90 habits moved a lot on both halves:

* **Move with genre** (26): contractions (4.4 writer gaps between academic
  writing and an informal description), abstract nouns, I and we, passive
  voice, adverbs, modal verbs, variation in sentence length, sound habits
  (long vowel sounds, syllable rhythm), building on the previous sentence,
  quoting and citing sources.
* **Pushed one way on short papers** (21): vocabulary range (+7.6 writer
  gaps at 250 words) and words used only once (+6.0), variety of grammar
  patterns, variety of letter combinations, how early new words appear,
  linking words, bunching of hedge words, list style, how the conclusion is
  built, spacing of repeated words. These change with length by how they
  are counted, for every writer.
* **Too noisy on short papers** (13): contrast, cause and sequence words,
  certainty words, hedging, questions, comma splices, that versus which.
  These are rare, so a short paper holds too few to count.

13 habits barely tell writers apart on this writing at all, mostly citation
habits (these papers have almost no citations).

## Finding 4: does leaning on the steady habits help?

Tested on writers the study never read (the 32 hold-out writers of the
calibration set, gate G9P), with 3 past papers each. Our scoring reproduced
the recorded G9P run exactly (210 of 210 papers).

**Weighting habits by steadiness** (steadier habits count more, the total
kept the same):

| | Own papers at "worth a conversation" or higher | Other writers' papers at that level | How well own and other papers separate (AUC) |
|---|---|---|---|
| Same length, today | 16.0% | 47.9% | 0.73 |
| Same length, weighted | 20.2% | 63.5% | 0.79 |
| 250-word paper, today | 28.9% | 65.4% | 0.73 |
| 250-word paper, weighted | 23.7% | 74.1% | 0.80 |

The weighting separates a writer's own papers from other writers' papers
clearly better (AUC gain +0.03 to +0.10 on same-length papers and +0.03 to
+0.13 on 250-word papers, 95% intervals by writer), better than the
existing habit weights (0.75 and 0.76). At the setting that flags as many
own papers as today, it catches 58% of other writers' papers instead of 46%
(same length) and 77% instead of 65% (250 words).

But at today's cut points it raises every distance, so on same-length
papers more honest papers reach "worth a conversation" (16% to 20%). By the
rule set before the test, that makes it **not a help yet**. It needs its own
cut points first, chosen on other writers, and then a fresh test.

**Counting only the 12 steadiest habits** for "habits outside the range of
past papers" did **not** help: it separated own from other papers better on
250-word papers (0.74 against 0.69) but worse on same-length papers (0.70
against 0.72) and new-genre papers (0.52 against 0.61). Twelve habits are
too few for a count.

The new-genre test had only 8 writers; nothing can be read from it.

## What this means for a teacher

* On a short paper or a paper in a new kind of writing, punctuation,
  sentence length and structure, word length and the small everyday words
  are the habits most worth looking at. Contractions, I and we, passive
  voice, vocabulary range and words used once are not: they change with the
  kind of paper and its length for everyone.
* No single habit decides anything on a 250-word paper.

## What was built

* `original/steady_habits.py`: `steady_habits()` (the 12 steadiest),
  `not_safe_habits()` (code and plain reason), `steadiness_factor()` and
  `preregistered_steady()` (empty). Report-only, fails closed, only for the
  default measurement. Nothing in the product reads it yet; it is there to
  be wired into a reading or page.
* No score-changing switch was added, because the weighting did not pass
  the rule set for it. `validation/steady_habits/evaluate.py` shows how to
  run it (through the existing `HABIT_WEIGHTS` machinery with a reference
  file built from the steadiness factor).

## Caveats

* Not student writing. Writers are published authors, adult study
  participants and preachers; the 16 two-genre writers are 13 adults
  writing academic papers and a neighbourhood description, and 3 published
  authors.
* Genre shifts for most habits rest on 6 to 10 writers per half; one change
  (academic to informal description) dominates.
* Short papers are openings of longer published texts, not papers written
  short.
* The steadiest list was chosen after seeing the study's numbers; only the
  hold-out test is independent of that choice. The hold-out has now been
  opened once for this work.
* Measured in the default measurement (`v1`) only.
