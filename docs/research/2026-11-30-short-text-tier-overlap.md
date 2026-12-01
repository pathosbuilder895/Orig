# What AI imitations and the authors' own short excerpts have in common (2026-11-30)

Report-only. Changes no score, constant or flag, and no gate reads it.

## The question

Gate G-A2, length matched (2026-11-20 addendum of
`ADVERSARIAL_BASELINE_FINDINGS_2026-09-20.md`), found that Claude's ~650-word
imitations of published authors and the same authors' own held-out writing
cut to the same length are both flagged by the live path, and that the score
does not tell them apart (AUROC 0.27 / 0.35 / 0.43 at N=3/5/10). Both groups
are far from the authors' past papers. This note asks what they have in
common: which tiers and measurements carry that distance, and by how much,
next to the same held-out documents at full length. It also asks where the
two short groups differ.

## What was scored

`validation/adversarial/tier_overlap.py` scores three groups on G-A2's live
path and flags (`report.LIVE_SCORING_ENV`, API route), against the same
baselines:

| Group | Documents | Words |
|---|---|---|
| AI imitation (the `llm_imitation` cells) | 25 | 583-722 |
| Honest, same length (`genuine_slice`: held-out documents cut to the imitation's word count) | 50 | 583-722 |
| Honest, full length (the same held-out documents uncut) | 50 | 2,500-19,372 |

For every document it records the route's own z-vector and each
measurement's share of the score's `rms_z` squared. Both are captured from
inside the route's scoring call; the capture only records. A z is the
document's value minus the past papers' mean, divided by their spread. The
spread is floored at 0.15/sqrt(N) (0.087 at N=3), and z is capped at 4, as
the score caps it. Between 52 and 73 measurements are active per document
(median 65).

All 125 scores are identical to the 2026-11-20 G-A2 report. They were scored
cold (no vector cache) at main `7ada859d`, with no uncommitted scoring code.
The report is `validation/adversarial/reports/2026-11-30_tier_overlap.json`.

Only measurements that are MEASURABLE on `public_authors`
(`validation/measurability.py`) are aggregated. Tier 16 (citation habits) is
corpus-limited there and `catastrophe_index` is structurally blank. The score
still uses them, so their part of the distance is reported apart, as "not
measurable here": 1.6% of the distance for the imitations, 3.7% for the
same-length excerpts and 11.2% for the full-length documents.

## Results

| | AI imitation | Honest, same length | Honest, full length |
|---|---|---|---|
| Median `rms_z` (overall distance) | 1.69 | 1.83 | 1.12 |
| `monitor`+ | 100% | 100% | 70% |
| `schedule_conversation`+ | 56% | 74% | 14% |

The full-length rates count each held-out document once per N it is scored
at (three times for the cross-work victims).

Mean |z| over each tier's measurable, active measurements, with that tier's
share of the distance in brackets:

| Tier | AI imitation | Honest, same length | Honest, full length |
|---|---|---|---|
| 1 Basic word use, sentence length | 1.38 (10.2%) | 1.45 (10.2%) | 0.88 (8.6%) |
| 2 Linking words, paragraphs | 1.45 (7.5%) | 1.62 (7.3%) | 0.94 (6.3%) |
| 3 Stance and argument | 1.02 (6.2%) | 1.06 (4.8%) | 0.66 (5.7%) |
| 4 Punctuation | 1.08 (10.3%) | 1.33 (12.2%) | 0.91 (13.4%) |
| 5 Grammar mix | 1.45 (14.0%) | 1.36 (10.9%) | 0.79 (10.0%) |
| 6 Small habits | 1.57 (13.3%) | 1.82 (15.8%) | 1.14 (15.2%) |
| 7 Predictability, rhythm | 1.19 (7.1%) | 1.16 (5.6%) | 0.72 (5.9%) |
| 8 Stress patterns | 0.94 (2.5%) | 0.72 (1.7%) | 0.65 (3.3%) |
| 9 Argument moves (one measurement) | 2.27 (2.7%) | 2.10 (2.2%) | 0.42 (0.4%) |
| 10 Meaning spread (active on 1-2 documents per group) | 0.44 (0.1%) | 0.16 (0.0%) | 0.11 (0.0%) |
| 13 Sentence-ending rhythm | 0.89 (5.9%) | 1.06 (6.9%) | 0.55 (5.7%) |
| 14 Error patterns | 1.41 (11.5%) | 1.83 (12.9%) | 0.87 (8.9%) |
| 15 Vocabulary architecture | 1.06 (7.2%) | 0.98 (6.1%) | 0.66 (5.4%) |

### 1. Same places, same proportions; the short documents sit further out

The imitations and the same-length excerpts draw their distance from the
same tiers in about the same proportions. Both sit further from the past
papers than the full-length documents in nearly every tier: pooled, the
ratio of mean |z| runs from 1.1 to 2.1 (15 of the 22 ratios for tiers 1-8 and
13-15 fall between 1.5 and 2), and argument moves sit about 5 times as far.
The size of the gap differs between the two victim sets. For the six
cross-work victims the ratios run from 0.9 to 1.8 (the excerpts' stress
patterns are slightly closer to the past papers than the full documents').
For the seven plain-manifest victims they run from 1.2 to 3.1. Only the
direction holds everywhere. Median `rms_z` is 1.5 (imitation) and 1.6
(excerpts) times the full-length value pooled, 1.4 and 1.5 for the
cross-work set, and 1.7 and 1.9 for the plain-manifest set.

### 2. Measurements that read differently on any short text

Eight measurements meet a rule chosen after looking at the data (it is coded
in the module as `standouts`). In each victim set separately, the
imitations' and the excerpts' mean z are on the same side of the past
papers and at least 1 away, while the full-length documents' mean z is
within 0.5. "Same side" counts the (victim, N) pairs, among those where the
measurement is active, in which the imitation and that victim's excerpts
sit on the same side of the past papers' mean.

| Measurement (tier) | AI imitation z | Honest same-length z | Honest full z | Same side |
|---|---|---|---|---|
| Share of words used only once, `hapax_legomena_rate` (1) | +2.31 | +2.94 | +0.12 | 21/21 |
| Where comma splices fall, `error_topology_consistency` (14) | +2.23 | +2.17 | +0.33 | 23/25 |
| Variety of argument moves, `structural_centrist_penalty` (9) | -2.27 | -2.10 | +0.18 | 23/23 |
| Cohesion devices, `cohesion_device_ratio` (2) | -2.18 | -2.16 | -0.01 | 20/23 |
| Character-pattern variety, `char_trigram_entropy` (4) | -1.73 | -1.20 | +0.10 | 8/8 |
| Grammar-pattern variety, `pos_trigram_entropy` (5) | -1.69 | -1.41 | +0.07 | 16/16 |
| Hedge clustering, `filler_hedge_cluster_rate` (7) | -1.64 | -1.71 | -0.08 | 19/25 |
| Discourse markers, `discourse_marker_density` (2) | +1.31 | +1.65 | +0.04 | 9/10 |

In the plain-manifest set three of the eight rest on few imitations, each
from a different victim: discourse markers on 1, character-pattern variety
on 2 and words used only once on 3. The other five rest on 4 to 7 there
(`summary.standouts.n_by_set` in the report).

Together they carry 19.4% of the imitations' distance and 16.3% of the
excerpts'. Of the extra distance over the full-length documents (the
difference in mean `rms_z` squared), they carry 36% for the imitations and
25% for the excerpts. **The rest of the extra is spread across most other
measurements**, each a little further out on a short text.

Why some of them move with length:

- **Words used only once.** A short text has had less room to repeat words,
  so a larger share of its words appear once. This is the textbook length
  effect on vocabulary measures.
- **Where comma splices fall.** It returns a fixed stand-in value of 0.5
  when a text has fewer than two comma splices
  (`original/features/prosodic.py:_error_topology_consistency`). That stand-in
  was returned for 13 of the 25 imitations and 19 of 26 distinct excerpts,
  against 2 of the 12 cross-work full-length documents at N=3. The z here is
  mostly the stand-in compared with real values. It is one of the
  nothing-to-measure measurements the `OPPORTUNITY_MASK` flag does not cover
  yet (CLAUDE.md, that flag's limit h).
- **Variety of argument moves.** It is one minus the share of distinct pairs
  of consecutive sentence moves (`original/features/tier9.py`). There are six
  move types, so at most 36 distinct pairs exist, and in a long text the
  same pairs recur. The distinct share therefore falls as a text grows, and
  the value rises with length. No document took its 0.5 stand-in path (fewer
  than 3 sentences).
- **Hedge clustering** is a Gini coefficient over the gaps between hedges
  (`original/features/tier7.py`). A short text has fewer hedges, and a Gini
  over a few gaps runs low.
- **Character- and grammar-pattern variety** are entropy estimates, which
  read lower on less text. The two cohesion and discourse-marker measures
  were not examined.

Several measurements with a large share of the distance do not meet the
rule, because they are just as far out in the full-length documents
(`sentence_initial_conjunction_rate`, `that_which_ratio`, `comma_rate`,
`comma_splice_rate`) or because only the imitations move
(`adjective_rate`). Abbreviation habits and polysyndeton look shared in the
pooled numbers but do not meet the rule in either victim set.

### 3. Where the imitations differ from the authors' own excerpts

For each measurable measurement active on at least 10 imitations (70 of
them), the module computes how well that measurement's own z separates the
excerpts from the imitations (AUROC of the excerpt above the imitation;
0.5 is chance). Eleven reach 0.8 or more, or 0.2 or less, pooled. Five do so
in both victim sets:

| Measurement (tier) | Pooled | Cross-work | Plain-manifest | Imitations active (cross-work / plain) |
|---|---|---|---|---|
| Stress-pattern variety, `stress_entropy_unigram` (8) | 0.93 | 0.91 | 1.00 | 11 / 2 |
| Word length, `avg_word_length` (1) | 0.91 | 0.90 | 0.96 | 16 / 5 |
| Function words, `function_word_ratio` (1) | 0.09 | 0.07 | 0.14 | 18 / 7 |
| Stress-pair variety, `stress_entropy_bigram` (8) | 0.89 | 0.87 | 1.00 | 14 / 2 |
| Stop words, `stop_word_ratio` (1) | 0.12 | 0.11 | 0.10 | 17 / 7 |

The two stress-pattern measurements' plain-manifest readings rest on 2
imitations from 2 victims against 4 excerpts, so for them "both sets" means
little. Word length, function words and stop words hold on 5 to 7 victims
there.

The other six pooled: `perplexity_proxy` 0.90, `dash_rate` 0.82,
`nominalization_density` 0.82, `latinate_ratio` 0.82, `noun_verb_ratio`
0.82, `adjective_rate` 0.81. Read together, the imitations use more function
and stop words, shorter and fewer Latinate words, fewer nominalizations and
adjectives, fewer dashes and more regular stress than the authors, and they
are more predictable.

The score counts these measurements, but each carries at most about 5% of
the distance (`avg_word_length` 0.9%). The score adds every active
measurement, so the short-text effects above outweigh them.

**These are hypotheses, not findings.** Seventy measurements were tried on
the same 25 imitations they are read on, so the best of them look better
than they are. The pairs reuse documents (18 of the 25 come from six
victims at three N). The pattern may describe one generator. It may also be
an era effect: these authors wrote ornate older prose, and a plainer modern
pastiche of them differs in exactly these ways. A student's own modern
writing may not differ from an AI's in this way at all. Testing it would
take a pre-registered rule scored on fresh imitations, preferably of modern
writers and from more than one generator.

## What it means

1. **The short-paper false alarm is broad, not one broken tier.** A group
   of measurements reads differently on any short text and carries about a
   quarter to a third of the extra distance. The rest is a wider wobble
   across nearly every measurement. Measuring the past papers at the new
   paper's length (`LENGTH_MATCHED_BASELINE`, off) is designed to address
   both at once; it was not run on these documents. Its own study
   (`docs/research/2026-11-14-length-matched-baseline.md` and CLAUDE.md)
   found that it removes false alarms but does not add detection, and it is
   still waiting for a shadow soak on real traffic.
2. **One of the standouts is a stand-in value**: the comma-splice position
   measurement on a text with fewer than two comma splices. It belongs with
   the other nothing-to-measure cases.
3. **The score does not separate AI imitation from the author at the same
   length, but some single measurements did, after the fact.** Whether a
   small, pre-registered set of measurements compared at matched length
   could do it is an open question. It is not a signal to ship.

## Limits

- Published authors, not students: nine 19th- and early 20th-century
  writers, Edwards (18th century), and translations of Augustine, Boethius
  and Kempis (5th, 6th and 15th century). One generator (Claude Opus 5.5)
  and 25 imitations of 13 authors; at N=5 and N=10, six authors.
- The share is of the score's `rms_z` squared, before the trajectory
  adjustment and the mapping to a 0-1 deviation.
- Same-side counts and separation cover only the documents where the
  measurement was active, which is why the denominators differ. Per-set
  counts are stored in the report (`n_by_set`); several plain-manifest
  readings rest on one to three victims, as noted above.
- The stand-in counts come from `extract_raw_features` on the same texts,
  with excerpts de-duplicated across N. The full-length count covers the
  twelve cross-work held-out documents only.
- The excerpts start mid-sentence, and five plain-manifest victims' first
  ~650 words are headings, synopses or verse (2026-11-20 addendum). The
  standouts and the five two-set separators hold in the cross-work set too,
  whose excerpts are continuous prose.
- 11.2% of the full-length documents' distance comes from tier-16 citation
  measurements the validation layer marks as blank on this corpus. Separately,
  `catastrophe_index` is labelled structurally blank there but is active in
  a few cells, so that label may be out of date.

## Reproduce

```bash
.venv/bin/python -m validation.adversarial.tier_overlap collect \
    --out validation/adversarial/reports/2026-11-30_tier_overlap.json
.venv/bin/python -m validation.adversarial.tier_overlap summarize \
    --report validation/adversarial/reports/2026-11-30_tier_overlap.json
```

`summarize` recomputes the summary from the stored documents and exits 1 if
it differs from the stored one.
