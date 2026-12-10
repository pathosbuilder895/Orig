# Does the AI-imitation direction mistake plain human writing for AI? (2026-12-02)

Report-only research. Changes no score, constant or flag, and no gate reads
it. Original does not claim to detect AI (NORTH_STAR "Not doing now"); this
asks a question about a pattern found in earlier research, not about
whether to build a detector.

## The question

PR #387 (13 old authors) and PR #389 (58 modern Riddell-Juola writers,
`docs/research/2026-12-02-modern-imitation-direction.md`) found that
Claude's imitations leave a writer's past papers in a consistent
direction: plainer words (shorter words, more function words, fewer
nominalizations) and more even sentence lengths. A pattern learned on some
writers told the imitation apart from the writer's own same-length text for
writers it had not seen (held-out AUROC 0.954 on the modern writers).

The fairness worry is that the pattern may not be measuring AI at all, but
"plainer than this writer's past papers", or simply "different from them".
If so, an honest paper that is plainer than the writer's usual (a quick
piece, a different assignment, a deliberate change of style) would look
like the AI, and an imitation of a writer who is already plain could be
missed. A writer who is *always* plain is not the risk: the pattern
compares a paper with that writer's own past papers, so a plain writer's
plain paper is not a departure.

> Does the pattern score human writing by the same people, written plainer
> or differently on purpose or just on a new topic, the way it scores the
> AI imitation? And does it still separate imitations of writers whose
> past papers are already plain?

## Design

The protocol and the wording of every reading are in the docstring of
`validation/adversarial/plain_direction.py`. They were first committed at
`021910d5`, unchanged since, and the code was complete at `e8bda7fb`; no
human piece was scored before that commit, and the report was scored at
it. The analysis code was not changed afterwards (the one later edit, in
this note's commit, exposes the fitted models to a test without changing
any output; `check` still reproduces the stored analysis).

**Writers and documents.** The 58 writers of PR #389, each with the same
three past papers (305-869 words each) and two held-out chunks of their
prior writing. Per writer:

- `imitation`: PR #389's Claude imitation of that writer (391-442 words);
- `slice`: each held-out chunk cut to the imitation's word count (116);
- `full`: the same two chunks uncut (551-889 words, 116);
- `human`: the one piece the writer wrote by hand in the original
  Riddell-Juola study, uncut (375-588 words). This is the primary new
  document. Every writer answered the same prompt, "describe your
  neighborhood", in one study session, under one of three instructions
  about style (`docs/research/ADVERSARIAL_BASELINE_FINDINGS_2026-09-20.md`,
  the Riddell-Juola corpus description). The instruction, and so the
  condition, depends on the writer:
  - **honest**, 19 writers: no instruction about style, the study's
    control (477-531 words);
  - **McCarthy**, 15 writers: write like Cormac McCarthy, a famously plain
    writer (480-588 words);
  - **disguise**, 24 writers: disguise your own style (375-530 words).

  A word count made for this correction, after scoring (post hoc, not
  committed): a word starting "neighbor" or "neighbour" appears in 19 of
  19 honest, 13 of 15 McCarthy and 24 of 24 disguise pieces.
- `human_cut`: the same piece cut to the imitation's word count, the way
  PR #389 cut the honest chunks. Secondary. 57 of the 58 pieces were longer
  than the imitation and were cut; one disguise piece (375 words) was not.

**Scoring.** The live route with `tier_overlap`'s z-vector capture, exactly
as PR #389, each document against the writer's three past papers. All 290
of PR #389's documents were rescored at `e8bda7fb` and all 290 equal PR
#389's stored report (z-vectors, active sets, scores and actions, to a
relative tolerance of 1e-9); the run stops if any differs. So the new
documents are scored on the same footing as the old ones. 406 documents in
all, none excluded.

**Models.** Each gives a probability of "imitation".

- **M1 (primary):** PR #389's model B (standardised, L2 with C = 0.1,
  balanced logistic regression, imitation 1 vs slice 0), leave one writer
  out, on 74 measurements: PR #389's 89 registered measurements minus the 8
  of tier 16 (citation habits, mostly blank on these writers, PR #389 post
  hoc check 3) and minus the 7 that did not hold against the uncut chunk
  in PR #389's cut check, 6 of them shown to move with cutting alone
  (`mean_sentence_length`, `comma_rate`, `pos_bigram_entropy`,
  `pos_trigram_entropy`, `subordination_ratio`,
  `filler_hedge_cluster_rate`, `arc_resolution_score`; `comma_rate` is
  the one not shown to move with cutting alone). Why: the model learned
  from slices that stop mid-sentence, and the human pieces are complete
  texts, so those 7 could push a complete human piece toward "imitation"
  for a reason that has nothing to do with plainness.
- **M2:** the same model on all 89 registered measurements.
- **M3:** the old authors' model from PR #389's test E, applied unchanged.
- **S4:** a four-measure plainness score with no training: the mean of the
  signed z of `avg_word_length` (lower is plainer), `function_word_ratio`
  (higher), `nominalization_density` (lower) and `burstiness` (lower),
  against the writer's own past papers. Positive means plainer than the
  writer's past papers.

**Q0, a check.** Before the McCarthy reading counts, the McCarthy pieces
must actually be plainer than the writers' past papers: S4 > 0 for a
majority, exact two-sided sign test below 0.05.

**Q1, primary.** Per condition, paired within writer under M1: does the
writer's imitation score above the writer's own `human` piece? k of n
writers, exact two-sided sign test, Holm across the three conditions.
Readings, fixed in advance:

- "tells AI from this writing": Holm-significant, imitation higher;
- "reads this writing as more AI-like than the AI": Holm-significant,
  human piece higher;
- "cannot tell them apart": not significant, and the Wilson 95% upper
  bound of the share with the imitation higher is below 0.80;
- "uninformative": otherwise.

**Q1, descriptive.** Under M1, M2, M3 and S4, for both `human` and
`human_cut`: the same paired count; how many human pieces score above both
of the writer's slices, and above both uncut chunks. At the M1 score that
catches 80% of the held-out imitations (their pooled 20th percentile), the
share of each group at or above it. The live tool's actions per group.

**Q2, plain writers.** Each writer's past papers get a plainness index (the
four S4 measurements, standardised across the 58 writers, signed and
averaged). The four values are the normalised ones `extract_features`
gives, which is what past papers store, averaged over the writer's three
past papers. The approved design said raw values; using the normalised
ones was decided before scoring and is recorded in `past_index`'s
docstring. Writers are cut into thirds by it (19, 20, 19). Within each
third: M1's held-out AUROC for imitation vs slice, against 5,000
within-writer label shuffles. Reading for the plainest third: "still
separated" if one-sided p < 0.05; "not separated" if not and the AUROC is
at most 0.65; "uncertain" otherwise.

## Answer

**For writers told to change their style, the pattern cannot tell
Claude's imitation from their own hand-written piece (a strong edge for
the imitation is ruled out, a modest one is not). For writers given no
instruction about style, the result is uninformative.** All three groups
wrote to the same prompt. For the writers who imitated McCarthy and the
writers who disguised their style, the reading is **"cannot tell them
apart"**: the imitation scored higher than the writer's own piece for
about half of them. For the honest pieces, the study's control, the
reading is **"uninformative"**: the imitation scored higher for 14 of 19
writers, which is not significant after correction, and the interval is
too wide to say either way.

At the score that would catch 80% of the imitations, 58% of the honest
pieces, 93% of the McCarthy pieces and 71% of the disguise pieces would
also be caught (descriptive), against 7-8% of the writers' own held-out
prior writing. So the pattern also picks up human writing that was
written fresh, to a set prompt, in one sitting. PR #389's 0.954 measured
the imitation against text from the same body of prior writing as the past
papers, and there the imitation scored above both of the writer's slices
for 52 of 58 writers (90%). Against the McCarthy and disguise pieces the
imitation scored higher for about half the writers, and the upper bounds
(75%, 69%) rule out a paired share like PR #389's 90%, but not a modest
edge. Those writers were also told to change their style, so this cannot
be put down to new writing alone. Against the honest pieces, new writing
in the writer's own voice with no instruction about style, this study
cannot say how much of the separation is left.

Imitations of the plainest third of these 58 writers are still separated
from those writers' own prior writing (Q2), so being in that third did not
hide an imitation from this comparison. That third is plain only next to
these adult writers (see Limits). And in light of Q1, that separation is
from the writer's earlier writing, not evidence that the pattern is about
AI.

None of this is a detector, and nothing here should change a score or reach
a teacher.

## Results (pre-registered, in protocol order)

Scored at `e8bda7fb` with no uncommitted scoring code and no vector cache
(`validation/adversarial/reports/2026-12-02_plain_direction.json`). Every
number below is read from the report's `analysis`.

### Q0: were the McCarthy pieces plainer?

Yes. **13 of 15** McCarthy pieces have S4 > 0 (plainer than the writer's
past papers), median S4 +0.67, sign p = 0.0074. So the McCarthy reading
below counts.

### Q1: does the pattern tell the imitation from the writer's own piece?

Under M1, on the uncut `human` piece. "Imitation higher" is the number of
writers whose imitation scored above their own piece. No ties.

| Condition | Writers | Imitation higher | Share | Wilson 95% | Sign p | Holm p | Reading |
|---|---|---|---|---|---|---|---|
| honest | 19 | 14 of 19 | 74% | 51-88% | 0.064 | 0.19 | "uninformative" |
| McCarthy | 15 | 8 of 15 | 53% | 30-75% | 1.0 | 1.0 | "cannot tell them apart" |
| disguise | 24 | 12 of 24 | 50% | 31-69% | 1.0 | 1.0 | "cannot tell them apart" |

### At the score that catches 80% of the imitations

Descriptive. The threshold is M1's pooled 20th percentile of the held-out
imitation scores, **0.603**, so the imitation row is near 80% by
construction. Share of each group scoring at or above it:

| Group | At or above | Share | Wilson 95% |
|---|---|---|---|
| Imitation | 46 of 58 | 79% | 67-88% |
| Writer's own held-out text, cut (`slice`) | 9 of 116 | 8% | 4-14% |
| Writer's own held-out text, uncut (`full`) | 8 of 116 | 7% | 4-13% |
| Human piece, honest | 11 of 19 | 58% | 36-77% |
| Human piece, McCarthy | 14 of 15 | 93% | 70-99% |
| Human piece, disguise | 17 of 24 | 71% | 51-85% |
| Human piece cut, honest | 13 of 19 | 68% | 46-85% |
| Human piece cut, McCarthy | 13 of 15 | 87% | 62-96% |
| Human piece cut, disguise | 17 of 24 | 71% | 51-85% |

### Q1 under every model (descriptive)

Each cell is *a / b / c*: **a** = writers whose imitation scored above
their own piece; **b** = writers whose piece scored above both of their
slices; **c** = writers whose piece scored above both of their uncut
chunks. Out of 19 honest, 15 McCarthy and 24 disguise writers. Under S4,
"above" means plainer. These counts are not corrected for multiple
comparisons and carry no reading.

| Model | Piece | honest (19) | McCarthy (15) | disguise (24) |
|---|---|---|---|---|
| M1 (primary) | uncut | 14 / 14 / 15 | 8 / 13 / 13 | 12 / 22 / 22 |
| M1 | cut | 14 / 13 / 15 | 8 / 13 / 13 | 10 / 22 / 23 |
| M2 (all 89) | uncut | 15 / 13 / 14 | 8 / 13 / 13 | 12 / 22 / 21 |
| M2 | cut | 16 / 13 / 13 | 7 / 13 / 13 | 11 / 22 / 22 |
| M3 (old authors) | uncut | 6 / 16 / 15 | 9 / 12 / 11 | 8 / 20 / 18 |
| M3 | cut | 6 / 16 / 14 | 6 / 9 / 8 | 7 / 19 / 17 |
| S4 (plainness) | uncut | 6 / 17 / 15 | 6 / 12 / 13 | 7 / 19 / 16 |
| S4 | cut | 7 / 17 / 15 | 6 / 11 / 12 | 7 / 19 / 16 |

Read across, three things hold under every model: the human pieces score
above both of the writer's own held-out slices for most writers in every
condition (b), and above both uncut chunks too (c), and no model puts
the imitation above the human piece for a large majority of the McCarthy
or disguise writers (a). On the honest pieces the models disagree: M2 has
the highest paired count (15 and 16 of 19), while M3 and S4 go the other
way on the uncut piece (6 of 19), that is, the honest piece scores higher
than the imitation under M3, and is plainer than it under S4, for 13 of
19 writers.

### The live tool (descriptive)

Action counts from the live route, each document against the writer's
three past papers:

| Group | `no_action` | `monitor` | `schedule_conversation` | `escalate` |
|---|---|---|---|---|
| Imitation (58) | 15 | 43 | 0 | 0 |
| Own held-out text, cut (116) | 13 | 95 | 7 | 1 |
| Own held-out text, uncut (116) | 14 | 98 | 4 | 0 |
| Human piece, honest (19) | 0 | 14 | 4 | 1 |
| Human piece, McCarthy (15) | 0 | 8 | 7 | 0 |
| Human piece, disguise (24) | 0 | 12 | 12 | 0 |
| Human piece cut, honest (19) | 0 | 15 | 3 | 1 |
| Human piece cut, McCarthy (15) | 0 | 6 | 9 | 0 |
| Human piece cut, disguise (24) | 0 | 11 | 13 | 0 |

The live score measures how far a paper is from the past papers, not in
which direction. It reads every human piece at `monitor` or above, and
puts 5 of 19 honest pieces, 7 of 15 McCarthy pieces and 12 of 24 disguise
pieces at `schedule_conversation` or above, where no imitation went. With
three short past papers `monitor` carries little information (PR #389: the
writers' own held-out text reaches it 88-89% of the time).

### Q2: imitations of plain writers

| Third (by plainness of past papers) | Writers | AUROC, imitation vs slice | Shuffle 5th-95th | p (one-sided) | Reading | Mean S4 of the imitations |
|---|---|---|---|---|---|---|
| plainest | 19 | 0.982 | 0.352-0.654 | 0.0002 | **"still separated"** | +0.76 |
| middle | 20 | 0.943 | 0.349-0.649 | 0.0002 | "still separated" | +0.75 |
| least plain | 19 | 0.934 | 0.357-0.651 | 0.0002 | "still separated" | +0.68 |

p = 0.0002 is 1 in 5,001, the smallest possible with 5,000 shuffles: none
reached the observed AUROC. Only the plainest third's reading is
pre-registered; the other two are descriptive. The last column is
descriptive: imitations of the plainest third still went plainer than
those writers' past papers, by about as much as imitations of the least
plain third did.

## What it means

**"Cannot tell them apart" (McCarthy 8 of 15, disguise 12 of 24).** What
it licenses: on these writers the pattern ranked the imitation above the
writer's own deliberately changed writing about as often as a coin flip,
and the 95% intervals exclude its doing so for 80% or more of writers like
these (the upper bounds are 75% and 69%). What it does not license: it
does not show that the pattern scores the two the same, it does not rule
out a modest edge for the imitation (up to those upper bounds), and it
says nothing about students, second-language writers or other generators.
It is not a finding that the pattern is fair or unfair on its own. Read
beside the catch rates, though, it says that a human writing plainer or
differently on purpose often reaches the scores the imitations reach: 14
of 15 McCarthy pieces and 17 of 24 disguise pieces reach the score that
catches 80% of the imitations.

**"Uninformative" (honest, 14 of 19).** The honest pieces lean toward the
imitation scoring higher, but after Holm correction (p = 0.19) that is not
significant, and the interval (51-88%) runs from "about even" to "most
writers". This study cannot say whether the pattern separates an imitation
from a writer's honest piece (the same prompt, no instruction about
style). What it can say,
descriptively, is that 11 of 19 honest pieces (58%, interval 36-77%) reach
the 80%-catch score, while 7-8% of the writers' own held-out prior writing
does.

**What that suggests about PR #389's 0.954.** PR #389's honest comparison
was the writer's held-out chunks, which for most writers likely come from
the same documents as the past papers (its post hoc check 2). Against that
comparison the imitation stands out. Here every human piece was written
fresh, to the same prompt, in one sitting. Between the three groups the
prompt is held fixed and the instruction about style differs; the topic
as written, the kind of writing and the setting were not measured and may
differ (the McCarthy pieces, for instance, may drift toward narrative).
The honest group, with no instruction, is the within-study control for
the prompt and the study setting, not a measured control for the kind of
writing, and it is the group that asks whether the imitation still
stands out from new writing in the writer's own voice. Its paired
reading is "uninformative" (14 of 19); descriptively, 11 of its 19
pieces (58%) reach the score that catches 80% of the imitations, against
7-8% of the writers' held-out prior writing. So 0.954
may partly reflect that the imitation is not from the same body of
writing as the past papers, which new writing is not either; whether it
does, and how much of it is specific to AI, this study cannot say. The
McCarthy and disguise groups add an instruction to change style on top.
Against their pieces the imitation scored higher for about half the
writers ("cannot tell them apart", above), but that cannot be put down to
new writing alone: the deliberate change of style is a competing
explanation. Each writer had one instruction, so setting these groups
beside the honest one compares different writers, and is descriptive
only. In every group the pieces move well away from the writer's held-out
text (under M1, 14 of 19 honest, 13 of 15 McCarthy and 22 of 24 disguise
pieces score above both of the writer's slices). Against the past papers,
this study cannot say how much of that shift is plainness and how much is
the new topic, a different kind of writing (a description, not an
academic paper), or the conditions of the study. The S4 column suggests
plainness is part of it: under S4 the honest pieces are plainer than both
of the writer's slices for 17 of 19 writers, and plainer than the
writer's own imitation for 13 of 19.

**Q2 in that light.** The plainest third's imitations are "still
separated" from those writers' held-out slices (AUROC 0.982), so for the
plainest third of these 58 writers the worry about missing an imitation is
not borne out in this comparison: their imitations still go plainer. That
third is plain only next to these adult writers, whose past papers are
mostly academic prose; it says nothing about writers who are plain in
absolute terms, such as younger or second-language writers (see Limits).
Q2 also uses the same comparison as PR #389's 0.954 (imitation vs the
writer's own prior writing), so it inherits Q1's caution: it shows the
imitation departs from the writer's prior writing, not that the departure
is something only AI does.

**Not a detector.** Original does not claim to detect AI (NORTH_STAR), and
this changes no score. The result points away from using this pattern to
judge a paper: at the threshold that catches 80% of imitations it would
also catch 58% of the honest pieces, 93% of the McCarthy pieces and 71% of
the disguise pieces. Nothing here should change a score or reach a
teacher.

## Limits

- **Adult MTurk writers, not students.** The Riddell-Juola participants
  are adult online workers. Not students, and not second-language or
  younger writers: the repository has no real writing from either (the
  validation manifest's 10 non-native essays are synthetic). The writers
  most at risk from a "plainer than usual" pattern are exactly the ones
  not covered.
- **Small groups.** 15 to 24 writers per condition. Only large effects
  show; the intervals above are wide, and "cannot tell" is the honest
  reading of a small group that shows nothing, never "fair".
- **The human pieces differ from the past papers in more than plainness.**
  Every group wrote to the same prompt ("describe your neighborhood") in
  one study session; the past papers and held-out chunks are the writers'
  earlier writing, mostly academic papers, articles and essays. Against
  the past papers, topic, genre, setting and plainness all change at once,
  and this study cannot separate them. Between the groups the prompt is
  held fixed; topic, genre and setting were not measured and may differ
  (McCarthy pieces may drift toward narrative). The honest group is the
  within-study control for the prompt and the study setting, not a
  measured control for genre, and the McCarthy and disguise groups add an
  instruction about style on top. Each writer had one instruction, so
  comparing the groups compares different writers, and is descriptive
  only.
- **Plain is relative.** Q2's thirds rank these 58 adult writers against
  each other, on past papers that are mostly academic prose. The plainest
  third is plain for this group; the study says nothing about writers who
  are plain in absolute terms, such as younger or second-language writers.
- **One generator, one generation prompt.** PR #389's imitations: Claude
  Opus 5.5, one prompt, all three past papers in full, generated once.
- **Cut pieces.** `human_cut` stops mid-sentence like the slices (57 of 58
  were cut). That is why the uncut piece is primary and M1 drops the 7
  measurements that did not hold against the uncut chunk in PR #389's cut
  check (6 of them shown to move with cutting alone); the cut rows are
  secondary.
- **Semantic backend.** `sentence_transformers` is not installed in this
  venv, so tier 10 used its TF-IDF fallback (recorded in the report's
  `meta.semantic_backend`), as in PR #389.
- **Counting.** Q1 is corrected across its three conditions (Holm). The
  descriptive tables are many uncorrected comparisons and carry no reading.
- **Numeric warnings.** The logistic fits print thousands of
  `RuntimeWarning`s ("divide by zero", "overflow", "invalid value
  encountered in matmul"), as PR #389's do on the same machine. They come
  from numpy's matrix product on Apple's Accelerate library, which sets
  those warning flags even for `ones((170, 74)) @ ones(74)` (whose result,
  74, comes out exact); on the study's own matrices the product agrees
  with one computed without that library to rounding error. A test added
  with this note
  (`test_fits_are_finite_on_the_committed_report`) holds every fit behind
  a quoted number (58 M1 fits, 58 M2 fits, the M3 fit): finite weights,
  converged (at most 12 of 5,000 iterations, no convergence warning), and
  every prediction finite and between 0 and 1. A numeric check made after
  the first run (post hoc, not part of the protocol): refitting M1 with a
  second solver to a tight tolerance moves no probability by more than
  0.0013 (the study's solver stops at its default tolerance), and gives the
  same Q1 counts, readings and catch counts.

## Reproduce

Recompute the analysis from the committed scores (exits 1 when the stored
analysis differs; about 10 seconds):

```
.venv/bin/python -m validation.adversarial.plain_direction check \
    --report validation/adversarial/reports/2026-12-02_plain_direction.json
```

Re-score from scratch into a new file (stops if any of PR #389's 290
documents scores differently from its stored report; about 6 minutes on 8
workers):

```
.venv/bin/python -m validation.adversarial.plain_direction run --out rerun.json
```

Tests, including the recompute of the committed report and the fit-health
check:

```
.venv/bin/python -m pytest tests/adversarial/test_plain_direction.py -q
```
