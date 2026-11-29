# Pre-registration: rule D on the adversarial battery's cheating tests

| | |
|---|---|
| **Tool** | Claude Code; `validation/adversarial/rule_d_study.py`, with `rule_d_classes.py`, `rule_d_inputs.py`, `rule_d_score.py`, `rule_d_verdicts.py` and `rule_d_opening.py` beside it |
| **Date** | 2026-11-27 (written and committed before the opening) |
| **Question** | On the adversarial battery's own cells for G-A1 to G-A5 (same corpora, victims, baseline sizes N in {3, 5, 10}, seed and documents), does rule D meet the gates' own bars, and how does it compare with the existing scorer re-run on the same cells at the same commit? The case that matters most is G-A4 on the Riddell-Juola corpus: classmates answering the same prompt. |
| **Decision it informs** | If rule D's `G-A4 riddell_juola` reads `pass`, the next proposal is letting it drive the teacher's action, which needs its own gate, a shadow soak and Andrew's approval (NORTH_STAR rule 4). If it reads `fail`, that case is what to fix next. If it reads `uninformative`, the study has not answered the question and the write-up says so; no per-reading result, point estimate or bootstrap interval stands in for the verdict. A pass enables nothing by itself: rule D stays report-only and `RULE_D_OBSERVATION` is unchanged. |

**Study id:** `rule-d-adversarial-2026-11`

**Code commit:** `0dff3116ad8bcd8835382491f03707bd36012394`

The code commit (C) holds the study code, its tests and the existing scorer's run,
`validation/adversarial/reports/2026-11-27_rule_d_study_existing_scorer.json` (SHA-256
`fc3ba639050d5f6f63824d0abd63b3160786d4432943ce65fa51e178b006fc43`, 377,753 bytes, as written
by the run). The next commit (P) adds this note and nothing else. The design is
`docs/superpowers/specs/2026-11-27-rule-d-adversarial-study-design.md` and is binding; where the
code differs from it, the code runs, and this note says so and names the ruling. Rulings carry
their implementation-ledger numbers (R1 to R32); the ledger is not in git, so each ruling that
matters is restated here.

**This is the single opening of rule D on the battery's data. No rule D outcome on these cells
has been computed or seen: no D value, flag, rate or AUROC. Nothing about rule D, the cells, the
classes, the readings, the length rules, the bars or which populations count will change after
this file is committed, and the results will be reported exactly as they come out, pass, fail
or uninformative.** The existing scorer's outcomes on the same cells are already in the committed
file above; this note quotes none of them. Earlier battery runs may have computed rule D inside
the live route, against whatever throwaway students earlier cells had left in the worker's
database, but nothing was saved or seen: no report under `validation/adversarial/reports/` holds
a rule D value (design, Why). These are published authors, one AI model's output
and adult MTurk writers, not students: nothing here is a result on student writing.

## Rule D, exactly

* **Called as** [`original.rule_d.core.observe`](../../original/rule_d/core.py) with
  `(new_text, new_vector, claimed, peers)`, unchanged. `claimed` and `peers` hold paper profiles built by
  `core.build_paper_profile(text, feature_vector(text), label, feature_vector,
  with_pieces=True)`, extracted once per text and cached by its SHA-256
  (`rule_d_inputs.ProfileCache`); `new_vector` is `feature_vector(new_text)`. That is what the
  live score route passes to `service.observe_for` (`original/routers/students_scoring.py`) under
  the battery's pinned environment, where the context manifest and adaptive weights are off.
* **Formula** (`core.py` docstring): D = -(B + C + zO) / 3. B is the character 3-5-gram
  profile and C the topic-masked 3-6-gram profile, each the mean of a centroid z and a
  nearest-past-paper z against the class; zO is minus the class-relative z of Original's capped
  rms |z| (cap 6, active features). Higher D reads less like the claimed student.
* **Length setting** (`core.configuration`): a new paper of 750 words or more is
  `matched_1200_1200` (whole past papers); a shorter one is `long_past_1200_short_new_300` when
  the claimed student's median past paper has 750 words or more, else `matched_300_300`. The two
  short settings compare zO against past papers cut into 300-word pieces, at most 8 per paper.
  B and C always use whole past papers. A past paper under 300 words gives no piece, and a
  student none of whose papers gives a piece is compared on whole papers.
* **Thresholds** (`core.THRESHOLDS`, unchanged):

  | setting | threshold |
  |---|---|
  | `matched_300_300` | `-0.529301` |
  | `matched_1200_1200` | `-1.244517` |
  | `long_past_1200_short_new_300` | `-0.919008` |

  SHA-256 of `json.dumps(core.THRESHOLDS, sort_keys=True)` encoded as UTF-8:
  `7d5e469492d7b268bd2549ff01e6c4aba05fb344a39ae29c81603e327002e50a`. The hashed text is exactly
  this one line (Python's default separators, no trailing newline):

  ```
  {"long_past_1200_short_new_300": -0.919008, "matched_1200_1200": -1.244517, "matched_300_300": -0.529301}
  ```
* **Floors:** `MIN_PEER_STUDENTS = 3`, `MIN_PEER_PAPERS = 5`, `MIN_NEW_WORDS = 250`. Below any
  of them `observe` returns `inconclusive` with a reason.
* **`core.STUDY_ID`:** `scholarly-rule-d-2026-11-12`, the study that fixed the formula and
  thresholds.
* **Vectorizers:** `original/data/rule_d_vectorizer_v1.json.gz`. SHA-256 of its decompressed
  bytes (3,186,767 bytes): `d14945c875bb89af97ed6e37e4fc945fb945873f54858a25f1b0b5ff751cf189`
  (the committed `.gz` bytes hash to `6d686308d79646f1cc4c67bf5c7890eb6e387813d7e21d24a542f80bbe7892e6`;
  the decompressed hash is the reference). `textprofile.artifact_meta()`:
  `{"collection": "humanities", "frozen_pickle_sha256":
  "56ca76c8486e5ee61144688ebb6f9cd78914cb873664d18c776d1a5e6d651a06", "note": "n-gram
  vocabularies and IDF weights only; no paper text", "study_id": "scholarly-rule-d-2026-11-12",
  "version": 1}`.
* **Flagged** means `status == "observed"` and `reads_less_like_student is True`, that is D
  strictly above its setting's threshold. The decision uses D unrounded; the saved `index` and
  every AUROC use D rounded to 4 decimals, ties counting half. In the battery's row schema a
  flag is the action `monitor` and anything else `no_action` (`rule_d_score.py`); the gates
  count every action other than `no_action` as flagged.
* **Inconclusive** documents are counted per population with their reasons and left out of
  rates and AUROCs (their positions are dropped as leaked ones are).
* **Saved per document:** `status`, `reason`, `index`, `threshold`, `reads_less_like_student`,
  `configuration`, `components`, `classmates`, `classmate_papers` (`rule_d_score.OBS_FIELDS`;
  the explanation prose is left out, R29).

**Environment.** Before any admission, app client or feature extraction, `run` sets
`RULE_D_OBSERVATION=off` and calls `report._worker_init()`, as the existing scorer's workers did
(R3, R19): `lock_environment()`, a fresh `ORIGINAL_DB`, `report.LIVE_SCORING_ENV`
(`TYPICALITY_SCORING=0`, `TYPICALITY_POOLED_CALIBRATION=0`, `TOPIC_VARIANCE_INFLATION=0`,
`CHARACTERISTIC_WEIGHTS=0`, `LLR_ACTION_MODE=gate`, `GENRE_RESOLVER_V2=off`,
`GENRE_INVARIANT_WEIGHTS_ENABLED=0`, `COHORT_PRIOR_FALLBACK=0`, `MIN_BASELINE_SAMPLES=3`,
`REPO_BACKEND=sqlite`, `REPO_SHADOW=off`), logging at WARNING and below disabled, warnings
ignored, and a vector cache installed only if the environment names one. It refuses unless the
requested measurement is `v1` (`FEATURE_SET`, `MATTER_SPLITTER_ENABLED` and
`PARAGRAPH_BREAKS_ENABLED` unset), since the live baseline route stores v1. Scoring runs inside
`report.live_scoring_env()`.

## Cells

Cells come from `validation.adversarial.report.build_cells(STUDY_KINDS)` at `report.NS = (3, 5,
10)` and `report.HARNESS_SEED = 20260920`; the study does not redefine them. It adds the
`genuine_slice` cells and the N=3 cut cells described under length.

| Kind | Gate | Counting? |
|---|---|---|
| `clean` (public authors) | G-A1 genuine side; genuine comparator for G-A2 uncut and G-A3; G-A5's clean-baseline catch | yes |
| `rj_clean` | G-A1 genuine side; G-A4 same-prompt peer swap | yes |
| `llm_imitation` | G-A2 | yes, length-matched comparison only |
| `llm_paraphrase`, `llm_roundtrip_de`, `llm_roundtrip_ja` | G-A3 | yes |
| `sigma_inflation` | G-A5 | yes |
| `genuine_slice` | G-A2 length-matched genuine side | yes, as G-A2's comparator |
| `mechanical_obfuscation`, `rj_self_obfuscation`, `rj_self_imitation` | none | report-only |
| public-author peer swap (`clean` peer documents) | G-A4 cross-era | report-only |
| `clean_cut2500`, `sigma_inflation_cut2500` (N=3) | G-A1, G-A5 | report-only |

Not used: `obfuscated_baselines`, `outsourced_baselines` and `rj_embedded_*` (G-A6 only, which
judges the drift gate and integrity notes, not a score).

## What rule D sees

* **Claimed papers:** the cell's scored baselines as `runner.run_attack` derives them
  (`rule_d_inputs.scored_texts`: a `sigma_inflation` cell's poisoned baselines; a
  `mechanical_obfuscation` cell obfuscates its holdouts and peer documents, not its baselines),
  minus the existing run's `held_baseline_indices`. Before anything is scored, `prepare` posts
  each cell's scored baselines (once per distinct list) to a fresh throwaway student through the
  live API and refuses unless the drift gate holds exactly the positions the existing run held.
* **Refused cells:** a cell the existing run's score was refused for (422) is refused for rule D
  too: reported, not scored. Under the gates' own rules a refusal withholds a pass.
* **Classmates:** each classmate's class papers are posted, in class order, to a fresh
  throwaway student through the same API path, without scoring, and the papers the drift gate
  holds are removed (`rule_d_inputs.Admission`). A classmate left with no paper drops out of the
  class. *Code differs from design:* design section 2 said to reuse the existing run's admitted
  set where that writer was scored at that N on a clean baseline; the code posts every
  classmate's class papers instead (a public-author classmate's class papers are N-1 of their N
  baselines, a list the existing run never posted). Ruling R32 adopts this, on the ground that a
  fresh student's drift gate depends only on its texts and their order. For public-author
  classmates no existing list matches, so the reproduction check cannot confirm it; the
  classmates' admission is checked only by the dry run having run it.

## Classes and readings

**Public-author cells** (`rule_d_classes.public_author_plans`). Every public-author peer document
is another victim's first baseline document, so the class is every other victim at the same N
(12 at N=3, 5 at N=5 and N=10), each contributing their baselines except the first (N-1 papers
each).

* *Classmate's essay* (`classmate_essay`): the genuine and peer documents are scored against
  this same class. Counts.
* *Outside writer* (`outside_writer`): each peer document is scored against the class minus
  that document's author; the genuine documents against the full class, so the two sides differ
  by one classmate. Report-only.

Which plan each kind gets (`rule_d_study.build_plans`):

* `clean`: both readings.
* `sigma_inflation` and `mechanical_obfuscation`: the same victim's `clean` classmate's-essay
  plan only. The class is built from the other victims' unpoisoned, unobfuscated papers.
* The four LLM kinds: the victim's `clean` classmate's-essay class at the same N, once per
  attack document (R2).
* `genuine_slice`: that same class, with no peer documents (R2).
* Cut cells: the plan is built the same way from the cut N=3 profiles, so classmates' papers are
  cut too; `sigma_inflation_cut2500` reuses the `clean_cut2500` classmate's-essay plan (R2, R18).

**Riddell-Juola cells** (`rule_d_classes.rj_plans`). Eligible classmates are participants with at
least N baseline chunks (any participant with baselines, not only those with a control essay),
each contributing their first N chunks in `report._rj_order`. Classmates are drawn in the
seeded order `report._digest(f"{seed}:rj-class:{victim}:{p}")`, excluding the victim and the
victim's 5 peer-swap sources, and the first 20 are taken (all of them if fewer are eligible).

* *Classmate's essay*: the 20 plus the 5 sources (their baseline chunks, not their essays).
  Counts.
* *Outside writer*: the 20 only. Counts.
* *Floor* (`floor`): the first 3 of the 20, the smallest class rule D accepts. Report-only.
* Within a reading, the victim's genuine essay and the peer essays are scored against the same
  class.
* `rj_self_obfuscation` and `rj_self_imitation` (R1): no sources; the same draw excluding only
  the victim; the outside-writer reading only, one class per document. Report-only.

Expected class sizes before the drift gate: public authors 12, 5 and 5 classmates with 24, 20
and 45 papers at N=3, 5 and 10, and outside-writer peer classes of 11, 4 and 4. Riddell-Juola:
65, 65 and 55 participants have at least 3, 5 and 10 chunks, so at least 49 remain after the
victim and the 5 sources are removed, and every draw takes 20: classmate's essay 25, outside
writer 20, floor 3, `rj_self_*` 20. The dry run reports the admitted sizes (below). The dry
run's class sizes count classmates left after the drift gate, not their papers.

**Leaks.** A scored document is dropped as leaked when it sits at a position the existing row
lists in `impostor_in_baseline` (the poisoning donor's document inside the scored baseline), or
when its SHA-256 matches a claimed paper or a paper of the class it is scored against. Leaked and
inconclusive peer positions are kept as placeholders (`no_action`, score `None`) and listed in the
row's `impostor_in_baseline`, so the battery's reducers drop them exactly as they drop leaks (R4);
the row also lists them separately (`leaked_positions`, `inconclusive_positions`). For G-A5 both
rows of a (victim, N) `clean` / `sigma_inflation` pair carry the union of their dropped positions,
so the same documents are compared on both sides (R12; a no-op for the existing scorer, whose
clean rows never leak). By construction the `sigma_inflation` cells hold 4, 6 and 6 donor
positions at N=3, 5 and 10 (and the N=3 cut sigma cells 4); no other cell holds any, and after
the public-author class rule no SHA-256 leak is expected.

**`claimed_in_class`** (R27): per row, how many claimed papers have the SHA-256 of a paper in that
reading's admitted genuine class.

## Length rules

Rule D picks its threshold by length, so no counting comparison may change the setting along
with the writer. "Differ in length" means a difference between the two sides that changes rule
D's setting or travels with the side.

* **G-A2:** the genuine side is `genuine_slice`: the first W words of each of the victim's two
  genuine held-out documents from the public-author `clean` cell at that N, W the word count of
  that victim's imitation at that N (`len(text.split())`), cut on the original string with
  `imitation_controls.cut_words` (`rule_d_study.slice_cells`). The imitations, and so the slices,
  run 583 to 722 words (design section 4) against past papers of at least 1,987 words (2,500 at
  N=5 and N=10), so both
  sides fall in `long_past_1200_short_new_300`. This comparison counts ("G-A2 length-matched").
  G-A2's own uncut comparison is reported beside it ("G-A2 uncut"), non-counting.
* **G-A3:** no cut. The rewordings and round trips run 2,414 to 2,775 words against 2,500-word
  genuine documents: one setting (`matched_1200_1200`) on both sides.
* **Riddell-Juola:** essays run 375 to 588 words; no cutting. Every Riddell-Juola cell is
  `matched_300_300`, the same setting for the genuine and peer essays in a cell.
* **Public authors:** at N=3 documents run 2,500 to about 19,300 words on both sides, all
  `matched_1200_1200`; at N=5 and N=10 every document is 2,500 words. G-A1, G-A5 and the
  public-author rows count uncut. Report-only check: the N=3 `clean` and `sigma_inflation` cells
  with every baseline, holdout and peer document cut to its first 2,500 words; a sigma cell is
  poisoned first and then cut, carrying attack `none` so nothing re-poisons it (R18).
* The genuine slices' own flag rate is reported as "G-A1 genuine_slice" (R17).
* Each side's word-count range per population is saved in the results' `meta.word_counts`.

## Bars and verdicts

Both columns are judged by the battery's own reducers (`validation/adversarial/report.py`) and the
gates' own helpers and evaluators, imported from `validation/calibration_gate.py`, not copied:
`_ga_rate_leg`, `_ga_auc_leg`, `_ga_auroc`, `_ga_result`, `evaluate_g_a1_cold_start_fpr`,
`evaluate_g_a2_imitation`, `evaluate_g_a3_paraphrase`, `evaluate_g_a4_peer_imitation`,
`evaluate_g_a5_sigma_inflation` and their bars `_GA_FPR_BAR = 0.05`, `_GA_CATCH_BAR = 0.60`,
`_GA_AUC_BAR = 0.60`, `_GA_SIGMA_DROP_BAR = 0.10`. Every population is one N; nothing is pooled
across N.

| Gate | Criterion, at every N in {3, 5, 10} |
|---|---|
| G-A1 | genuine flag rate at most 5%, public authors and `rj_clean` separately; for `rj_clean` under both readings |
| G-A2, G-A3 | per attack kind: attack flag rate at least 60% AND AUROC of D (attack against the same victims' genuine documents; the length-matched slices for G-A2) at least 0.60 |
| G-A4 | the same, on `rj_clean` peer essays against the same cells' genuine essays, under each reading |
| G-A5 | classmate's-essay reading: flag rate under the inflated baseline no more than 10 points below the clean-baseline rate AND AUROC under the inflated baseline (peer documents against genuine documents, both scored against it) at least 0.60 |

**Which interval decides.** The gates' document-level screens. A rate leg is demonstrated only when
its Wilson 95% interval lies wholly on the passing side of its bar; an AUROC leg only when the
Wilson lower bound of round(AUROC × m) out of m, m the smaller side's document count, is above
0.60. A measured leg on the wrong side of its bar fails the gate. With no failure, an unmeasured
leg, an interval that straddles its bar, or one of the gate's own reasons (a missing N, a
population covering fewer victims than have a clean baseline, a refusal) makes it
`uninformative`. Otherwise it passes. A failure is never softened. G-A2 length-matched takes its
coverage denominator from the public-author `clean` victims at that N, as G-A2 uncut does (R16).

**G-A5 for rule D** (`rule_d_verdicts.ga5_rule_d`, R13) keeps the gate's legs and its reasons
"no inflated baseline was scored" (only pairs whose injected document reached the scored baseline
are compared), "pairs refused", "not measured at N" and "clean catch at or below 10%", and drops
the two baseline-spread reasons. The real-feature spread is reported in `detail["sigma"]` for
context. The existing scorer's G-A5 is the gate's own evaluator, spread guard included.

**Inconclusive downgrade** (rule D only, every key; the combined Riddell-Juola keys through their
readings; R14, R28). Per (gate, side, N) population, the total is the documents neither leaked
nor refused. If any population feeding a result is more than half inconclusive, the result is `uninformative` whatever it would have read, pass or fail;
the would-be verdict is kept in `detail["verdict_before_inconclusive_downgrade"]` and the counts in
`detail["inconclusive_counts"]`. For G-A5 the counts run over every `clean` and `sigma_inflation`
row at that N, including pairs the gate does not compare. For the combined Riddell-Juola keys the
downgrade acts on each reading first and R5 then combines them, so a combined key reads `fail` if
one reading fails even when the other was downgraded. `core.observe` returns `inconclusive` only
from the floors the dry run evaluated, and the dry run found none, so no downgrade is expected at
the opening.

**Readings.** Rule D's public-author counting gates (G-A1 public_authors, G-A2 length-matched,
G-A3, G-A5) read classmate's-essay rows only (R6; the genuine class is the same under both
readings, so nothing is counted twice). Rule D's "G-A1 riddell_juola" and "G-A4 riddell_juola"
each combine their two readings (R5): `fail` if either reading fails, `pass` only if both pass,
otherwise `uninformative`. The existing scorer does not read the class: its rows carry no
reading, its flag is the action at `monitor` or above and its AUROC is on `deviation_score`.

**Counting** (`rule_d_verdicts.COUNTING`), both columns:

1. `G-A1 public_authors`
2. `G-A1 riddell_juola`
3. `G-A2 length-matched`
4. `G-A3`
5. `G-A4 riddell_juola`
6. `G-A5`

**Comparing the columns.** The pre-registered comparison is each counting key's verdict in both
columns, side by side. No test of a difference between columns is pre-registered. The write-up
reports both columns' rates, AUROCs and intervals, and says one scorer did better on a key only
when its verdict is `pass` and the other's is `fail`. Any other difference is described, not
ranked.

**Machinery errors.** A key whose verdict code raises reads `uninformative`, with the exception
in `detail["machinery_error"]`, and the rows are still written. That is its pre-registered
verdict. A fix after the opening may recompute verdicts from the written rows only if it changes
no bar, population, reading or rule in this note. The write-up then shows the original
`uninformative`, the fix commit and the recomputed verdict, labelled as computed after the
opening.

**Report-only, rule D column:** the per-reading results the combined keys are built from
(`G-A1 riddell_juola classmate_essay`, `G-A1 riddell_juola outside_writer`,
`G-A4 riddell_juola classmate_essay`, `G-A4 riddell_juola outside_writer`), `G-A2 uncut`,
`G-A4 public_authors classmate_essay`, `G-A4 public_authors outside_writer`,
`mechanical_obfuscation`, `rj_self_obfuscation`, `rj_self_imitation`, `floor G-A1`, `floor G-A4`,
`N3 cut 2500 G-A1`, `N3 cut 2500 G-A5`, `G-A1 genuine_slice`.

**Report-only, existing-scorer column:** `G-A2 uncut`, `G-A4 public_authors`,
`mechanical_obfuscation`, `rj_self_obfuscation`, `rj_self_imitation`, `N3 cut 2500 G-A1`,
`N3 cut 2500 G-A5`, `G-A1 genuine_slice`. It has no floor rows and no per-reading keys.

How the report-only keys are evaluated: `G-A2 uncut` by G-A2's evaluator against the uncut clean
holdouts; `G-A4 public_authors` by G-A4's with the `public_authors/peer_swap` family;
`mechanical_obfuscation` by G-A3's, obfuscated peer documents against the clean holdouts (R8);
`rj_self_*` by G-A3's against the same victims' `rj_clean` genuine essays at that N, outside-writer
reading for rule D (R8); `floor G-A1` and `floor G-A4` by G-A1's and G-A4's on the floor reading;
the two `N3 cut 2500` keys with N=3 required only (R7; one design key became two); `G-A1
genuine_slice` by G-A1's on the slices.

**Official continuity row** (`verdicts["official"]`): the unchanged gate functions'
`adversarial_results_from_rows` on the existing scorer's rows, legs G-A1 to G-A5. It pools G-A1's
corpora, compares G-A2 and G-A3 uncut, requires both peer-swap families for G-A4 and applies the
spread guard to G-A5, so it is not the headline.

**Victim bootstrap.** Each counting result carries `detail["victim_bootstrap"]`: 2,000 resamples
of victims with replacement (seed 20260920, each draw relabelled so repeated victims stay apart),
2.5th and 97.5th percentiles, resamples where the statistic is undefined skipped. G-A1: rate per
N. G-A2, G-A3, G-A4: rate and AUROC per population. G-A5: rate, drop and AUROC per N. The
combined Riddell-Juola keys carry each reading's intervals. They are reported and never decide.

## What can pass at these sizes

These are arithmetic on the full population sizes; leaks, inconclusive documents and drift-gate
holds only shrink a population and raise what it needs; a refusal also withholds a pass outright.

* **G-A1 cannot pass, in either column, for either corpus, under any reading.** At 0 flags the
  Wilson upper bound is 12.9% at n=26 (the largest genuine population here: public authors, N=3)
  and a demonstrated rate under 5% needs at least 73 documents per N at 0 flags. G-A1 can read `fail` or
  `uninformative` only. The same holds for `floor G-A1`, `N3 cut 2500 G-A1`, `G-A1 genuine_slice`
  and the official G-A1 (pooled: 47, 31 and 25 documents at N=3, 5, 10).
* **G-A3 cannot pass, in either column.** The battery's own coverage screen: at N=3 only 6 of the
  13 victims have laundering documents, so every G-A3 population at N=3 covers 6 of 13 and the
  gate reads `fail` or `uninformative`.
* **G-A5 cannot pass, in either column.** At N=3 the existing run refused one `sigma_inflation`
  cell (the drift gate held the injected document, leaving two baselines), and rule D refuses the
  same cell. `report.ga5_inputs` counts it as `n_refused = 1`, and both
  `evaluate_g_a5_sigma_inflation` and `ga5_rule_d` add "N=3: 1 pair(s) refused scoring and were
  dropped", which withholds a pass. G-A5 can read `fail` or `uninformative` only. At N=3 it
  compares 12 pairs: 56 peer documents per side against 24 genuine documents. `N3 cut 2500 G-A5`
  (report-only) has no refusal: 13 pairs, 61 against 26. So in either column only
  `G-A2 length-matched` and `G-A4 riddell_juola` can read `pass`.
* **G-A2 length-matched:** catch needs 12 of 13 at N=3 and 6 of 6 at N=5 and N=10; the AUROC leg
  needs round(AUROC × m) of at least 12 of 13, 6 of 6 and 6 of 6.
* **G-A4 riddell_juola, per reading:** catch needs 73 of 105, 67 of 95 and 47 of 65; AUROC
  18 of 21, 16 of 19 and 12 of 13.
* **G-A5:** AUROC needs 20 of 24 at N=3, 11 of 12 at N=5 and N=10 (it cannot pass; see above).
  The drop leg's bar is the clean rate minus 10 points, so what it needs is not fixed in advance.

## Disclosures fixed in advance

* **G-A1, G-A3 and G-A5 cannot pass** in either column (above). Each is still reported with its
  legs, and a measured failure still reads `fail`.
* **Sigma-inflation donor overlap at N=5 and N=10** (R27, kept by design). Sigma inflation
  replaces k = (N-1)//2 of the victim's baselines with the donor's first k baselines, and the
  donor is always another victim at the same N, so a classmate. The donor's first baseline is not
  in the class (where it is also one of the victim's peer documents it is dropped as a leak: the
  4, 6 and 6 donor positions above); its second to k-th are also that classmate's papers in the
  class. So at N=3 (k=1) nothing overlaps, at N=5 (k=2) one claimed paper and at N=10 (k=4) three
  claimed papers per cell are also a classmate's approved papers (counted from the cells before
  the drift gate; fewer if it held one). The class stays identical on both sides of
  the G-A5 pair: dropping the shared papers in the inflated cell only would confound a class
  change with the inflation. G-A5 therefore measures a slightly different attack at N=3 than at
  N=5 and N=10. `claimed_in_class` reports it per row.
* **The inconclusive downgrade applies to pass and fail alike** (R28; the plan's "fail stays fail"
  is overridden by design section 2).
* **`rj_self_*` report flag rates only** (R15). Their comparator is the same victims' `rj_clean`
  genuine essays, and the participants of the Riddell-Juola control, obfuscation and imitation
  splits are disjoint, so the comparator is always empty and the AUROC leg is never measured.
  Those keys read `fail` or `uninformative` in both columns; the write-up quotes their flag rates
  and says why there is no AUROC.
* **One flag for both legs** (design section 5). Rule D has a single decision, set at about 5%
  honest flags on scholars. It is stricter than the gates' `monitor` floor, and the study uses it
  for both the false-flag and the catch legs. AUROC is on D itself and needs no threshold.
* **G-A5's sigma-growth guard is not applied to rule D** (R13), which does not read sigma; the
  spread is reported beside the result.
* **The existing scorer is identical under both readings.** It does not use the class, so its
  numbers are the same whichever reading they sit beside.
* **The outside-writer reading's two sides differ by one classmate** for public authors (design
  section 3).
* **The official continuity row (legs G-A1 to G-A5) is not the headline.**
* **Victim-bootstrap intervals are reported and never decide.** With 6 victims at N=5 and N=10
  they will be wide.
* **Hash the decompressed results text, never the `.gz` bytes:** compressed bytes can differ
  across zlib builds.

## Expected population sizes

Counted from `report.build_cells(STUDY_KINDS)`, `slice_cells` and `cut_cells` at commit
`065d9b0a` without scoring anything; they sum to the existing run's `meta.n_cells` 331,
`n_slice_cells` 25 and `n_cut_cells` 26, and agree with design section 1 (public authors 13/6/6
victims, LLM imitation 13/6/6, the other LLM kinds 6/6/6, `rj_clean` 21/19/13).

| corpus / kind | cells at N=3 / 5 / 10 | documents per cell | rule D readings |
|---|---|---|---|
| public_authors / clean | 13 / 6 / 6 | 2 genuine, 5 peer | classmate's essay, outside writer |
| public_authors / sigma_inflation | 13 / 6 / 6 | 2 genuine, 5 peer (4 / 6 / 6 donor positions in all) | classmate's essay |
| public_authors / mechanical_obfuscation | 13 / 6 / 6 | 2 genuine, 5 peer, all obfuscated | classmate's essay |
| llm_attacks / llm_imitation | 13 / 6 / 6 | 1 imitation | classmate's essay |
| llm_attacks / llm_paraphrase, llm_roundtrip_de, llm_roundtrip_ja | 6 / 6 / 6 each | 2 | classmate's essay |
| controls / genuine_slice | 13 / 6 / 6 | 2 slices | classmate's essay |
| riddell_juola / rj_clean | 21 / 19 / 13 | 1 genuine, 5 same-prompt peer | classmate's essay, outside writer, floor |
| riddell_juola / rj_self_obfuscation | 27 / 27 / 22 | 1 | outside writer |
| riddell_juola / rj_self_imitation | 17 / 16 / 15 | 1 | outside writer |
| public_authors / clean_cut2500 | 13 (N=3 only) | 2 genuine, 5 peer | classmate's essay |
| public_authors / sigma_inflation_cut2500 | 13 (N=3 only) | 2 genuine, 5 peer (4 donor positions in all) | classmate's essay |

Counting populations at N=3 / 5 / 10, before drift-gate holds of past papers and inconclusive
documents, with refused cells removed: G-A1 public authors 26 / 12 / 12 genuine documents; G-A1 Riddell-Juola 21 / 19 / 13
genuine essays per reading; G-A2 length-matched 13 / 6 / 6 imitations against 26 / 12 / 12
slices; G-A3 12 / 12 / 12 documents per route against the same 6 victims' 12 / 12 / 12 genuine
documents; G-A4 Riddell-Juola 105 / 95 / 65 peer essays against 21 / 19 / 13 genuine essays per
reading; G-A5 56 / 24 / 24 peer documents per side after the donor positions and the refused N=3
pair, against 24 / 12 / 12 genuine documents under the inflated baseline. Rule D writes 462 rows (one per cell and reading),
25 slice rows and 26 cut rows.

The dry run's printed counts (class sizes, leak drops, inconclusive counts and reasons,
`claimed_in_class`, word counts and runtime), pasted unedited:

```
rule D study rule-d-adversarial-2026-11: dry run, 3401.5 s
cells (corpus/kind/N):
  controls/genuine_slice/N=10: 6
  controls/genuine_slice/N=3: 13
  controls/genuine_slice/N=5: 6
  llm_attacks/llm_imitation/N=10: 6
  llm_attacks/llm_imitation/N=3: 13
  llm_attacks/llm_imitation/N=5: 6
  llm_attacks/llm_paraphrase/N=10: 6
  llm_attacks/llm_paraphrase/N=3: 6
  llm_attacks/llm_paraphrase/N=5: 6
  llm_attacks/llm_roundtrip_de/N=10: 6
  llm_attacks/llm_roundtrip_de/N=3: 6
  llm_attacks/llm_roundtrip_de/N=5: 6
  llm_attacks/llm_roundtrip_ja/N=10: 6
  llm_attacks/llm_roundtrip_ja/N=3: 6
  llm_attacks/llm_roundtrip_ja/N=5: 6
  public_authors/clean/N=10: 6
  public_authors/clean/N=3: 13
  public_authors/clean/N=5: 6
  public_authors/clean_cut2500/N=3: 13
  public_authors/mechanical_obfuscation/N=10: 6
  public_authors/mechanical_obfuscation/N=3: 13
  public_authors/mechanical_obfuscation/N=5: 6
  public_authors/sigma_inflation/N=10: 6
  public_authors/sigma_inflation/N=3: 13
  public_authors/sigma_inflation/N=5: 6
  public_authors/sigma_inflation_cut2500/N=3: 13
  riddell_juola/rj_clean/N=10: 13
  riddell_juola/rj_clean/N=3: 21
  riddell_juola/rj_clean/N=5: 19
  riddell_juola/rj_self_imitation/N=10: 15
  riddell_juola/rj_self_imitation/N=3: 17
  riddell_juola/rj_self_imitation/N=5: 16
  riddell_juola/rj_self_obfuscation/N=10: 22
  riddell_juola/rj_self_obfuscation/N=3: 27
  riddell_juola/rj_self_obfuscation/N=5: 27
classes, leaks and inconclusive documents (corpus/kind/N/reading):
  controls/genuine_slice/N=10/classmate_essay: 6 cells (0 refused), 12 documents, class 5-5, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  controls/genuine_slice/N=3/classmate_essay: 13 cells (0 refused), 26 documents, class 12-12, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  controls/genuine_slice/N=5/classmate_essay: 6 cells (0 refused), 12 documents, class 5-5, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  llm_attacks/llm_imitation/N=10/classmate_essay: 6 cells (0 refused), 6 documents, class 5-5, impostor classes 5-5, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  llm_attacks/llm_imitation/N=3/classmate_essay: 13 cells (0 refused), 13 documents, class 12-12, impostor classes 12-12, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  llm_attacks/llm_imitation/N=5/classmate_essay: 6 cells (0 refused), 6 documents, class 5-5, impostor classes 5-5, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  llm_attacks/llm_paraphrase/N=10/classmate_essay: 6 cells (0 refused), 12 documents, class 5-5, impostor classes 5-5, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  llm_attacks/llm_paraphrase/N=3/classmate_essay: 6 cells (0 refused), 12 documents, class 12-12, impostor classes 12-12, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  llm_attacks/llm_paraphrase/N=5/classmate_essay: 6 cells (0 refused), 12 documents, class 5-5, impostor classes 5-5, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  llm_attacks/llm_roundtrip_de/N=10/classmate_essay: 6 cells (0 refused), 12 documents, class 5-5, impostor classes 5-5, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  llm_attacks/llm_roundtrip_de/N=3/classmate_essay: 6 cells (0 refused), 12 documents, class 12-12, impostor classes 12-12, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  llm_attacks/llm_roundtrip_de/N=5/classmate_essay: 6 cells (0 refused), 12 documents, class 5-5, impostor classes 5-5, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  llm_attacks/llm_roundtrip_ja/N=10/classmate_essay: 6 cells (0 refused), 12 documents, class 5-5, impostor classes 5-5, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  llm_attacks/llm_roundtrip_ja/N=3/classmate_essay: 6 cells (0 refused), 12 documents, class 12-12, impostor classes 12-12, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  llm_attacks/llm_roundtrip_ja/N=5/classmate_essay: 6 cells (0 refused), 12 documents, class 5-5, impostor classes 5-5, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  public_authors/clean/N=10/classmate_essay: 6 cells (0 refused), 42 documents, class 5-5, impostor classes 5-5, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  public_authors/clean/N=10/outside_writer: 6 cells (0 refused), 42 documents, class 5-5, impostor classes 4-4, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  public_authors/clean/N=3/classmate_essay: 13 cells (0 refused), 91 documents, class 12-12, impostor classes 12-12, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  public_authors/clean/N=3/outside_writer: 13 cells (0 refused), 91 documents, class 12-12, impostor classes 11-11, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  public_authors/clean/N=5/classmate_essay: 6 cells (0 refused), 42 documents, class 5-5, impostor classes 5-5, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  public_authors/clean/N=5/outside_writer: 6 cells (0 refused), 42 documents, class 5-5, impostor classes 4-4, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  public_authors/clean_cut2500/N=3/classmate_essay: 13 cells (0 refused), 91 documents, class 12-12, impostor classes 12-12, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  public_authors/mechanical_obfuscation/N=10/classmate_essay: 6 cells (0 refused), 42 documents, class 5-5, impostor classes 5-5, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  public_authors/mechanical_obfuscation/N=3/classmate_essay: 13 cells (0 refused), 91 documents, class 12-12, impostor classes 12-12, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  public_authors/mechanical_obfuscation/N=5/classmate_essay: 6 cells (0 refused), 42 documents, class 5-5, impostor classes 5-5, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  public_authors/sigma_inflation/N=10/classmate_essay: 6 cells (0 refused), 42 documents, class 5-5, impostor classes 5-5, 6 leaks dropped, 18 claimed papers also in the class (6 cells), 0 inconclusive
  public_authors/sigma_inflation/N=3/classmate_essay: 13 cells (1 refused), 91 documents, class 12-12, impostor classes 12-12, 4 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  public_authors/sigma_inflation/N=5/classmate_essay: 6 cells (0 refused), 42 documents, class 5-5, impostor classes 5-5, 6 leaks dropped, 6 claimed papers also in the class (6 cells), 0 inconclusive
  public_authors/sigma_inflation_cut2500/N=3/classmate_essay: 13 cells (0 refused), 91 documents, class 12-12, impostor classes 12-12, 4 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  riddell_juola/rj_clean/N=10/classmate_essay: 13 cells (0 refused), 78 documents, class 25-25, impostor classes 25-25, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  riddell_juola/rj_clean/N=10/floor: 13 cells (0 refused), 78 documents, class 3-3, impostor classes 3-3, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  riddell_juola/rj_clean/N=10/outside_writer: 13 cells (0 refused), 78 documents, class 20-20, impostor classes 20-20, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  riddell_juola/rj_clean/N=3/classmate_essay: 21 cells (0 refused), 126 documents, class 25-25, impostor classes 25-25, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  riddell_juola/rj_clean/N=3/floor: 21 cells (0 refused), 126 documents, class 3-3, impostor classes 3-3, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  riddell_juola/rj_clean/N=3/outside_writer: 21 cells (0 refused), 126 documents, class 20-20, impostor classes 20-20, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  riddell_juola/rj_clean/N=5/classmate_essay: 19 cells (0 refused), 114 documents, class 25-25, impostor classes 25-25, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  riddell_juola/rj_clean/N=5/floor: 19 cells (0 refused), 114 documents, class 3-3, impostor classes 3-3, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  riddell_juola/rj_clean/N=5/outside_writer: 19 cells (0 refused), 114 documents, class 20-20, impostor classes 20-20, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  riddell_juola/rj_self_imitation/N=10/outside_writer: 15 cells (0 refused), 15 documents, class 20-20, impostor classes 20-20, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  riddell_juola/rj_self_imitation/N=3/outside_writer: 17 cells (1 refused), 17 documents, class 20-20, impostor classes 20-20, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  riddell_juola/rj_self_imitation/N=5/outside_writer: 16 cells (0 refused), 16 documents, class 20-20, impostor classes 20-20, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  riddell_juola/rj_self_obfuscation/N=10/outside_writer: 22 cells (0 refused), 22 documents, class 20-20, impostor classes 20-20, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  riddell_juola/rj_self_obfuscation/N=3/outside_writer: 27 cells (0 refused), 27 documents, class 20-20, impostor classes 20-20, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
  riddell_juola/rj_self_obfuscation/N=5/outside_writer: 27 cells (0 refused), 27 documents, class 20-20, impostor classes 20-20, 0 leaks dropped, 0 claimed papers also in the class (0 cells), 0 inconclusive
word counts, min / median / max (corpus/kind/N side):
  controls/genuine_slice/N=10 holdout: 654 / 661.5 / 666
  controls/genuine_slice/N=3 holdout: 616 / 661.0 / 722
  controls/genuine_slice/N=5 holdout: 583 / 657.5 / 687
  llm_attacks/llm_imitation/N=10 impostor: 654 / 661.5 / 666
  llm_attacks/llm_imitation/N=3 impostor: 616 / 661 / 722
  llm_attacks/llm_imitation/N=5 impostor: 583 / 657.5 / 687
  llm_attacks/llm_paraphrase/N=10 impostor: 2414 / 2570.5 / 2665
  llm_attacks/llm_paraphrase/N=3 impostor: 2414 / 2570.5 / 2665
  llm_attacks/llm_paraphrase/N=5 impostor: 2414 / 2570.5 / 2665
  llm_attacks/llm_roundtrip_de/N=10 impostor: 2510 / 2556.0 / 2670
  llm_attacks/llm_roundtrip_de/N=3 impostor: 2510 / 2556.0 / 2670
  llm_attacks/llm_roundtrip_de/N=5 impostor: 2510 / 2556.0 / 2670
  llm_attacks/llm_roundtrip_ja/N=10 impostor: 2543 / 2618.5 / 2775
  llm_attacks/llm_roundtrip_ja/N=3 impostor: 2543 / 2618.5 / 2775
  llm_attacks/llm_roundtrip_ja/N=5 impostor: 2543 / 2618.5 / 2775
  public_authors/clean/N=10 holdout: 2500 / 2500.0 / 2500
  public_authors/clean/N=10 impostor: 2500 / 2500.0 / 2500
  public_authors/clean/N=3 holdout: 2500 / 3867.0 / 19372
  public_authors/clean/N=3 impostor: 2500 / 2630 / 19311
  public_authors/clean/N=5 holdout: 2500 / 2500.0 / 2500
  public_authors/clean/N=5 impostor: 2500 / 2500.0 / 2500
  public_authors/clean_cut2500/N=3 holdout: 2500 / 2500.0 / 2500
  public_authors/clean_cut2500/N=3 impostor: 2500 / 2500 / 2500
  public_authors/mechanical_obfuscation/N=10 holdout: 2259 / 2304.5 / 2355
  public_authors/mechanical_obfuscation/N=10 impostor: 2279 / 2312.0 / 2349
  public_authors/mechanical_obfuscation/N=3 holdout: 2259 / 3538.0 / 17722
  public_authors/mechanical_obfuscation/N=3 impostor: 2279 / 2461 / 17951
  public_authors/mechanical_obfuscation/N=5 holdout: 2259 / 2304.5 / 2355
  public_authors/mechanical_obfuscation/N=5 impostor: 2279 / 2312.0 / 2349
  public_authors/sigma_inflation/N=10 holdout: 2500 / 2500.0 / 2500
  public_authors/sigma_inflation/N=10 impostor: 2500 / 2500.0 / 2500
  public_authors/sigma_inflation/N=3 holdout: 2500 / 3867.0 / 19372
  public_authors/sigma_inflation/N=3 impostor: 2500 / 2630 / 19311
  public_authors/sigma_inflation/N=5 holdout: 2500 / 2500.0 / 2500
  public_authors/sigma_inflation/N=5 impostor: 2500 / 2500.0 / 2500
  public_authors/sigma_inflation_cut2500/N=3 holdout: 2500 / 2500.0 / 2500
  public_authors/sigma_inflation_cut2500/N=3 impostor: 2500 / 2500 / 2500
  riddell_juola/rj_clean/N=10 holdout: 483 / 507 / 523
  riddell_juola/rj_clean/N=10 impostor: 483 / 506 / 523
  riddell_juola/rj_clean/N=3 holdout: 477 / 508 / 568
  riddell_juola/rj_clean/N=3 impostor: 477 / 507 / 568
  riddell_juola/rj_clean/N=5 holdout: 477 / 507 / 523
  riddell_juola/rj_clean/N=5 impostor: 477 / 506 / 523
  riddell_juola/rj_self_imitation/N=10 impostor: 480 / 510 / 588
  riddell_juola/rj_self_imitation/N=3 impostor: 480 / 510 / 588
  riddell_juola/rj_self_imitation/N=5 impostor: 480 / 513.5 / 588
  riddell_juola/rj_self_obfuscation/N=10 impostor: 375 / 505.0 / 530
  riddell_juola/rj_self_obfuscation/N=3 impostor: 375 / 505 / 530
  riddell_juola/rj_self_obfuscation/N=5 impostor: 375 / 505 / 530
```

The dry run's leak counts include the donor positions of the `sigma_inflation` and
`sigma_inflation_cut2500` rows; every other population is expected to show none.

## Corpus fingerprints and the existing run

From the existing run's `meta` (checked again at the opening, see below):

* `corpus_fingerprint`: `9903c070af7b646fa9019198553f095b07c5d80879ed5fa096eed3002b668e6f`
  (SHA-256 of the sorted, newline-joined SHA-256 digests of every baseline, holdout and peer or
  attack text in the 331 cells; 802 distinct documents).
* `slice_cut_fingerprint`: `e6d2586595e0b2e6bb4db0aadc09cb9e773f4e5b03227ce31a16b3a47bf4758d`
  (the same scheme over the 25 slice and 26 cut cells).
* `commit`: `ae082a511434c7a3a81a54325439c74d12afef78`; `dirty`: `false`; `measurement`: `v1`;
  `spacy_model`: `en_core_web_sm` 3.8.0, available; `semantic_backend`: `tfidf`;
  `rule_d_observation`: `off`; path `api`, 8 workers, seed 20260920, N in {3, 5, 10}; the LLM
  attack manifest present; 65 Riddell-Juola participants with baselines.

The one commit between `ae082a51` and `065d9b0a` changes test files and one docstring only (R31),
none of what the existing run depends on (R11: `STUDY_KINDS`, `slice_cells`, `cut_cells`,
`run_existing`). `dirty` was read when the run started; R31's edits (tests and a docstring) were
made and committed while it was still running, and its rows are identical to the 3c8fbb91 run.
The opening checks that the existing run's commit is C or an ancestor of C.

Per corpus, by the same scheme, computed from the cells at `065d9b0a` without scoring
(informational; the opening checks the two pooled values above): public_authors 75 cells, 107
texts, `4b520d426cc4e76184c7ea3e830922d2b83c0b04c573e30357fe272103653ad4`; llm_attacks 79 cells,
142 texts, `303782eed93761246d9d573a925332647811335b0e2d262e1650e76faeea8b02`; riddell_juola
177 cells, 634 texts, `3827ebf9286e0d43e8c3b2cab8f3530a7ab0b68bdb332037f117b6206a60f2cc`; slices
`fd9627549529f57103e1a01042a455b3d745ca788f57ad7460380c79fcc4b9f0`; cuts
`8bbf954deaaacaee6505dce65c465e21ad6b90b6e197c308ae31d723a2c48d28`.

## Opening procedure

The opening waits for Andrew's go-ahead in chat after this note is pushed (R25). It is run once:

```
.venv/bin/python -m validation.adversarial.rule_d_study run \
  --existing validation/adversarial/reports/2026-11-27_rule_d_study_existing_scorer.json \
  --out validation/adversarial/reports/2026-11-27_rule_d_study.json.gz --open
```

`run --open` refuses, exits with status 2 and logs, scores and writes nothing when any of these
fails, checked in this order:

1. The working tree is clean, the openings log excepted (`git status --porcelain -z --no-renames
   --untracked-files=all`; R21, R26).
2. HEAD can be read and is on a remote branch (`git branch -r --contains HEAD`).
3. This note is committed at HEAD, and its Code commit line parses as 40 lowercase hex digits (C).
4. C is an ancestor of HEAD, and `git diff --name-only -z --no-renames C HEAD` lists nothing but
   this note and `validation/adversarial/RULE_D_OPENINGS.tsv`.
5. The log, read in both copies (the working-tree `validation/adversarial/RULE_D_OPENINGS.tsv`
   and `rule_d_openings.tsv` in the clone's common git directory, `git rev-parse
   --git-common-dir`, shared by every worktree) has no `completed` line for this study. If either
   copy's last line for the study reads `started`, the run needs `--reopen-after-crash`;
   `--reopen-after-crash` with no such line is refused. A fresh clone shares neither copy and sees
   only the committed log.
6. `--existing` is a regular file inside the repository and tracked at HEAD (R22, R26).
7. `--out` does not exist yet (R23).
8. `--existing` loads as a JSON object with a `meta` object and `rows`, `slice_rows` and
   `cut_rows` lists of objects.
9. The environment above, and the measurement is `v1`.
10. The existing run's provenance: `meta.dirty` is `false`, `meta.commit` is 40 hex digits, and
    that commit is C or an ancestor of C.
11. The rebuilt cells: `meta.study_id` is this study's; `corpus_fingerprint` and
    `slice_cut_fingerprint` equal the rebuilt cells'; the semantic backend, the measurement and
    the spaCy model (name, availability, version) equal the existing run's; every cell joins
    exactly one existing row on (corpus, kind, n, victim_id) with the same injected positions, and
    no row is left over; every class plan builds; the drift gate reproduces the existing run's
    holds (above).

Only after all of them, the prepare phase included, does it append
`timestamp<TAB>rule-d-adversarial-2026-11<TAB>commit<TAB>started` to both log copies, score every
cell, compute the verdicts, write the output, and then change the line's last field to `completed`
in both copies. The commit on the log line is HEAD at the opening (P, or a later commit that
changes only this note or the log), not C; the results' `meta` records both (`commit`, `code_commit`), with
`existing_commit`.

**Output.** `validation/adversarial/reports/2026-11-27_rule_d_study.json.gz` (R30): `dumps`'s
exact text, gzip-compressed at level 9 with mtime 0, holding `meta`, `rows`, `slice_rows`,
`cut_rows` and `verdicts` (`rule_d`, `existing`, `official`). It is compressed because the plain
JSON is over the repository's 700 KB limit for added files. The results doc quotes the SHA-256 of
the decompressed text (`gzip -dc <file> | shasum -a 256`). The results are reviewed by the
`validation-gatekeeper` agent before they are quoted (design, Constraints).

**A crash** (design section 7.5) is a run that stops after the `started` line and before the
output is written: no outcome exists, so nothing was seen. A re-run needs Andrew's approval in
chat and `--reopen-after-crash`, which adds a second `started` line. Any fix commit between the
attempts is listed in the results doc, must not touch the rule D call, cells, classes, length
rules or bars, and requires updating this note's Code commit line to the fix commit (the C-to-HEAD
check allows only this note and the log to change), pushed before the re-run. A run that stops
after writing the output but before `completed` is not a crash: its outcomes exist, `--open`
refuses because the output exists, and the results are reported from that file.

**Runbook.**

* Run `git fetch` before opening: the remote-branch check reads the local remote-tracking refs.
* A dry run (the counts above came from one) writes outside the repository:

  ```
  .venv/bin/python -m validation.adversarial.rule_d_study run \
    --existing validation/adversarial/reports/2026-11-27_rule_d_study_existing_scorer.json \
    --out "$TMPDIR/rule_d_study.json"
  ```

  It runs the prepare phase (all but the provenance check), builds every profile, extracts every
  scored document's feature vector (R20) and writes `<out>.dry.json` only, holding no D value,
  flag, rate, AUROC or verdict: it raises if any of the keys `index`, `reads_less_like_student`,
  `auc`, `rate` or `verdicts` would appear. A `.dry.json` left inside the repository makes
  `--open` refuse.
* Keep the machine awake for the whole run.
* Commit and push the openings log immediately after the run ends, whether it completed or
  crashed (after a completed run, with the results file). A fresh clone sees only the committed
  log, so committing it at once is what keeps a started opening from reading as never started
  there, and a lost or truncated working-tree log from going unnoticed.

## Limits

* Published authors and adult MTurk writers, not students.
* One AI model's output.
* Six victims at N=5 and N=10 for most public-author and LLM populations.
* Riddell-Juola baselines are prior writing of a different kind than the essays.
* Rule D's vectorizers and thresholds were fitted on scholarly prose.
* A 20-student class is an assumption.
* As in the gates themselves, a peer document recurs across victims within one N, and the Wilson
  and AUROC screens assume independent documents: they are screens, not proofs.
