# Ignoring topic words before measuring (2026-12-12)

**Short answer: it does not help Original's habits. Nothing was wired.**
A negative result on published prose, fan fiction and adult study
participants, not on student writing.

## The question

When a writer changes subject or genre, Original reads their new paper as
further from their past papers than it should. Stamatatos (2017, "Authorship
attribution using text distortion") hid every word that is not a common
English word before measuring, keeping punctuation, word lengths and the
common words, and his cross-genre attribution improved a lot. Does the same
idea lower Original's honest flags on a topic change?

The study was written down before it was run
(`validation/topic_mask/README.md`, committed in b2f518b before the first
results run). Run it with
`.venv/bin/python -m validation.topic_mask.run --out report.json`
(about 40 minutes; vectors are cached in `/tmp/topic_mask_vectors.json`).
Results: `validation/topic_mask/report_2026-12-12.json`.

## What was tried

The mask (`original/features/topic_mask.py`, not called by any scoring path)
turns every word outside rule D's 166 function words into `x`s of the same
length (`Paul wrote Romans` becomes `Xxxx xxxxx Xxxxxx`). Sixteen habits read
the content words themselves (word variety, rare words, word length, lexical
chains, Latinate words, nominalisations and so on: list V in the README).

| Arm | What changes |
|---|---|
| A | Today: every paper measured as written |
| B | The 16 V habits left out of every comparison |
| Bg | As B, but only when the product's own topic distance is above 0.25 |
| C1 | Every paper, past and new, measured on masked text (the direct Stamatatos copy) |
| C2 | Only the 16 V habits measured on masked text |
| D, Dm | Rule D as it ships, and its masked n-gram term alone (report-only, for comparison) |

## Corpora and trials

Only what is committed (the Lewis/Chesterton corpus that first showed the
problem is not, for copyright reasons):

- **cross_work**: 6 published essayists, 4 past papers from 2 works; the new
  papers come from the same works (same topic) or from 2 other works (cross
  topic; for Chesterton a novel against essays).
- **pan20**: 12 fan-fiction writers; past papers from one fandom, new papers
  from the same fandom or the other.
- **rj** (Riddell-Juola modern adult writers): the 33 derivation writers only
  (the proxy-bands hold-out was not read); 3 past papers; the two nearest and
  two farthest other papers by topic distance.

51 writers. Same-topic: 114 honest papers, 1,380 other-writer papers.
Cross-topic: 126 honest, 1,380 other-writer. Papers about 1,250 words
(shorter for rj). "Flagged" means "worth a conversation" or higher.
Intervals resample writers (1,000 draws).

## Results

The problem is real on these corpora: under today's scoring, 17.5% of
honest cross-topic papers are flagged against 5.3% of same-topic ones, and
AUC falls from 0.844 to 0.724.

Cross-topic cells (the cells the fix is for):

| Arm | AUC | Change in AUC (95% interval) | Honest flagged | Other writers caught |
|---|---|---|---|---|
| A (today) | 0.724 | | 17.5% (22 of 126) | 43.8% |
| B leave out | 0.717 | -0.008 (-0.016 to +0.001) | 24.6% | 54.6% |
| Bg leave out on topic change | 0.724 | +0.000 (-0.001 to +0.001) | 17.5% | 43.8% |
| C1 all masked | 0.692 | -0.032 (-0.060 to -0.007) | 21.4% | 41.0% |
| C2 V habits masked | 0.723 | -0.001 (-0.008 to +0.006) | 19.8% | 46.1% |
| D rule D | 0.894 | +0.170 (+0.131 to +0.213) | 26.2% | 83.1% |
| Dm rule D masked term | 0.847 | +0.122 (+0.063 to +0.183) | | |

Same-topic cells (do no harm):

| Arm | AUC | Change in AUC (95% interval) | Honest flagged | Other writers caught |
|---|---|---|---|---|
| A (today) | 0.844 | | 5.3% (6 of 114) | 41.8% |
| B | 0.825 | -0.018 (-0.026 to -0.012) | 11.4% | 53.0% |
| Bg | 0.844 | +0.000 | 5.3% | 41.8% |
| C1 | 0.825 | -0.019 (-0.046 to +0.008) | 7.0% | 39.2% |
| C2 | 0.833 | -0.010 (-0.016 to -0.005) | 5.3% | 44.5% |
| D | 0.979 | +0.136 (+0.097 to +0.177) | 2.6% | 86.4% |

**Every variant failed its pre-registered criteria.**

- **Leaving the topic habits out (B)** made things worse: more honest
  papers flagged in both cells (cross 17.5% to 24.6%, same 5.3% to 11.4%) and
  a lower AUC. Mean deviation rose for honest and other-writer papers alike
  (cross-topic honest 0.514 to 0.535, other 0.586 to 0.604): the habits left
  out sat, on average, closer to the past papers than the habits that remain,
  so every paper reads further away. The higher catch rate is that same
  shift, not better separation.
- **Leaving them out only on a topic change (Bg)** did almost nothing,
  because the product's topic distance passed 0.25 on 1 of 126 honest
  cross-topic papers. Even between a novel and essays, or between two
  fandoms, the topic measure mostly stays under its own "new topic" line.
  This is the same trap the `TOPIC_VARIANCE_INFLATION` and
  `GENRE_INVARIANT_WEIGHTS_ENABLED` rows warn about.
- **Measuring on masked text (C1, C2)** lowered AUC and raised honest flags
  a little (C1 significantly lower AUC in the cross-topic cell).
- **Rule D** separated writers far better than the habit score in both
  cells (AUC 0.894 cross, 0.979 same), but in the cross-topic cell it flagged
  more honest papers (26.2%) than today's score, so it also fails the honest
  flag criterion. Its masked n-gram term alone reached AUC 0.847. Rule D is
  already shown to teachers as a report-only observation and was never a
  candidate here. Its class here contains the real writer of each
  other-writer paper, which helps it, as it would in a real class.

Per corpus, no masking arm beat today's cross-topic AUC by a clear margin
anywhere (best: C2 on rj, +0.006, interval -0.007 to +0.019).

## Which habits it helps and hurts

From the habit table in the report (honest and other-writer cross-topic
papers, average distance from the writer's past papers in spreads, capped at
6; "separation" is other-writer minus honest).

**The topic habits are not the problem.** Most of them separate writers even
across a topic change, so leaving them out throws away signal:
nominalisation density (separation 0.63), thematic progression (0.58),
average word length (0.52), lexical chains (0.36), paragraph topic position
(0.34), Latinate words (0.29), rare words (0.25). Two did read honest papers
as further than other writers' (vocabulary introduction rate -0.02,
repetition gap entropy -0.22); masking moved both to slightly positive.

**Masking destroys most of them.** On masked text, nominalisation density,
thematic progression, lexical chains, Latinate words, type-token ratio and
theological register become constants (no writer has them active any more);
rare words and character-trigram entropy keep no separation. Average word
length and paragraph topic position do not change at all, by design.

**Masking also breaks habits outside the list.** The word-class tagger cannot
tag `xxxx`, so adjective rate (separation 0.38 to -0.03), passive voice (0.45
to 0.01) and noun-verb ratio (0.41 to 0.16) lose their signal, and the
rhythm habits that count syllables change (clausulae consistency 0.24 to
0.03). That is why C1, which masks everything, is the worst arm.

**What does drive honest cross-topic flags** is register and layout, not
topic words: the habits where honest cross-topic papers sit furthest from
their own past papers are first-person words (1.76 spreads), paragraph length
(1.76), pronoun reference (1.72), that/which (1.61) and adjective rate (1.53).
Masking cannot touch these; a fix for honest flags on a genre change would
have to address them.

## Caveats

- Not student writing: published essayists, fan fiction and adult study
  participants. Students' topic changes may look different.
- The Lewis/Chesterton corpus that showed the worst failure (AUC 0.387) is
  not committed, so the case the idea was aimed at could not be rerun.
- The rj cross-topic cell is "the two farthest papers by topic", a smaller
  shift than a genre change; its honest flag rate was still 24.2% against
  9.1% for the nearest two.
- Several variants were tested on the same trials with no correction for
  multiplicity; with every one failing, that does not change the reading.
- Default scoring settings without a peer pool (no `LLR_ACTION_MODE=gate`
  step-down), the v1 measurement, 3 or 4 past papers.
- The descriptive habit table was recomputed after the run (the first
  version filtered habits by one writer's past papers); the criteria numbers
  did not change.
- An earlier, related study (`docs/research/POSNOISE_DISTORTION_FINDINGS_2026-08-10.md`)
  tried a masked character-model channel and was uninformative for want of a
  cross-genre corpus; this one reaches a verdict, negative, on the corpora
  that are committed.

## What was done

- No production switch was added and no score changed. The mask stays a
  validation tool (`original/features/topic_mask.py`, unused by scoring).
- Rule D's masked n-gram term, which already ships report-only, is the one
  form of topic masking with a measured benefit here.
