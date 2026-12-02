# Do Claude imitations of modern writers depart in a consistent direction? (2026-12-02)

Report-only research. Changes no score, constant or flag, and no gate reads
it. Original does not claim to detect AI (NORTH_STAR "Not doing now"); this
asks a question about the instrument, not about whether to build a detector.

## The question

On 2026-12-01 a direction analysis of PR #387's report found that Claude's
imitations of 13 public-domain authors leave the authors' past papers in a
different direction from the authors' own same-length excerpts: shorter
words, more function words, fewer nominalizations and Latin-root words, less
bursty sentence lengths. A leave-one-author-out model told imitation from
excerpt at held-out AUROC 0.886, above every one of 2,000 label shuffles.

Every one of those authors wrote in the 18th or 19th century, or is an old
translation. Claude writes modern prose. So "plainer words" might only mean
"a modern writer imitating old prose", and against a modern student's past
papers it could vanish or flip. This study asks:

> When Claude imitates a writer whose past papers are modern prose, does it
> depart from those papers in a consistent direction that the writer's own
> honest text of the same length does not? And do word length, function
> words, nominalizations and burstiness move the same way as on the old
> authors, the opposite way, or not at all?

## Design

Fixed in `validation/adversarial/modern_direction.py` and committed
(`b66c0fc7`) before any imitation was generated or scored. The analysis code
was not changed afterwards.

**Writers.** The Riddell-Juola participants (65 MTurk writers, CC0,
`validation/adversarial/corpus/riddell_juola/`). Each one's prior writing,
mostly modern academic papers, articles and essays, is committed in chunks
of 86-889 words. Per writer, chunks are ordered by the sha256 of their text;
the first two chunks of at least 550 words are held out as honest text, and
the next three of at least 300 words are the past papers. 58 writers
qualify. Past papers here are short (300-889 words each), far shorter than
the old authors' (thousands of words).

**Imitations.** One per writer, written by a fresh Claude Code subagent
(`claude-opus-5-5`) from the 2026-11-19 imitation prompt on the writer's
three past papers, asking for about 400 words (600 on the old authors). Dash
markers restored and the 8-gram copy check applied as on the old corpus.
All 58 were accepted on the first attempt: 391-442 words, at most 1.0% of
word 8-grams shared with the past papers. The owner approved sending these
participants' writing to the model. See
`validation/adversarial/corpus/rj_imitations/PROVENANCE.md`.

**Honest comparators.** Each held-out chunk cut to the imitation's word
count (the old study's `genuine_slice`, `cut_words`), and the same chunk
uncut. No excerpt starts on a heading (none of the 116 held-out chunks
opened on one).

**Scoring.** The live route (`report._row`, API path, `LIVE_SCORING_ENV`),
with `tier_overlap`'s capture of each document's z-vector. 58 imitations,
116 same-length excerpts, 116 full-length chunks, each against the same
three past papers.

**Analysis**, on z capped at 4, an inactive measurement set to 0, over the
89 measurements MEASURABLE on `riddell_juola` (tier 16, citation habits, is
measurable here, unlike on the old authors):

- **A. Direction per measurement.** Per writer, the imitation's z minus the
  mean of the two excerpts' z. Two-sided sign test across writers per
  measurement (measurements with a usable difference for at least 60% of
  writers). Statistic: how many reach p < 0.05. Null: which of a writer's
  three documents is "the imitation", permuted within writer, 5,000 runs.
- **B. Leave-one-writer-out logistic regression** (standardised, L2,
  C = 0.1, balanced), imitation vs excerpt, every measurable measurement.
  Pooled held-out AUROC against 2,000 within-writer label shuffles.
- **C. Per tier:** B on one tier at a time, 1,000 shuffles each, Holm
  across tiers.
- **D. The named question:** A's sign test for `avg_word_length`,
  `function_word_ratio`, `nominalization_density` and `burstiness`, Holm
  across the four. "Same" or "opposite" only when significant after Holm;
  otherwise "none". Also all 14 measurements the old analysis found, Holm
  across 14.
- **E. Transfer:** B's model fitted on the 13 old authors only and applied
  unchanged to the modern writers. Above the shuffle null's 97.5th
  percentile "transfers", below its 2.5th "flips", else "does not transfer".
- **Overall:** "consistent direction" if A and B both pass (p < 0.05), "no
  consistent direction" if neither does, "mixed" otherwise.

The script reproduces the old analysis exactly on its own data: 14
consistent measurements of 59, held-out AUROC 0.886, 13 of 13 authors with
the imitation above every excerpt (`tests/adversarial/test_modern_direction.py`
holds the 14 and their directions).

## Answer

**Yes.** Against modern writers' own past papers, Claude's imitations again
leave in a consistent direction that the writers' own same-length text does
not, and word length, function words, nominalizations and burstiness all
move **the same way** as on the old authors. A model trained only on the old
authors still tells the modern imitations from the modern excerpts. So
"plainer words" is not only "a modern writer imitating old prose": it also
shows up when the writer being imitated writes modern prose.

The live score does not use this direction. It reads the imitations as a
little *closer* to the writers' past papers than the writers' own excerpts
(below).

## Results (pre-registered)

Scored at `b66c0fc7` with no uncommitted scoring code and no vector cache
(`validation/adversarial/reports/2026-12-02_modern_direction.json`).
Overall verdict by the protocol: **consistent direction** (A and B both
pass).

Old-author figures are PR #387's, after its review moved the shuffles from
rows to roles (`validation/adversarial/direction.py`,
`reports/2026-12-01_direction.json`): there one excerpt text was scored at
three baseline sizes, and a row shuffle made chance look too narrow. Here
each writer has one baseline size and the 174 imitation and excerpt rows
are 174 different texts, so a row shuffle within writer is a role shuffle.

| Test | Old authors (2026-12-01) | Modern writers (this study) |
|---|---|---|
| Writers | 13 (25 imitations, 50 excerpts) | 58 (58 imitations, 116 excerpts) |
| A. Measurements on a consistent side (sign p < 0.05) | 14 of 59 (shuffle 95th 4, max 12) | **35 of 63** (shuffle mean 3.3, 95th 7, max 15; p = 0.0002, none of 5,000 reached 35) |
| B. Leave-one-out AUROC, imitation vs excerpt | 0.886 (shuffle 95th 0.705, max 0.874) | **0.954** (shuffle 95th 0.587, max 0.691; none of 2,000 reached it) |
| B. Imitation above every excerpt of its writer | 13 of 13 authors (imitations' mean) | 52 of 58 writers (shuffle mean 19.3, max 39) |
| B. Same models, imitation vs the uncut text | 0.864 (not length matched) | 0.955 (not length matched) |
| C. Tiers that survive Holm | t1, t5, t8, t15 (also t4, t7 on all baseline sizes, not N=3 alone) | 11 of 12: every tier but t16 (citations, AUROC 0.499) |
| E. Old-author model on modern writers | n/a | **0.766, transfers** (shuffle 2.5-97.5%: 0.413-0.587) |

**D. The named question** (sign test across writers, Holm across the four;
"median" is the median over writers of imitation z minus excerpt z):

| Measurement | Old authors: imitation | Modern: imitation lower | Median | Holm p | Reading |
|---|---|---|---|---|---|
| `avg_word_length` | lower, 11 of 11 | 44 of 57 (77%, CI 65-86%) | -0.65 | 0.0001 | **same** |
| `function_word_ratio` | higher, 12 of 13 | 17 of 58 (29%, CI 19-42%), so higher in 71% | +0.67 | 0.0022 | **same** |
| `nominalization_density` | lower, 13 of 13 | 42 of 57 (74%, CI 61-83%) | -0.80 | 0.0009 | **same** |
| `burstiness` | lower, 12 of 13 | 43 of 55 (78%, CI 66-87%) | -0.51 | 0.0001 | **same** |

All 14 measurements the old analysis found (Holm across 14): 11 move the
same way (the four above plus `stop_word_ratio`, `latinate_ratio`,
`stress_entropy_bigram`, `breath_group_regularity`, `adjective_rate`,
`noun_verb_ratio`, `perplexity_proxy`), none moves the opposite way,
`counter_argument_ratio` shows no direction (29 of 48 lower, p = 0.19),
and `dash_rate` and `question_ratio` were not measured: fewer than 60% of
writers had a usable difference (most of these writers use neither).

The modern effects are smaller in z units than the old ones (median word
length -0.65 against -1.44, function words +0.67 against +2.34). That fits
part of the old effect being era, but z units are not comparable across the
two studies: there each author had a few long past papers, here three short
chunks, so the spread that divides each z is measured differently.

### What the imitations do, read off the 35 measurements

Descriptive, not a separate test. Per writer, relative to the writer's own
same-length excerpt, the imitation has:

- **plainer words:** shorter words, more function and stop words, fewer
  nominalizations, Latin-root words and adjectives, a lower noun-to-verb
  ratio, more adverbs (15 of 58 lower, mean z +1.10 against -0.08);
- **less repetition:** higher type-token and hapax rates (mean z +1.22
  against +0.57; both groups are the same length), weaker lexical chains
  (55 of 58 lower, the most consistent measurement of all), fewer cohesion
  devices;
- **more even rhythm:** lower burstiness, lower breath-group variance,
  more regular breath groups. The sentences are *not* shorter (mean
  sentence length higher in 37 of 57, mean z +0.01 against -0.20), so the
  burstiness drop is not a by-product of shorter sentences, as PR #387
  also concluded for the old authors.

## Post hoc checks

Chosen after the first run, to rule out two artifacts
(`modern_direction.post_hoc`, stored as the report's `post_hoc`):

1. **Cut mid-sentence.** The excerpts are cut at the imitation's length, so
   113 of 116 stop mid-sentence, while every imitation ends cleanly. The
   uncut held-out chunks end on a sentence (114 of 116). A leave-one-out
   model trained on imitation vs uncut chunk: AUROC 0.971, imitation above
   both chunks for 55 of 58 writers, and the four named measurements move
   the same way (word length 42 of 57 lower, function words higher for 39
   of 58, nominalizations 42 of 57 lower, burstiness 44 of 55 lower). The
   uncut chunks are longer (551-889 words), so this trades the cut for a
   length difference.
2. **Same document.** The corpus numbers each writer's chunks in order, so
   a held-out chunk numbered next to a past-paper chunk is likely from the
   same document. 41 writers have such a pair. For the other 17 the
   registered models give AUROC 0.995, imitation above both excerpts for
   17 of 17, and all four named measurements the same way (word length 15
   of 16 lower). The direction is not a same-document artifact. Chunk
   numbers do not mark document ends, so this is a proxy.

The all-writer model (description only) leans most on
`stress_entropy_unigram`, lexical chain density, counter-arguments,
cohesion devices and breath-group variance (all lower in the imitation),
and type-token ratio, mean sentence length and contractions (higher).

## The live score

Descriptive. Same past papers, same route:

| | Imitation | Excerpt, same length | Uncut chunk |
|---|---|---|---|
| Words | 391-442 | 391-442 | 551-889 |
| Median deviation score | 0.440 | 0.494 | 0.463 |
| `monitor`+ | 74% | 89% | 88% |
| `schedule_conversation`+ | 0% | 7% | 3% |

The deviation score puts the imitation above the writer's own excerpt only
34% of the time (AUROC 0.337). It measures how far, not which way, and on
that the imitations are, if anything, closer. That matches G-A2's
length-matched result on the old authors (AUROC 0.27-0.43). With three
short past papers the honest texts already reach `monitor` 88-89% of the
time, so `monitor` carries little information at this baseline size.

## What this does and does not show

- **One generator, one prompt.** Claude Opus 5.5, told the output was a
  test document, given all three past papers in full. Another model, a
  shorter prompt, or a student who edits the output may move differently.
- **MTurk writers' prior writing, not a class.** Academic papers, articles
  and essays these writers wrote before the study, cut into chunks by the
  corpus's authors. The honest comparator is the same writer's other
  pre-existing writing, which is close to the past papers in kind. An
  honest student who writes plainer than usual (in a hurry, on a different
  assignment, in a second language) would also move "plainer" and was not
  tested. Plainer words and an even rhythm are not, on this evidence, a
  sign of AI that is safe to act on.
- **A direction, not a detector.** Original does not claim to detect AI
  (NORTH_STAR), and this changes no score. Using a direction like this
  would be a product decision and would need, at least: other generators,
  real student submissions, honest writers who simplify, and a false-alarm
  rate measured on them.
- **Counting.** A is one test of a count; the 35 individual measurements
  are read descriptively, not each corrected. D is corrected (Holm).
- **Environment.** No `sentence_transformers` in this venv, so tier 10's
  one measurable measurement used its TF-IDF fallback (recorded in the
  report's `meta.semantic_backend`).
- **Fixed seed, one generation.** The 58 imitations were generated once,
  all accepted on the first attempt.

## Reproduce

```
.venv/bin/python -m validation.adversarial.modern_direction collect \
    --out validation/adversarial/reports/2026-12-02_modern_direction.json
.venv/bin/python -m validation.adversarial.modern_direction analyze \
    --report validation/adversarial/reports/2026-12-02_modern_direction.json
.venv/bin/python -m validation.adversarial.modern_direction post-hoc \
    --report validation/adversarial/reports/2026-12-02_modern_direction.json
```

Scoring takes about 1.5 minutes on 8 workers; the analysis's permutation
nulls take a few minutes more. `analyze` and `post-hoc` exit 1 when the
stored results differ from the recomputed ones.
