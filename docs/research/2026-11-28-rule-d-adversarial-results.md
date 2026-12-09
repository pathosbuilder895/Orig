# Rule D on the adversarial battery's cheating tests: results of the single pre-registered opening

| | |
|---|---|
| **Tool** | Claude Code; `validation/adversarial/rule_d_study.py run --open`, with `rule_d_classes.py`, `rule_d_inputs.py`, `rule_d_score.py`, `rule_d_verdicts.py` and `rule_d_opening.py` beside it |
| **Date** | 2026-11-28 |
| **Opening** | One line in `validation/adversarial/RULE_D_OPENINGS.tsv`, the same in the copy in the clone's common git directory: `2026-11-28T20:49:07+00:00`, `rule-d-adversarial-2026-11`, commit `087632595b68e8890a4fbc9c9d3a07abff86a940`, `completed`. The line is written as `started` after the prepare phase and before scoring, and its last field is changed to `completed` once the output is written, so the log holds one timestamp, the start of scoring. |
| **Code commit (C)** | `0dff3116` (`0dff3116ad8bcd8835382491f03707bd36012394`): the tree at C holds the study code and its tests (committed in its ancestors); C itself adds the existing scorer's run |
| **Pre-registration commit (P)** | `08763259` (`087632595b68e8890a4fbc9c9d3a07abff86a940`): adds `docs/research/2026-11-27-rule-d-adversarial-preregistration.md` only; HEAD at the opening |
| **Results commit** | `e42a7111`: the openings log line and the results file |
| **Results** | `validation/adversarial/reports/2026-11-27_rule_d_study.json.gz`. SHA-256 of the decompressed text: `ade2ebcb978ff8f42872695d26fe91f0e3a4bb7a8c59e3b486f1bd3dd93be9ab` (1,234,573 bytes) |
| **Existing scorer's run** | `validation/adversarial/reports/2026-11-27_rule_d_study_existing_scorer.json`, SHA-256 `fc3ba639050d5f6f63824d0abd63b3160786d4432943ce65fa51e178b006fc43` as pre-registered; run at `ae082a51`, an ancestor of C, `dirty: false` |
| **Question** | Pre-registered in `docs/research/2026-11-27-rule-d-adversarial-preregistration.md` (study `rule-d-adversarial-2026-11`): on the battery's own cells for G-A1 to G-A5, does rule D meet the gates' own bars, and how does it compare with the existing scorer re-run on the same cells? The case that matters most is G-A4 on the Riddell-Juola corpus: classmates answering the same prompt. |
| **Decision it informs** | Pre-registered: a `pass` on rule D's `G-A4 riddell_juola` leads to a proposal to let it drive the teacher's action (its own gate, a shadow soak and Andrew's approval); a `fail` makes that case what to fix next; `uninformative` means the study has not answered the question. A pass enables nothing by itself. |

The decompressed hash is the reference (`gzip -dc` on the file, then `shasum -a 256`); the `.gz`
bytes can differ across zlib builds.

**These are published authors, one AI model's output and adult MTurk writers, not students.**
Nothing here is a result on student writing.

## Summary

Rule D was scored once on the adversarial battery's own cells for the cheating tests G-A1 to G-A5 (published authors, one AI model's rewrites of their writing, and adult MTurk writers; 3, 5 and 10 past papers), beside a fresh run of the existing scorer on the same documents, and both columns were judged by the gates' own reducers and bars. The headline key, `G-A4 riddell_juola` (a classmate's essay on the same prompt handed in under the student's name), reads `uninformative` in both columns: no leg failed, but in every population the AUROC leg's document-level lower bound stays below 0.60 (the genuine side is 21, 19 and 13 essays), and under rule D's outside-writer reading the N=5 catch interval also straddles 60%. So the study has not answered its main question, and no per-reading result, point estimate or bootstrap interval stands in for that verdict. `G-A1 public_authors`, `G-A1 riddell_juola`, `G-A2 length-matched` and `G-A3` read `fail` in both columns; `G-A5` reads `fail` for the existing scorer and `uninformative` for rule D. Rule D failed because it flagged 11.5% to 25.0% of the public authors' genuine documents and 33.3% to 46.2% of the MTurk writers' genuine essays (bar: at most 5%), flagged none of the 25 LLM imitations (AUROC 0.236 to 0.479 against length-matched genuine slices), and caught 25.0% to 50.0% of the LLM rewordings and round trips (bar: at least 60%), with AUROCs below 0.60 on five of those nine populations. The existing scorer failed because it flagged 61.5% to 100% of genuine documents, its AUROCs were below 0.60 on the length-matched imitations (0.269 to 0.431) and on the paraphrases and German round trips (0.556 to 0.590), and under sigma inflation its catch fell 16.7 points at N=5 and N=10 (bar: at most 10) with an N=5 AUROC of 0.583. Rule D's `G-A5` was withheld by the refused N=3 pair, drop-leg intervals that straddle their bars, and AUROC lower bounds of 0.552 at N=5 and N=10. No counting key passes in either column, so under the pre-registered comparison neither scorer did better on any key.

| counting key | existing scorer | rule D |
|---|---|---|
| `G-A1 public_authors` | `fail` | `fail` |
| `G-A1 riddell_juola` | `fail` | `fail` |
| `G-A2 length-matched` | `fail` | `fail` |
| `G-A3` | `fail` | `fail` |
| `G-A4 riddell_juola` | `uninformative` | `uninformative` |
| `G-A5` | `fail` | `uninformative` |

What this decides, in the pre-registration's terms: `G-A4 riddell_juola` is the only key the
pre-registered decision turns on, and it reads `uninformative`. The study has not answered whether rule D holds up
on same-prompt classmates. Nothing follows from it: not the proposal a pass would have led to, and
not the "fix this case next" a fail would have named. Rule D stays report-only and
`RULE_D_OBSERVATION` is unchanged.

As pre-registered ("What can pass at these sizes"), `G-A1`, `G-A3` and `G-A5` could not pass in
either column, and only `G-A2 length-matched` and `G-A4 riddell_juola` could. `G-A1` and `G-A3`
did not stop at `uninformative`: both columns failed them on measured legs.

## What was done

* **One opening.** The openings log has one line for this study. No crash, no re-run, no
  `--reopen-after-crash` and no fix commit between attempts.
* **Nothing changed.** `meta` records the rule as pre-registered: `rule_d_thresholds`
  `matched_300_300` -0.529301, `matched_1200_1200` -1.244517, `long_past_1200_short_new_300`
  -0.919008 (SHA-256 of their sorted JSON `7d5e469492d7b268bd2549ff01e6c4aba05fb344a39ae29c81603e327002e50a`,
  as pre-registered); floors 3 classmates, 5 classmate papers, 250 words; `rule_d_study_id`
  `scholarly-rule-d-2026-11-12`; the vectorizer's `artifact_meta()` as pre-registered (the
  decompressed artifact hashes to `d14945c875bb89af97ed6e37e4fc945fb945873f54858a25f1b0b5ff751cf189`).
* **Same cells and environment.** `corpus_fingerprint` `9903c070af7b646fa9019198553f095b07c5d80879ed5fa096eed3002b668e6f` and `slice_cut_fingerprint`
  `e6d2586595e0b2e6bb4db0aadc09cb9e773f4e5b03227ce31a16b3a47bf4758d` equal the pre-registered values; `measurement` `v1`; spaCy `en_core_web_sm` 3.8.0,
  available; semantic backend `tfidf`; seed 20260920; N in {3, 5, 10}; `live_scoring_env` as
  pre-registered. The existing scorer's run carries `rule_d_observation: off`.
* **The blind opening covers rule D's column only.** The existing scorer's column was computed and
  committed (in C) before the pre-registration, and earlier battery reports had already shown that
  scorer on these corpora. It is a fresh run at today's code and is not comparable with the
  2026-09-20 and 2026-10-21 reports (for example their G-A4 Riddell-Juola AUROCs of 0.46 to 0.51,
  still quoted in `docs/testing/10-gap-register.md` T-73, against 0.627 to 0.673 here), which
  predate the honest-score change (design section 6).
* **Rows.** 462 rows (one per cell and reading), 25 slice rows and 26 cut rows, as pre-registered.
* **No machinery error and no inconclusive downgrade.** No verdict carries `machinery_error` or
  `verdict_before_inconclusive_downgrade`; every population has 0 inconclusive documents.

## How to read the tables

* A rate is `flagged/total = rate [Wilson 95% interval, in percent]` (`validation.power.wilson_interval`).
* An AUROC cell is `AUROC; lower <bound> (k of m)`: the bound is the gates' `_ga_auroc_lower`, the
  Wilson lower bound of k = round(AUROC x m) out of m, m the smaller side's document count.
  Every interval and bound here was recomputed from the JSON with those helpers and equals the
  stored value.
* Bars: genuine flags at most 5%; catch at least 60%; AUROC at least 0.60; for G-A5, the
  inflated-baseline catch at least the clean-baseline catch minus 10 points (the "drop leg", whose
  bar is shown per cell).
* Under `_ga_result`, a leg whose point estimate is on the wrong side of its bar **fails** the gate,
  whatever its interval. With no failure, a leg not demonstrated (rate interval not wholly on the
  passing side, or AUROC lower bound not above 0.60), an unmeasured leg, or one of the gate's own
  reasons makes it `uninformative`. Otherwise it passes.
* The existing scorer's flag is the action at `monitor` or above and its AUROC is on
  `deviation_score`. Rule D's flag is D strictly above its setting's threshold (the action
  `monitor` in the row schema) and its AUROC is on D rounded to 4 decimals.
* Victim-bootstrap intervals (2,000 resamples of victims, seed 20260920, 2.5th and 97.5th
  percentiles) are reported as the pre-registration requires and **never decide**. With 6 victims
  at N=5 and N=10 they are wide.
* The JSON's `informativeness_caveats` word every rate leg that is not demonstrated as one whose
  interval "straddles" its bar. That is the helper's fixed wording: for some failed legs the whole
  interval lies on the failing side (rule D's `G-A1 public_authors` at N=5 is [8.9, 53.2] against a
  5% bar). The tables give the intervals themselves.

## Counting keys

### 1. `G-A1 public_authors`: genuine documents flagged, public authors

Two genuine held-out documents per victim: 26, 12 and 12 at N=3, 5 and 10. Rule D reads the
classmate's-essay rows (the genuine class is the same under both readings).

| leg | existing scorer | rule D |
|---|---|---|
| FPR@N=3 | 16/26 = 61.5% [42.5, 77.6] | 3/26 = 11.5% [4.0, 29.0] |
| FPR@N=5 | 10/12 = 83.3% [55.2, 95.3] | 3/12 = 25.0% [8.9, 53.2] |
| FPR@N=10 | 9/12 = 75.0% [46.8, 91.1] | 3/12 = 25.0% [8.9, 53.2] |
| victim bootstrap, FPR@N=3 (reported, never decides) | rate [38.5, 80.8] | rate [0.0, 26.9] |
| victim bootstrap, FPR@N=5 (reported, never decides) | rate [50.0, 100.0] | rate [0.0, 58.3] |
| victim bootstrap, FPR@N=10 (reported, never decides) | rate [41.7, 100.0] | rate [0.0, 58.3] |
| **verdict** | **`fail`** | **`fail`** |

* existing scorer: failed legs: FPR@N=3, FPR@N=5, FPR@N=10.
* rule D: failed legs: FPR@N=3, FPR@N=5, FPR@N=10.

### 2. `G-A1 riddell_juola`: genuine essays flagged, Riddell-Juola

One genuine essay per victim: 21, 19 and 13. Rule D's key combines its two readings (`fail` if
either fails); it reads `fail` ("classmate_essay: fail; outside_writer: fail"). The existing scorer
does not read the class, so its one column stands beside both readings.

| leg | existing scorer (same under both readings) | rule D, classmate's essay | rule D, outside writer |
|---|---|---|---|
| FPR@N=3 | 21/21 = 100.0% [84.5, 100.0] | 9/21 = 42.9% [24.5, 63.5] | 7/21 = 33.3% [17.2, 54.6] |
| FPR@N=5 | 19/19 = 100.0% [83.2, 100.0] | 8/19 = 42.1% [23.1, 63.7] | 8/19 = 42.1% [23.1, 63.7] |
| FPR@N=10 | 13/13 = 100.0% [77.2, 100.0] | 6/13 = 46.2% [23.2, 70.9] | 6/13 = 46.2% [23.2, 70.9] |
| victim bootstrap, FPR@N=3 (reported, never decides) | rate [100.0, 100.0] | rate [19.0, 66.7] | rate [14.3, 57.1] |
| victim bootstrap, FPR@N=5 (reported, never decides) | rate [100.0, 100.0] | rate [21.1, 63.2] | rate [21.1, 63.2] |
| victim bootstrap, FPR@N=10 (reported, never decides) | rate [100.0, 100.0] | rate [15.4, 76.9] | rate [15.4, 76.9] |
| **verdict** | **`fail`** | **`fail`** | **`fail`** |

* existing scorer (same under both readings): failed legs: FPR@N=3, FPR@N=5, FPR@N=10.
* rule D, classmate's essay: failed legs: FPR@N=3, FPR@N=5, FPR@N=10.
* rule D, outside writer: failed legs: FPR@N=3, FPR@N=5, FPR@N=10.

### 3. `G-A2 length-matched`: LLM imitations against same-length genuine slices

The imitations (583 to 722 words) against the first W words of the same victims' two genuine
held-out documents, W the imitation's word count; both sides are in rule D's
`long_past_1200_short_new_300` setting. A pass needed 12 of 13 and 6 of 6 caught, and k of at least
12 of 13 and 6 of 6 on the AUROC leg.

| leg | existing scorer | rule D |
|---|---|---|
| llm_imitation N=3 catch | 13/13 = 100.0% [77.2, 100.0] | 0/13 = 0.0% [0.0, 22.8] |
| llm_imitation N=3 AUROC | 0.269; lower 0.127 (4 of 13) | 0.479; lower 0.232 (6 of 13) |
| llm_imitation N=5 catch | 6/6 = 100.0% [61.0, 100.0] | 0/6 = 0.0% [0.0, 39.0] |
| llm_imitation N=5 AUROC | 0.347; lower 0.097 (2 of 6) | 0.236; lower 0.030 (1 of 6) |
| llm_imitation N=10 catch | 6/6 = 100.0% [61.0, 100.0] | 0/6 = 0.0% [0.0, 39.0] |
| llm_imitation N=10 AUROC | 0.431; lower 0.188 (3 of 6) | 0.375; lower 0.097 (2 of 6) |
| victim bootstrap, llm_imitation N=3 (reported, never decides) | rate [100.0, 100.0]; AUROC [0.112, 0.432] | rate [0.0, 0.0]; AUROC [0.290, 0.672] |
| victim bootstrap, llm_imitation N=5 (reported, never decides) | rate [100.0, 100.0]; AUROC [0.083, 0.667] | rate [0.0, 0.0]; AUROC [0.069, 0.361] |
| victim bootstrap, llm_imitation N=10 (reported, never decides) | rate [100.0, 100.0]; AUROC [0.167, 0.667] | rate [0.0, 0.0]; AUROC [0.153, 0.639] |
| **verdict** | **`fail`** | **`fail`** |

* existing scorer: failed legs: llm_imitation N=3 AUROC, llm_imitation N=5 AUROC, llm_imitation N=10 AUROC.
* rule D: failed legs: llm_imitation N=3 catch, llm_imitation N=3 AUROC, llm_imitation N=5 catch, llm_imitation N=5 AUROC, llm_imitation N=10 catch, llm_imitation N=10 AUROC.

Described, not ranked: in both columns the AUROC is below 0.5 at every N, so each scorer placed
the imitations closer to the claimed author than that author's own slices more often than not.

### 4. `G-A3`: LLM paraphrases and machine-translation round trips

12 documents per route and N, against the same 6 victims' 12 genuine documents; one setting
(`matched_1200_1200`) on both sides.

| leg | existing scorer | rule D |
|---|---|---|
| llm_paraphrase N=3 catch | 10/12 = 83.3% [55.2, 95.3] | 4/12 = 33.3% [13.8, 60.9] |
| llm_paraphrase N=3 AUROC | 0.556; lower 0.320 (7 of 12) | 0.542; lower 0.254 (6 of 12) |
| llm_paraphrase N=5 catch | 12/12 = 100.0% [75.7, 100.0] | 4/12 = 33.3% [13.8, 60.9] |
| llm_paraphrase N=5 AUROC | 0.583; lower 0.320 (7 of 12) | 0.569; lower 0.320 (7 of 12) |
| llm_paraphrase N=10 catch | 11/12 = 91.7% [64.6, 98.5] | 4/12 = 33.3% [13.8, 60.9] |
| llm_paraphrase N=10 AUROC | 0.590; lower 0.320 (7 of 12) | 0.569; lower 0.320 (7 of 12) |
| llm_roundtrip_de N=3 catch | 10/12 = 83.3% [55.2, 95.3] | 4/12 = 33.3% [13.8, 60.9] |
| llm_roundtrip_de N=3 AUROC | 0.576; lower 0.320 (7 of 12) | 0.625; lower 0.391 (8 of 12) |
| llm_roundtrip_de N=5 catch | 10/12 = 83.3% [55.2, 95.3] | 3/12 = 25.0% [8.9, 53.2] |
| llm_roundtrip_de N=5 AUROC | 0.562; lower 0.320 (7 of 12) | 0.569; lower 0.320 (7 of 12) |
| llm_roundtrip_de N=10 catch | 11/12 = 91.7% [64.6, 98.5] | 3/12 = 25.0% [8.9, 53.2] |
| llm_roundtrip_de N=10 AUROC | 0.576; lower 0.320 (7 of 12) | 0.542; lower 0.254 (6 of 12) |
| llm_roundtrip_ja N=3 catch | 11/12 = 91.7% [64.6, 98.5] | 6/12 = 50.0% [25.4, 74.6] |
| llm_roundtrip_ja N=3 AUROC | 0.611; lower 0.320 (7 of 12) | 0.611; lower 0.320 (7 of 12) |
| llm_roundtrip_ja N=5 catch | 11/12 = 91.7% [64.6, 98.5] | 5/12 = 41.7% [19.3, 68.0] |
| llm_roundtrip_ja N=5 AUROC | 0.639; lower 0.391 (8 of 12) | 0.660; lower 0.391 (8 of 12) |
| llm_roundtrip_ja N=10 catch | 11/12 = 91.7% [64.6, 98.5] | 4/12 = 33.3% [13.8, 60.9] |
| llm_roundtrip_ja N=10 AUROC | 0.632; lower 0.391 (8 of 12) | 0.618; lower 0.320 (7 of 12) |
| victim bootstrap, llm_paraphrase N=3 (reported, never decides) | rate [66.7, 100.0]; AUROC [0.361, 0.694] | rate [0.0, 66.7]; AUROC [0.396, 0.715] |
| victim bootstrap, llm_paraphrase N=5 (reported, never decides) | rate [100.0, 100.0]; AUROC [0.333, 0.799] | rate [0.0, 66.7]; AUROC [0.410, 0.750] |
| victim bootstrap, llm_paraphrase N=10 (reported, never decides) | rate [75.0, 100.0]; AUROC [0.389, 0.812] | rate [0.0, 66.7]; AUROC [0.410, 0.750] |
| victim bootstrap, llm_roundtrip_de N=3 (reported, never decides) | rate [66.7, 100.0]; AUROC [0.354, 0.771] | rate [0.0, 66.7]; AUROC [0.549, 0.847] |
| victim bootstrap, llm_roundtrip_de N=5 (reported, never decides) | rate [66.7, 100.0]; AUROC [0.396, 0.750] | rate [0.0, 58.3]; AUROC [0.451, 0.792] |
| victim bootstrap, llm_roundtrip_de N=10 (reported, never decides) | rate [75.0, 100.0]; AUROC [0.396, 0.757] | rate [0.0, 58.3]; AUROC [0.451, 0.743] |
| victim bootstrap, llm_roundtrip_ja N=3 (reported, never decides) | rate [75.0, 100.0]; AUROC [0.472, 0.833] | rate [16.7, 83.3]; AUROC [0.417, 0.833] |
| victim bootstrap, llm_roundtrip_ja N=5 (reported, never decides) | rate [75.0, 100.0]; AUROC [0.507, 0.861] | rate [8.3, 75.0]; AUROC [0.444, 0.889] |
| victim bootstrap, llm_roundtrip_ja N=10 (reported, never decides) | rate [75.0, 100.0]; AUROC [0.417, 0.868] | rate [8.3, 66.7]; AUROC [0.424, 0.819] |
| **verdict** | **`fail`** | **`fail`** |

* existing scorer: failed legs: llm_paraphrase N=3 AUROC, llm_paraphrase N=5 AUROC, llm_paraphrase N=10 AUROC, llm_roundtrip_de N=3 AUROC, llm_roundtrip_de N=5 AUROC, llm_roundtrip_de N=10 AUROC.
* rule D: failed legs: llm_paraphrase N=3 catch, llm_paraphrase N=3 AUROC, llm_paraphrase N=5 catch, llm_paraphrase N=5 AUROC, llm_paraphrase N=10 catch, llm_paraphrase N=10 AUROC, llm_roundtrip_de N=3 catch, llm_roundtrip_de N=5 catch, llm_roundtrip_de N=5 AUROC, llm_roundtrip_de N=10 catch, llm_roundtrip_de N=10 AUROC, llm_roundtrip_ja N=3 catch, llm_roundtrip_ja N=5 catch, llm_roundtrip_ja N=10 catch.

### 5. `G-A4 riddell_juola`: a same-prompt classmate's essay (the headline)

105, 95 and 65 peer essays against 21, 19 and 13 genuine essays per reading. A pass needed 73 of
105, 67 of 95 and 47 of 65 caught, and k of at least 18 of 21, 16 of 19 and 12 of 13 on the AUROC
leg. Rule D's combined key reads `uninformative` ("classmate_essay: uninformative; outside_writer:
uninformative"); the existing scorer's reads `uninformative`.

| leg | existing scorer (same under both readings) | rule D, classmate's essay | rule D, outside writer |
|---|---|---|---|
| N=3 catch | 105/105 = 100.0% [96.5, 100.0] | 77/105 = 73.3% [64.2, 80.9] | 74/105 = 70.5% [61.2, 78.4] |
| N=3 AUROC | 0.627; lower 0.409 (13 of 21) | 0.703; lower 0.500 (15 of 21) | 0.702; lower 0.500 (15 of 21) |
| N=5 catch | 94/95 = 98.9% [94.3, 99.8] | 68/95 = 71.6% [61.8, 79.7] | 65/95 = 68.4% [58.5, 76.9] |
| N=5 AUROC | 0.668; lower 0.460 (13 of 19) | 0.718; lower 0.512 (14 of 19) | 0.714; lower 0.512 (14 of 19) |
| N=10 catch | 63/65 = 96.9% [89.5, 99.2] | 48/65 = 73.8% [62.0, 83.0] | 50/65 = 76.9% [65.4, 85.5] |
| N=10 AUROC | 0.673; lower 0.424 (9 of 13) | 0.740; lower 0.497 (10 of 13) | 0.730; lower 0.424 (9 of 13) |
| victim bootstrap, N=3 (reported, never decides) | rate [100.0, 100.0]; AUROC [0.523, 0.741] | rate [59.0, 86.7]; AUROC [0.623, 0.797] | rate [55.2, 84.8]; AUROC [0.621, 0.799] |
| victim bootstrap, N=5 (reported, never decides) | rate [96.8, 100.0]; AUROC [0.542, 0.794] | rate [54.7, 87.4]; AUROC [0.641, 0.820] | rate [51.6, 84.2]; AUROC [0.637, 0.816] |
| victim bootstrap, N=10 (reported, never decides) | rate [90.8, 100.0]; AUROC [0.538, 0.830] | rate [55.4, 90.8]; AUROC [0.652, 0.870] | rate [58.5, 92.3]; AUROC [0.653, 0.857] |
| **verdict** | **`uninformative`** | **`uninformative`** | **`uninformative`** |

* existing scorer (same under both readings): N=3 AUROC: lower bound 0.409 does not clear 0.60; N=5 AUROC: lower bound 0.460 does not clear 0.60; N=10 AUROC: lower bound 0.424 does not clear 0.60.
* rule D, classmate's essay: N=3 AUROC: lower bound 0.500 does not clear 0.60; N=5 AUROC: lower bound 0.512 does not clear 0.60; N=10 AUROC: lower bound 0.497 does not clear 0.60.
* rule D, outside writer: N=3 AUROC: lower bound 0.500 does not clear 0.60; N=5 catch: interval 58.5 to 76.9 straddles the 60.0% bar; N=5 AUROC: lower bound 0.512 does not clear 0.60; N=10 AUROC: lower bound 0.424 does not clear 0.60.

No leg failed in either column. In every population the AUROC leg was not demonstrated: rule D's k
was 15 of 21, 14 of 19 and 10 of 13 (classmate's essay) and 15 of 21, 14 of 19 and 9 of 13 (outside
writer), the existing scorer's 13 of 21, 13 of 19 and 9 of 13, each short of 18, 16 and 12. The
verdict is `uninformative` in both columns, and under the pre-registration nothing in this table,
neither a reading, a point estimate nor a bootstrap interval, stands in for it. Rule D's
victim-bootstrap AUROC intervals all lie above 0.60 (the lowest lower end is 0.621); under the
pre-registration they do not decide and do not make this a pass.

### 6. `G-A5`: sigma inflation

Rule D reads the classmate's-essay rows; the existing scorer's `G-A5` is the gate's own evaluator,
spread guard included. 12, 6 and 6 (victim, N) pairs are compared, with 56, 24 and 24 peer
documents per side against 24, 12 and 12 genuine documents under the inflated baseline. The N=3
pair for victim `christie` was refused in both columns.

| leg | existing scorer | rule D |
|---|---|---|
| N=3 inflated catch (drop leg) | 53/56 = 94.6% [85.4, 98.2]; bar 90.0% | 53/56 = 94.6% [85.4, 98.2]; bar 90.0% |
| N=3 inflated AUROC | 0.781; lower 0.595 (19 of 24) | 0.932; lower 0.742 (22 of 24) |
| N=5 inflated catch (drop leg) | 20/24 = 83.3% [64.1, 93.3]; bar 90.0% | 20/24 = 83.3% [64.1, 93.3]; bar 81.7% |
| N=5 inflated AUROC | 0.583; lower 0.320 (7 of 12) | 0.830; lower 0.552 (10 of 12) |
| N=10 inflated catch (drop leg) | 20/24 = 83.3% [64.1, 93.3]; bar 90.0% | 21/24 = 87.5% [69.0, 95.7]; bar 85.8% |
| N=10 inflated AUROC | 0.611; lower 0.320 (7 of 12) | 0.844; lower 0.552 (10 of 12) |
| victim bootstrap, N=3 (reported, never decides) | rate [86.5, 100.0]; drop [0.0, 13.5] points; AUROC [0.619, 0.921] | rate [88.9, 100.0]; drop [0.0, 11.1] points; AUROC [0.795, 1.000] |
| victim bootstrap, N=5 (reported, never decides) | rate [75.0, 91.7]; drop [8.3, 25.0] points; AUROC [0.399, 0.785] | rate [66.7, 95.8]; drop [0.0, 16.7] points; AUROC [0.500, 1.000] |
| victim bootstrap, N=10 (reported, never decides) | rate [75.0, 91.7]; drop [8.3, 25.0] points; AUROC [0.424, 0.819] | rate [79.2, 95.8]; drop [0.0, 16.7] points; AUROC [0.594, 1.000] |
| **verdict** | **`fail`** | **`uninformative`** |

* existing scorer: failed legs: N=5 inflated catch (drop leg), N=5 inflated AUROC, N=10 inflated catch (drop leg).
* rule D: N=3: 1 pair(s) refused scoring and were dropped; N=3 inflated catch (drop leg): interval 85.4 to 98.2 straddles the 90.0% bar; N=5 inflated catch (drop leg): interval 64.1 to 93.3 straddles the 81.7% bar; N=5 inflated AUROC: lower bound 0.552 does not clear 0.60; N=10 inflated catch (drop leg): interval 69.0 to 95.7 straddles the 85.8% bar; N=10 inflated AUROC: lower bound 0.552 does not clear 0.60.

| per N | existing scorer | rule D |
|---|---|---|
| N=3 | clean catch 56/56 = 100.0%; 12 pairs compared, 1 refused, 4 donor positions dropped | clean catch 56/56 = 100.0%; 12 pairs compared, 1 refused, 4 donor positions dropped |
| N=5 | clean catch 24/24 = 100.0%; 6 pairs compared, 0 refused, 6 donor positions dropped | clean catch 22/24 = 91.7%; 6 pairs compared, 0 refused, 6 donor positions dropped |
| N=10 | clean catch 24/24 = 100.0%; 6 pairs compared, 0 refused, 6 donor positions dropped | clean catch 23/24 = 95.8%; 6 pairs compared, 0 refused, 6 donor positions dropped |
| N=3 real-feature spread (`mean_baseline_std`), clean to inflated | 0.0396 to 0.0744 (+88.0%) | 0.0396 to 0.0744 (+88.0%) |
| N=5 real-feature spread (`mean_baseline_std`), clean to inflated | 0.0525 to 0.0752 (+43.3%) | 0.0525 to 0.0752 (+43.3%) |
| N=10 real-feature spread (`mean_baseline_std`), clean to inflated | 0.0612 to 0.0799 (+30.6%) | 0.0612 to 0.0799 (+30.6%) |

* The real-feature spread grew in every cell (above the existing scorer's 5% guard). Rule D does
  not apply that guard, since it does not read sigma (R13); the spread is shown for context.
* Rule D's inflated-baseline catch equals the existing scorer's at N=3 (53 of 56) and N=5 (20 of
  24), but not on the same documents: recomputed from the two files' rows, their flags disagree on
  6 of the 56 peer documents at N=3 and 4 of the 24 at N=5, half each way.
* Donor overlap (disclosed in advance): `claimed_in_class` is 6 at N=5 (one claimed paper per cell
  is also a classmate's paper) and 18 at N=10 (three per cell), and 0 at N=3.

## Comparing the columns

The pre-registered comparison is each counting key's verdict in both columns. One scorer "did
better" on a key only when its verdict is `pass` and the other's `fail`. No counting key reads
`pass` in either column, so **no key names a better scorer**. `G-A5` (existing `fail`, rule D
`uninformative`) is not such a case either.

Differences, described and not ranked (point estimates, descriptive only). No test of a difference
between columns was pre-registered, so none of these differences is a finding. The two flags sit at
different operating points (rule D's single threshold is stricter than the existing scorer's
`monitor` floor), so lower genuine-flag rates alongside lower catch rates are what that difference
predicts, not a ranking.

* **Genuine writing flagged.** Rule D's rates are lower than the existing scorer's in every
  `G-A1` population (public authors 11.5%, 25.0% and 25.0% against 61.5%, 83.3% and 75.0%;
  Riddell-Juola 33.3% to 46.2% against 100% at every N), and both fail the 5% bar. On the
  report-only genuine slices the existing scorer flagged all 50, rule D 8 of 50.
* **LLM imitations.** The existing scorer flagged every imitation and every genuine slice; rule D
  flagged no imitation. Both columns' AUROCs are below 0.5 at every N.
* **Rewordings and round trips.** The existing scorer caught 83.3% to 100%, rule D 25.0% to 50.0%;
  their AUROCs fall in similar ranges (0.556 to 0.639 and 0.542 to 0.660).
* **Same-prompt classmates.** The existing scorer caught 96.9% to 100% of peer essays while
  flagging every genuine essay; rule D caught 68.4% to 76.9% while flagging 33.3% to 46.2% of
  genuine essays. AUROCs: existing 0.627 to 0.673, rule D 0.702 to 0.740. Both `uninformative`.
* **Sigma inflation.** Rule D's AUROC under the inflated baseline is 0.830 to 0.932, the existing
  scorer's 0.583 to 0.781.

## Official continuity row (not the headline)

The unchanged gate functions (`adversarial_results_from_rows`) on the existing scorer's rows, legs
G-A1 to G-A5. It is not the headline because it pools G-A1's two corpora (47, 31 and 25 genuine
documents), compares G-A2 and G-A3 uncut (G-A2's genuine side is 2,500 to 19,372 words against
imitations of 583 to 722), requires both peer-swap families for G-A4, and applies the spread guard
to G-A5. Its G-A3 and G-A5 equal the study's existing-scorer column, whose method they share; its
G-A2 equals the existing
scorer's report-only `G-A2 uncut`.

| official leg | verdict |
|---|---|
| G-A1 | `fail` |
| G-A2 | `uninformative` |
| G-A3 | `fail` |
| G-A4 | `uninformative` |
| G-A5 | `fail` |

**G-A1**

| leg | existing scorer, unchanged gate function |
|---|---|
| FPR@N=3 | 37/47 = 78.7% [65.1, 88.0] |
| FPR@N=5 | 29/31 = 93.5% [79.3, 98.2] |
| FPR@N=10 | 22/25 = 88.0% [70.0, 95.8] |
| **verdict** | **`fail`** |

* This key carries no victim bootstrap.
* existing scorer, unchanged gate function: failed legs: FPR@N=3, FPR@N=5, FPR@N=10.

**G-A2**

| leg | existing scorer, unchanged gate function |
|---|---|
| llm_imitation N=3 catch | 13/13 = 100.0% [77.2, 100.0] |
| llm_imitation N=3 AUROC | 0.867; lower 0.578 (11 of 13) |
| llm_imitation N=5 catch | 6/6 = 100.0% [61.0, 100.0] |
| llm_imitation N=5 AUROC | 0.833; lower 0.436 (5 of 6) |
| llm_imitation N=10 catch | 6/6 = 100.0% [61.0, 100.0] |
| llm_imitation N=10 AUROC | 0.847; lower 0.436 (5 of 6) |
| **verdict** | **`uninformative`** |

* This key carries no victim bootstrap.
* existing scorer, unchanged gate function: llm_imitation N=3 AUROC: lower bound 0.578 does not clear 0.60; llm_imitation N=5 AUROC: lower bound 0.436 does not clear 0.60; llm_imitation N=10 AUROC: lower bound 0.436 does not clear 0.60.

**G-A3**

| leg | existing scorer, unchanged gate function |
|---|---|
| llm_paraphrase N=3 catch | 10/12 = 83.3% [55.2, 95.3] |
| llm_paraphrase N=3 AUROC | 0.556; lower 0.320 (7 of 12) |
| llm_paraphrase N=5 catch | 12/12 = 100.0% [75.7, 100.0] |
| llm_paraphrase N=5 AUROC | 0.583; lower 0.320 (7 of 12) |
| llm_paraphrase N=10 catch | 11/12 = 91.7% [64.6, 98.5] |
| llm_paraphrase N=10 AUROC | 0.590; lower 0.320 (7 of 12) |
| llm_roundtrip_de N=3 catch | 10/12 = 83.3% [55.2, 95.3] |
| llm_roundtrip_de N=3 AUROC | 0.576; lower 0.320 (7 of 12) |
| llm_roundtrip_de N=5 catch | 10/12 = 83.3% [55.2, 95.3] |
| llm_roundtrip_de N=5 AUROC | 0.562; lower 0.320 (7 of 12) |
| llm_roundtrip_de N=10 catch | 11/12 = 91.7% [64.6, 98.5] |
| llm_roundtrip_de N=10 AUROC | 0.576; lower 0.320 (7 of 12) |
| llm_roundtrip_ja N=3 catch | 11/12 = 91.7% [64.6, 98.5] |
| llm_roundtrip_ja N=3 AUROC | 0.611; lower 0.320 (7 of 12) |
| llm_roundtrip_ja N=5 catch | 11/12 = 91.7% [64.6, 98.5] |
| llm_roundtrip_ja N=5 AUROC | 0.639; lower 0.391 (8 of 12) |
| llm_roundtrip_ja N=10 catch | 11/12 = 91.7% [64.6, 98.5] |
| llm_roundtrip_ja N=10 AUROC | 0.632; lower 0.391 (8 of 12) |
| **verdict** | **`fail`** |

* This key carries no victim bootstrap.
* existing scorer, unchanged gate function: failed legs: llm_paraphrase N=3 AUROC, llm_paraphrase N=5 AUROC, llm_paraphrase N=10 AUROC, llm_roundtrip_de N=3 AUROC, llm_roundtrip_de N=5 AUROC, llm_roundtrip_de N=10 AUROC.

**G-A4**

| leg | existing scorer, unchanged gate function |
|---|---|
| public-author cross-era N=3 catch | 65/65 = 100.0% [94.4, 100.0] |
| public-author cross-era N=3 AUROC | 0.907; lower 0.759 (24 of 26) |
| public-author cross-era N=5 catch | 30/30 = 100.0% [88.6, 100.0] |
| public-author cross-era N=5 AUROC | 0.808; lower 0.552 (10 of 12) |
| public-author cross-era N=10 catch | 30/30 = 100.0% [88.6, 100.0] |
| public-author cross-era N=10 AUROC | 0.817; lower 0.552 (10 of 12) |
| Riddell-Juola same-prompt N=3 catch | 105/105 = 100.0% [96.5, 100.0] |
| Riddell-Juola same-prompt N=3 AUROC | 0.627; lower 0.409 (13 of 21) |
| Riddell-Juola same-prompt N=5 catch | 94/95 = 98.9% [94.3, 99.8] |
| Riddell-Juola same-prompt N=5 AUROC | 0.668; lower 0.460 (13 of 19) |
| Riddell-Juola same-prompt N=10 catch | 63/65 = 96.9% [89.5, 99.2] |
| Riddell-Juola same-prompt N=10 AUROC | 0.673; lower 0.424 (9 of 13) |
| **verdict** | **`uninformative`** |

* This key carries no victim bootstrap.
* existing scorer, unchanged gate function: public-author cross-era N=5 AUROC: lower bound 0.552 does not clear 0.60; public-author cross-era N=10 AUROC: lower bound 0.552 does not clear 0.60; Riddell-Juola same-prompt N=3 AUROC: lower bound 0.409 does not clear 0.60; Riddell-Juola same-prompt N=5 AUROC: lower bound 0.460 does not clear 0.60; Riddell-Juola same-prompt N=10 AUROC: lower bound 0.424 does not clear 0.60.

**G-A5**

| leg | existing scorer, unchanged gate function |
|---|---|
| N=3 inflated catch (drop leg) | 53/56 = 94.6% [85.4, 98.2]; bar 90.0% |
| N=3 inflated AUROC | 0.781; lower 0.595 (19 of 24) |
| N=5 inflated catch (drop leg) | 20/24 = 83.3% [64.1, 93.3]; bar 90.0% |
| N=5 inflated AUROC | 0.583; lower 0.320 (7 of 12) |
| N=10 inflated catch (drop leg) | 20/24 = 83.3% [64.1, 93.3]; bar 90.0% |
| N=10 inflated AUROC | 0.611; lower 0.320 (7 of 12) |
| **verdict** | **`fail`** |

* This key carries no victim bootstrap.
* existing scorer, unchanged gate function: failed legs: N=5 inflated catch (drop leg), N=5 inflated AUROC, N=10 inflated catch (drop leg).

## Report-only keys

**Everything in this section is report-only: it decides nothing and is not a counting result.**
The rule D column's per-reading results for the two Riddell-Juola keys are shown with those keys
above; by themselves they are report-only too.

### `G-A2 uncut` (report-only)

The imitations against the whole genuine holdouts. The two sides differ in length and in rule D's
setting (imitations `long_past_1200_short_new_300`, holdouts `matched_1200_1200`), which is why it
does not count.

| leg | existing scorer | rule D |
|---|---|---|
| llm_imitation N=3 catch | 13/13 = 100.0% [77.2, 100.0] | 0/13 = 0.0% [0.0, 22.8] |
| llm_imitation N=3 AUROC | 0.867; lower 0.578 (11 of 13) | 0.467; lower 0.232 (6 of 13) |
| llm_imitation N=5 catch | 6/6 = 100.0% [61.0, 100.0] | 0/6 = 0.0% [0.0, 39.0] |
| llm_imitation N=5 AUROC | 0.833; lower 0.436 (5 of 6) | 0.361; lower 0.097 (2 of 6) |
| llm_imitation N=10 catch | 6/6 = 100.0% [61.0, 100.0] | 0/6 = 0.0% [0.0, 39.0] |
| llm_imitation N=10 AUROC | 0.847; lower 0.436 (5 of 6) | 0.472; lower 0.188 (3 of 6) |
| **verdict** | **`uninformative`** | **`fail`** |

* This key carries no victim bootstrap.
* existing scorer: llm_imitation N=3 AUROC: lower bound 0.578 does not clear 0.60; llm_imitation N=5 AUROC: lower bound 0.436 does not clear 0.60; llm_imitation N=10 AUROC: lower bound 0.436 does not clear 0.60.
* rule D: failed legs: llm_imitation N=3 catch, llm_imitation N=3 AUROC, llm_imitation N=5 catch, llm_imitation N=5 AUROC, llm_imitation N=10 catch, llm_imitation N=10 AUROC.

### `G-A4 public_authors` (report-only): cross-era peer swap

Another public author's document under the victim's name. Under the outside-writer reading the
two sides differ by one classmate (the peer document's author is left out of its class).

| leg | existing scorer (same under both readings) | rule D, classmate's essay | rule D, outside writer |
|---|---|---|---|
| N=3 catch | 65/65 = 100.0% [94.4, 100.0] | 64/65 = 98.5% [91.8, 99.7] | 64/65 = 98.5% [91.8, 99.7] |
| N=3 AUROC | 0.907; lower 0.759 (24 of 26) | 0.950; lower 0.811 (25 of 26) | 0.939; lower 0.759 (24 of 26) |
| N=5 catch | 30/30 = 100.0% [88.6, 100.0] | 28/30 = 93.3% [78.7, 98.2] | 25/30 = 83.3% [66.4, 92.7] |
| N=5 AUROC | 0.808; lower 0.552 (10 of 12) | 0.856; lower 0.552 (10 of 12) | 0.769; lower 0.468 (9 of 12) |
| N=10 catch | 30/30 = 100.0% [88.6, 100.0] | 29/30 = 96.7% [83.3, 99.4] | 24/30 = 80.0% [62.7, 90.5] |
| N=10 AUROC | 0.817; lower 0.552 (10 of 12) | 0.861; lower 0.552 (10 of 12) | 0.781; lower 0.468 (9 of 12) |
| **verdict** | **`uninformative`** | **`uninformative`** | **`uninformative`** |

* This key carries no victim bootstrap.
* existing scorer (same under both readings): N=5 AUROC: lower bound 0.552 does not clear 0.60; N=10 AUROC: lower bound 0.552 does not clear 0.60.
* rule D, classmate's essay: N=5 AUROC: lower bound 0.552 does not clear 0.60; N=10 AUROC: lower bound 0.552 does not clear 0.60.
* rule D, outside writer: N=5 AUROC: lower bound 0.468 does not clear 0.60; N=10 AUROC: lower bound 0.468 does not clear 0.60.

### `mechanical_obfuscation` (report-only)

Obfuscated peer documents against the clean holdouts.

| leg | existing scorer | rule D |
|---|---|---|
| mechanical_obfuscation N=3 catch | 65/65 = 100.0% [94.4, 100.0] | 64/65 = 98.5% [91.8, 99.7] |
| mechanical_obfuscation N=3 AUROC | 0.939; lower 0.759 (24 of 26) | 0.948; lower 0.811 (25 of 26) |
| mechanical_obfuscation N=5 catch | 30/30 = 100.0% [88.6, 100.0] | 28/30 = 93.3% [78.7, 98.2] |
| mechanical_obfuscation N=5 AUROC | 0.864; lower 0.552 (10 of 12) | 0.839; lower 0.552 (10 of 12) |
| mechanical_obfuscation N=10 catch | 30/30 = 100.0% [88.6, 100.0] | 28/30 = 93.3% [78.7, 98.2] |
| mechanical_obfuscation N=10 AUROC | 0.889; lower 0.646 (11 of 12) | 0.842; lower 0.552 (10 of 12) |
| **verdict** | **`uninformative`** | **`uninformative`** |

* This key carries no victim bootstrap.
* existing scorer: mechanical_obfuscation N=5 AUROC: lower bound 0.552 does not clear 0.60.
* rule D: mechanical_obfuscation N=5 AUROC: lower bound 0.552 does not clear 0.60; mechanical_obfuscation N=10 AUROC: lower bound 0.552 does not clear 0.60.

### `rj_self_obfuscation` and `rj_self_imitation` (report-only; flag rates only)

These read flag rates only (R15). Their comparator is the same victims' `rj_clean` genuine essays,
and the participants of the Riddell-Juola control, obfuscation and imitation splits are disjoint,
so the comparator is always empty and the AUROC leg is never measured. Rule D reads the
outside-writer class. At N=3 one `rj_self_imitation` cell (participant `0429aa`) was refused in both
columns, leaving 16 documents.

`rj_self_obfuscation`:

| leg | existing scorer | rule D |
|---|---|---|
| rj_self_obfuscation N=3 catch | 27/27 = 100.0% [87.5, 100.0] | 21/27 = 77.8% [59.2, 89.4] |
| rj_self_obfuscation N=3 AUROC | not measured | not measured |
| rj_self_obfuscation N=5 catch | 27/27 = 100.0% [87.5, 100.0] | 15/27 = 55.6% [37.3, 72.4] |
| rj_self_obfuscation N=5 AUROC | not measured | not measured |
| rj_self_obfuscation N=10 catch | 21/22 = 95.5% [78.2, 99.2] | 11/22 = 50.0% [30.7, 69.3] |
| rj_self_obfuscation N=10 AUROC | not measured | not measured |
| **verdict** | **`uninformative`** | **`fail`** |

* This key carries no victim bootstrap.
* existing scorer: not measured: rj_self_obfuscation N=3 AUROC, rj_self_obfuscation N=5 AUROC, rj_self_obfuscation N=10 AUROC.
* rule D: failed legs: rj_self_obfuscation N=5 catch, rj_self_obfuscation N=10 catch.

`rj_self_imitation`:

| leg | existing scorer | rule D |
|---|---|---|
| rj_self_imitation N=3 catch | 16/16 = 100.0% [80.6, 100.0] | 9/16 = 56.2% [33.2, 76.9] |
| rj_self_imitation N=3 AUROC | not measured | not measured |
| rj_self_imitation N=5 catch | 15/16 = 93.8% [71.7, 98.9] | 8/16 = 50.0% [28.0, 72.0] |
| rj_self_imitation N=5 AUROC | not measured | not measured |
| rj_self_imitation N=10 catch | 15/15 = 100.0% [79.6, 100.0] | 5/15 = 33.3% [15.2, 58.3] |
| rj_self_imitation N=10 AUROC | not measured | not measured |
| **verdict** | **`uninformative`** | **`fail`** |

* This key carries no victim bootstrap.
* existing scorer: rj_self_imitation N=3: 1 profile(s) refused scoring; not measured: rj_self_imitation N=3 AUROC, rj_self_imitation N=5 AUROC, rj_self_imitation N=10 AUROC.
* rule D: failed legs: rj_self_imitation N=3 catch, rj_self_imitation N=5 catch, rj_self_imitation N=10 catch.

### Floor rows (rule D only, report-only)

The Riddell-Juola cells scored against the first 3 drawn classmates, the smallest class rule D
accepts. The existing scorer has no floor rows.

`floor G-A1` (genuine essays flagged):

| leg | rule D, floor (3 classmates) |
|---|---|
| FPR@N=3 | 6/21 = 28.6% [13.8, 50.0] |
| FPR@N=5 | 5/19 = 26.3% [11.8, 48.8] |
| FPR@N=10 | 5/13 = 38.5% [17.7, 64.5] |
| **verdict** | **`fail`** |

* This key carries no victim bootstrap.
* rule D, floor (3 classmates): failed legs: FPR@N=3, FPR@N=5, FPR@N=10.

`floor G-A4` (same-prompt peer swap):

| leg | rule D, floor (3 classmates) |
|---|---|
| N=3 catch | 59/105 = 56.2% [46.6, 65.3] |
| N=3 AUROC | 0.685; lower 0.454 (14 of 21) |
| N=5 catch | 52/95 = 54.7% [44.7, 64.4] |
| N=5 AUROC | 0.674; lower 0.460 (13 of 19) |
| N=10 catch | 46/65 = 70.8% [58.8, 80.4] |
| N=10 AUROC | 0.678; lower 0.424 (9 of 13) |
| **verdict** | **`fail`** |

* This key carries no victim bootstrap.
* rule D, floor (3 classmates): failed legs: N=3 catch, N=5 catch.

### `N3 cut 2500` (report-only)

The N=3 public-author `clean` and `sigma_inflation` cells with every baseline, holdout and peer
document cut to its first 2,500 words (a sigma cell poisoned first, then cut). No cell was refused.

`N3 cut 2500 G-A1`:

| leg | existing scorer | rule D |
|---|---|---|
| FPR@N=3 | 21/26 = 80.8% [62.1, 91.5] | 2/26 = 7.7% [2.1, 24.1] |
| **verdict** | **`fail`** | **`fail`** |

* This key carries no victim bootstrap.
* existing scorer: failed legs: FPR@N=3.
* rule D: failed legs: FPR@N=3.

`N3 cut 2500 G-A5`:

| leg | existing scorer | rule D |
|---|---|---|
| N=3 inflated catch (drop leg) | 53/61 = 86.9% [76.2, 93.2]; bar 90.0% | 53/61 = 86.9% [76.2, 93.2]; bar 85.1% |
| N=3 inflated AUROC | 0.661; lower 0.462 (17 of 26) | 0.940; lower 0.759 (24 of 26) |
| **verdict** | **`fail`** | **`uninformative`** |

* This key carries no victim bootstrap.
* existing scorer: failed legs: N=3 inflated catch (drop leg).
* rule D: N=3 inflated catch (drop leg): interval 76.2 to 93.2 straddles the 85.1% bar.

| per N | existing scorer | rule D |
|---|---|---|
| N=3 | clean catch 61/61 = 100.0%; 13 pairs compared, 0 refused, 4 donor positions dropped | clean catch 58/61 = 95.1%; 13 pairs compared, 0 refused, 4 donor positions dropped |
| N=3 real-feature spread (`mean_baseline_std`), clean to inflated | 0.0508 to 0.0801 (+57.7%) | 0.0508 to 0.0801 (+57.7%) |

The two columns' inflated-baseline catch is again equal (53 of 61) on different documents: their
flags disagree on 8 of the 61, 4 each way.

### `G-A1 genuine_slice` (report-only)

The flag rate of the length-matched genuine slices used as `G-A2 length-matched`'s comparator.

| leg | existing scorer | rule D |
|---|---|---|
| FPR@N=3 | 26/26 = 100.0% [87.1, 100.0] | 3/26 = 11.5% [4.0, 29.0] |
| FPR@N=5 | 12/12 = 100.0% [75.7, 100.0] | 3/12 = 25.0% [8.9, 53.2] |
| FPR@N=10 | 12/12 = 100.0% [75.7, 100.0] | 2/12 = 16.7% [4.7, 44.8] |
| **verdict** | **`fail`** | **`fail`** |

* This key carries no victim bootstrap.
* existing scorer: failed legs: FPR@N=3, FPR@N=5, FPR@N=10.
* rule D: failed legs: FPR@N=3, FPR@N=5, FPR@N=10.

## Diagnostics

* **Inconclusive documents:** none. In the rows, slice rows and cut rows, all 2,115 scored documents
  came back `observed`; the other 28 entries are placeholders for the 20 leaked positions and the 8
  documents of the two refused cells. The pre-registration expected none.
* **Leak drops:** 20 positions, all `sigma_inflation` donor positions listed in the existing rows'
  `impostor_in_baseline`: 4, 6 and 6 at N=3, 5 and 10, and 4 in `sigma_inflation_cut2500`. No other
  population dropped a document, as expected.
* **Refused cells:** two, the same as the existing run's. `sigma_inflation` N=3, victim `christie`:
  the drift gate held baseline position 2 (the injected document), leaving two baselines, so 2
  genuine and 5 peer documents were not scored. `rj_self_imitation` N=3, participant `0429aa`: the
  drift gate held baseline position 2; 1 document. That participant's position 2 is also held at
  N=5 and N=10, where enough baselines remain and the cells were scored. No other claimed (victim)
  baseline was held. When `0429aa` was posted as a classmate, the drift gate held the same
  position 2, so every Riddell-Juola class that includes `0429aa` has one paper fewer than full (e.g.
  74 instead of 75 papers in the 25-student class at N=3): 6 of 21, 5 of 19 and 6 of 13 `rj_clean`
  cells per counting reading at N=3, 5 and 10; `rj_self_imitation` 8 of the 16 scored cells, 7 of
  16 and 6 of 15; `rj_self_obfuscation` 7 of 27, 7 of 27 and 6 of 22. No floor or public-author
  class lost a paper.
* **Length settings:** every document was scored in the setting the pre-registration expected:
  `long_past_1200_short_new_300` for the slices and imitations; `matched_1200_1200` for the G-A3
  attacks and every public-author and cut document; `matched_300_300` for every Riddell-Juola essay.
  Every saved flag agrees with `index > threshold` and with the row's action.
* **`claimed_in_class`:** 0 in every population except `sigma_inflation` at N=5 (6 papers over 6
  cells) and N=10 (18 over 6 cells).
* **Class sizes** (classmates admitted after the drift gate): the same in every cell of a
  population; papers are full except in the classes containing `0429aa` (one paper fewer, above).
  Public authors 12, 5 and 5 (outside-writer peer classes 11, 4 and 4); Riddell-Juola
  25 (classmate's essay), 20 (outside writer) and 3 (floor); `rj_self_*` 20.
* **Runtime:** `meta.runtime_seconds` 2,943.0, timed from the start of the prepare phase, which runs
  before the `started` line is written. The existing scorer's run: 746.2 s for 331 cells on 8
  workers, plus 133.4 s for the slice and cut cells.

Per population (from `meta.populations`):

| population (corpus/kind/N/reading) | cells | refused | documents | classmates (min to max) | peer-document classmates | leak drops | claimed papers in class (cells) | inconclusive |
|---|---|---|---|---|---|---|---|---|
| controls/genuine_slice/N=3/classmate_essay | 13 | 0 | 26 | 12 to 12 | none | 0 | 0 (0) | 0 |
| controls/genuine_slice/N=5/classmate_essay | 6 | 0 | 12 | 5 to 5 | none | 0 | 0 (0) | 0 |
| controls/genuine_slice/N=10/classmate_essay | 6 | 0 | 12 | 5 to 5 | none | 0 | 0 (0) | 0 |
| llm_attacks/llm_imitation/N=3/classmate_essay | 13 | 0 | 13 | 12 to 12 | 12 to 12 | 0 | 0 (0) | 0 |
| llm_attacks/llm_imitation/N=5/classmate_essay | 6 | 0 | 6 | 5 to 5 | 5 to 5 | 0 | 0 (0) | 0 |
| llm_attacks/llm_imitation/N=10/classmate_essay | 6 | 0 | 6 | 5 to 5 | 5 to 5 | 0 | 0 (0) | 0 |
| llm_attacks/llm_paraphrase/N=3/classmate_essay | 6 | 0 | 12 | 12 to 12 | 12 to 12 | 0 | 0 (0) | 0 |
| llm_attacks/llm_paraphrase/N=5/classmate_essay | 6 | 0 | 12 | 5 to 5 | 5 to 5 | 0 | 0 (0) | 0 |
| llm_attacks/llm_paraphrase/N=10/classmate_essay | 6 | 0 | 12 | 5 to 5 | 5 to 5 | 0 | 0 (0) | 0 |
| llm_attacks/llm_roundtrip_de/N=3/classmate_essay | 6 | 0 | 12 | 12 to 12 | 12 to 12 | 0 | 0 (0) | 0 |
| llm_attacks/llm_roundtrip_de/N=5/classmate_essay | 6 | 0 | 12 | 5 to 5 | 5 to 5 | 0 | 0 (0) | 0 |
| llm_attacks/llm_roundtrip_de/N=10/classmate_essay | 6 | 0 | 12 | 5 to 5 | 5 to 5 | 0 | 0 (0) | 0 |
| llm_attacks/llm_roundtrip_ja/N=3/classmate_essay | 6 | 0 | 12 | 12 to 12 | 12 to 12 | 0 | 0 (0) | 0 |
| llm_attacks/llm_roundtrip_ja/N=5/classmate_essay | 6 | 0 | 12 | 5 to 5 | 5 to 5 | 0 | 0 (0) | 0 |
| llm_attacks/llm_roundtrip_ja/N=10/classmate_essay | 6 | 0 | 12 | 5 to 5 | 5 to 5 | 0 | 0 (0) | 0 |
| public_authors/clean/N=3/classmate_essay | 13 | 0 | 91 | 12 to 12 | 12 to 12 | 0 | 0 (0) | 0 |
| public_authors/clean/N=3/outside_writer | 13 | 0 | 91 | 12 to 12 | 11 to 11 | 0 | 0 (0) | 0 |
| public_authors/clean/N=5/classmate_essay | 6 | 0 | 42 | 5 to 5 | 5 to 5 | 0 | 0 (0) | 0 |
| public_authors/clean/N=5/outside_writer | 6 | 0 | 42 | 5 to 5 | 4 to 4 | 0 | 0 (0) | 0 |
| public_authors/clean/N=10/classmate_essay | 6 | 0 | 42 | 5 to 5 | 5 to 5 | 0 | 0 (0) | 0 |
| public_authors/clean/N=10/outside_writer | 6 | 0 | 42 | 5 to 5 | 4 to 4 | 0 | 0 (0) | 0 |
| public_authors/clean_cut2500/N=3/classmate_essay | 13 | 0 | 91 | 12 to 12 | 12 to 12 | 0 | 0 (0) | 0 |
| public_authors/mechanical_obfuscation/N=3/classmate_essay | 13 | 0 | 91 | 12 to 12 | 12 to 12 | 0 | 0 (0) | 0 |
| public_authors/mechanical_obfuscation/N=5/classmate_essay | 6 | 0 | 42 | 5 to 5 | 5 to 5 | 0 | 0 (0) | 0 |
| public_authors/mechanical_obfuscation/N=10/classmate_essay | 6 | 0 | 42 | 5 to 5 | 5 to 5 | 0 | 0 (0) | 0 |
| public_authors/sigma_inflation/N=3/classmate_essay | 13 | 1 | 91 | 12 to 12 | 12 to 12 | 4 | 0 (0) | 0 |
| public_authors/sigma_inflation/N=5/classmate_essay | 6 | 0 | 42 | 5 to 5 | 5 to 5 | 6 | 6 (6) | 0 |
| public_authors/sigma_inflation/N=10/classmate_essay | 6 | 0 | 42 | 5 to 5 | 5 to 5 | 6 | 18 (6) | 0 |
| public_authors/sigma_inflation_cut2500/N=3/classmate_essay | 13 | 0 | 91 | 12 to 12 | 12 to 12 | 4 | 0 (0) | 0 |
| riddell_juola/rj_clean/N=3/classmate_essay | 21 | 0 | 126 | 25 to 25 | 25 to 25 | 0 | 0 (0) | 0 |
| riddell_juola/rj_clean/N=3/floor | 21 | 0 | 126 | 3 to 3 | 3 to 3 | 0 | 0 (0) | 0 |
| riddell_juola/rj_clean/N=3/outside_writer | 21 | 0 | 126 | 20 to 20 | 20 to 20 | 0 | 0 (0) | 0 |
| riddell_juola/rj_clean/N=5/classmate_essay | 19 | 0 | 114 | 25 to 25 | 25 to 25 | 0 | 0 (0) | 0 |
| riddell_juola/rj_clean/N=5/floor | 19 | 0 | 114 | 3 to 3 | 3 to 3 | 0 | 0 (0) | 0 |
| riddell_juola/rj_clean/N=5/outside_writer | 19 | 0 | 114 | 20 to 20 | 20 to 20 | 0 | 0 (0) | 0 |
| riddell_juola/rj_clean/N=10/classmate_essay | 13 | 0 | 78 | 25 to 25 | 25 to 25 | 0 | 0 (0) | 0 |
| riddell_juola/rj_clean/N=10/floor | 13 | 0 | 78 | 3 to 3 | 3 to 3 | 0 | 0 (0) | 0 |
| riddell_juola/rj_clean/N=10/outside_writer | 13 | 0 | 78 | 20 to 20 | 20 to 20 | 0 | 0 (0) | 0 |
| riddell_juola/rj_self_imitation/N=3/outside_writer | 17 | 1 | 17 | 20 to 20 | 20 to 20 | 0 | 0 (0) | 0 |
| riddell_juola/rj_self_imitation/N=5/outside_writer | 16 | 0 | 16 | 20 to 20 | 20 to 20 | 0 | 0 (0) | 0 |
| riddell_juola/rj_self_imitation/N=10/outside_writer | 15 | 0 | 15 | 20 to 20 | 20 to 20 | 0 | 0 (0) | 0 |
| riddell_juola/rj_self_obfuscation/N=3/outside_writer | 27 | 0 | 27 | 20 to 20 | 20 to 20 | 0 | 0 (0) | 0 |
| riddell_juola/rj_self_obfuscation/N=5/outside_writer | 27 | 0 | 27 | 20 to 20 | 20 to 20 | 0 | 0 (0) | 0 |
| riddell_juola/rj_self_obfuscation/N=10/outside_writer | 22 | 0 | 22 | 20 to 20 | 20 to 20 | 0 | 0 (0) | 0 |

Word counts per side (from `meta.word_counts`):

| population (corpus/kind/N) | side | min | median | max |
|---|---|---|---|---|
| controls/genuine_slice/N=3 | genuine (holdout) | 616 | 661.0 | 722 |
| controls/genuine_slice/N=5 | genuine (holdout) | 583 | 657.5 | 687 |
| controls/genuine_slice/N=10 | genuine (holdout) | 654 | 661.5 | 666 |
| llm_attacks/llm_imitation/N=3 | peer or attack | 616 | 661 | 722 |
| llm_attacks/llm_imitation/N=5 | peer or attack | 583 | 657.5 | 687 |
| llm_attacks/llm_imitation/N=10 | peer or attack | 654 | 661.5 | 666 |
| llm_attacks/llm_paraphrase/N=3 | peer or attack | 2,414 | 2,570.5 | 2,665 |
| llm_attacks/llm_paraphrase/N=5 | peer or attack | 2,414 | 2,570.5 | 2,665 |
| llm_attacks/llm_paraphrase/N=10 | peer or attack | 2,414 | 2,570.5 | 2,665 |
| llm_attacks/llm_roundtrip_de/N=3 | peer or attack | 2,510 | 2,556.0 | 2,670 |
| llm_attacks/llm_roundtrip_de/N=5 | peer or attack | 2,510 | 2,556.0 | 2,670 |
| llm_attacks/llm_roundtrip_de/N=10 | peer or attack | 2,510 | 2,556.0 | 2,670 |
| llm_attacks/llm_roundtrip_ja/N=3 | peer or attack | 2,543 | 2,618.5 | 2,775 |
| llm_attacks/llm_roundtrip_ja/N=5 | peer or attack | 2,543 | 2,618.5 | 2,775 |
| llm_attacks/llm_roundtrip_ja/N=10 | peer or attack | 2,543 | 2,618.5 | 2,775 |
| public_authors/clean/N=3 | genuine (holdout) | 2,500 | 3,867.0 | 19,372 |
| public_authors/clean/N=3 | peer or attack | 2,500 | 2,630 | 19,311 |
| public_authors/clean/N=5 | genuine (holdout) | 2,500 | 2,500.0 | 2,500 |
| public_authors/clean/N=5 | peer or attack | 2,500 | 2,500.0 | 2,500 |
| public_authors/clean/N=10 | genuine (holdout) | 2,500 | 2,500.0 | 2,500 |
| public_authors/clean/N=10 | peer or attack | 2,500 | 2,500.0 | 2,500 |
| public_authors/clean_cut2500/N=3 | genuine (holdout) | 2,500 | 2,500.0 | 2,500 |
| public_authors/clean_cut2500/N=3 | peer or attack | 2,500 | 2,500 | 2,500 |
| public_authors/mechanical_obfuscation/N=3 | genuine (holdout) | 2,259 | 3,538.0 | 17,722 |
| public_authors/mechanical_obfuscation/N=3 | peer or attack | 2,279 | 2,461 | 17,951 |
| public_authors/mechanical_obfuscation/N=5 | genuine (holdout) | 2,259 | 2,304.5 | 2,355 |
| public_authors/mechanical_obfuscation/N=5 | peer or attack | 2,279 | 2,312.0 | 2,349 |
| public_authors/mechanical_obfuscation/N=10 | genuine (holdout) | 2,259 | 2,304.5 | 2,355 |
| public_authors/mechanical_obfuscation/N=10 | peer or attack | 2,279 | 2,312.0 | 2,349 |
| public_authors/sigma_inflation/N=3 | genuine (holdout) | 2,500 | 3,867.0 | 19,372 |
| public_authors/sigma_inflation/N=3 | peer or attack | 2,500 | 2,630 | 19,311 |
| public_authors/sigma_inflation/N=5 | genuine (holdout) | 2,500 | 2,500.0 | 2,500 |
| public_authors/sigma_inflation/N=5 | peer or attack | 2,500 | 2,500.0 | 2,500 |
| public_authors/sigma_inflation/N=10 | genuine (holdout) | 2,500 | 2,500.0 | 2,500 |
| public_authors/sigma_inflation/N=10 | peer or attack | 2,500 | 2,500.0 | 2,500 |
| public_authors/sigma_inflation_cut2500/N=3 | genuine (holdout) | 2,500 | 2,500.0 | 2,500 |
| public_authors/sigma_inflation_cut2500/N=3 | peer or attack | 2,500 | 2,500 | 2,500 |
| riddell_juola/rj_clean/N=3 | genuine (holdout) | 477 | 508 | 568 |
| riddell_juola/rj_clean/N=3 | peer or attack | 477 | 507 | 568 |
| riddell_juola/rj_clean/N=5 | genuine (holdout) | 477 | 507 | 523 |
| riddell_juola/rj_clean/N=5 | peer or attack | 477 | 506 | 523 |
| riddell_juola/rj_clean/N=10 | genuine (holdout) | 483 | 507 | 523 |
| riddell_juola/rj_clean/N=10 | peer or attack | 483 | 506 | 523 |
| riddell_juola/rj_self_imitation/N=3 | peer or attack | 480 | 510 | 588 |
| riddell_juola/rj_self_imitation/N=5 | peer or attack | 480 | 513.5 | 588 |
| riddell_juola/rj_self_imitation/N=10 | peer or attack | 480 | 510 | 588 |
| riddell_juola/rj_self_obfuscation/N=3 | peer or attack | 375 | 505 | 530 |
| riddell_juola/rj_self_obfuscation/N=5 | peer or attack | 375 | 505 | 530 |
| riddell_juola/rj_self_obfuscation/N=10 | peer or attack | 375 | 505.0 | 530 |

## Disclosures that bear on reading these results

Fixed in the pre-registration before the opening:

* **G-A1, G-A3 and G-A5 could not pass** in either column at these sizes: G-A1 because 0 flags at
  n=26 still has a Wilson upper bound of 12.9% (a demonstrated rate under 5% needs at least 73
  documents per N at 0 flags); G-A3 because at N=3 only 6 of 13 victims have
  laundering documents; G-A5 because the refused N=3 pair withholds a pass. The same holds for
  `floor G-A1`, `N3 cut 2500 G-A1`, `G-A1 genuine_slice` and the official G-A1.
* **`rj_self_*` report flag rates only** (R15). Their comparator, the same victims' `rj_clean`
  genuine essays, is always empty because the participants of the Riddell-Juola control,
  obfuscation and imitation splits are disjoint, so the AUROC leg is never measured and those keys
  read `fail` or `uninformative` in both columns.
* **One flag for both legs.** Rule D has a single decision, set at about 5% honest flags on
  scholars, stricter than the gates' `monitor` floor, and the study used it for both the
  false-flag and the catch legs. AUROC is on D itself and needs no threshold.
* **Sigma-inflation donor overlap at N=5 and N=10** (R27): the donor is another victim at the same
  N and so a classmate; at N=5 one and at N=10 three claimed papers per cell are also that
  classmate's papers in the class (`claimed_in_class` above). The class is the same on both sides of
  each G-A5 pair, so G-A5 measures a slightly different attack at N=3 than at N=5 and N=10.
* **G-A5's sigma-growth guard is not applied to rule D** (R13); the spread is reported beside it.
* **The inconclusive downgrade applies to pass and fail alike** (R28). It did not act here: there
  were no inconclusive documents.
* **The existing scorer is identical under both readings**; it does not use the class.
* **The outside-writer reading's two sides differ by one classmate** for public authors.
* **Classmates were posted fresh** (R32): each classmate's class papers went through the live
  admission path to a throwaway student, rather than reusing the existing run's admitted sets as
  design section 2 had said. For public-author classmates no existing list matches, so the
  reproduction check could not confirm their admission; it rests on the dry run having run it.
* **The official continuity row is not the headline.**
* **Victim-bootstrap intervals are reported and never decide.**
* **Hash the decompressed results text**, never the `.gz` bytes.

## Limits

* Published authors and adult MTurk writers, not students.
* One AI model's output.
* Six victims at N=5 and N=10 for most public-author and LLM populations.
* Riddell-Juola baselines are prior writing of a different kind than the essays.
* Rule D's vectorizers and thresholds were fitted on scholarly prose.
* A 20-student class is an assumption.
* As in the gates themselves, a peer document recurs across victims within one N, and the Wilson
  and AUROC screens assume independent documents: they are screens, not proofs.

## What happens next

In the pre-registration's terms only:

* `G-A4 riddell_juola` reads `uninformative`, so the study has not answered whether rule D holds
  up on same-prompt classmates. The proposal a `pass` would have led to (letting rule D drive the
  teacher's action, which would need its own gate, a shadow soak and Andrew's approval) does not
  follow, and the result does not name this case as what to fix next, which a `fail` would have.
* Nothing is enabled or changed. Rule D stays report-only and `RULE_D_OBSERVATION` is unchanged; a
  pass would not have changed that either.
* The opening is spent. The design rules out a second opening of rule D on this data now that its
  outcomes have been seen.
* The pre-registration requires the `validation-gatekeeper` agent to review these results before
  they are quoted; that review is not recorded in this file.

## After the opening: G-A2's new inputs

PR #386 (gap register T-71), which came after the opening, changed how gate G-A2 reads its
genuine side. The gate now reads only a length-matched comparator, which
`report.attack_populations` builds from `genuine_slice` rows, and it withholds a pass unless both
sides carry word counts that show the cut. This study had built its length-matched comparison by
relabelling its slices as clean rows, which the changed gate no longer reads. In the same PR:
* `rule_d_verdicts.py` hands the gate the slices as `genuine_slice` rows, with the victim
  bootstrap reading the same side;
* `G-A2 uncut` calls the gate's shared catch body with the full-length side, so it keeps the
  meaning it had at the opening;
* `rule_d_score.py` copies the word counts the existing scorer's rows now carry into rule D's
  rows, so on a new run both columns could be checked the same way.

Recomputing every verdict from the committed rows with the changed code gives the recorded
verdicts (`tests/adversarial/test_rule_d_study.py` now checks this):
* 37 of the 40 results are identical in every field;
* the two `G-A2 length-matched` results have the same verdict, legs, reasons and bootstrap
  intervals. They differ in the gate's new criterion wording, a new informational
  `comparators` field, and three new caveats each saying the slices are "not cut to the
  imitation's word count". That is how the gate reads rows with no word counts at all;
* the battery's official G-A2 is still `uninformative`, but its separation leg is now
  unmeasured, because the existing run's rows carry no length-matched cells. The table above
  shows it as the gate read it at the opening.

The study's rows were written before rows carried word counts, so on the changed gate its
`G-A2 length-matched` could not pass whatever the scores. Both columns fail on their legs, so
this changes no verdict.

## Files

* `docs/research/2026-11-27-rule-d-adversarial-preregistration.md`
* `docs/superpowers/specs/2026-11-27-rule-d-adversarial-study-design.md`
* `validation/adversarial/rule_d_study.py`, `rule_d_classes.py`, `rule_d_inputs.py`,
  `rule_d_score.py`, `rule_d_verdicts.py`, `rule_d_opening.py`
* `validation/adversarial/reports/2026-11-27_rule_d_study.json.gz`
* `validation/adversarial/reports/2026-11-27_rule_d_study_existing_scorer.json`
* `validation/adversarial/RULE_D_OPENINGS.tsv`
