# Habits no longer compared under the repaired counting, and clearer names (2026-12-23)

This changes `FEATURE_SET=3` ("fs3", the repaired counters), which is off by
default. Live (v1) scores, actions and stored vectors do not change. Some
teacher-facing words change on the live page too.

## The rule used

A habit was dropped only when both were true:

1. The owner had already approved dropping it (2026-12-18 open-questions
   report, or question 5 of the 2026-12-22 fix plan).
2. On counting rules 5 it still failed a check: a planted example came out
   wrong, or it did not agree with the separate reference count in
   `validation/habit_accuracy/whole_paper.py` (104 development papers, bar: rank
   agreement 0.90, and at most 10% of papers on one value).

"Dropped" means listed in `original/features/opportunity.py:SET_ASIDE_V3`. The
habit stays in the vector, so the order never changes. It is left out of the
score, of the list of differences and of the count of habits compared.

## Dropped

| Habit | What failed |
|---|---|
| `breath_group_variance` | Agreement 0.75. It also repeats the mix of short and long sentences (r = 0.95). |
| `metric_flatness_score` | Agreement 0.27. |
| `semantic_field_dispersion` | Agreement 0.78, and it moves with paper length (0.43). |
| `chiasmus_rate` | Agreement 0.25, and 71% of papers read the same value. "The teacher called the student. The student thanked the teacher." reads 1.0; "Ask not what your country can do for you; ask what you can do for your country." reads 0. |
| `citation_density_cv` | Page-only citations such as (44) are not seen. Only 2 of the 104 papers could be measured, so it cannot be checked. |
| `list_marker_preference` | "o" bullets and short-dash bullets are missed. Only 4 of the 104 papers could be measured. |

`sentence_length_variance` was already set aside (2026-12-10).

## Not dropped: waiting for the owner

| Habit | Why it was kept |
|---|---|
| `error_topology_consistency` | Approved for removal, but the repaired counter reads the planted examples correctly. None of the 104 papers had enough comma splices to check it further. |
| `conclusion_strategy_score` | Approved as report-only. It read all 7 planted endings correctly, but agrees only 0.56 with the reference, which is itself a rough cue-word rule. |
| `theological_register_score` | Approved as report-only. Agreement 0.96. Clear uses of Grace or Christian as a person's name are no longer counted (counting rules 6); some are still missed on purpose, so that doctrine is never hidden. It follows the topic of the assignment. |
| `citation_style_consistency` | Approved as report-only. Planted examples correct; 1 paper measured. |
| `source_loyalty_index` | Approved as report-only. Planted examples correct; 2 papers measured. |
| `clausula_type_consistency` | Agreement -0.04, so it looks unreliable, but the approved decision was to keep it. |

## Names

Changed wherever the name is true of the counter that carries it:

| Habit | New name | Where |
|---|---|---|
| `lexical_chain_density` | word overlap between neighbouring sentences | live and fs3 |
| `transition_predictability` | word overlap between neighbouring paragraphs | live and fs3 |
| `paragraph_topic_position` | paragraphs that open with their densest sentence | live and fs3 |
| `stumble_rate_consistency` | mistake rate compared with past papers | live and fs3 |
| `repetition_gap_entropy` | how bunched-up repeated words are | fs3 |
| `filler_hedge_cluster_rate` | softening words piled together | fs3 |
| `paraphrase_density` | credited ideas not in quotation marks | fs3 (the live counter also counts sentences that quote) |

`polysyndeton_ratio` keeps its name; its card now says which lists each
counter counts. The other approved names were already in place, word for word or in
meaning: `that_which_ratio`, `vocabulary_introduction_rate`, `perplexity_proxy`,
`structural_centrist_penalty`, `pronoun_ambiguity_rate`,
`semantic_field_concentration`, `vowel_sonority_ratio`, `latinate_ratio`.

Approved but **not** used, because the counter does something else:

| Habit | Approved name | What it really counts |
|---|---|---|
| `stress_entropy_unigram` | share of syllables carrying a beat | how even the split is; all-beat and no-beat papers read the same |
| `clausulae_consistency` | sentences ending on a beat | how alike the endings are; all-beat and no-beat endings both read 1.0 |
| `catastrophe_index` | paragraphs that end open | the mix of open and closed endings; it reads 0 when every one is open |

## Limits

The checks use published writers and planted examples, not student writing.
Dropping these habits was not shown to catch more papers by another writer. The
ability to tell writers apart moved from AUC 0.838 to 0.830 on the cut-point
study's calibration writers and from 0.862 to 0.867 on the habit-weights study's
writers; neither change was tested for significance.

Measurements stored under counting rules 5 are out of date: a score falls back to
the live measurement until `scripts/backfill_measurements.py` re-measures them.
