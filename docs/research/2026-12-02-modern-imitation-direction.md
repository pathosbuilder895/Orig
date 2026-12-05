# Do Claude imitations of modern writers depart in a consistent direction? (2026-12-02)

Report-only research. Changes no score, constant or flag, and no gate reads
it. Original does not claim to detect AI (NORTH_STAR "Not doing now"); this
asks a question about the instrument, not about whether to build a detector.

## The question

On 2026-12-01 an exploratory direction analysis of PR #387's report found
that Claude's imitations of 13 public-domain authors leave the authors' past
papers in a different direction from the authors' own same-length excerpts:
shorter words, more function words, fewer nominalizations and Latin-root
words, less bursty sentence lengths. A leave-one-author-out model told
imitation from excerpt at held-out AUROC 0.886, above every one of 2,000
label shuffles. That analysis was done after the fact, on the same 25
imitations the pattern was first noticed in, so it is a hypothesis; this
study is its first pre-registered test.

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
qualify. Past papers here are short (305-869 words each), far shorter than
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
89 measurements MEASURABLE on `riddell_juola`. That count includes tier 16
(citation habits) only because `validation/measurability.py` marks tier 16
corpus-limited for `plato` and `public_authors` by name and names no
Riddell-Juola limit. In these texts tier 16 is mostly blank (post hoc
check 3), so the 89 are in practice the old authors' 81 plus eight mostly
empty columns.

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

The script reproduces the old analysis's observed figures exactly on its
own data: 14 consistent measurements of 59, held-out AUROC 0.886, 13 of 13
authors with the imitation above every excerpt
(`tests/adversarial/test_modern_direction.py` holds the 14 and their
directions). It does not reproduce the old shuffle nulls or per-tier
results: those are PR #387's (next section), because its own row shuffle
would be too narrow on the old data.

## Answer

**Yes.** Against modern writers' own past papers, Claude's imitations again
leave in a consistent direction that the writers' own same-length text does
not, and word length, function words, nominalizations and burstiness all
move **the same way** as on the old authors. A model trained only on the old
authors still tells the modern imitations from the modern excerpts. So
"plainer words" is not only "a modern writer imitating old prose": it also
shows up when the writer being imitated writes modern prose.

Two qualifications from the post hoc checks. Seven of the 35 measurements
that moved are mostly an artifact of cutting the honest excerpt
mid-sentence; none of the four named measurements is. And for most
writers the honest text probably comes from the same documents as the past
papers, so the separation is likely higher here than it would be against a
student's new assignment.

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
The old column is exploratory (see above); the modern column is the
pre-registered test.

| Test | Old authors (2026-12-01) | Modern writers (this study) |
|---|---|---|
| Writers | 13 (25 imitations, 50 excerpts) | 58 (58 imitations, 116 excerpts) |
| A. Measurements on a consistent side (sign p < 0.05) | 14 of 59 (shuffle 95th 4, max 12) | **35 of 63** (shuffle mean 3.3, 95th 7, max 15; p = 0.0002, none of 5,000 reached 35) |
| B. Leave-one-out AUROC, imitation vs excerpt | 0.886 (shuffle 95th 0.705, max 0.874) | **0.954** (shuffle 95th 0.587, max 0.691; none of 2,000 reached it) |
| B. Imitation above every excerpt of its writer | 13 of 13 authors (imitations' mean) | 52 of 58 writers (shuffle mean 19.3, max 39) |
| B. Same models, imitation vs the uncut text | 0.864 (not length matched) | 0.955 (not length matched) |
| C. Tiers that survive Holm | 6 of 11: t1, t4, t5, t7, t8, t15 (at three past papers alone, 5 of 11: t1, t2, t5, t8, t15) | 11 of 12: every tier but t16, which is uninformative here, not a measured null (mostly blank, post hoc check 3) |
| E. Old-author model on modern writers | n/a | **0.766, transfers** (shuffle 2.5-97.5%: 0.413-0.587); imitation vs uncut chunk 0.706 |

Part of C's widening is power: 58 writers against 13 authors.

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

## Post hoc checks

Chosen after the first run (`modern_direction.post_hoc`, stored as the
report's `post_hoc`; `post-hoc` recomputes it and exits 1 on a difference).
None of this is part of the protocol.

1. **Cut mid-sentence.** The excerpts are cut at the imitation's length, so
   113 of 116 stop mid-sentence, while every imitation ends cleanly. The
   uncut held-out chunks end on a sentence (114 of 116). A leave-one-out
   model trained on imitation vs uncut chunk: AUROC 0.971, imitation above
   both chunks for 55 of 58 writers, and the four named measurements move
   the same way (word length 42 of 57 lower, function words higher for 39
   of 58, nominalizations 42 of 57 lower, burstiness 44 of 55 lower). The
   uncut chunks are longer (551-889 words), so this trades the cut for a
   length difference.

   Per measurement, **28 of A's 35 hold** against the uncut chunk (same
   side, sign p < 0.05). Seven do not: `mean_sentence_length`,
   `pos_bigram_entropy`, `pos_trigram_entropy` (reverses),
   `subordination_ratio`, `filler_hedge_cluster_rate`,
   `arc_resolution_score` and `comma_rate`. For all but `comma_rate`,
   cutting alone moves the writer's own honest text (cut excerpt vs its
   uncut chunk, p <= 0.0005), so those six are mostly the cut, not the
   imitation. The registered model is not a cut detector: applied
   unchanged to the uncut chunks it gives 0.955 (B's row above).

2. **Same document.** The corpus numbers each writer's chunks in order, so
   a held-out chunk numbered next to a past-paper chunk is likely from the
   same document. 41 writers have such a pair. For the other 17 the
   registered models give AUROC 0.995, imitation above both excerpts for
   17 of 17, and all four named measurements the same way (word length 15
   of 16 lower). So there is no sign that adjacency drives the direction.
   But the proxy is weak: 13 of those 17 have a held-out chunk within two
   numbers of a past-paper chunk (15 within three), and documents span
   several ~525-word chunks. For most writers the honest comparator
   probably comes from the same documents as the past papers, which makes
   0.954 likely optimistic next to a student's new assignment on a new
   topic.

3. **Tier 16 is mostly blank here.** Writers with the measurement active
   on any document, of 58: `source_loyalty_index` 0, `ibid_usage_rate` 0,
   `signal_verb_entropy` 8, `citation_density_cv` 9, `block_quote_rate`
   10, `paraphrase_density` 19, `citation_position_pref` 20,
   `signal_verb_assertiveness` 31. None reached A's 60%-of-writers bar.
   So C's t16 row (AUROC 0.499) is a blank tier, not evidence of no
   difference. Without tier 16, B's model gives 0.957 on the remaining 81
   measurements (0.954 with it).

4. **What the imitations do.** A reading of A's per-measurement results;
   the groupings were chosen after seeing them. Per writer, relative to
   the writer's own same-length excerpt, the imitation has:

   - **plainer words:** shorter words, more function and stop words, fewer
     nominalizations, Latin-root words and adjectives, a lower
     noun-to-verb ratio, more adverbs (15 of 58 lower, mean z +1.10
     against -0.08);
   - **less repetition:** higher type-token ratio (mean z +1.22 against
     +0.57) and hapax rate (+1.01 against +0.40), both groups the same
     length; weaker lexical chains (55 of 58 lower, the most consistent
     measurement of all; 52 of 58 against the uncut chunk), fewer
     cohesion devices;
   - **more even rhythm:** lower burstiness, lower breath-group variance,
     more regular breath groups. Cutting does not move burstiness on
     honest text (cut excerpt lower than its uncut chunk for 27 of 55
     writers, p = 1), and against the uncut chunk the imitation is lower
     for 44 of 55. The imitation's sentences are no shorter than the
     writer's (mean sentence length lower than the uncut chunk's for 28 of
     57, p = 1), so the burstiness drop is not a by-product of shorter
     sentences, as PR #387 also concluded for the old authors. (Against
     the cut excerpt mean sentence length looks higher in the imitation,
     but that is the cut: a truncated last sentence lowers the excerpt's
     mean, 49 of 57 writers.)

5. **The all-writer model's largest weights** (description only; with
   correlated measurements a weight's sign is not the measurement's own
   direction): negative on `stress_entropy_unigram`, lexical chain
   density, counter-arguments, cohesion devices, breath-group variance,
   clausulae consistency and punctuation diversity; positive on type-token
   ratio, mean sentence length (partly the cut, check 1) and contractions.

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
- **Same documents.** The honest comparator is likely cut from the same
  documents as the past papers for most writers (post hoc check 2), so
  every separation here is probably optimistic.
- **Counting.** A is one test of a count; the 35 individual measurements
  are read descriptively, not each corrected, and 7 of them do not hold
  against the uncut chunk (post hoc check 1). D is corrected (Holm).
- **Environment.** No `sentence_transformers` in this venv, so tier 10's
  one measurable measurement used its TF-IDF fallback (recorded in the
  report's `meta.semantic_backend`). The old report records no backend,
  so E's one tier-10 column may not be like for like.
- **Fixed seed, one generation.** The 58 imitations were generated once,
  all accepted on the first attempt.

## Reproduce

Recompute the analysis and post hoc checks from the committed scores (each
exits 1 when the stored results differ):

```
.venv/bin/python -m validation.adversarial.modern_direction analyze \
    --report validation/adversarial/reports/2026-12-02_modern_direction.json
.venv/bin/python -m validation.adversarial.modern_direction post-hoc \
    --report validation/adversarial/reports/2026-12-02_modern_direction.json
```

Re-score from scratch into a new file (`collect` also runs the analysis),
then add the post hoc checks to it:

```
.venv/bin/python -m validation.adversarial.modern_direction collect --out rerun.json
.venv/bin/python -m validation.adversarial.modern_direction post-hoc \
    --report rerun.json --write
```

Scoring takes about 1.5 minutes on 8 workers; the analysis's permutation
nulls take a few minutes more.

The column sets are frozen in the script (`REGISTERED_MEASURABLE`) as the
registry had them at `b66c0fc7`, so a later registry change does not move
the registered analysis. If the registry later marks any of them
corpus-limited (as is proposed for tier 16 on `riddell_juola`), both
commands say so and keep them; post hoc check 3 is the result without
tier 16. Any other non-measurable status still stops the run.
