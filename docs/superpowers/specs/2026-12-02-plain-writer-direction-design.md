# Does the AI-imitation direction mistake plain human writing for AI? (design, 2026-12-02)

Approved by the owner 2026-12-02. Report-only: changes no score, constant or
flag, and no gate reads it.

## Why

PR #387 (old authors) and PR #389 (58 modern Riddell-Juola writers) found that
Claude's imitations leave a writer's past papers in a consistent direction:
plainer words (shorter words, more function words, fewer nominalizations) and
more even sentence lengths. A pattern learned on some writers separates the
imitation from the writer's own same-length text for unseen writers (held-out
AUROC 0.954 on the modern writers).

The fairness worry: the pattern may be measuring "plainer than this writer's
usual" rather than AI. Then an honest paper that is plainer than the writer's
past papers would be called AI, and an imitation of a writer who is already
plain could be missed. A writer who is always plain is not the risk, because
the pattern compares a paper with that writer's own past papers.

## Goals

1. **Q1, human writing.** Would the pattern score human writing by the same
   people as AI? Each of the 58 imitated writers also wrote one new piece by
   hand in the original study (`corpus/riddell_juola/`):
   - `control`, 19 writers: "describe your neighborhood", no instruction. The
     honest case: their own voice on a new topic.
   - `imitation` (human), 15 writers: imitating Cormac McCarthy, a famously
     plain writer. Humans writing plainer on purpose.
   - `obfuscation`, 24 writers: disguising their own style. Humans changing
     style on purpose.

   Correction 2026-12-02: all three conditions answered the same prompt
   (describe your neighbourhood) under three instructions; see the research
   note.
2. **Q0, check.** Before Q1's McCarthy reading counts, the McCarthy pieces
   must actually be plainer than the writers' past papers.
3. **Q2, plain writers.** Split the 58 writers into thirds by how plain their
   past papers are, and check whether the plainest third's imitations are
   still separated from their own text.

## Non-goals and anti-goals

- No detector, no score change, no flag, no gate. The NORTH_STAR "Not doing
  now" list excludes AI-authorship claims.
- No new AI text and no downloads: everything is already committed.
- Second-language and younger writers are not covered (no real data in the
  repo); the note says so.
- Anti-goal: a reading that calls the pattern "fair" because a small group
  happened not to show an effect. With 15-24 writers per group only large
  effects show; readings must say "cannot tell" or "uninformative" when the
  interval is wide.

## Approaches considered

1. **Apply PR #389's learned pattern to the human pieces (chosen).** It tests
   exactly the model that showed the separation.
2. A four-measure plainness score with no model. Interpretable, but it is not
   what showed the separation, so it is a secondary reading, not the primary.
3. A new AI-versus-human model trained on these pieces. That is building a
   detector (out of scope) and there are too few pieces.

## Design

**Branch.** `claude/plain-writer-direction`, stacked on PR #389
(`claude/modern-imitation-direction`). New module
`validation/adversarial/plain_direction.py`, reusing `modern_direction`'s
selection, scoring, z handling and model fit. Report
`validation/adversarial/reports/2026-12-02_plain_direction.json`; tests
`tests/adversarial/test_plain_direction.py`; research note
`docs/research/2026-12-02-plain-writer-direction.md`.

**Protocol committed before any human piece is scored.** The module docstring
holds the protocol and the readings; committed first, as PR #389 did.

**Scoring.** The live route with `tier_overlap`'s z capture, same three past
papers per writer as PR #389. All of PR #389's 174 cells are rescored at this
branch's head and must equal its stored report (`modern_direction.same_result`
tolerance), so old and new cells are comparable. New cells per writer:
- `human`: the study piece uncut (375-588 words, a complete text). Primary.
- `human_cut`: cut to the imitation's word count, matching how PR #389 cut
  the honest excerpts. Secondary.

**Models.**
- Primary M1: PR #389's model B (standardised, L2 C=0.1, balanced logistic
  regression, imitation 1 vs slice 0), leave one writer out, on PR #389's
  registered riddell_juola columns minus tier 16 (mostly blank there) and
  minus the 7 columns PR #389's cut check found to be artifacts of cutting
  the honest excerpts mid-sentence (`mean_sentence_length`, `comma_rate`,
  `pos_bigram_entropy`, `pos_trigram_entropy`, `subordination_ratio`,
  `filler_hedge_cluster_rate`, `arc_resolution_score`). Reason: the human
  pieces are complete texts, and the slices the model learned from are not,
  so those columns would push a complete human piece toward "imitation" for
  a reason unrelated to plainness.
- Secondary: M2 (PR #389's model B on all registered columns), M3 (the old
  authors' model applied unchanged, PR #389's test E), S4 (four-measure
  plainness: mean of signed z of `avg_word_length` (-), `function_word_ratio`
  (+), `nominalization_density` (-), `burstiness` (-); positive = plainer
  than the writer's past papers; no training).

**Q0 check.** S4 of each McCarthy piece; plainer than usual if S4 > 0 for a
majority passing an exact two-sided sign test at 0.05. If it fails, Q1's
McCarthy reading is "uninformative: the pieces were not plainer".

**Q1 primary statistic (per group).** Paired within writer: does the writer's
imitation score above their own human piece under M1? k of n writers, exact
two-sided sign test, Holm across the three groups. Readings:
- "tells AI from this writing": Holm-significant, imitation higher;
- "reads this writing as more AI-like than the AI": Holm-significant, human
  higher;
- "cannot tell them apart": not significant and the Wilson 95% upper bound of
  the share (imitation higher) is below 0.80;
- "uninformative": otherwise.

**Q1 descriptive.** Under M1, M2, M3 and S4: the same paired count; how many
human pieces score above both of the writer's slices and above both uncut
held-out chunks; and, at the M1 score that catches 80% of the held-out
imitations (pooled 20th percentile), the share of human pieces, slices and
uncut chunks at or above it, with Wilson intervals. The live score's action
rates for the human pieces beside the imitations'.

**Q2.** Plainness of each writer's past papers: the four named features
extracted from the three past papers (raw values, the product's own
extractor), averaged per writer, standardised across the 58 writers, signed
as in S4, averaged. Thirds by that index (19/20/19, ties by writer id).
Within each third: M1's held-out imitation-vs-slice AUROC, against 5,000
within-writer label shuffles of the fixed predictions. Reading for the
plainest third: "still separated" if one-sided p < 0.05; "not separated" if
not and the AUROC is at most 0.65; "uncertain" otherwise. Descriptive: the
other thirds, and S4 of the imitations by third (do imitations of plain
writers still go plainer?).

**Seeds.** `SeedSequence(2026120201)`, spawned per stage.

## Left to the builder

Function boundaries, the report's layout, print formatting, test fixtures.
