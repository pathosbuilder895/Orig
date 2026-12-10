# validation/ — the instrumentation & validation layer

The scoring engine answers questions; this layer makes sure the questions
and answers can't get mixed up. Background: the 2026-07-30 Instrument
Report ("The instruments were broken, not the math") and
`docs/superpowers/specs/2026-07-31-instrumentation-validation-layer-design.md`.

## The rules the layer enforces

1. **Measurability is data** (`measurability.py`). Every feature column has
   a status — `measurable`, `scoring_only` (comparison-shaped, hardwired to
   0.5 outside scoring), `structurally_blank` (constant via a fallback path
   regardless of corpus, e.g. tier 12's `catastrophe_index`), `disabled`
   (tracks `DISABLED_FEATURE_GROUPS` live), or `corpus_limited` (measurable
   in principle but known-blank on a named corpus, e.g. tier 16's citation
   fingerprint on Plato/`public_authors` prose). Precedence is
   disabled > scoring_only > structurally_blank > corpus_limited > measurable.
   `assert_aggregatable(codes, corpus)` raises `MeasurabilityError` on any
   non-measurable column instead of silently averaging it in.
2. **Power before verdicts** (`power.py`). Conformal p-values floor at
   `1/(N+1)` (`conformal_p_floor`); `band_reachable`/`min_docs_for_band` say
   whether a given threshold is arithmetically reachable at a given N, and
   `wilson_interval`/`bar_decidable` answer the same question for a binomial
   rate. Gate verdicts (`GateResult` in `calibration_gate.py`) are
   three-valued — `pass` / `fail` / `uninformative` — and the dataclass
   itself enforces that `passed=True` iff `verdict=="pass"`, so the two
   fields can't drift apart. A gate whose criterion is unreachable at the
   current corpus size downgrades a would-be pass to `uninformative`; a
   genuine failure is never downgraded. **An `uninformative` verdict must
   never be quoted as a pass** — `python -m validation.calibration_gate
   --strict` folds `uninformative` into `fail` for exactly that reason (the
   non-strict default still runs but prints which gates were uninformative,
   so a bare exit code can't hide it).
3. **Reports carry their spec** (`experiment.py`). Every runner builds an
   `ExperimentSpec` (task / git SHA / seed / env lock / corpus composition /
   windowing / features / aggregation / thresholds) and embeds it under an
   `"experiment"` key in its report JSON. `diff_specs()` explains why two
   runs disagree and raises if asked to compare runs with different `task`
   values — those answer different questions and are not comparable.
4. **Corpus floors are policy** (`corpus_policy.py`, `manifest_schema.py`).
   Only the **attribution** floor is actually enforced today, by
   `validation/public_authors/run.py` calling `check_attribution_pool()` at
   load time: **>= 300 words** (`ATTRIBUTION_MIN_WORDS`) **and** >= 3
   baseline documents per candidate (`ATTRIBUTION_MIN_BASELINE_DOCS`); short
   texts are verification-only, never attribution candidates. The
   attribution word floor is 300, matching the declared verification floor
   — not 500. That's a measured decision (2026-07-31): at 500 words, the
   real manifest loses *all three* of author `kempis`'s baseline documents
   (393–499 words each) — the same author an earlier corpus (chunker) fix
   had just repaired. The two constants are kept as separate names so
   attribution can be raised independently once the corpus carries longer
   chunks. A policy violation never aborts a run: `check_attribution_pool()`
   returns a list of `PolicyViolation`s (`short_document` / `thin_baseline`)
   and the caller **excludes** the offending document or author from the
   candidate pool, then re-checks the remaining floors — the run continues
   on whoever is left (see the real example below). The **verification**
   floor (`VERIFICATION_MIN_WORDS=300`, `check_verification_pool()`) is a
   declared constant with no production caller yet — exercised only by
   `tests/test_corpus_policy.py`, not wired into any runner.
   `genre_dominance` is a *separate*
   check on a *different* task: `check_genre_balance()` flags a
   weight-derivation corpus where one genre exceeds 60% of the words, and
   its only caller (`scripts/derive_measured_weights.py`) prints it as an
   advisory to stderr. It excludes nothing and never touches the
   attribution candidate pool. `manifest_schema.py`'s
   `CorpusEntry` carries `genre` and a `Provenance` enum
   (`real_historical` / `synthetic_ai` / `student_pilot`). No committed
   corpus is `student_pilot`: the seminary corpus is 25 essays generated
   from templates by `validation/generate_modern_corpus.py` plus 114
   Gutenberg sermons. Reports written before 2026-10-21 (including
   `calibration_report_2026-09-07.json`) label it `student_pilot`; that
   label was wrong and is now `synthetic_template+real_historical`.
5. **Attribution is an ensemble** (`attribution/delta.py`,
   `attribution/ensemble.py`). Three independent engines score the same
   held-out essay: the existing deviation-calibrated scorer, a cosine-delta
   nearest-centroid engine, and a classic Burrows'-Delta (MFW) engine that
   reads raw text directly with no dependency on the feature pipeline. Both
   delta engines z-score against the *candidate pool's* spread, never a
   single author's own baseline spread, so a loose per-author baseline can't
   become an attribution black hole. `ensemble_vote()` attributes on 2-of-3
   agreement and naming the agreeing engines; on a 3-way split it returns
   `None` with `"engines disagree — manual review"` — it never forces a
   top-1 answer.
6. **Gates must be able to fail** (`gate_contracts.py`,
   `tests/test_gate_falsifiability.py`). `GATE_CONTRACTS` registers, per
   gate, what it claims and a concrete input (`failure_witness`) on which it
   must produce `verdict=="fail"`; several gates also register a
   `label_destruction` input that must never pass. The meta-test scans every
   `evaluate_g*` exported by `calibration_gate.py`: an entry must exist, its
   failure witness must actually fail, and any registered label-destruction
   result must not be `"pass"`. A new gate added without a registered
   failure mode fails the suite, not just a review comment.

## Real measured evidence

**2026-09-07 full battery** — `validation/calibration_report_2026-09-07.json`,
the first committed report with G7, G8, the TermSim gates and three-valued
verdicts populated, and the first since 2026-07-31. Run locally with the
vector cache (10 h 21 min on a 10-core Mac; the run started at commit
f47a4d30 and the report's `git_sha` is the checkout at write time,
642b1d08 — the commits between are CI/docs/`--only` plumbing with no
scoring change). Verdicts, `--strict`:

| Gate | Verdict | Measured | Why not pass |
|------|---------|----------|--------------|
| G1 | uninformative | 0/316 flagged | conformal floor: per-entity N ≤ 11 → min p 0.083 > 0.03 band; 10 folds drift-held |
| G1p | **fail** | 17/191 flagged (8.9%) on Plato, every fold pooled (n = 179, band reachable) | pooled calibration over-flags genuine folds even where exchangeability holds; worst dialogues charmides/laches at 20% |
| G2 | pass | impostor q 0.048 vs holdout 0.200 | — |
| G2b | pass | paraphrased impostor q 0.048 vs holdout 0.250 | — |
| G3 | uninformative | top-1 0.778, n = 27 | Wilson CI [0.59, 0.89] straddles the 0.7 bar |
| G4 | pass | early 0.636 ≤ middle 0.666 ≤ late 0.731 | — |
| G5 | pass | g1 dev 0.633 → 0.685 shuffled; g3 acc 0.148; g4 non-monotone 2/3 | — (10 real / 61 shuffled folds drift-held, excluded from the health check as designed) |
| G6 | uninformative | skipped | p_central floor 0.200 at n = 4, threshold 0.02 needs n ≥ 49 |
| G7 | uninformative | skipped | cross-genre corpus not committed (Plan 02) |
| G8 | pass | precision 1.000, abstention 0.333, shuffled control 0.306 | — |
| G9 | uninformative | skipped | no real student corpus exists yet (`validation/student_bands/`, never committed); the gate behind the teacher page's percentage, see `validation/band_rates.json` |
| G9P | **fail** | hold-out writers, 3 past papers, pilot path: own papers at schedule_conversation+ 16.0% (15/94, CI 0.10-0.25) vs bar 5%; other writers 47.9% (46/96, CI 0.38-0.58) vs bar 50%; with HABIT_WEIGHTS on 13.8% / 50.0%, with QUOTE_STRIP on 18.1% / 44.8% (both still fail) | proxy set (`validation/proxy_bands/`, published and synthetic writing, not student writing; never quoted to teachers); 2026-12-10, `validation/proxy_band_rates.json` |
| T-1 | fail | honest-term action budget | TermSim evidence artifact (`validation/termsim/reports/latest.json`) |
| T-2 | pass | ghost detection floor | — |
| T-3 | fail | baseline-growth neutrality | TermSim evidence artifact |
| T-4 | pass | cold-start parity | — |

The 2026-08-26 G2 floor-asymmetry audit returned **genuine**, not artifact:
8/19 holdouts (42.1%) versus 20/23 impostors (87.0%) were already at their
own conformal rank-1 floor. The separation survives a scale-free rank read;
see `validation/audits/g2_floor_asymmetry_2026-08-26.json`.

The 2026-09-07 pooled-typicality exchangeability audit
(`validation/audits/pooling_exchangeability_2026-09-07.json`) is the first
real-corpus run of the Task 7 assessor: G1-eligible Plato dialogues and
the G6 native-English corpus are **exchangeable**; seminary,
`public_authors`, and every cross-corpus union are **heterogeneous**
(details in `validation/audits/README.md`). The battery's `G1p` gate
therefore pools within Plato only and is reported alongside, never instead
of, the self-calibrated G1.

`validation/benchmarks/2026-08-02/public_authors/report.json` (committed;
`validation/benchmarks/*` is otherwise git-ignored and only specific runs are
added as evidence, see `validation/benchmarks/README.md`) is a real run of
`validation.public_authors.run` on the decontaminated corpus: 11 eligible
authors, 27 held-out essays. Top-1 accuracy, with 95% Wilson intervals:
deviation-calibrated 74.07% [0.55, 0.87], cosine-delta 81.48% [0.63, 0.92],
MFW-delta 100% [0.88, 1.00]; the 2-of-3 ensemble covers 100% of essays at
81.48% accuracy (see `report.md` in the same directory for the per-author
and confusion-matrix breakdown). At n=27 the intervals overlap, so don't read
the row order as a ranking. This is attribution among 11 published authors,
not verification of student writing.

The earlier `validation/benchmarks/2026-07-31/public_authors/` run is marked
`INVALID.md` and must not be quoted: its corpus filed a French novel under
`edwards` and ended `james` in index back-matter, and those two authors held
7 of its 22 essays. It is kept as a record, and it does still show the
exclude-not-abort behavior rule 4 describes: `douglass` and `thoreau` had
only 1 baseline document each against the 3-document floor, were excluded
from the candidate pool, and the run completed over the remaining 9.

## Running

    # fast unit layer (part of the main suite)
    .venv/bin/python -m pytest tests/ -q

    # gate battery — G1, G1p-G8 + T-1..T-4, corpus-driven via the in-process
    # API client. Cold, it re-extracts every corpus text once per LOO fold
    # (20+ CPU-hours, 2026-09-07); CALIBRATION_GATE_VECTOR_CACHE=<dir>
    # memoises the route-level feature_vector on disk (same vectors, one
    # extraction per distinct text — see validation/vector_cache.py) and
    # the --out report records that it was used.
    # This is a multi-minute run even cached (it LOO-scores whole documents
    # across seminary + public_authors + Plato, plus the G5 permutation-null
    # rerun) — don't run it casually, and use --strict before quoting
    # any number out of it, since the default treats an uninformative
    # gate as non-failing.
    CALIBRATION_GATE_VECTOR_CACHE=.benchmark_cache/calibration_gate/vectors \
        .venv/bin/python -m validation.calibration_gate --strict
    # Re-run one leg (or a group) without the rest:
    CALIBRATION_GATE_VECTOR_CACHE=.benchmark_cache/calibration_gate/vectors \
        .venv/bin/python -m validation.calibration_gate --strict --only G1,G1p
    # The weekly CI job (.github/workflows/calibration-battery.yml,
    # non-blocking, dispatchable) runs the same command as a six-job matrix
    # over --only groups with the vector cache persisted via actions/cache,
    # then merges the leg reports (scripts/merge_calibration_reports.py)
    # into the `calibration-report` artifact; a leg whose job overran is
    # listed under missing_legs, never silently absent. The run goes red
    # only on ERROR (a crashed, cut-off or missing leg, a gate that raised):
    # scripts/battery_gate.py and merge --fail-on-error-only. A fail or
    # uninformative verdict is a measurement, listed but not red.
    # First complete CI run: 2026-09-08, run 34226363871 (cold cache):
    # G2 12 min, G2b 12 min, G6+G7+G8+T 9 min, G1+G1p 1 h 33 min,
    # G3+G4 2 h 32 min (G3 alone 2 h 11 min), G5 4 h 26 min -- G5 is the
    # leg to watch against the 5.5 h step timeout. CI has no
    # sentence-transformers, so tier 10 runs its TF-IDF backend there (the
    # report's vector_cache.semantic_backend says which); verdicts matched
    # the local sentence-transformers run gate for gate, with small shifts
    # in the continuous values (G2 holdout median 0.222 vs 0.200).

    # deployment-shaped layer (real API, isolated DB per matrix cell)
    .venv/bin/python -m validation.termsim describe --seed 20260826
    .venv/bin/python -m validation.termsim run --matrix standard --seed 20260826
    # persistence-faithful variant (needs `bash scripts/local_postgres.sh up`):
    .venv/bin/python -m validation.termsim run --matrix standard --seed 20260826 --backend postgres
    # pool >=3 seeds' baseline cells into the T-gate evidence artifact:
    .venv/bin/python -m validation.termsim gate-evidence --seeds 20260826,20260827,20260828

TermSim is the mandatory middle leg for score-changing flags. Enablement now
requires all three: (1) the relevant corpus gate passes, (2) the identical-script
TermSim diff is acceptable, and (3) the pilot shadow soak demonstrates that the
mechanism engages sanely on real traffic. Its public-domain personas are synthetic;
absolute rates do not transfer to students. Only configuration differences on the
same script are interpretable. The harness patches the two API route modules' local
`feature_vector` bindings to use `.benchmark_cache/termsim/vectors/`; production code
has no cache path, and baseline-dependent comparison dimensions are always recomputed.

    # G8's shuffled-label control requires scikit-learn. It is installed by
    # requirements-demo.txt (and therefore requirements.txt), with the same
    # supported range in requirements-dev.txt. A hand-built environment
    # without it reports G8 UNINFORMATIVE and strict mode exits non-zero.

    # NOTE on G7 (cross-topic same-author FPR): its corpus
    # (validation/genre_crossgenre_2026-08/) is NOT committed — the Lewis
    # and Chesterton editions are still under copyright — so on a fresh
    # checkout G7 reports UNINFORMATIVE and --strict therefore exits 1.
    # That is the intended behaviour, not a bug: the suite must not read as
    # having covered topic invariance when it could not measure it. To make
    # G7 informative, fetch the texts in that directory's clean_corpus.py
    # MANIFEST and run its extract_vectors.py (~10 min). G7 additionally
    # needs the intermediate chunks.json to survive that step — topic
    # distance is computed from TEXT, and without it the topic-variance
    # inflation under test cannot fire at all, which G7 detects and reports
    # rather than scoring the un-inflated pipeline and calling it a pass.

    # adversarial verification gates G-A1..G-A6 (SP1 red-team harness,
    # validation/adversarial/). Unlike G1-G6 these score through the LIVE
    # path (pilot flags, typicality off) in parallel workers
    # (ADVERSARIAL_WORKERS, default cores-2). G-A2/G-A3 read the committed
    # validation/adversarial/corpus/llm_attacks/ (61 Claude Opus 5.5 docs,
    # generated 2026-11-19 through llm_attack_jobs.py with the owner's
    # approval; see its PROVENANCE.md). Without that directory they are
    # UNINFORMATIVE, never covered. Extending it needs the owner's approval
    # again: gen_llm_attacks.py (API key) or llm_attack_jobs.py (Claude
    # subagents). Since 2026-11-20 G-A2's separation leg compares the
    # ~650-word imitations with the same victims' genuine documents CUT TO
    # EACH IMITATION'S LENGTH (report.py's genuine_slice cells), never with
    # the full-length documents: a short paper against long past papers
    # reads as unlike them whoever wrote it, and the full-length AUROC
    # (0.83-0.87) did not survive length matching (gap register T-71). A
    # population without the length-matched side cannot pass; the
    # full-length AUROC is kept in the gate's detail for the record only.
    .venv/bin/python -m validation.calibration_gate --strict \
        --only "G-A1,G-A2,G-A3,G-A4,G-A5,G-A6"
    # the same harness with its report-only cells, raw rows to JSON; --reuse
    # recomputes the summary and gates from saved rows without rescoring.
    # First run: docs/research/ADVERSARIAL_BASELINE_FINDINGS_2026-09-20.md
    .venv/bin/python -m validation.adversarial.report --out /tmp/adversarial.json

    # what would GENRE_RESOLVER_V2 change? (committed corpora)
    .venv/bin/python validation/genre_2026-08/measure_shadow.py

    # ...and on REAL traffic, which is the number that actually decides the
    # rollout. Requires GENRE_RESOLVER_V2=shadow set on a deployment first;
    # reading it here measures fixtures, not students.
    render logs --tail 100000 | .venv/bin/python validation/genre_2026-08/read_shadow_log.py

    # attribution benchmark, three engines side by side — this is what
    # produced the committed report above.
    .venv/bin/python -m validation.public_authors.run

Weights remain HELD: nothing here writes to `original/constants.py`.
