# Plain-writer direction study Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Test whether PR #389's AI-imitation direction pattern scores human writing by the same 58 Riddell-Juola writers (honest, deliberately plain, disguised) as AI, and whether it still separates imitations of the plainest writers.

**Architecture:** One report-only module, `validation/adversarial/plain_direction.py`, importing selection, scoring helpers, z handling and the model fit from `validation/adversarial/modern_direction.py`. Protocol and analysis code are committed before any human piece is scored; the scored report is committed after.

**Tech Stack:** Python 3.11, numpy, scikit-learn (LogisticRegression, StandardScaler, roc_auc_score), the live scoring route via `validation/adversarial/report.py` and `tier_overlap`'s z capture.

**Spec:** `docs/superpowers/specs/2026-12-02-plain-writer-direction-design.md`

## Global Constraints

- Report-only: no change under `original/`, no constant, flag or gate change.
- No new AI text, no downloads.
- Python: `/Users/andrew/Code/Orig/.venv/bin/python` (this worktree has no `.venv`).
- Seed: `np.random.SeedSequence(2026120201)`, spawned per stage.
- Primary columns: `modern_direction.REGISTERED_MEASURABLE["riddell_juola"]` minus tier 16 minus `mean_sentence_length, comma_rate, pos_bigram_entropy, pos_trigram_entropy, subordination_ratio, filler_hedge_cluster_rate, arc_resolution_score`.
- S4 signs: `avg_word_length` -1, `function_word_ratio` +1, `nominalization_density` -1, `burstiness` -1 (positive = plainer than the writer's past papers).
- Readings and thresholds exactly as the spec: Holm over the 3 groups at 0.05; "cannot tell" needs Wilson 95% upper bound < 0.80; catch point = pooled 20th percentile of held-out imitation scores; Q2 "not separated" at AUROC <= 0.65; 5,000 Q2 shuffles.
- No U+2014/U+2015 in any file, commit or PR text.
- Commit trailer `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. A human piece shorter than its writer's imitation: `human_cut` would equal `human`; mark the doc `cut_is_whole: true` and still score it.
2. A document whose z capture failed (`z` is None): excluded from every statistic and counted in the report, never treated as zeros.
3. A named feature inactive on a document: S4 averages the active named features only; none active gives NaN, excluded from Q0 counts and reported.
4. A tie between a writer's imitation and human scores: dropped from the sign test and counted.
5. Rescored PR #389 cells that differ from its stored report: `run` stops with the differing cells listed instead of writing a report.

---

### Task 1: Protocol and analysis

**Files:**
- Create: `validation/adversarial/plain_direction.py` (docstring = protocol and readings, constants, analysis functions)
- Test: `tests/adversarial/test_plain_direction.py`

**Interfaces:**
- Consumes: `modern_direction.{REGISTERED_MEASURABLE, CORPUS, zfill, sign_p, wilson, holm, _fit, _emp_p_hi, OLD_REPORT, old_data, measurable_mask}`; `original.constants.{ALL_FEATURE_CODES, FEATURE_TIER}`.
- Produces:
  - `CONDITIONS = {"control": "honest", "imitation": "mccarthy", "obfuscation": "disguise"}` (split name -> group label)
  - `primary_columns() -> list[int]`
  - `plainness(z: np.ndarray, active: np.ndarray) -> float`
  - `held_out_scores(docs: list[dict], cols: list[int]) -> np.ndarray` (one score per doc; for writer w, a model fitted on the other writers' imitation and slice docs)
  - `old_model_scores(docs: list[dict]) -> np.ndarray` (PR #389's test E model, fitted once on the old authors)
  - `paired(scores, docs, condition_of: dict[str, str]) -> dict[str, dict]` (per group: k imitation higher, n, ties, p)
  - `q1_readings(paired_out: dict) -> dict[str, dict]` (adds p_holm, share, Wilson CI, reading)
  - `q0_check(docs, condition_of) -> dict`
  - `catch_rates(scores, docs, condition_of) -> dict`
  - `q2(scores, docs, past_index: dict[str, float], rng) -> dict`
  - `analyze(docs: list[dict], past_index: dict[str, float], condition_of: dict[str, str]) -> dict`

- [ ] **Step 1: Write the failing tests** (synthetic docs built with a `_doc(group, victim, z=..., index=...)` helper like `tests/adversarial/test_direction.py`):
  - `test_primary_columns_drop_tier16_and_cut_artifacts`: no tier-16 code, none of the 7, every code in the registered riddell_juola set, count = registered count - 8 tier-16 - 7.
  - `test_plainness_signs_and_inactive`: z = {avg_word_length: -1, function_word_ratio: +1, nominalization_density: -1, burstiness: -1} all active gives +1.0; only `avg_word_length` active at -2 gives +2.0; none active gives NaN.
  - `test_held_out_scores_never_see_the_writer`: a writer whose own docs are relabelled leaves their own scores unchanged.
  - `test_paired_counts_and_ties`: 3 writers, imitation above human for 2, equal for 1: k=2, n=2, ties=1.
  - `test_q1_readings`: k=15 of 15 gives "tells AI from this writing"; 0 of 15 gives "reads this writing as more AI-like than the AI"; 8 of 15 gives "cannot tell them apart" (Wilson upper < 0.80); 10 of 15 gives "uninformative".
  - `test_q0_uninformative_when_not_plainer`: McCarthy S4 all negative gives `plainer: False` and the McCarthy Q1 reading becomes "uninformative: the pieces were not plainer".
  - `test_catch_rates_threshold`: imitation scores 0.1..1.0 in steps of 0.1, threshold = their 20th percentile, a human doc at 0.95 is flagged, at 0.05 is not.
  - `test_q2_thirds_and_readings`: 9 writers split 3/3/3 by index; plainest third with perfect separation reads "still separated" (p < 0.05 with few shuffles is allowed to be "uncertain"; assert reading in the allowed pair), a third with reversed scores reads "not separated".
  - `test_docs_without_z_are_excluded_and_counted`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `/Users/andrew/Code/Orig/.venv/bin/python -m pytest tests/adversarial/test_plain_direction.py -q`
Expected: FAIL (module not found)

- [ ] **Step 3: Implement the module.** Docstring states the protocol and readings from the spec verbatim in substance. `held_out_scores` uses `modern_direction._fit` on docs with `group in ("imitation", "slice")` of the other writers and predicts every doc of writer w. `q2` shuffles labels within writer over the fixed held-out predictions (as `modern_direction.transfer_test` does), one-sided p by `_emp_p_hi`. Thirds: sort writers by (index, writer id), sizes `n//3`, `n - 2*(n//3)`, `n//3` from plainest to least plain.

- [ ] **Step 4: Run tests to verify they pass**

Run: `/Users/andrew/Code/Orig/.venv/bin/python -m pytest tests/adversarial/test_plain_direction.py -q`
Expected: all pass

### Task 2: Scoring, past-paper plainness and CLI

**Files:**
- Modify: `validation/adversarial/plain_direction.py`
- Test: `tests/adversarial/test_plain_direction.py`

**Interfaces:**
- Consumes: `modern_direction.{selection, load_imitations, build_jobs, public_selection, same_result, _semantic_backend}`, `tier_overlap.{_init, _run_job, _round_doc, _scoring_code_changes}`, `imitation_controls.{cut_words, _git_sha}`, `fetch_riddell_juola.load_riddell_juola_split_by_id`, `original.features` extractor for raw feature values.
- Produces:
  - `study_pieces(imitated: set[str]) -> dict[str, tuple[str, str]]` (writer -> (group label, text))
  - `build_jobs(sel, imitations, pieces) -> list[tuple]` (PR #389's 174 jobs plus `human` and `human_cut` cells per writer)
  - `past_index(sel) -> dict[str, float]` (Q2 plainness index of each writer's three past papers)
  - `collect(workers: int) -> dict` (docs, meta, past_index, reproduce check)
  - CLI: `run --out PATH [--workers N]`, `check --report PATH` (recompute `analyze` from stored docs and compare with `same_result`)

- [ ] **Step 1: Write the failing tests**
  - `test_study_pieces_cover_the_58`: on the committed corpus, 58 writers, groups honest 19, mccarthy 15, disguise 24.
  - `test_build_jobs_add_two_cells_per_writer_with_the_same_past_papers`: `len(jobs) == 174 + 116`; each `human` cell's `profile.baselines` equals that writer's PR #389 past texts; `human_cut` text equals `cut_words(piece, len(imitation.split()))`.
  - `test_cut_is_whole_when_piece_is_shorter`: a 300-word piece against a 400-word imitation marks `cut_is_whole`.
  - `test_reproduce_check_lists_differences`: a stored doc with one altered z makes the check return that (group, victim, index).
  - `test_main_run_and_check_round_trip` with monkeypatched collect and small shuffle counts (pattern of `test_direction.py::test_main_runs_and_checks_its_own_output`).

- [ ] **Step 2: Run tests to verify they fail**

Run: `/Users/andrew/Code/Orig/.venv/bin/python -m pytest tests/adversarial/test_plain_direction.py -q`
Expected: the new tests FAIL

- [ ] **Step 3: Implement.** `collect` rescores all jobs with `tier_overlap._run_job` in a spawn pool (`initializer=tier_overlap._init`), compares the 290 rescored PR #389 docs with `reports/2026-12-02_modern_direction.json` by `same_result`, and raises with the differing keys if any differ. `past_index` extracts the four named raw features from each past text, averages per writer, standardises across writers, applies the S4 signs, averages.

- [ ] **Step 4: Run the module's tests and the neighbours**

Run: `/Users/andrew/Code/Orig/.venv/bin/python -m pytest tests/adversarial/test_plain_direction.py tests/adversarial/test_modern_direction.py tests/adversarial/test_direction.py -q`
Expected: all pass

- [ ] **Step 5: Commit the protocol before scoring** (Tasks 1 and 2 together, plus the spec and this plan)

```bash
git add validation/adversarial/plain_direction.py tests/adversarial/test_plain_direction.py docs/superpowers/specs/2026-12-02-plain-writer-direction-design.md docs/superpowers/plans/2026-12-02-plain-writer-direction.md
git commit -m "Add the pre-registered protocol for testing the AI direction on plain human writing"
```

### Task 3: Score and analyse

**Files:**
- Create: `validation/adversarial/reports/2026-12-02_plain_direction.json`
- Modify: `tests/adversarial/test_plain_direction.py` (add a test that the committed report recomputes)

- [ ] **Step 1: Run in the background**

Run: `/Users/andrew/Code/Orig/.venv/bin/python -m validation.adversarial.plain_direction run --out validation/adversarial/reports/2026-12-02_plain_direction.json --workers 8`
Expected: reproduce check passes (0 differing), 406 docs, report written, readings printed.

- [ ] **Step 2: Check it recomputes**

Run: `/Users/andrew/Code/Orig/.venv/bin/python -m validation.adversarial.plain_direction check --report validation/adversarial/reports/2026-12-02_plain_direction.json`
Expected: exit 0

- [ ] **Step 3: Add `test_committed_report_recomputes`** (stored Q1 counts, Q0, Q2 AUROCs recompute from stored docs), run the module tests, commit the report.

### Task 4: Review, note and PR

**Files:**
- Create: `docs/research/2026-12-02-plain-writer-direction.md`
- Modify: `docs/research/ADVERSARIAL_BASELINE_FINDINGS_2026-09-20.md` (one pointer paragraph)

- [ ] **Step 1:** Run the validation-gatekeeper and score-integrity-reviewer on the branch diff; fix their findings.
- [ ] **Step 2:** Write the note: the question, what was scored, the readings in the order Q0, Q1, Q2, the descriptive tables, anything added after the first run labelled post hoc, limits (adult online workers, not students or second-language writers; 15-24 per group).
- [ ] **Step 3:** Commit, push `claude/plain-writer-direction`, open a PR to `main` stating it is stacked on #389 and #387. Do not merge.
