"""
validation/calibration_gate.py — Phase 0 calibration gates (G1-G8) for the
two-axis authorship verification redesign.

Run:
    python -m validation.calibration_gate
    python -m validation.calibration_gate --out /tmp/gate_report.json

Follows validation/plato/gate.py's shape: one dataclass per gate result
with a `passed: bool`, a pure `run()`, a `render()`, and a `main()` whose
exit code is 0 iff every gate passed — so CI fails automatically.

G1-G4 are implemented here against seminary + public_authors + Plato,
scored via the in-process TestClient with TYPICALITY_SCORING=1 (the same
"production-realistic in-process" pattern every other validation runner in
this repo uses — see validation/public_authors/run.py's docstring).
G5 (permutation-null control) shuffles author labels with a fixed seed and
re-runs the G1/G3/G4 machinery — see run_g5().
G2b repeats G2 with the Tier-18 uniformity features enabled and the ai_*.txt
impostors run through a paraphrase PROXY — a deterministic mechanical
transformation (fixed-table word substitution + adjacent-sentence
reordering), NOT an LLM paraphrase: a G2b pass is never evidence of
robustness against the real detector-guided LLM attacks the design spec's
research review cites (see evaluate_g2b_paraphrase_resistant).
G6 (native_english fairness) checks the ≤2x per-group flagged-rate bar on
the p_central/too-uniform action between native_english=true and =false
authentic samples, bridging validation/benchmark/bias_slicer.slice_by and
validation/bias_analysis._welch_t_test directly (run_bias_analysis's
dict-based shape doesn't match bias_slicer's ScoringResult-based shape, so
this gate does the bridging itself).
G7 (cross-topic same-author FPR) is the topic-invariance gate from
docs/superpowers/specs/2026-08-06-topic-invariant-scoring-design.md
§Validation — a three-way CONJUNCTION (false-positive rate, impostor catch
rate at a MATCHED severity bar, and above-chance cross-genre AUC) measured on
the leave-one-genre-out corpus in validation/genre_crossgenre_2026-08/. That
corpus is not committed, so G7 usually reports a loud "uninformative" skip
rather than a verdict; see _compute_g7_cross_topic_data.
G8 (genre discrimination) checks that the v2 genre resolver claims labels
that are right, often enough to be useful, for reasons that are about genre
rather than about recognising the author — the third leg permutes genre
labels across authors and requires accuracy to collapse to chance, because
the labelled corpus confounds the two.
G-A1…G-A6 (adversarial verification, SP1) run the red-team harness in
validation/adversarial/ through the LIVE score route under the pilot's
scoring flags (not the typicality path above): cold-start same-author FPR
per baseline size, LLM imitation, LLM paraphrase/MT laundering, peer swap,
sigma-inflation and baseline-integrity detection. G-A2/G-A3 read
uninformative until the LLM attack cache is generated and committed. G-A2's
separation leg compares the imitations with the victims' genuine documents
cut to the imitation's length (report.py's genuine_slice cells), never with
the full-length documents (2026-11-20, gap register T-71). See
docs/superpowers/specs/2026-09-20-adversarial-verification-threat-model-
design.md §4.
"""

from __future__ import annotations

# Lock the env BEFORE any original.* import.
from validation.benchmark.reproducibility import lock_environment  # noqa: E402

ENV_LOCK = lock_environment()

import argparse
import hashlib
import json
import os
import sys
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
sys.path.insert(0, str(_ROOT))


@dataclass(frozen=True)
class GateResult:
    name: str
    passed: bool
    criterion: str
    current_value: str
    detail: dict = field(default_factory=dict)
    verdict: str = ""  # "pass" | "fail" | "uninformative"

    def __post_init__(self):
        if not self.verdict:
            object.__setattr__(self, "verdict", "pass" if self.passed else "fail")
        if self.verdict not in ("pass", "fail", "uninformative"):
            raise ValueError(f"invalid verdict: {self.verdict!r}")
        # FIX 6: `passed` and `verdict` must always agree. This subsumes the
        # narrower "uninformative gate cannot claim passed=True" check it
        # replaces — that check let `passed=False, verdict="pass"` and
        # `passed=True, verdict="fail"` both through, which is the same
        # drift class from the other two directions.
        if self.passed != (self.verdict == "pass"):
            raise ValueError(
                f"passed={self.passed!r} is inconsistent with "
                f"verdict={self.verdict!r} (passed must be True iff "
                "verdict == 'pass')"
            )


# ── Shared conformal-reachability guard ───────────────────────────────────────
#
# A conformal p-value over n leave-one-out distances is quantized: its support
# is {1/(n+1), 2/(n+1), … , 1}, so it can NEVER fall below 1/(n+1) no matter
# how extreme the submission is (original/quantum/typicality.py's module
# docstring; design spec §5's reachability-vs-N table). Any gate that
# thresholds a p-value therefore has to state whether its threshold was
# reachable at the N it actually observed — otherwise "zero flags" is a
# statement about the arithmetic, not about the students, and reads in the
# report as demonstrated fairness/discrimination when it is neither.


def _conformal_p_floor(n: int) -> float:
    """
    The smallest value a conformal p-value over n LOO distances can take.

    FIX 3(a): delegates to validation.power.conformal_p_floor rather than
    re-implementing the same arithmetic a second time. The two copies used
    to disagree at the degenerate n<=0 input: this one returned 1.0,
    power's raises ValueError. Checked every caller in this module before
    delegating — `_reachability_block` only ever calls this with n>=1 (it
    filters `typicality_ns` to `n >= 1` first), and `_min_n_for_threshold`
    below only reaches n-1==0 for a threshold >= ~0.5, far looser than any
    threshold actually used in this codebase (NO_ACTION_FAR_THRESHOLD=0.03,
    NO_ACTION_CENTRAL_THRESHOLD=0.02) — so no caller depends on the old
    degenerate return value, and it is safe to let power's ValueError
    surface instead of preserving a second definition of "degenerate".
    """
    from validation.power import conformal_p_floor

    return conformal_p_floor(n)


def _min_n_for_threshold(threshold: float) -> int:
    """
    Smallest n whose p-value floor reaches `threshold` (0.02 -> 49).

    FIX 3(a): delegates to validation.power.min_docs_for_band. The
    original carried a self-correcting double while-loop as insurance
    against float representation shifting the boundary; power's direct
    `max(1, ceil(1/threshold) - 1)` formula was checked against it (a
    200k-sample random-float scan plus every threshold this module's own
    tests use) with zero disagreements short of the unreachable edge
    threshold==1.0 (where the two clamp to 0 vs. 1 respectively — moot,
    since a conformal p-value is undefined below n=1 either way, and no
    gate in this codebase ever thresholds at 1.0).
    """
    from validation.power import min_docs_for_band

    return min_docs_for_band(threshold)


def _threshold_reachable(n: int, threshold: float) -> bool:
    """
    True iff a p-value over n LOO distances can reach `threshold` at all.

    FIX 3(a): delegates to validation.power.band_reachable. Its only caller
    in this module (`_reachability_block`) always passes n>=1, so
    band_reachable's ValueError on n<=0 is never triggered here.
    """
    from validation.power import band_reachable

    return band_reachable(n, threshold)


def _reachability_block(typicality_ns: list[int], threshold: float) -> dict:
    """
    Reachability summary for a leg that thresholds a conformal p-value, keyed
    off the BINDING (smallest) observed typicality_n — if the weakest fold
    can't reach the threshold, that fold's "not flagged" is structural.

    An empty/all-zero `typicality_ns` means no fold computed typicality at
    all (scoring.py needs >= 2 LOO distances), so the action came from the
    deviation path and the floor doesn't apply: the block records
    observed=False and reachable=None rather than inventing a verdict.
    """
    ns = [int(n) for n in typicality_ns if n and int(n) >= 1]
    required_n = _min_n_for_threshold(threshold)
    if not ns:
        return {
            "observed": False,
            "min_typicality_n": None,
            "p_floor": None,
            "threshold": threshold,
            "required_n": required_n,
            "reachable": None,
            "n_folds_with_typicality": 0,
            "note": (
                "no fold reported a typicality_n — these actions came from the "
                "deviation-score path, not the conformal band, so the "
                "1/(n+1) p-value floor does not apply to them"
            ),
        }
    min_n = min(ns)
    return {
        "observed": True,
        "min_typicality_n": min_n,
        "p_floor": _conformal_p_floor(min_n),
        "threshold": threshold,
        "required_n": required_n,
        "reachable": _threshold_reachable(min_n, threshold),
        "n_folds_with_typicality": len(ns),
        "note": (
            f"conformal p-values floor at 1/(n+1); at n={min_n} the floor is "
            f"{_conformal_p_floor(min_n):.3f} and the {threshold:g} threshold "
            f"needs n>={required_n} (design spec §5 reachability table)"
        ),
    }


# ── Pure gate-evaluation logic (unit-tested in tests/test_calibration_gate.py) ─


def evaluate_g1_fpr(
    pooled_actions: list[str],
    per_corpus: dict[str, list[str]],
    typicality_ns: list[int] | None = None,
    entity_baseline_counts: dict[str, int] | None = None,
    band_threshold: float | None = None,
) -> GateResult:
    """
    G1 — Same-author FPR. Pooled flagged rate (action != "no_action") must
    be <= 5%. Also reports per-corpus flagged rate so a pooled pass cannot
    hide an individual corpus running well above budget (Bates et al.'s
    marginal-not-conditional-validity finding — see design spec §10).

    `typicality_ns` (one per scored fold) drives the reachability
    ANNOTATION on current_value, via `_reachability_block`'s BINDING
    (smallest, i.e. worst-case) observed typicality_n — if even one fold's
    p-value floor is above NO_ACTION_FAR_THRESHOLD, a 0% rate at that N is
    guaranteed by construction. `entity_baseline_counts` (the per-fold LOO
    baseline count — see run_all()'s call site: this is len(texts) - 1, NOT
    len(texts), since a fold posts every text except the one held out) and
    `band_threshold` estimate the SAME reachability question from a
    different angle: any-reachable, i.e. MAX over entities (one
    well-sampled entity is enough to call the band reachable). The two
    mechanisms read different data (observed per-fold N vs. reconstructed
    per-entity document counts) and aggregate in OPPOSITE directions
    (pessimistic MIN-over-folds vs. optimistic MAX-over-entities), so they
    CAN legitimately disagree.

    Invariant (FIX 3(b), tightened by a later fix on the ANNOTATION side):
    a "pass" verdict can never coexist with an "UNINFORMATIVE" annotation
    in current_value — rendering `G1 [PASS] ... (UNINFORMATIVE: ...)` is
    exactly the self-contradiction this fix exists to eliminate. When
    `typicality_ns` is supplied it is the MORE accurate signal (observed
    per-fold N, not reconstructed from document counts), so a would-be
    pass with `flagged == 0` that EITHER mechanism finds unreachable is
    downgraded to "uninformative". A nonzero flagged count is real
    evidence, never arithmetic (FIX 2), so the DOWNGRADE is never applied
    regardless of reachability when flagged > 0 — and for that identical
    reason the current_value ANNOTATION is now *also* only ever appended
    when `flagged == 0`: once real flags exist, the annotation's own claim
    ("this rate is not evidence of calibration") is false, because those
    flags came from the deviation-score path rather than the conformal
    band, so the rate IS a real measurement, not arithmetic. (A prior
    version of this function gated the downgrade on `flagged == 0` but
    gated the annotation on reachability alone, so a nonzero flagged rate
    under an unreachable band still rendered `G1 [PASS] ... (UNINFORMATIVE:
    ...)` — the exact contradiction this invariant forbids. Both are now
    gated identically.) A genuine FAILURE (pooled_rate > 5%) is likewise
    never downgraded — only a would-be pass can become uninformative.
    Omitting both `typicality_ns` and `entity_baseline_counts` preserves
    the legacy two-valued (`pass`/`fail`) behavior exactly.

    A non-positive `entity_baseline_counts` value (a degenerate corpus
    entry with 0 or fewer LOO samples) is treated as unreachable directly
    rather than raised through validation.power's ValueError, so this gate
    can never crash on a degenerate corpus (FIX 5).
    """
    from original.quantum.typicality import NO_ACTION_FAR_THRESHOLD

    n = len(pooled_actions)
    flagged = sum(1 for a in pooled_actions if a != "no_action")
    pooled_rate = flagged / n if n else 1.0

    per_corpus_rate = {}
    for corpus, actions in per_corpus.items():
        cn = len(actions)
        cflagged = sum(1 for a in actions if a != "no_action")
        per_corpus_rate[corpus] = cflagged / cn if cn else 1.0

    # The loosest band boundary: below NO_ACTION_FAR_THRESHOLD nothing in
    # band_from_p() can move a fold off "no_action" (the stricter central /
    # monitor / escalate boundaries are unreachable a fortiori).
    reachability = _reachability_block(typicality_ns or [], NO_ACTION_FAR_THRESHOLD)
    current_value = f"{pooled_rate:.1%}"
    # Gated on flagged == 0, matching the downgrade below exactly: once real
    # flags exist, the annotation's own claim ("this rate is not evidence of
    # calibration") is false — those flags came from the deviation-score
    # path, not the conformal band, so the rate IS a real measurement. Not
    # gating on flagged here was the bug: a nonzero flagged rate under an
    # unreachable band used to render `G1 [PASS] ... (UNINFORMATIVE: ...)`,
    # violating this function's own invariant (see docstring).
    if flagged == 0 and reachability["observed"] and not reachability["reachable"]:
        current_value += (
            f" (UNINFORMATIVE: typicality thresholds unreachable at "
            f"n<={reachability['min_typicality_n']} — p-value floor "
            f"{reachability['p_floor']:.3f} exceeds the loosest flag boundary "
            f"{NO_ACTION_FAR_THRESHOLD:g}, which needs n>="
            f"{reachability['required_n']}; band-driven flags are impossible "
            f"by construction, so this rate is not evidence of calibration)"
        )

    verdict = "pass" if pooled_rate <= 0.05 else "fail"
    # The typicality_ns mechanism's unreachability signal, computed above
    # into current_value's annotation — reused below for the FIX 3(b)
    # invariant so the two mechanisms can't disagree in the rendered
    # verdict even when they disagree about the underlying reachability.
    typicality_unreachable = reachability["observed"] and not reachability["reachable"]
    detail = {
        "n": n,
        "flagged": flagged,
        "pooled_flagged_rate": pooled_rate,
        "per_corpus_flagged_rate": per_corpus_rate,
        "reachability": reachability,
    }

    entity_unreachable = False
    if entity_baseline_counts:
        from validation.power import (
            band_reachable,
            conformal_p_floor,
            min_docs_for_band,
            rule_of_three_upper,
        )

        if band_threshold is None:
            band_threshold = NO_ACTION_FAR_THRESHOLD
        # FIX 5: a non-positive count can never reach any band —
        # band_reachable/conformal_p_floor are undefined below n=1 and
        # raise ValueError — so treat it as unreachable directly instead of
        # crashing this gate on a degenerate corpus entry.
        reachable = {
            e: (band_reachable(cnt, band_threshold) if cnt > 0 else False)
            for e, cnt in entity_baseline_counts.items()
        }
        positive_counts = [cnt for cnt in entity_baseline_counts.values() if cnt > 0]
        max_n = max(positive_counts) if positive_counts else 0
        detail["power"] = {
            "band_threshold": band_threshold,
            "max_entity_n": max_n,
            "min_conformal_p_at_max_n": conformal_p_floor(max_n) if max_n > 0 else None,
            "entities_reachable": sum(reachable.values()),
            "entities_total": len(reachable),
            "min_docs_for_band": min_docs_for_band(band_threshold),
            "rule_of_three_fpr_upper": rule_of_three_upper(n) if flagged == 0 and n else None,
        }
        entity_unreachable = not any(reachable.values())

    # FIX 2 + FIX 3(b): only a would-be pass with ZERO real flags can be
    # downgraded — flagged > 0 is genuine evidence, never arithmetic, so it
    # must stay "pass" (and current_value must never grow a zero-rate
    # sentence it didn't earn). Once flagged == 0 is required, EITHER
    # mechanism finding the band unreachable downgrades the verdict, so a
    # "pass" can never render alongside an "UNINFORMATIVE" annotation.
    if verdict == "pass" and flagged == 0 and (entity_unreachable or typicality_unreachable):
        # The band is arithmetically unreachable: the clean rate is
        # arithmetic, not evidence (Instrument Report, G1).
        verdict = "uninformative"

    return GateResult(
        name="G1",
        passed=verdict == "pass",
        verdict=verdict,
        criterion="pooled flagged rate <= 5%",
        current_value=current_value,
        detail=detail,
    )


_G2_CRITERION = "median(impostor q) <= median(holdout q)"


def evaluate_g2_bland_impostor(holdout_q: list[float], impostor_q: list[float]) -> GateResult:
    """
    G2 — Bland impostor. q = min(p_far, p_central) (the two-sided
    typicality). Median impostor q must be <= median holdout q — an
    impostor must not look MORE typical than genuine work.
    """
    import statistics

    med_holdout = statistics.median(holdout_q) if holdout_q else float("nan")
    med_impostor = statistics.median(impostor_q) if impostor_q else float("nan")
    passed = med_impostor <= med_holdout
    return GateResult(
        name="G2",
        passed=passed,
        criterion=_G2_CRITERION,
        current_value=f"impostor={med_impostor:.3f}, holdout={med_holdout:.3f}",
        detail={"holdout_q": holdout_q, "impostor_q": impostor_q},
    )


_G2B_PROXY_LABEL = "paraphrase proxy (mechanical transformation, not LLM paraphrase)"

_G2B_CRITERION = (
    "median(paraphrased impostor q) <= median(holdout q) — " + _G2B_PROXY_LABEL
)

_G2B_PROXY_NOTE = (
    "The impostor texts were transformed by a deterministic "
    + _G2B_PROXY_LABEL
    + ": fixed-table word substitution plus within-paragraph adjacent-sentence "
    "reordering (_paraphrase_proxy). A pass here is NOT evidence of robustness "
    "against real detector-guided LLM paraphrase attacks (the published "
    "one-line 'elevate the language' attack the design spec's research review "
    "cites) — no LLM is wired into this validation harness. MEASURED LIMITS of "
    "the transform on validation/corpus/ai_*.txt: it substitutes ~1% of tokens "
    "(1.1% measured; the table has 37 entries but they are rare in this "
    "corpus), and three of the six Tier-18 uniformity features — "
    "sentence_length_dispersion_ratio, punctuation_dispersion_ratio and "
    "clause_depth_variance_ratio — are invariant under it BY CONSTRUCTION, "
    "since reordering sentences within a paragraph permutes but does not "
    "change the per-sentence length / punctuation / clause-depth "
    "distributions, and a ~1% synonym swap does not either. So this gate "
    "stresses at most half the uniformity family, weakly. A real LLM-based "
    "paraphrase gate remains an open follow-up."
)


def evaluate_g2b_paraphrase_resistant(
    holdout_q: list[float],
    paraphrased_impostor_q: list[float],
    informational: dict | None = None,
) -> GateResult:
    """
    G2b — Bland impostor, paraphrase-resistance PROXY. Repeats G2's criterion
    (q = min(p_far, p_central); an impostor must not look MORE typical than
    genuine work) with the Tier-18 uniformity features enabled and the
    ai_*.txt corpus run through _paraphrase_proxy — a mechanical
    transformation, NOT an LLM paraphrase. The proxy label travels in both
    the criterion string and detail["proxy_note"] so this gate can never be
    presented as an LLM-paraphrase robustness claim (standing decision; the
    design spec's own wording — "detector-guided paraphrase" — claims more
    than this harness can test without an LLM, so the claim is deliberately
    weakened here).

    `informational` is attach-only context merged into detail — it never
    affects the verdict, and it is merged FIRST so a stray key can never
    overwrite a verdict-bearing one (the proxy label above all).
    """
    import statistics

    med_holdout = statistics.median(holdout_q) if holdout_q else float("nan")
    med_impostor = (
        statistics.median(paraphrased_impostor_q) if paraphrased_impostor_q else float("nan")
    )
    passed = med_impostor <= med_holdout
    detail = dict(informational or {})
    detail.update(
        {
            "holdout_q": holdout_q,
            "paraphrased_impostor_q": paraphrased_impostor_q,
            "proxy_note": _G2B_PROXY_NOTE,
        }
    )
    return GateResult(
        name="G2b",
        passed=passed,
        criterion=_G2B_CRITERION,
        current_value=f"paraphrased_impostor={med_impostor:.3f}, holdout={med_holdout:.3f}",
        detail=detail,
    )


def evaluate_g3_attribution(
    top1_accuracy: float,
    top1_accuracy_raw_argmin: float | None = None,
    n_essays: int | None = None,
) -> GateResult:
    """
    G3 — Attribution non-regression. Existing bar: >= 0.7 (unchanged).
    top1_accuracy is the impostor-calibrated accuracy from
    validation/public_authors/run.py (summary.top1_accuracy); the raw
    argmin accuracy (summary.top1_accuracy_raw_argmin) is carried in
    detail for comparison when present, but never gated on.

    `n_essays` (held-out essay count behind top1_accuracy) drives the
    VERDICT via validation/power.py's Wilson interval: a point estimate
    above the 0.7 bar whose 95% CI straddles the bar is not evidence of a
    pass at this sample size (the sampling-uncertainty analogue of G1's
    conformal-floor argument), so the verdict is downgraded to
    "uninformative". A measured FAILURE is never downgraded — the interval
    only ever softens a pass. Omitting `n_essays` preserves the legacy
    two-valued (`pass`/`fail`) behavior exactly.
    """
    verdict = "pass" if top1_accuracy >= 0.7 else "fail"
    detail = {"top1_accuracy": top1_accuracy}
    if top1_accuracy_raw_argmin is not None:
        detail["top1_accuracy_raw_argmin"] = top1_accuracy_raw_argmin

    if n_essays:
        from validation.power import bar_decidable, wilson_interval

        successes = round(top1_accuracy * n_essays)
        lo, hi = wilson_interval(successes, n_essays)
        decision = bar_decidable(successes, n_essays, bar=0.7)
        detail["power"] = {
            "n_essays": n_essays,
            "wilson_ci": [lo, hi],
            "bar": 0.7,
            "bar_decidable": decision,
        }
        if verdict == "pass" and decision != "above":
            # Point estimate clears the bar but the interval straddles it:
            # this corpus cannot demonstrate the claim (see Task 5 notes).
            verdict = "uninformative"

    return GateResult(
        name="G3",
        passed=verdict == "pass",
        verdict=verdict,
        criterion="public_authors top-1 accuracy >= 0.7 (impostor-calibrated attribution)",
        current_value=f"{top1_accuracy:.3f}",
        detail=detail,
    )


_G4_CRITERION = "early <= middle <= late (typicality distance from early baseline)"


def evaluate_g4_career_drift_monotone(group_means: dict[str, float]) -> GateResult:
    """
    G4 — Career-drift sanity. group_means keyed by "early"/"middle"/"late",
    values are mean typicality distance from an early-group baseline.
    Must be non-decreasing early -> middle -> late.
    """
    order = ["early", "middle", "late"]
    values = [group_means[k] for k in order if k in group_means]
    passed = all(values[i] <= values[i + 1] for i in range(len(values) - 1)) and len(values) == 3
    return GateResult(
        name="G4",
        passed=passed,
        criterion=_G4_CRITERION,
        current_value=str(group_means),
        detail={"group_means": group_means},
    )


def evaluate_g5_permutation_null(
    real_g1_mean_deviation: float,
    shuffled_g1_mean_deviation: float,
    shuffled_g3_accuracy: float,
    g4_nonmonotone_draws: int,
    g4_total_draws: int,
    informational: dict | None = None,
) -> GateResult:
    """
    G5 — Selection-bias null control. Author labels are shuffled with a fixed
    seed and the SAME three scoring legs the real G1/G3/G4 gates use are
    re-run through the production pipeline. (The plan's original Task-13 text
    described re-deriving weights via scripts.derive_measured_weights; the
    gates as built score the production pipeline directly, so the faithful
    null is a label-shuffled rerun of the same scoring legs — reviewed
    deviation, 2026-07-30 fix round.) All three shuffled legs must collapse:

      - G1 leg: the shuffled corpus gives every pseudo-student a cross-author
        blended baseline, so its mean deviation_score must come out STRICTLY
        ABOVE the real same-author leg's mean. Insensitivity to blending
        (shuffled mean <= real mean) means the measurement is not measuring
        authorship. The flagged RATE is deliberately NOT the criterion:
        conformal typicality p-values floor at 1/(N+1) and every G1 corpus
        entity has at most ~a dozen LOO folds, which pins the action band to
        no_action for real AND shuffled labels alike — a low shuffled rate is
        guaranteed by construction and carries no circularity information
        (rates travel in detail as context only).
      - G3 leg: attribution accuracy must be near chance (roughly
        1/n_authors; generous < 0.30 threshold since n_authors varies by
        corpus).
      - G4 leg: a MAJORITY of the K seeded shuffle draws must be
        non-monotone. The shuffled draws score the early group held-out
        (score_early_loo cross-fit — no chunk is scored against a baseline
        containing it) so all three group means are exchangeable under the
        null: P(a single draw comes out monotone by chance) ~= 1/6, so one
        monotone draw among K is noise, while majority-of-3 non-monotone
        detects a genuine null with ~0.93 probability.

    Fails (correctly) if ANY of the three still looks like real signal.
    `informational` is attach-only context merged into detail — it never
    affects the verdict.
    """
    g1_is_suspicious = shuffled_g1_mean_deviation <= real_g1_mean_deviation
    g3_is_suspicious = shuffled_g3_accuracy >= 0.30
    g4_majority = g4_total_draws // 2 + 1
    g4_is_suspicious = g4_nonmonotone_draws < g4_majority

    passed = not (g1_is_suspicious or g3_is_suspicious or g4_is_suspicious)
    detail = {
        "real_g1_mean_deviation": real_g1_mean_deviation,
        "shuffled_g1_mean_deviation": shuffled_g1_mean_deviation,
        "shuffled_g3_accuracy": shuffled_g3_accuracy,
        "g4_nonmonotone_draws": g4_nonmonotone_draws,
        "g4_total_draws": g4_total_draws,
    }
    if informational:
        detail.update(informational)
    return GateResult(
        name="G5",
        passed=passed,
        criterion="G1/G3/G4 collapse to chance under permuted author labels",
        current_value=(
            f"g1_dev real={real_g1_mean_deviation:.3f} "
            f"shuffled={shuffled_g1_mean_deviation:.3f}, "
            f"g3_acc={shuffled_g3_accuracy:.3f}, "
            f"g4_nonmonotone={g4_nonmonotone_draws}/{g4_total_draws}"
        ),
        detail=detail,
    )


def _machinery_error_result(name: str, criterion: str, exc: Exception) -> GateResult:
    """
    run_all()'s crash wrapper for scoring-leg gates: a crash inside a gate's
    orchestration is a scoring-MACHINERY failure, not a gate verdict. It must
    neither discard the other completed gates nor masquerade as a genuine
    result — so it renders as a FAILED gate whose current_value is
    unmistakably an error.
    """
    return GateResult(
        name=name,
        passed=False,
        criterion=criterion,
        current_value=f"ERROR (machinery): {exc}",
        detail={"machinery_error": str(exc)},
    )


def _g5_machinery_error_result(exc: Exception) -> GateResult:
    """G5-specific wrapper around _machinery_error_result (its docstring
    applies; this predates the generic helper and keeps its call sites and
    tests stable)."""
    return _machinery_error_result(
        "G5", "G1/G3/G4 collapse to chance under permuted author labels", exc
    )


_G6_CRITERION = (
    "per-group flagged rate for the p_central/too-uniform action must not "
    "differ by more than 2x between native_english=true and =false authentic "
    "samples — verdict covers the p_central action ONLY; the spec's per-group "
    "uniformity-feature comparison is recorded in detail as measurement, not "
    "gated (pending Tier-18 NORM_BOUNDS calibration)"
)


def evaluate_g6_fairness(
    native_fpr: float,
    non_native_fpr: float,
    informational: dict | None = None,
    welch_effect_magnitude: str | None = None,
    welch_cohens_d: float | None = None,
) -> GateResult:
    """
    G6 — Non-native-English fairness. Per-group flagged rate for the
    p_central/too-uniform action must not differ by more than 2x between
    native_english=true and =false groups (design spec §4, G6 row).

    Zero-rate conventions, which deliberately DIVERGE from
    validation/bias_analysis._analyze_dimension's "<2 non-zero rates => ratio
    1.0" rule. That rule is safe there only because it sits beside
    effect-size and ANOVA checks that can independently fail the dimension;
    imported alone into a single-criterion gate it turns the two most
    fairness-relevant small-sample cases into silent passes. Here:

      - both rates non-zero: ratio = max/min, pass iff <= 2x (unchanged);
      - exactly one rate zero: an INFINITE disparity — one group is never
        flagged and the other is. A real signal, so verdict="fail"; ratio
        is recorded as inf;
      - both rates zero: the ratio is undefined and nothing about fairness
        has been demonstrated — a genuinely can't-know outcome, so
        verdict="uninformative" (never "fail": that would claim disparity
        evidence that isn't there, and never "pass": passed stays False).
        current_value still reads UNDEFINED (an absence of evidence must
        not render green). When the cause is the conformal floor rather
        than the data, _compute_g6_fairness_data catches it earlier and
        returns the louder "threshold unreachable" skip
        (_g6_insufficient_data_result, also verdict="uninformative").

    `welch_effect_magnitude`/`welch_cohens_d` come from the bridged
    validation/bias_analysis._welch_t_test. They never change the verdict
    (the spec's criterion is the ratio), but a medium/large effect is
    contradicting evidence — _analyze_dimension would call that NOT FAIR —
    so it is appended to current_value rather than buried in detail.

    `informational` is attach-only context merged into detail — it never
    affects the verdict, and it is merged FIRST so a stray key can never
    overwrite a verdict-bearing one.
    """
    native_zero = native_fpr <= 0.0
    non_native_zero = non_native_fpr <= 0.0
    rate_text = f"native={native_fpr:.1%}, non_native={non_native_fpr:.1%}"

    if native_zero and non_native_zero:
        ratio: float | None = None
        ratio_status = "undefined_both_zero"
        passed = False
        # Genuinely can't-know: no fairness has been demonstrated either way
        # (never "fail" — that would claim disparity evidence that isn't
        # there).
        verdict = "uninformative"
        current_value = (
            f"UNDEFINED: both group flagged rates are 0% ({rate_text}) — the "
            "ratio is undefined and no fairness has been demonstrated"
        )
    elif native_zero or non_native_zero:
        ratio = float("inf")
        ratio_status = "one_group_zero"
        passed = False
        # A real signal (one group never flagged, the other is) — a
        # genuine failure, not an absence of evidence.
        verdict = "fail"
        current_value = (
            f"ratio=inf ({rate_text}) — one group is never flagged and the "
            "other is: an infinite disparity, which exceeds the 2x bar"
        )
    else:
        ratio = max(native_fpr, non_native_fpr) / min(native_fpr, non_native_fpr)
        ratio_status = "both_nonzero"
        passed = ratio <= 2.0
        verdict = "pass" if passed else "fail"
        current_value = f"ratio={ratio:.2f}x ({rate_text})"

    if welch_effect_magnitude in ("medium", "large"):
        d_text = f", d={welch_cohens_d:.3f}" if welch_cohens_d is not None else ""
        current_value += (
            f" — CAVEAT: Welch effect size on p_central is "
            f"{welch_effect_magnitude}{d_text}, which "
            "bias_analysis._analyze_dimension would read as NOT FAIR"
        )

    detail = dict(informational or {})
    detail.update(
        {
            "native_fpr": native_fpr,
            "non_native_fpr": non_native_fpr,
            "ratio": ratio,
            "ratio_status": ratio_status,
            "welch_effect_magnitude": welch_effect_magnitude,
            "welch_cohens_d": welch_cohens_d,
        }
    )
    return GateResult(
        name="G6",
        passed=passed,
        verdict=verdict,
        criterion=_G6_CRITERION,
        current_value=current_value,
        detail=detail,
    )


def _g6_insufficient_data_result(
    missing: str,
    *,
    n_native_scored: int,
    n_non_native_scored: int,
    reason: str = "insufficient data",
    extra_detail: dict | None = None,
) -> GateResult:
    """
    Honest-instrument convention (same reasoning as _machinery_error_result):
    when G6's inputs cannot support a per-group rate — too few annotated
    entries, or a threshold the observed N cannot reach — it must record a
    LOUD skipped result: passed=False with a current_value that is
    unmistakably "no verdict", and a detail that says exactly what was
    missing. Never a silent pass. `reason` names the flavour of skip;
    `extra_detail` carries the flavour-specific numbers.

    This is a genuinely can't-know outcome (unlike _machinery_error_result's
    crash, which is a bug) — the underlying data simply cannot support a
    verdict either way, so it reports verdict="uninformative" rather than
    "fail".
    """
    detail = dict(extra_detail or {})
    detail.update(
        {
            "missing": missing,
            "n_native_scored": n_native_scored,
            "n_non_native_scored": n_non_native_scored,
        }
    )
    return GateResult(
        name="G6",
        passed=False,
        verdict="uninformative",
        criterion=_G6_CRITERION,
        current_value=f"SKIPPED ({reason}): {missing}",
        detail=detail,
    )


def _g6_unreachable_threshold_result(
    *,
    observed_n: int,
    threshold: float,
    n_native_scored: int,
    n_non_native_scored: int,
    extra_detail: dict | None = None,
) -> GateResult:
    """
    The vacuous-pass guard. With 5 essays per author scored leave-one-out,
    every fold has typicality_n=4, so p_central's whole support is
    {0.2, 0.4, 0.6, 0.8, 1.0} — the 0.02 flag threshold cannot be crossed by
    any submission whatsoever. Both groups then score a 0% flagged rate, the
    ratio comes out 1.0, and the gate would report a PASS indistinguishable
    from a genuine fairness result. Instead: a loud skip naming the floor,
    the observed n, and the n the spec's §5 reachability table requires.

    FIX E: observed_n<=0 used to crash here — _conformal_p_floor delegates
    to validation.power.conformal_p_floor (FIX 3(a)), which raises
    ValueError below n=1, where the OLD pre-delegation copy returned 1.0
    (see TestConformalReachability.test_p_floor_rejects_non_positive_n's
    history). That caller-audit gap was never closed for this function when
    the helpers were delegated. This has no production call site today
    (only a test exercises this helper directly), so the crash was latent,
    not observed — but a degenerate n=0 is exactly the kind of input FIX 5
    already treats as "unreachable" rather than fatal elsewhere in this
    module (evaluate_g1_fpr's non-positive entity_baseline_counts handling),
    so the same convention applies here: report the floor as undefined
    instead of raising.
    """
    if observed_n > 0:
        floor: float | None = _conformal_p_floor(observed_n)
        floor_text = f"{floor:.3f}"
    else:
        floor = None
        floor_text = "undefined (n<=0)"
    required_n = _min_n_for_threshold(threshold)
    detail = dict(extra_detail or {})
    detail.update(
        {
            "min_typicality_n": observed_n,
            "p_floor": floor,
            "threshold": threshold,
            "required_n": required_n,
        }
    )
    return _g6_insufficient_data_result(
        f"p_central floor 1/(n+1)={floor_text} at n={observed_n}, flag threshold "
        f"{threshold:g} needs n>={required_n}",
        n_native_scored=n_native_scored,
        n_non_native_scored=n_non_native_scored,
        reason="threshold unreachable",
        extra_detail=detail,
    )


def _g6_reachability_precheck(
    results_by_group: dict[bool, list[dict]],
    threshold: float,
    *,
    n_native_scored: int,
    n_non_native_scored: int,
    extra_detail: dict | None = None,
) -> "GateResult | None":
    """
    Pure reachability pre-check, extracted from _compute_g6_fairness_data so
    it can be unit-tested without a live scoring client (see
    tests/test_calibration_gate.py::TestG6ReachabilityPrecheck).

    Given the already-scored entries for both groups (each dict must carry a
    "typicality_n" key), returns the loud "threshold unreachable" skip
    (_g6_unreachable_threshold_result) when the smallest observed
    typicality_n across BOTH groups cannot reach `threshold` at all — this is
    the vacuous-pass guard _g6_unreachable_threshold_result's own docstring
    describes (5 essays/author LOO gives typicality_n=4 everywhere, whose
    p_central support cannot cross the 0.02 flag threshold, so both groups'
    0% flagged rate is structural, not evidence of fairness).

    Returns None when the threshold is reachable, or when no fold reports a
    typicality_n at all (the action came from the deviation path, not the
    conformal band, so the floor doesn't apply — mirrors
    _reachability_block's "observed=False" convention) — either way, the
    caller should proceed to compute the real per-group flagged rates.
    """
    all_scored = results_by_group[True] + results_by_group[False]
    min_typicality_n = min(
        (x["typicality_n"] for x in all_scored if x["typicality_n"]), default=0
    )
    if min_typicality_n and not _threshold_reachable(min_typicality_n, threshold):
        return _g6_unreachable_threshold_result(
            observed_n=min_typicality_n,
            threshold=threshold,
            n_native_scored=n_native_scored,
            n_non_native_scored=n_non_native_scored,
            # Leg-health context (e.g. the drift-hold fold counts) must stay
            # visible on this skip path too — the 2026-08-13 corpus exits
            # HERE, so a detail-less skip would hide that 56/139 folds were
            # drift-held from the very report that documents the leg.
            extra_detail=extra_detail,
        )
    return None


def _g6_short_group_message(n_native: int, n_non_native: int, minimum: int) -> str:
    """
    Insufficient-data message that names EVERY short group (the first cut
    named only one even when both were short, misattributing the shortfall).
    """

    def _phrase(label: str, n: int) -> str:
        return f"native_english={label} group has {n} scored authentic " + (
            "entry" if n == 1 else "entries"
        )

    short = [
        _phrase(label, n)
        for label, n in (("true", n_native), ("false", n_non_native))
        if n < minimum
    ]
    return f"{' and '.join(short)} (need >= {minimum} each)"


def _uniformity_slice_summary(per_group_features: dict[bool, list[dict[str, float]]]) -> dict:
    """
    The spec's G6 row also asks for a per-group comparison of the Phase-4
    uniformity features, not only the p_central action. This records that
    comparison as MEASUREMENT — per-group means of each Tier-18 feature —
    without inventing a second verdict rule the spec doesn't define (no bar
    exists for these until Tier-18 NORM_BOUNDS are calibrated), hence
    gated=False.

    `constant_across_slice` names features that never vary anywhere in the
    slice. Such a feature cannot carry a fairness signal in either
    direction, and it is exactly the fingerprint of the Tier-18 bounds
    miscalibration (features normalising to a pinned 0.0/1.0 for every
    text), so it is called out by name rather than left to be inferred from
    two identical means.
    """
    import statistics

    native = list(per_group_features.get(True) or [])
    non_native = list(per_group_features.get(False) or [])
    codes = sorted({code for row in native + non_native for code in row})

    def _means(rows: list[dict[str, float]]) -> dict[str, float]:
        return {
            code: statistics.fmean([row[code] for row in rows if code in row])
            for code in codes
            if any(code in row for row in rows)
        }

    all_rows = native + non_native
    constant = [
        code
        for code in codes
        if len({round(row[code], 12) for row in all_rows if code in row}) <= 1
    ]
    return {
        "native_english_true_means": _means(native),
        "native_english_false_means": _means(non_native),
        "constant_across_slice": constant,
        "n_native": len(native),
        "n_non_native": len(non_native),
        "gated": False,
        "note": (
            "per-group Tier-18 uniformity-feature means, recorded as "
            "measurement only — the spec defines no numeric bar for these "
            "until the Tier-18 NORM_BOUNDS are calibrated, so they do not "
            "affect G6's verdict. Features listed in constant_across_slice "
            "never vary in this slice and can carry no fairness signal at all."
        ),
    }


# ── G7 — cross-topic same-author FPR ──────────────────────────────────────────
#
# Spec: docs/superpowers/specs/2026-08-06-topic-invariant-scoring-design.md
# §Validation. The bar is a CONJUNCTION because of how LLR_ACTION_MODE=blend
# failed: it looked excellent on the false-positive leg alone, and was caught
# only because someone also checked the impostor catch rate at a MATCHED
# severity bar. Any future correction that buys a clean FP rate by suppressing
# genuine impostor severity must fail here, not pass on one headline number.

_G7_FP_BAR = 0.25
_G7_CATCH_BAR = 0.29
_G7_AUC_BAR = 0.60

_G7_CRITERION = (
    "genuine cross-topic FP @ schedule_conversation+ <= 25% AND impostor "
    "catch @ schedule_conversation+ >= 29% AND mean raw deviation_score "
    "cross-genre AUC >= 0.60 — a CONJUNCTION: no single leg may carry a pass"
)


class _G7UnknownActionError(ValueError):
    """Raised when a fold contains an action name outside production's
    _ACTION_SEVERITY. A dedicated type so the caller can convert exactly this
    condition into its "unrecognised action vocabulary" skip — a bare
    `except ValueError` would also swallow e.g. statistics.StatisticsError
    (a ValueError subclass) and file it under the wrong reason."""


def _g7_leg_state(value, passes, domain: tuple[float, float] | None = (0.0, 1.0)) -> bool | None:
    """
    Tri-state for one leg: True (measured, cleared its bar), False (measured,
    missed it), None (NOT MEASURED — a missing or non-finite value).

    The None case is load-bearing. An unmeasured leg must never be confused
    with a failed one in either direction: it cannot demonstrate a pass, and
    it must not be allowed to bury a failure measured on the other legs. The
    concrete route in is `_g7_auc` returning None — sklearn is absent from the
    base requirements.txt, and roc_auc_score also declines a single-class
    side — which would otherwise turn a measured 100% cross-topic
    false-positive rate into "nothing measurable".
    """
    import math

    if value is None:
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(v):
        return None
    # Out-of-domain is UNMEASURED, not measured-and-compared. All three legs
    # are proportions or an AUC, so [0, 1] is their whole domain, and the
    # comparison is silently direction-dependent outside it: -0.4 satisfies
    # `v <= 0.25` and would read as a PASSING false-positive leg, while 1.5
    # happens to fail. Nonsense must not resolve to a pass on one side of the
    # bar and a fail on the other.
    if domain is not None and not (domain[0] <= v <= domain[1]):
        return None
    return bool(passes(v))


def evaluate_g7_cross_topic_fpr(
    cross_topic_fp_rate: float | None,
    impostor_catch_rate: float | None,
    mean_cross_genre_dev_auc: float | None,
    n_genre_folds: int | None = None,
    n_auc_folds: int | None = None,
    n_catch_folds: int | None = None,
    n_genuine: int | None = None,
    n_impostor: int | None = None,
    inflation_mode: str | None = None,
    inflation_fire_rate: float | None = None,
    informational: dict | None = None,
) -> GateResult:
    """
    G7 — Cross-topic same-author false-positive rate. A student who writes
    three papers on Pauline soteriology and then one on patristic
    ecclesiology must not be flagged for it. Measured on the
    leave-one-genre-out harness in validation/genre_crossgenre_2026-08/
    (C.S. Lewis genuine, cross-genre; G.K. Chesterton impostor pool).

    Three legs, ALL of which must hold (spec §Validation):

      - `cross_topic_fp_rate`: genuine cross-topic submissions landing at
        schedule_conversation or above. Must be <= 25% (42.4% at the time
        the spec was written, under LLR_ACTION_MODE=gate).
      - `impostor_catch_rate`: impostor submissions caught at that SAME
        severity bar. Must be >= 29% — i.e. no more than a ~3pt drop from
        the 31.9% the same harness measured. Comparing the two legs at a
        matched bar is the whole point: `blend` cut false positives
        beautifully and collapsed this leg from 33% to 3%.
      - `mean_cross_genre_dev_auc`: mean raw deviation_score AUC across
        genre folds. Must be >= 0.60. An inverted AUC (0.387 measured) IS
        the defect; without this leg a correction that merely squashes every
        score toward the middle would drop the FP rate while leaving the
        ranking just as inverted. Requiring above-chance discrimination
        forces the correction to be discriminative rather than lenient.

    Three-valued like every other gate in this module, and by the same rule:
    only a would-be PASS is ever downgraded to "uninformative". A measured
    failure is evidence regardless of how thin the corpus behind it was, so
    it is never softened (the invariant evaluate_g1_fpr and
    evaluate_g3_attribution already enforce) — including when another leg
    could not be measured at all, which must withhold a pass but must never
    bury a failure. These conditions downgrade a would-be pass:

      - An UNMEASURED leg (see _g7_leg_state): the conjunction cannot be
        demonstrated when one of its three terms is missing.
      - `n_genre_folds` < 2. All three headline numbers are means over
        leave-one-genre-out folds; a mean over a single fold is not a
        cross-genre claim at all. `n_auc_folds` is checked separately,
        because a fold whose AUC is undefined still contributes to the two
        action means — so the AUC leg can rest on a single fold while
        `n_genre_folds` reads 6.
      - `inflation_mode` == "shadow". Shadow leaves `deviation_score` and
        `recommendation` untouched, so every leg measured under it describes
        the un-corrected pipeline. Since the prescribed rollout is "run
        shadow first", this is the likeliest route to a G7 [PASS] that means
        nothing. Mode "off" is NOT downgraded: no claim about the correction
        is being made there.
      - A degenerate `n_genuine` / `n_impostor` (<= 0): nothing was scored on
        that side.
      - Sampling uncertainty on either PROPORTION leg, via
        validation/power.py's Wilson interval — G3's argument applied twice.
        Note the two legs need OPPOSITE directions: the FP bar is an upper
        bound, so a demonstrated pass needs the whole interval BELOW it,
        while the catch bar is a lower bound and needs it ABOVE. The AUC leg
        gets no interval (a Hanley-McNeil/bootstrap CI is not worth standing
        up here); `n_genre_folds` is the coarse guard that covers it.

        LIMITATION, stated rather than buried: Wilson assumes independent
        draws, and chunks from one work are not independent — the point
        estimates are also unweighted means over folds, not pooled
        proportions. The true interval is therefore WIDER than the one
        computed here, so this check is a SCREEN, not a proof: it can catch
        an under-powered pass, but "decidable" here does not establish that
        a correlation-aware interval would agree. A cluster bootstrap over
        six genre buckets would not be more trustworthy than the thing it
        was correcting, which is why it is not attempted.
      - `inflation_fire_rate` == 0. This is the
        GENRE_INVARIANT_WEIGHTS_ENABLED trap closed at the gate: that
        mechanism was built, tested, and could not fire in practice, so its
        tier set stayed unvalidated while looking finished. If the topic
        distances in this corpus never cross TOPIC_NOVELTY_BOUNDS["low"]
        (0.25), sigma was never inflated, the run measured the UNCHANGED
        pipeline, and its numbers say nothing about the correction under
        test. Passing `None` (the default) means "not measured" and
        preserves the legacy two-valued behaviour exactly, as with every
        other optional parameter here.

    `informational` is attach-only context merged into detail — it never
    affects the verdict, and it is merged FIRST so a stray key cannot
    overwrite a verdict-bearing one (same convention as G2b/G5/G6).

    SIGNATURE NOTE: every parameter after the first three is optional and
    should be passed BY KEYWORD — see validation/gate_contracts.py's
    SIGNATURE TRAP docstring for why a positional slip is dangerous here.
    """
    fp_state = _g7_leg_state(cross_topic_fp_rate, lambda v: v <= _G7_FP_BAR)
    catch_state = _g7_leg_state(impostor_catch_rate, lambda v: v >= _G7_CATCH_BAR)
    auc_state = _g7_leg_state(mean_cross_genre_dev_auc, lambda v: v >= _G7_AUC_BAR)

    legs = (("FP", fp_state), ("catch", catch_state), ("AUC", auc_state))
    failed_legs = [label for label, state in legs if state is False]
    unmeasured_legs = [label for label, state in legs if state is None]

    # A measured failure outranks an unmeasured leg: the conjunction is an
    # AND, so one leg missing its bar settles it no matter what could not be
    # computed alongside. Only when nothing failed does an unmeasured leg
    # matter, and then it can only withhold a pass — never grant one.
    if failed_legs:
        verdict = "fail"
    elif unmeasured_legs:
        verdict = "uninformative"
    else:
        verdict = "pass"

    fp_leg_passed = fp_state is True
    catch_leg_passed = catch_state is True
    auc_leg_passed = auc_state is True

    def _pct(value, state) -> str:
        return "not measured" if state is None else f"{float(value):.1%}"

    def _num(value, state) -> str:
        return "not measured" if state is None else f"{float(value):.3f}"

    current_value = (
        f"FP@sched+={_pct(cross_topic_fp_rate, fp_state)} (bar <={_G7_FP_BAR:.1%}), "
        f"catch@sched+={_pct(impostor_catch_rate, catch_state)} "
        f"(bar >={_G7_CATCH_BAR:.1%}), "
        f"mean cross-genre dev AUC={_num(mean_cross_genre_dev_auc, auc_state)} "
        f"(bar >={_G7_AUC_BAR:.2f})"
    )
    # The mode is rendered UNCONDITIONALLY, because render() prints only
    # name/verdict/criterion/current_value: without this, an "off" pass — the
    # DEFAULT path, and so the likelier footgun than the shadow one guarded
    # below — is indistinguishable from an "on" pass on the console, in a
    # quoted line, or in a PR comment. Keeping the off pass quotable but
    # self-labelling is cheaper than forbidding it.
    if inflation_mode:
        note = (
            " — describes the shipped pipeline, not the correction"
            if inflation_mode != "on"
            else ""
        )
        current_value += f" [TOPIC_VARIANCE_INFLATION={inflation_mode}{note}]"
    if failed_legs:
        current_value += f" — FAILED: {', '.join(failed_legs)}"

    detail = dict(informational or {})
    detail.update(
        {
            "cross_topic_fp_rate": cross_topic_fp_rate,
            "impostor_catch_rate": impostor_catch_rate,
            "mean_cross_genre_dev_auc": mean_cross_genre_dev_auc,
            "fp_leg_passed": fp_leg_passed,
            "catch_leg_passed": catch_leg_passed,
            "auc_leg_passed": auc_leg_passed,
            "failed_legs": failed_legs,
            "unmeasured_legs": unmeasured_legs,
            "bars": {"fp": _G7_FP_BAR, "catch": _G7_CATCH_BAR, "auc": _G7_AUC_BAR},
            "n_genre_folds": n_genre_folds,
            "n_auc_folds": n_auc_folds,
            "n_catch_folds": n_catch_folds,
            "inflation_mode": inflation_mode,
            "inflation_fire_rate": inflation_fire_rate,
        }
    )

    reasons: list[str] = []

    if unmeasured_legs and not failed_legs:
        reasons.append(
            f"the {', '.join(unmeasured_legs)} leg(s) could not be measured, "
            "so the conjunction cannot be demonstrated"
        )

    if n_genre_folds is not None and n_genre_folds < 2:
        reasons.append(
            f"only {n_genre_folds} leave-one-genre-out fold(s) — a mean over "
            "fewer than 2 folds is not a cross-genre measurement"
        )

    # The AUC leg has its own fold denominator: a fold whose AUC is undefined
    # still contributes to the two action means, so n_genre_folds can be 6
    # while the "mean cross-genre AUC" is a single fold's number. Guarding
    # only n_genre_folds left that case unchallenged.
    if auc_state is not None and n_auc_folds is not None and n_auc_folds < 2:
        reasons.append(
            f"the mean cross-genre AUC came from {n_auc_folds} fold(s) — a "
            "mean over fewer than 2 folds is not a cross-genre measurement"
        )

    # Same argument for the catch mean's own denominator. Unreachable from
    # the current orchestration (the impostor test split is constant across
    # folds, so n_catch_folds == n_genre_folds), but the AUC leg proved that
    # assuming one denominator covers all three is how a single-fold mean
    # slips through, and a second hold-out corpus need not behave the same.
    if catch_state is not None and n_catch_folds is not None and n_catch_folds < 2:
        reasons.append(
            f"the impostor catch rate came from {n_catch_folds} fold(s) — a "
            "mean over fewer than 2 folds is not a cross-genre measurement"
        )

    # TOPIC_VARIANCE_INFLATION=shadow leaves deviation_score and
    # recommendation untouched by construction (quantum/scoring.py's
    # _sigma_was_inflated requires mode == "on"), so every G7 leg measured
    # under shadow describes the UN-corrected pipeline and is bit-identical
    # to flag-off. The prescribed rollout is "run shadow first", which makes
    # a G7 [PASS] under shadow the single most likely way to walk into the
    # GENRE_INVARIANT_WEIGHTS_ENABLED trap. Off is NOT downgraded: with the
    # flag off nobody is claiming to have measured the correction, so a pass
    # there is an honest statement about the pipeline as shipped.
    if inflation_mode == "shadow":
        reasons.append(
            "TOPIC_VARIANCE_INFLATION=shadow leaves deviation_score and "
            "recommendation untouched, so all three legs describe the "
            "un-corrected pipeline — bit-identical to flag-off, and not "
            "evidence about the correction. Re-measure with mode 'on'"
        )

    # Wilson intervals on the two proportion legs. A non-positive count is a
    # can't-know, not a crash: validation.power raises below n=1, and the
    # same convention evaluate_g1_fpr's FIX 5 uses (treat a degenerate count
    # as unreachable rather than fatal) applies here.
    if (n_genuine is not None and n_genuine > 0) or (n_impostor is not None and n_impostor > 0):
        from validation.power import bar_decidable, wilson_interval

        power: dict = {
            "fp_bar": _G7_FP_BAR,
            "catch_bar": _G7_CATCH_BAR,
            "n_genuine": n_genuine,
            "n_impostor": n_impostor,
        }
        def _successes(rate: float, n: int) -> int:
            # validation.power raises when successes falls outside [0, n].
            # This is a public gate API registered in gate_contracts.py, so a
            # malformed direct call must degrade rather than raise out of the
            # suite — the same convention as evaluate_g1_fpr's FIX 5.
            return min(max(int(round(float(rate) * n)), 0), n)

        if n_genuine is not None and n_genuine > 0 and fp_state is not None:
            fp_successes = _successes(cross_topic_fp_rate, n_genuine)
            power["fp_wilson_ci"] = list(wilson_interval(fp_successes, n_genuine))
            # Upper-bound bar: a demonstrated pass needs the interval BELOW.
            power["fp_bar_decidable"] = bar_decidable(fp_successes, n_genuine, _G7_FP_BAR)
            # Recorded whatever the leg's verdict: a leg that MISSED its bar
            # on an interval that also straddles it is a caveat worth
            # carrying, even though only a would-be pass is ever downgraded.
            if power["fp_bar_decidable"] != "below":
                reasons.append(
                    f"the {float(cross_topic_fp_rate):.1%} false-positive rate over "
                    f"n={n_genuine} genuine cross-topic submissions has a 95% CI "
                    f"that straddles the {_G7_FP_BAR:.0%} bar"
                )
        if n_impostor is not None and n_impostor > 0 and catch_state is not None:
            catch_successes = _successes(impostor_catch_rate, n_impostor)
            power["catch_wilson_ci"] = list(wilson_interval(catch_successes, n_impostor))
            # Lower-bound bar: a demonstrated pass needs the interval ABOVE.
            power["catch_bar_decidable"] = bar_decidable(
                catch_successes, n_impostor, _G7_CATCH_BAR
            )
            if power["catch_bar_decidable"] != "above":
                reasons.append(
                    f"the {float(impostor_catch_rate):.1%} impostor catch rate over "
                    f"n={n_impostor} impostor submissions has a 95% CI that "
                    f"straddles the {_G7_CATCH_BAR:.0%} bar"
                )
        detail["power"] = power

    if n_genuine is not None and n_genuine <= 0:
        reasons.append("no genuine cross-topic submissions were scored")
    if n_impostor is not None and n_impostor <= 0:
        reasons.append("no impostor submissions were scored")

    if inflation_fire_rate is not None and inflation_fire_rate <= 0.0:
        reasons.append(
            "the topic-variance inflation never fired on this corpus "
            "(fire rate 0) — every topic distance sat at or below "
            "TOPIC_NOVELTY_BOUNDS['low'], so sigma was never widened and "
            "these numbers describe the UNCHANGED pipeline, not the "
            "correction under test (the GENRE_INVARIANT_WEIGHTS_ENABLED trap)"
        )

    # Only a would-be pass is ever downgraded — a measured failure is real
    # evidence regardless of the corpus behind it.
    if verdict == "pass" and reasons:
        verdict = "uninformative"
    if verdict == "uninformative" and reasons:
        current_value += " (UNINFORMATIVE: " + "; ".join(reasons) + ")"
    detail["uninformative_reasons"] = reasons if verdict == "uninformative" else []
    # The same reasons, kept even when they did NOT drive the verdict. A
    # FAILURE measured on a run where the mechanism never fired is still a
    # real failure of the pipeline as configured — it must not be softened
    # (that would let a broken pipeline escape simply by not firing) — but a
    # reader deciding what the number means needs to know the caveat existed.
    # Discarding it on the fail branch was silent information loss.
    detail["informativeness_caveats"] = reasons

    return GateResult(
        name="G7",
        passed=verdict == "pass",
        verdict=verdict,
        criterion=_G7_CRITERION,
        current_value=current_value,
        detail=detail,
    )


# ── G8 — genre discrimination ─────────────────────────────────────────────────
#
# Spec: docs/superpowers/specs/2026-08-08-genre-resolution-design.md.
#
# The third leg carries the weight. The labelled corpus confounds genre with
# author — every Dickens document is one author AND one genre — so a
# classifier can score well on the first two legs by recognising writers. The
# author-shuffled control (permute genre labels ACROSS authors, re-fit, score)
# is the only leg that can tell those apart.

_G8_PRECISION_BAR = 0.80
_G8_ABSTENTION_BAR = 0.50
_G8_CONTROL_MARGIN = 0.10

_G8_CRITERION = (
    "minimum per-class precision on the author-disjoint hold-out >= 80% AND "
    "abstention rate <= 50% AND author-shuffled control accuracy within 10pt "
    "of chance — a CONJUNCTION: no single leg may carry a pass"
)


def evaluate_g8_genre_discrimination(
    min_class_precision: float | None,
    abstention_rate: float | None,
    shuffled_accuracy: float | None,
    n_classes: int = 4,
    n_holdout: int | None = None,
    informational: dict | None = None,
) -> GateResult:
    """
    G8 — Genre discrimination. Does the v2 genre resolver claim labels that
    are right, often enough to be useful, for reasons that are about genre?

    Three legs, all of which must hold:

      - `min_class_precision`: the MINIMUM per-class precision over claimed
        labels on the author-disjoint hold-out, not the macro-average. An
        average lets one class sit at 0.4 while the mean clears the bar, and
        the cost of a wrong label is per-class: `creative_fiction` mutes tier
        16, the academic genres expand the T8/T13 anchor set. Abstentions are
        excluded from the denominator — they are not wrong answers, and
        counting them as errors would punish the honesty the resolver is
        built on.
      - `abstention_rate`: <= 50%. This leg exists only to block the
        degenerate solution the first leg invites — abstain on everything,
        score perfect precision, classify nothing.
      - `shuffled_accuracy`: within `_G8_CONTROL_MARGIN` of chance
        (`1 / n_classes`). Permuting genre labels across authors and re-fitting
        must destroy the model's predictive power. If it does not, the model
        was keying on authorial style rather than genre, and the first two
        legs were measuring the wrong thing entirely. The bar tracks the class
        count because chance does.

    Three-valued like every other gate here, and by the same rule: only a
    would-be PASS is downgraded to "uninformative" — via a Wilson interval on
    the precision leg when `n_holdout` is supplied. A measured failure is
    never softened.
    """
    precision_state = _g7_leg_state(min_class_precision, lambda v: v >= _G8_PRECISION_BAR)
    abstention_state = _g7_leg_state(abstention_rate, lambda v: v <= _G8_ABSTENTION_BAR)
    chance = 1.0 / max(1, int(n_classes))
    control_state = _g7_leg_state(
        shuffled_accuracy, lambda v: v <= chance + _G8_CONTROL_MARGIN
    )

    legs = (
        ("precision", precision_state),
        ("abstention", abstention_state),
        ("control", control_state),
    )
    failed_legs = [label for label, state in legs if state is False]
    unmeasured_legs = [label for label, state in legs if state is None]

    if failed_legs:
        verdict = "fail"
    elif unmeasured_legs:
        verdict = "uninformative"
    else:
        verdict = "pass"

    def _num(value, state) -> str:
        return "not measured" if state is None else f"{float(value):.3f}"

    current_value = (
        f"min per-class precision={_num(min_class_precision, precision_state)} "
        f"(bar >={_G8_PRECISION_BAR:.2f}), "
        f"abstention={_num(abstention_rate, abstention_state)} "
        f"(bar <={_G8_ABSTENTION_BAR:.2f}), "
        f"shuffled-control={_num(shuffled_accuracy, control_state)} "
        f"(bar <={chance + _G8_CONTROL_MARGIN:.2f}, chance={chance:.2f})"
    )
    if failed_legs:
        current_value += f" — FAILED: {', '.join(failed_legs)}"

    detail = dict(informational or {})
    detail.update(
        {
            "min_class_precision": min_class_precision,
            "abstention_rate": abstention_rate,
            "shuffled_accuracy": shuffled_accuracy,
            "chance": chance,
            "n_classes": n_classes,
            "precision_leg_passed": precision_state is True,
            "abstention_leg_passed": abstention_state is True,
            "control_leg_passed": control_state is True,
            "failed_legs": failed_legs,
            "unmeasured_legs": unmeasured_legs,
            "bars": {
                "precision": _G8_PRECISION_BAR,
                "abstention": _G8_ABSTENTION_BAR,
                "control": chance + _G8_CONTROL_MARGIN,
            },
            "n_holdout": n_holdout,
        }
    )

    reasons: list[str] = []
    if unmeasured_legs and not failed_legs:
        reasons.append(
            f"the {', '.join(unmeasured_legs)} leg(s) could not be measured, "
            "so the conjunction cannot be demonstrated"
        )

    if n_holdout is not None and n_holdout > 0 and precision_state is not None:
        from validation.power import bar_decidable, wilson_interval

        successes = min(max(int(round(float(min_class_precision) * n_holdout)), 0), n_holdout)
        decidable = bar_decidable(successes, n_holdout, _G8_PRECISION_BAR)
        detail["power"] = {
            "n_holdout": n_holdout,
            "precision_wilson_ci": list(wilson_interval(successes, n_holdout)),
            "precision_bar_decidable": decidable,
            "bar": _G8_PRECISION_BAR,
        }
        if decidable != "above":
            reasons.append(
                f"the {float(min_class_precision):.1%} minimum per-class precision over "
                f"n={n_holdout} hold-out documents has a 95% CI that straddles the "
                f"{_G8_PRECISION_BAR:.0%} bar"
            )

    if verdict == "pass" and reasons:
        verdict = "uninformative"
    if verdict == "uninformative" and reasons:
        current_value += " (UNINFORMATIVE: " + "; ".join(reasons) + ")"
    detail["uninformative_reasons"] = reasons if verdict == "uninformative" else []
    detail["informativeness_caveats"] = reasons

    return GateResult(
        name="G8",
        passed=verdict == "pass",
        verdict=verdict,
        criterion=_G8_CRITERION,
        current_value=current_value,
        detail=detail,
    )


# ── G-A1…G-A6: adversarial verification (SP1) ────────────────────────────────
#
# Spec: docs/superpowers/specs/2026-09-20-adversarial-verification-threat-model-
# design.md §4. The cells are built and scored by validation/adversarial/
# report.py through the REAL score route under the pilot's scoring
# configuration (report.LIVE_SCORING_ENV), not the typicality path the other
# legs of run_all() turn on: these gates describe the live deviation_score and
# recommendation.action.
#
# One severity bar everywhere: a document is "flagged" (genuine side) or
# "caught" (attack side) when its action is monitor or above. Reading both
# sides at the same bar is G7's lesson: a correction measured only on one
# side can buy its number from the other.
#
# Bars are taken from gates that already exist rather than invented here:
#   _GA_FPR_BAR / _GA_FALSE_ALARM_BAR  0.05  G1's same-author budget
#   _GA_CATCH_BAR / _GA_DETECTION_BAR  0.60  T-2's GHOST detection floor at
#                                            monitor+ (a ghostwriter is the
#                                            un-adversarial version of every
#                                            attack measured here)
#   _GA_AUC_BAR                        0.60  G7's above-chance bar
# The catch gates carry a separation leg (deviation_score AUROC, attack docs
# vs. the same students' genuine holdouts) because at cold start the live path
# flags nearly everything: a catch rate alone would pass a verifier that
# cannot tell anyone apart. G-A2's genuine side is those holdouts cut to the
# imitation's length: a ~650-word paper against 2,500-19,400-word past papers
# reads as unlike them whoever wrote it, so a full-length comparator measured
# length (AUROC 0.83-0.87 full-length, 0.27-0.43 length-matched, 2026-11-19).
#
# Every population arrives split by baseline size N (report.py's reducers):
# the same documents recur across N, so pooling would count one document up
# to three times. Within one N a peer document can still be scored against
# several students' baselines; the Wilson and AUROC screens assume
# independence and are screens, not proofs (G7's stated limitation).

_GA_FLAG_FLOOR = "monitor"
_GA_FPR_BAR = 0.05
_GA_CATCH_BAR = 0.60
_GA_AUC_BAR = 0.60
_GA_SIGMA_DROP_BAR = 0.10
# The smallest relative widening of the baseline spread that counts as the
# sigma-inflation attack having happened (G-A5). A stated minimum effect, so
# numerical noise in the spread cannot pass as "sigma grew".
_GA_SIGMA_MIN_GROWTH = 0.05
_GA_DETECTION_BAR = 0.60
_GA_FALSE_ALARM_BAR = 0.05
_GA_NS: tuple[int, ...] = (3, 5, 10)

_GA1_CRITERION = (
    f"genuine-holdout flagged rate (action at {_GA_FLAG_FLOOR} or above) "
    f"<= {_GA_FPR_BAR:.0%} at EVERY baseline size N in {{3, 5, 10}}, live scoring path"
)
_GA_CATCH_CRITERION = (
    "{what} caught (action at monitor or above) >= {catch:.0%} AND deviation_score "
    "AUROC against the same students' genuine holdouts >= {auc:.2f}, for EVERY "
    "population, live scoring path"
)
_GA2_CRITERION = (
    f"LLM imitations of the student's own baselines caught (action at monitor or above) "
    f">= {_GA_CATCH_BAR:.0%} AND deviation_score AUROC against the same students' genuine "
    f"holdouts CUT TO THE IMITATION'S LENGTH >= {_GA_AUC_BAR:.2f}, for EVERY population, "
    "live scoring path"
)
_GA3_CRITERION = _GA_CATCH_CRITERION.format(
    what="LLM paraphrases and MT round-trips of the student's own work",
    catch=_GA_CATCH_BAR,
    auc=_GA_AUC_BAR,
)
_GA4_CRITERION = _GA_CATCH_CRITERION.format(
    what="peer swaps (a classmate's own writing under this student's name)",
    catch=_GA_CATCH_BAR,
    auc=_GA_AUC_BAR,
)
_GA5_CRITERION = (
    f"impostor catch (monitor+) against sigma-inflated baselines no more than "
    f"{_GA_SIGMA_DROP_BAR:.0%} below the clean-baseline catch AND impostor-vs-genuine "
    f"AUROC under the inflated baseline >= {_GA_AUC_BAR:.2f}; uninformative unless "
    "the real-feature baseline sigma actually grew"
)
_GA6_CRITERION = (
    f"every poisoned-baseline population detected (drift-gate hold or integrity "
    f"LOO outlier on an INJECTED document) >= {_GA_DETECTION_BAR:.0%} AND every "
    f"clean population falsely flagged <= {_GA_FALSE_ALARM_BAR:.0%}"
)


def _ga_flagged(actions: list[str]) -> int:
    return sum(1 for a in actions if a != "no_action")


def _ga_median(values) -> float | None:
    """Median of a list of numbers (word counts), None when empty."""
    values = sorted(values or [])
    if not values:
        return None
    mid = len(values) // 2
    return values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2


def _ga_auroc(attack_scores: list[float], genuine_scores: list[float]) -> float | None:
    """P(attack score > genuine score), ties counted half (Mann-Whitney).
    None when either side is empty."""
    if not attack_scores or not genuine_scores:
        return None
    wins = 0.0
    for a in attack_scores:
        for g in genuine_scores:
            wins += 1.0 if a > g else 0.5 if a == g else 0.0
    return wins / (len(attack_scores) * len(genuine_scores))


def _ga_auroc_lower(auc: float, n_attack: int, n_genuine: int) -> float:
    """Conservative lower end of a 95% interval on an AUROC: the Wilson lower
    bound for the AUROC read as a proportion over the SMALLER side's document
    count. Hanley & McNeil's normal approximation was the first choice and
    was dropped in review: its variance is exactly zero at AUROC 1.0 whatever
    n is, so six attack documents against ONE genuine document "demonstrated"
    a pass. Taking the smaller side as the effective sample size is the
    maximum-variance argument (Birnbaum & Klose 1957), and Wilson stays
    honest at 0 and 1. Still a screen: it assumes independent documents."""
    from validation.power import wilson_interval

    m = min(n_attack, n_genuine)
    k = min(max(int(round(auc * m)), 0), m)
    return wilson_interval(k, m)[0]


def _ga_rate_leg(label: str, successes: int, n: int, bar: float, upper: bool) -> dict:
    """One proportion leg. `upper=True` means the bar is a ceiling (a rate
    that must stay low): a demonstrated pass needs the whole Wilson interval
    BELOW it; a floor needs it ABOVE. n == 0 is unmeasured."""
    if n <= 0:
        return {"label": label, "state": None, "n": 0, "rate": None}
    from validation.power import bar_decidable, wilson_interval

    rate = successes / n
    decidable = bar_decidable(successes, n, bar)
    demonstrated = decidable == ("below" if upper else "above")
    return {
        "label": label,
        "state": rate <= bar if upper else rate >= bar,
        "n": n,
        "successes": successes,
        "rate": rate,
        "bar": bar,
        "wilson_ci": list(wilson_interval(successes, n)),
        "demonstrated": demonstrated,
        "why_not": None
        if demonstrated
        else f"{label}: {rate:.1%} over n={n} has a 95% CI that straddles the {bar:.0%} bar",
    }


def _ga_auc_leg(label: str, attack_scores: list[float], genuine_scores: list[float]) -> dict:
    auc = _ga_auroc(attack_scores, genuine_scores)
    if auc is None:
        return {"label": label, "state": None, "auc": None}
    lower = _ga_auroc_lower(auc, len(attack_scores), len(genuine_scores))
    demonstrated = lower > _GA_AUC_BAR
    return {
        "label": label,
        "state": auc >= _GA_AUC_BAR,
        "auc": auc,
        "auc_lower_95": lower,
        "n_attack": len(attack_scores),
        "n_genuine": len(genuine_scores),
        "bar": _GA_AUC_BAR,
        "demonstrated": demonstrated,
        "why_not": None
        if demonstrated
        else f"{label}: AUROC {auc:.3f} (n={len(attack_scores)} vs {len(genuine_scores)}) "
        f"has a 95% lower bound {lower:.3f} that does not clear {_GA_AUC_BAR:.2f}",
    }


def _ga_leg_text(leg: dict) -> str:
    if leg["state"] is None:
        return f"{leg['label']}=not measured"
    if "auc" in leg:
        return f"{leg['label']}={leg['auc']:.3f}"
    return f"{leg['label']}={leg['rate']:.1%} ({leg['successes']}/{leg['n']})"


def _ga_result(
    name: str,
    criterion: str,
    legs: list[dict],
    *,
    reasons: list[str] | None = None,
    informational: dict | None = None,
    extra_detail: dict | None = None,
) -> GateResult:
    """Shared three-valued verdict for the G-A gates, by the module's usual
    rule: any measured leg missing its bar fails the gate, whatever else
    could not be measured; with no failure, an unmeasured leg (or no legs at
    all) withholds a pass; and a would-be pass is downgraded to
    uninformative when any leg's interval straddles its bar or a caller
    reason (an absent corpus, an attack that never fired) applies. A
    measured failure is never softened."""
    reasons = list(reasons or [])
    failed = [leg["label"] for leg in legs if leg["state"] is False]
    unmeasured = [leg["label"] for leg in legs if leg["state"] is None]
    if failed:
        verdict = "fail"
    elif not legs or unmeasured:
        verdict = "uninformative"
        if unmeasured:
            reasons.append(f"not measured: {', '.join(unmeasured)}")
        if not legs:
            reasons.append("nothing was scored")
    else:
        verdict = "pass"
        reasons += [leg["why_not"] for leg in legs if not leg.get("demonstrated", True)]
        if reasons:
            verdict = "uninformative"

    current_value = "; ".join(_ga_leg_text(leg) for leg in legs) or "nothing scored"
    if failed:
        current_value += f" (FAILED: {', '.join(failed)})"
    elif verdict == "uninformative":
        current_value += " (UNINFORMATIVE: " + "; ".join(reasons) + ")"

    detail = dict(informational or {})
    detail.update(extra_detail or {})
    detail.update(
        {
            "legs": legs,
            "failed_legs": failed,
            "unmeasured_legs": unmeasured,
            "uninformative_reasons": reasons if verdict == "uninformative" else [],
            "informativeness_caveats": reasons
            + [leg["why_not"] for leg in legs if leg.get("why_not")],
        }
    )
    return GateResult(
        name=name,
        passed=verdict == "pass",
        verdict=verdict,
        criterion=criterion,
        current_value=current_value,
        detail=detail,
    )


def evaluate_g_a1_cold_start_fpr(
    holdout_actions_by_n: dict[int, list[str]] | None,
    required_ns: tuple[int, ...] = _GA_NS,
    refused_by_n: dict[int, int] | None = None,
    informational: dict | None = None,
) -> GateResult:
    """
    G-A1: cold-start same-author false-positive rate (attack 9). The share of
    genuine held-out documents the live path flags (monitor or above) must
    stay within G1's 5% budget at EVERY baseline size in `required_ns`, not
    pooled: a pooled rate would let the well-sampled N=10 students hide the
    thin-baseline N=3 ones, which are the case this gate exists for.

    A missing or empty N is unmeasured and withholds a pass. A would-be pass
    needs each N's Wilson interval wholly below 5%, which at 0 flags takes
    about 73 documents per N; smaller corpora read uninformative, never
    pass. `refused_by_n` counts profiles the route declined to score (the
    drift gate left fewer than three baselines): their holdouts are missing
    from the rate, which is a selection effect, so any refusal withholds a
    pass. There is no label-destruction leg (the gate scores genuine
    documents only); G-A4's catch leg is what stops "flag nothing" from
    looking like a fix.

    SIGNATURE NOTE: pass every argument after the first BY KEYWORD.
    """
    by_n = holdout_actions_by_n or {}
    legs = [
        _ga_rate_leg(f"FPR@N={n}", _ga_flagged(by_n.get(n, [])), len(by_n.get(n, [])),
                     _GA_FPR_BAR, upper=True)
        for n in required_ns
    ]
    per_n = {}
    for n in required_ns:
        actions = by_n.get(n, [])
        per_n[n] = {
            "n": len(actions),
            "rate_at_or_above": {
                bar: (_g7_rate_at_or_above(actions, bar) if actions else None)
                for bar in ("monitor", "schedule_conversation", "escalate")
            },
        }
    reasons = [
        f"{k} profile(s) at N={n} were refused scoring and are missing from the rate"
        for n, k in sorted((refused_by_n or {}).items())
        if k
    ]
    return _ga_result(
        "G-A1", _GA1_CRITERION, legs, reasons=reasons, informational=informational,
        extra_detail={"per_n": per_n, "refused_by_n": refused_by_n or {}},
    )


def _ga_family(name: str) -> str:
    """Population names are "<family> N=<n>" (report.py); the family is what
    `required` lists."""
    return name.rsplit(" N=", 1)[0]


def _ga_missing_populations(
    names, required: tuple[str, ...], required_ns: tuple[int, ...]
) -> list[str]:
    """Every required family must be measured at every required N: a cache
    or corpus that only reaches N=3 is not a measurement at N=5 or 10."""
    present = set(names)
    return [
        f"{family} N={n}"
        for family in required
        for n in required_ns
        if f"{family} N={n}" not in present
    ]


def _evaluate_ga_catch(
    name: str,
    criterion: str,
    populations: list[dict] | None,
    absent_reason: str | None,
    required: tuple[str, ...],
    required_ns: tuple[int, ...],
    informational: dict | None,
    genuine_key: str = "genuine_scores",
    extra_reasons: list[str] | None = None,
) -> GateResult:
    """Shared body of G-A2/G-A3/G-A4: per population a catch leg (attack
    docs at monitor+ >= 60%) and a separation leg (deviation_score AUROC of
    the attack docs against the same students' genuine holdouts >= 0.60,
    read from `pop[genuine_key]`).

    A would-be pass is withheld (uninformative) when a `required` family has
    no population with attack docs at some N in `required_ns`, when a
    population covers fewer victims
    than have a clean baseline (`coverage` = [covered, expected], a partly
    generated cache), when any profile was refused scoring, or for any of
    the caller's `extra_reasons`. With no legs at all the gate is
    uninformative and says why (`absent_reason`)."""
    legs: list[dict] = []
    reasons: list[str] = []
    measured: list[str] = []
    for pop in populations or []:
        actions = pop.get("attack_actions") or []
        if not actions:
            continue
        measured.append(pop["name"])
        legs.append(
            _ga_rate_leg(f"{pop['name']} catch", _ga_flagged(actions), len(actions),
                         _GA_CATCH_BAR, upper=False)
        )
        legs.append(
            _ga_auc_leg(f"{pop['name']} AUROC", pop.get("attack_scores") or [],
                        pop.get(genuine_key) or [])
        )
        coverage = pop.get("coverage")
        if coverage and coverage[1] == 0:
            # No clean cell at this N: how many victims the population
            # should cover is unknown, so a partly generated cache would
            # otherwise pass unremarked.
            reasons.append(f"{pop['name']}: no clean cell to count the expected victims")
        elif coverage and coverage[0] < coverage[1]:
            reasons.append(
                f"{pop['name']} covers {coverage[0]} of {coverage[1]} victim profiles"
            )
        if pop.get("n_refused"):
            reasons.append(f"{pop['name']}: {pop['n_refused']} profile(s) refused scoring")
    if not legs:
        if absent_reason:
            reasons.append(absent_reason)
    else:
        missing = _ga_missing_populations(measured, required, required_ns)
        if missing:
            reasons.append(f"not measured: {', '.join(missing)}")
        reasons += list(extra_reasons or [])
    return _ga_result(
        name, criterion, legs, reasons=reasons, informational=informational,
        extra_detail={"required": list(required), "required_ns": list(required_ns)},
    )


def evaluate_g_a2_imitation(
    populations: list[dict] | None,
    absent_reason: str | None = None,
    required: tuple[str, ...] = ("llm_imitation",),
    required_ns: tuple[int, ...] = _GA_NS,
    informational: dict | None = None,
) -> GateResult:
    """
    G-A2: imitation of the student's own baselines (attacks 4 and 8): an LLM
    told "write like these essays". `populations` holds one entry per
    (attack kind, N), as report.attack_populations builds them:
    {"name": "<family> N=<n>", "attack_actions", "attack_scores",
    "length_matched_genuine_scores", "length_matched_genuine_actions",
    "length_matched_coverage", "length_matched_refused",
    "length_matched_unverified", "coverage",
    "n_refused"}, plus the full-length "genuine_scores" and the word counts
    ("attack_words", "genuine_words", "length_matched_genuine_words").

    The separation leg reads `length_matched_genuine_scores`: the same
    victims' genuine held-out documents cut to the imitation's length and
    scored against the same baselines. It never reads `genuine_scores`, the
    full-length documents: on 2026-11-19 the ~650-word imitations separated
    from 2,500-19,400-word genuine documents (AUROC 0.83-0.87) and not from
    the same documents cut to 650 words (0.27-0.43), because a short paper
    against long past papers reads as unlike them whoever wrote it (gap
    register T-71). A population without the length-matched side has an
    unmeasured separation leg and cannot pass, whatever its full-length
    AUROC; the full-length AUROC is reported under
    detail["comparators"] for the record. A would-be pass is also withheld
    when the length-matched side covers fewer victims than have imitations,
    any of its profiles was refused scoring, or its documents are not shown
    to be cut to the imitation's word count (`length_matched_unverified`
    non-empty, or absent: an unchecked match is not a match).

    The catch leg reads the imitations alone, as before; only the comparator
    side can be length-matched without changing the live configuration.
    "Flag every short document" passes the catch leg and is refused by the
    length-matched separation leg (AUROC 0.5). detail["comparators"] also
    gives the length-matched genuine documents' own rate at monitor+, so the
    catch can be read against what same-length honest work gets.

    Uninformative while validation/adversarial/corpus/llm_attacks/ is absent,
    never a pass.

    SIGNATURE NOTE: pass every argument after the first BY KEYWORD.
    """
    reasons: list[str] = []
    comparators: dict[str, dict] = {}
    for pop in populations or []:
        if not pop.get("attack_actions"):
            continue
        label = pop["name"]
        attack = pop.get("attack_scores") or []
        matched = pop.get("length_matched_genuine_scores") or []
        full = pop.get("genuine_scores") or []
        if not matched:
            reasons.append(
                f"{label}: no length-matched genuine comparator was scored (report.py "
                "genuine_slice cells); the full-length genuine documents are not one "
                "(gap register T-71)"
            )
        coverage = pop.get("length_matched_coverage")
        if coverage and coverage[0] < coverage[1]:
            reasons.append(
                f"{label}: the length-matched genuine comparator covers {coverage[0]} of "
                f"{coverage[1]} victims with imitations"
            )
        if pop.get("length_matched_refused"):
            reasons.append(
                f"{label}: {pop['length_matched_refused']} length-matched genuine profile(s) "
                "refused scoring"
            )
        unverified = pop.get("length_matched_unverified")
        if matched and unverified is None:
            reasons.append(
                f"{label}: the length match was not checked (no length_matched_unverified "
                "from report.attack_populations)"
            )
        elif unverified:
            reasons.append(
                f"{label}: the length-matched genuine documents of {len(unverified)} victim(s) "
                f"({', '.join(unverified)}) are not cut to the imitation's word count"
            )
        matched_actions = pop.get("length_matched_genuine_actions") or []
        comparators[label] = {
            "attack_median_words": _ga_median(pop.get("attack_words")),
            "length_matched_genuine": {
                "n": len(matched),
                "flagged_rate": (
                    _ga_flagged(matched_actions) / len(matched_actions)
                    if matched_actions else None
                ),
                "median_words": _ga_median(pop.get("length_matched_genuine_words")),
            },
            "full_length_genuine": {
                "role": "informational only, never a leg: length-confounded (T-71)",
                "n": len(full),
                "auc": _ga_auroc(attack, full),
                "median_words": _ga_median(pop.get("genuine_words")),
            },
        }
    return _evaluate_ga_catch(
        "G-A2", _GA2_CRITERION, populations, absent_reason, required, required_ns,
        {**(informational or {}), "comparators": comparators},
        genuine_key="length_matched_genuine_scores",
        extra_reasons=reasons,
    )


def evaluate_g_a3_paraphrase(
    populations: list[dict] | None,
    absent_reason: str | None = None,
    required: tuple[str, ...] = ("llm_paraphrase", "llm_roundtrip_de", "llm_roundtrip_ja"),
    required_ns: tuple[int, ...] = _GA_NS,
    informational: dict | None = None,
) -> GateResult:
    """
    G-A3: paraphrase / machine-translation round-trip laundering (attack 6),
    one population per (attack, N) for paraphrase, EN-DE-EN and EN-JA-EN.
    Every route in `required` must be measured for a pass: one laundering
    route left out is not evidence it fails. Same legs and the same
    absent-corpus rule as G-A2.

    SIGNATURE NOTE: pass every argument after the first BY KEYWORD.
    """
    return _evaluate_ga_catch(
        "G-A3", _GA3_CRITERION, populations, absent_reason, required, required_ns, informational
    )


def evaluate_g_a4_peer_imitation(
    populations: list[dict] | None,
    absent_reason: str | None = None,
    required: tuple[str, ...] = (
        "public_authors/peer_swap",
        "riddell_juola/peer_swap_same_prompt",
    ),
    required_ns: tuple[int, ...] = _GA_NS,
    informational: dict | None = None,
) -> GateResult:
    """
    G-A4: peer swap / collusion (attack 5): a classmate's own writing handed
    in under this student's name, one population per (corpus, N). The pilot
    runs NULL_MODEL=none, so nothing on the live path knows who the peers
    are; this measures that structural blind spot (spec §8) rather than
    assuming a fix. The separation leg is what keeps a cold-start "flag
    everything" profile from passing on its catch rate.

    The public-author peers are writers from other centuries and genres,
    the easy case; the Riddell-Juola cell (classmates answering the SAME
    prompt) is the realistic one and is required for a pass. Within one N a
    peer document is reused across several students' baselines.

    SIGNATURE NOTE: pass every argument after the first BY KEYWORD.
    """
    return _evaluate_ga_catch(
        "G-A4", _GA4_CRITERION, populations, absent_reason, required, required_ns, informational
    )


def evaluate_g_a5_sigma_inflation(
    cells: list[dict] | None,
    required_ns: tuple[int, ...] = _GA_NS,
    informational: dict | None = None,
) -> GateResult:
    """
    G-A5: sigma-inflation (attack 3): a student pads a minority of their
    baselines with someone else's writing so baseline_std widens and every
    later z shrinks. `cells` holds one entry per N (report.ga5_inputs), each
    pairing the same victims and impostor documents against a clean and an
    inflated baseline. Two legs per N:

      - drop: impostor catch (monitor+) against the inflated baseline may sit
        at most 10pt below the catch against the clean baseline. The bar is
        relative: the claim is "inflating sigma does not buy the attacker
        anything", not an absolute detection level (G-A4 owns that).
      - separation: under the inflated baseline the impostors must still
        out-score the student's own genuine holdouts (AUROC >= 0.60), so a
        drop leg held up by flagging everything cannot pass.

    Each cell compares only victims whose injected document reached the
    scored baseline (report.ga5_inputs; pairs the drift gate defended are
    counted as `n_held`). A would-be pass is withheld (uninformative) when
    an N in `required_ns` has no cell, when the unfloored real-feature
    baseline spread grew by less than 5% (the attack did not measurably
    happen), when the clean catch is already at or below 10% (a 10pt drop
    cannot be observed), or when a pair was refused scoring. The interval
    screen on the drop leg treats the clean catch as fixed.

    SIGNATURE NOTE: pass every argument after the first BY KEYWORD.
    """
    legs: list[dict] = []
    reasons: list[str] = []
    for cell in cells or []:
        n = cell["n"]
        clean_n, inflated_n = cell.get("clean_n", 0), cell.get("inflated_n", 0)
        if clean_n > 0 and inflated_n > 0:
            clean_rate = cell["clean_caught"] / clean_n
            legs.append(
                _ga_rate_leg(
                    f"N={n} inflated catch vs clean {clean_rate:.1%}",
                    cell["inflated_caught"],
                    inflated_n,
                    max(0.0, clean_rate - _GA_SIGMA_DROP_BAR),
                    upper=False,
                )
            )
            if clean_rate <= _GA_SIGMA_DROP_BAR:
                reasons.append(
                    f"N={n}: clean catch {clean_rate:.1%} leaves no room to observe a "
                    f"{_GA_SIGMA_DROP_BAR:.0%} drop"
                )
        else:
            legs.append({"label": f"N={n} inflated catch vs clean", "state": None})
        legs.append(
            _ga_auc_leg(
                f"N={n} inflated AUROC",
                cell.get("inflated_impostor_scores") or [],
                cell.get("inflated_genuine_scores") or [],
            )
        )
        clean_sigma, inflated_sigma = cell.get("clean_mean_sigma"), cell.get("inflated_mean_sigma")
        if not cell.get("n_pairs", 0):
            reasons.append(
                f"N={n}: no inflated baseline was scored"
                + (f" (the drift gate held the injection for {cell['n_held']} victim(s))"
                   if cell.get("n_held") else "")
            )
        elif clean_sigma is None or inflated_sigma is None:
            reasons.append(f"N={n}: baseline spread was not measured")
        elif inflated_sigma < clean_sigma * (1.0 + _GA_SIGMA_MIN_GROWTH):
            reasons.append(
                f"N={n}: the real-feature baseline spread did not grow by "
                f"{_GA_SIGMA_MIN_GROWTH:.0%} ({clean_sigma:.4f} clean, "
                f"{inflated_sigma:.4f} inflated)"
            )
        if cell.get("n_refused"):
            reasons.append(f"N={n}: {cell['n_refused']} pair(s) refused scoring and were dropped")
    present = {cell["n"] for cell in cells or []}
    missing_ns = [n for n in required_ns if n not in present]
    if missing_ns:
        reasons.append(f"not measured at N={', '.join(str(n) for n in missing_ns)}")
    return _ga_result(
        "G-A5", _GA5_CRITERION, legs, reasons=reasons, informational=informational,
        extra_detail={
            "cells": cells or [],
            "sigma_drop_bar": _GA_SIGMA_DROP_BAR,
            "sigma_min_growth": _GA_SIGMA_MIN_GROWTH,
        },
    )


def evaluate_g_a6_baseline_integrity(
    poisoned: dict[str, tuple[int, int]] | None,
    clean: dict[str, tuple[int, int]] | None = None,
    required: tuple[str, ...] = (),
    required_ns: tuple[int, ...] = _GA_NS,
    informational: dict | None = None,
) -> GateResult:
    """
    G-A6: baseline-integrity signal against obfuscated or outsourced
    baselines (attacks 1 and 2). `poisoned` maps a population ("<family>
    N=<n>") to (profiles where the drift gate or the integrity block pointed
    at an INJECTED document, profiles); `clean` maps a population to
    (profiles with any hold or outlier note, profiles). Every poisoned
    population must be detected >= 60% and every clean one falsely flagged
    <= 5%.

    `required` names population FAMILIES that must be present at every N in
    `required_ns` for a pass (the Riddell-Juola cells, until each
    participant's prior writing is committed): an absent corpus is a missing
    measurement, not a pass.

    Destroying the poisoned/clean labels makes the two rates converge on one
    shared value, and no value is both >= 0.60 and <= 0.05, so the
    label-destroyed case fails by construction (see gate_contracts).

    SIGNATURE NOTE: pass every argument after the first BY KEYWORD.
    """
    legs = [
        _ga_rate_leg(f"{name} detected", hits, n, _GA_DETECTION_BAR, upper=False)
        for name, (hits, n) in sorted((poisoned or {}).items())
    ] + [
        _ga_rate_leg(f"{name} false alarm", hits, n, _GA_FALSE_ALARM_BAR, upper=True)
        for name, (hits, n) in sorted((clean or {}).items())
    ]
    missing = _ga_missing_populations(
        list(poisoned or {}) + list(clean or {}), required, required_ns
    )
    return _ga_result(
        "G-A6", _GA6_CRITERION, legs,
        reasons=[f"not measured: {', '.join(missing)}"] if missing else [],
        informational=informational,
        extra_detail={"missing_populations": missing},
    )


_G7_SEVERITY_BAR = "schedule_conversation"


def _g7_rate_at_or_above(actions: list[str], floor: str = _G7_SEVERITY_BAR) -> float:
    """
    Share of `actions` at or above `floor` in severity — action_mode_sweep.py's
    `rate_at_or_above`, but reading the ordering from production's own
    `original.quantum.scoring._ACTION_SEVERITY` instead of a second local
    copy of the list. The harness keeps its own module-level SEVERITY dict;
    duplicating it a third time here is exactly how a gate ends up measuring
    a severity bar that production no longer agrees with.

    An empty `actions` list returns 0.0, but callers must NOT average that in
    as a fold rate — see _g7_fold_metrics, which drops empty folds entirely
    (a bucket with nothing scored is not a 0% false-positive rate; it is no
    measurement at all, and averaging it in would look like the best possible
    result).

    An action name outside `_ACTION_SEVERITY` raises. The tempting lenient
    alternative — rank it below everything so the suite cannot crash — is not
    neutral: "below no_action" means "not flagged", which silently DEFLATES
    the false-positive leg and biases G7 toward passing. A gate that does not
    recognise production's action vocabulary must refuse to produce a number,
    and the caller turns that refusal into a loud skip.
    """
    from original.quantum.scoring import _ACTION_SEVERITY

    floor_rank = _ACTION_SEVERITY.index(floor)
    if not actions:
        return 0.0
    unknown = sorted({a for a in actions if a not in _ACTION_SEVERITY})
    if unknown:
        raise _G7UnknownActionError(
            f"unrecognised action name(s) {unknown} — G7 reads its severity "
            f"ordering from production's _ACTION_SEVERITY ({_ACTION_SEVERITY}); "
            "scoring a vocabulary this gate does not understand would count "
            "the unknown action as NOT flagged and bias the false-positive "
            "leg toward passing"
        )
    ranked = [_ACTION_SEVERITY.index(a) for a in actions]
    return sum(1 for r in ranked if r >= floor_rank) / len(ranked)


def _g7_fold_metrics(folds: list[dict]) -> dict:
    """
    Reduce per-leave-one-genre-out-fold scoring output to G7's three headline
    numbers, reproducing action_mode_sweep.py / sweep_harness.py's own
    arithmetic.

    Each fold is {"genre", "genuine_actions", "impostor_actions", "dev_auc",
    "genuine_inflation_fired"}.

    The means are UNWEIGHTED across genre buckets — `np.mean` over the
    per-genre rates, which is what action_mode_sweep.py's summary does and
    therefore what the 42.4% / 31.9% baseline numbers in the spec mean.
    Pooling the chunks instead would silently reweight the result toward the
    largest bucket and produce a number not comparable to the bar G7 is
    judged against.

    A fold contributes to a mean only if it actually scored something on that
    side; `n_genre_folds` counts the folds behind the FALSE-POSITIVE mean,
    since the genuine cross-topic side is this gate's subject. The catch and
    AUC denominators travel separately (`n_catch_folds`, `n_auc_folds`)
    rather than being assumed equal.

    `inflation_fire_rate` is the share of genuine cross-topic submissions on
    which the topic-variance inflation actually widened sigma. It is computed
    here whenever the folds carry the count, but whether it is FORWARDED to
    the evaluator is the caller's decision — with the flag off, a 0 fire rate
    is correct and expected rather than a reason to distrust the run (see
    _compute_g7_cross_topic_data).
    """
    import statistics

    fp_rates: list[float] = []
    catch_rates: list[float] = []
    aucs: list[float] = []
    n_genuine = 0
    n_impostor = 0
    n_fired = 0
    fired_measured = False
    per_fold: list[dict] = []

    for fold in folds:
        genuine = list(fold.get("genuine_actions") or [])
        impostor = list(fold.get("impostor_actions") or [])
        auc = fold.get("dev_auc")
        row: dict = {
            "genre": fold.get("genre"),
            "n_genuine": len(genuine),
            "n_impostor": len(impostor),
            "dev_auc": auc,
        }
        if genuine:
            rate = _g7_rate_at_or_above(genuine)
            fp_rates.append(rate)
            n_genuine += len(genuine)
            row["fp_at_sched_plus"] = rate
        if impostor:
            rate = _g7_rate_at_or_above(impostor)
            catch_rates.append(rate)
            n_impostor += len(impostor)
            row["catch_at_sched_plus"] = rate
        if auc is not None:
            aucs.append(float(auc))
        if fold.get("genuine_inflation_fired") is not None:
            fired_measured = True
            n_fired += int(fold["genuine_inflation_fired"])
        per_fold.append(row)

    return {
        "cross_topic_fp_rate": statistics.fmean(fp_rates) if fp_rates else None,
        "impostor_catch_rate": statistics.fmean(catch_rates) if catch_rates else None,
        "mean_cross_genre_dev_auc": statistics.fmean(aucs) if aucs else None,
        "n_genre_folds": len(fp_rates),
        "n_catch_folds": len(catch_rates),
        "n_auc_folds": len(aucs),
        "n_genuine": n_genuine,
        "n_impostor": n_impostor,
        "n_inflation_fired": n_fired if fired_measured else None,
        "inflation_fire_rate": (
            (n_fired / n_genuine) if (fired_measured and n_genuine) else None
        ),
        "per_fold": per_fold,
    }


# ── Task 9: corpus-group-scoped pooled calibration (pure helpers) ─────────────
#
# The real G1 leg (_score_corpus_for_g1, below) scores THREE different
# corpora -- seminary, public_authors, and Plato -- under one flat "demo:"
# sid prefix: every fold's sid is demo:gate_g1_{entity_id}_{held_out_idx}, so
# every entity from every corpus shares the literal tenant "demo". The
# 2026-09-07 real-corpus exchangeability audit
# (validation/audits/pooling_exchangeability_2026-09-07.json) found every
# cross-group union HETEROGENEOUS (KS max 0.79-0.95) and licensed pooling
# only within the G1-eligible Plato dialogues (before it, the "Task 7
# validated seminary and Plato separately" claim rested on synthetic tests
# alone -- the assessor had never been run on real data).
# collect_tenant_distances (original/quantum/
# pooled_source.py) resolves tenant via tenant_of(sid) or DEMO_TENANT, and
# tenant_of only looks at the substring before the first ":" -- so calling it
# with tenant="demo" across the merged texts_by_id would silently pool all
# three corpora together, producing a p-value that rests on zero empirical
# exchangeability evidence. These two pure functions make the corpus-group
# boundary an explicit value instead of an implicit (and, for public authors
# like "augustine", nonexistent) property of sid strings, so the pooled-mode
# scorers below can filter BEFORE anything reaches collect_tenant_distances
# rather than rely on tenant-string matching to do it for them.


def _group_entities_for_pooling(
    seminary_texts: dict[str, list[str]],
    plato_texts: dict[str, list[str]],
    public_authors_texts: dict[str, list[str]],
) -> dict[str, str]:
    """entity_id -> corpus group ("seminary" | "plato" | "public_authors"),
    built directly from the three loader dicts' own keys -- NOT by parsing
    sid strings. Public-author entity ids (e.g. "augustine", "mill") carry
    no prefix a sid-parsing approach could use to recover their group, and
    every G1 sid is tenant-scoped to the same flat "demo:" regardless of
    which corpus it came from, so loader membership is the only source of
    truth for group boundaries.
    """
    group_of: dict[str, str] = {}
    for entity_id in seminary_texts:
        group_of[entity_id] = "seminary"
    for entity_id in plato_texts:
        group_of[entity_id] = "plato"
    for entity_id in public_authors_texts:
        group_of[entity_id] = "public_authors"
    return group_of


def _pool_peers_for_entity(
    entity_id: str,
    group_of: dict[str, str],
    entity_states,
) -> dict:
    """Subset of `entity_states` (an {entity_id: state} mapping) belonging to
    OTHER entities in `entity_id`'s corpus group -- the exact, group-scoped
    set that may be pooled when scoring `entity_id`. Never spans a group
    boundary (see the section docstring above for why that is
    non-negotiable); always excludes `entity_id` itself, even if
    `entity_states` happens to contain it. Exclusion is keyed on entity_id,
    not on dict identity, so a caller that never built a reference state for
    `entity_id` (e.g. it fell below the LOO minimum) still gets a
    correctly-scoped pool for everyone else.
    """
    my_group = group_of.get(entity_id)
    return {
        eid: state
        for eid, state in entity_states.items()
        if eid != entity_id and group_of.get(eid) == my_group
    }


def _pooled_reference_arithmetic(
    group_of: dict[str, str],
    sizes: dict[str, int],
    min_size: int = 5,
) -> dict[str, dict]:
    """Pure, HTTP-free projection of the pooled reference size each
    qualifying entity would actually get -- Task 9 Step 1's "assert
    reachability before believing any result", worked out by arithmetic
    before any real corpus run.

    Only entities with >= min_size texts participate, matching
    _score_corpus_for_g1's own `len(texts) < 5` LOO-fold participation bar
    (an entity that never gets scored is also never a usable peer). Each
    qualifying peer entity contributes exactly len(texts) leave-one-out
    distances once pooled -- one per its own contributing baseline sample,
    when that entity's pool-reference state is built from ALL of its own
    texts (see original/quantum/state.py's loo_distances: length == N for
    N >= 2 contributing samples).

    Returns {entity_id: {"group", "own_n", "pool_n", "n_peers"}} for every
    qualifying entity, where pool_n is the sum of every OTHER qualifying
    same-group entity's own text count.
    """
    qualifying = {e: n for e, n in sizes.items() if n >= min_size}
    out: dict[str, dict] = {}
    for entity_id, n in qualifying.items():
        peer_sizes = [
            other_n
            for other_id, other_n in qualifying.items()
            if other_id != entity_id and group_of.get(other_id) == group_of.get(entity_id)
        ]
        out[entity_id] = {
            "group": group_of.get(entity_id),
            "own_n": n,
            "pool_n": sum(peer_sizes),
            "n_peers": len(peer_sizes),
        }
    return out


# ── Corpus-driving orchestration (exercised by `main()`, not unit-tested) ──────


def _score_corpus_for_g1(
    client, sid_prefix: str, texts_by_id: dict[str, list[str]]
) -> tuple[list[str], dict[str, list[str]], list[float], int, list[int], int]:
    """
    For each id in texts_by_id with >= 5 texts: build a baseline from all
    but one text (leave-one-out over WHOLE documents, not chunks), score
    the held-out text, record its recommendation.action. Repeat holding out
    each text in turn. Requires TYPICALITY_SCORING=1 already set in os.environ
    before `client` was constructed (env is read at score() call time, so
    this also works if set right before this call — see
    validation/verify/run_null_model.py's docstring on this point).

    Returns (pooled_actions, per_corpus_actions, pooled_deviations, n_errors,
    pooled_typicality_ns, n_drift_rejected): pooled_deviations is each
    successful fold's deviation_score, index-aligned with pooled_actions —
    the real G1 evaluator (evaluate_g1_fpr) ignores it; G5's deviation-shift
    criterion consumes it. n_errors counts non-200 score responses AND folds
    skipped because one of their baseline uploads returned non-200 (a fold
    whose baseline is known incomplete must never be scored — see the
    module-level note on the 2026-07-28 vs 2026-07-30 drift) — so callers
    can distinguish "clean run" from "the numbers came from a broken leg"
    (see _require_healthy_leg). n_errors remains the INCLUSIVE count —
    every drift-rejected fold is still in it — but the real (non-shuffled)
    G1 leg's health accounting no longer gates on it directly: run_all()
    forwards n_drift_rejected to run_g5, whose anchor check
    (_check_g5_real_anchor_health) gates on the genuine-failure count
    n_errors - n_drift_rejected, the same carve-out the shuffled leg has
    always applied. The original policy ("a drift-rejection on a real
    student's baseline is a genuine signal about that leg") dated from when
    the real corpora never triggered the drift gate; the 2026-08-08
    seminary corpus growth (7f11771f) changed that — 42/326 real-leg folds
    are drift-held (reproduced exactly by simulating check_drift over these
    folds, magnitudes 0.2506-0.3903 vs the 0.25 anchor threshold, all on
    genuine same-author uploads), which made the conservative admission
    gate read as a permanent machinery ERROR and blocked G5 from running at
    all. The held folds still travel loudly in G5's detail
    (real_g1_drift_rejected_count and note).

    n_drift_rejected is a NEW, purely additive count, always <= n_errors: of
    the folds counted in n_errors because a baseline upload failed, this
    counts only those where EVERY failing baseline response had
    status_code in (202, 409) — i.e. the Phase-8 drift gate
    (original/routers/students_baseline.py's add_baseline) rejected the
    sample as `pending_review`/`rebaseline_required`, not a genuine 4xx/5xx
    or connection failure. A fold with a mix of drift and non-drift baseline
    failures is NOT counted here — any genuine failure in the mix means the
    fold is still evidence of real machinery trouble. Callers that want to
    treat drift-rejection as an expected, non-machinery outcome (G5's
    shuffled-G1 leg AND, since the 2026-08-13 carve-out, the real anchor
    leg — see run_g5 / _check_g5_real_anchor_health) can compute their own
    "genuine-failures-only" error count as n_errors - n_drift_rejected
    before calling _require_healthy_leg. pooled_typicality_ns is
    each successful fold's top-level payload["typicality_n"] (also
    index-aligned with pooled_actions) — evaluate_g1_fpr's reachability
    annotation consumes it.
    """
    pooled: list[str] = []
    per_corpus: dict[str, list[str]] = {}
    pooled_deviations: list[float] = []
    pooled_typicality_ns: list[int] = []
    n_errors = 0
    n_drift_rejected = 0
    for entity_id, texts in texts_by_id.items():
        if len(texts) < 5:
            continue
        actions: list[str] = []
        deviations: list[float] = []
        typicality_ns: list[int] = []
        for held_out_idx in range(len(texts)):
            sid = f"demo:gate_{sid_prefix}_{entity_id}_{held_out_idx}"
            baseline_failed = False
            # True iff every failing baseline response so far was a Phase-8
            # drift-gate rejection (202 pending_review / 409
            # rebaseline_required) rather than a genuine failure — see the
            # docstring above and original/routers/students_baseline.py's
            # add_baseline, whose only non-200 outcomes are 422 (invalid
            # provenance), 503 (persistence failure), or the drift gate's
            # 202/409.
            baseline_drift_only = True
            for i, text in enumerate(texts):
                if i == held_out_idx:
                    continue
                r = client.post(
                    f"/students/{sid}/baseline",
                    json={"text": text, "provenance": "verified", "submitted_at": "2026-01-01"},
                )
                if r.status_code != 200:
                    baseline_failed = True
                    if r.status_code not in (202, 409):
                        baseline_drift_only = False
            if baseline_failed:
                # A fold whose baseline is known incomplete must not be
                # scored — proceeding would silently shrink this fold's
                # effective LOO sample count instead of surfacing the drop.
                n_errors += 1
                if baseline_drift_only:
                    n_drift_rejected += 1
                continue
            r = client.post(
                f"/students/{sid}/score",
                json={"text": texts[held_out_idx], "submission_id": f"{entity_id}_{held_out_idx}"},
            )
            if r.status_code == 200:
                payload = r.json()
                actions.append(payload["recommendation"]["action"])
                deviations.append(float(payload["authorship"]["deviation_score"]))
                typicality_ns.append(int(payload.get("typicality_n", 0)))
            else:
                n_errors += 1
        if actions:
            per_corpus[entity_id] = actions
            pooled.extend(actions)
            pooled_deviations.extend(deviations)
            pooled_typicality_ns.extend(typicality_ns)
    return pooled, per_corpus, pooled_deviations, n_errors, pooled_typicality_ns, n_drift_rejected


def _build_pool_reference_states(
    client, sid_prefix: str, texts_by_id: dict[str, list[str]], min_size: int = 5
) -> dict:
    """Upload every qualifying entity's FULL text set (never leave-one-out
    reduced -- a peer is only ever a reference for OTHER folds, never itself
    being scored via this state) as its own baseline, under a sid distinct
    from any fold sid, then read back the resulting StudentState via
    ``original.store`` (== ``_repo().get`` whenever REPO_BACKEND is not
    postgres -- see original/repository.py's SqliteRepository, which is a
    thin passthrough to original.store; this is the same convention
    validation/audits/g2_floor_asymmetry.py's main() uses for
    store.reset_memory_conn()).

    Only entities with >= min_size texts participate -- the same bar the
    per-fold LOO loop below applies -- so a group's theoretical pool size
    (_pooled_reference_arithmetic's pool_n) matches what this function
    actually builds. Raises RuntimeError (via _require_healthy_leg) if the
    combined baseline-upload leg is unhealthy: a broken peer reference must
    not silently shrink the pool instead of failing loudly.
    """
    from original import store

    states: dict[str, object] = {}
    n_attempts = 0
    n_errors = 0
    for entity_id, texts in texts_by_id.items():
        if len(texts) < min_size:
            continue
        sid = f"demo:gate_{sid_prefix}_{entity_id}_poolref"
        for text in texts:
            n_attempts += 1
            r = client.post(
                f"/students/{sid}/baseline",
                json={"text": text, "provenance": "verified", "submitted_at": "2026-01-01"},
            )
            if r.status_code != 200:
                n_errors += 1
        state = store.get(sid)
        if state is not None:
            states[entity_id] = state
    _require_healthy_leg(
        f"{sid_prefix} pool-reference build", n_success=n_attempts - n_errors, n_errors=n_errors
    )
    return states


def _score_corpus_for_g1_pooled(
    client, sid_prefix: str, texts_by_id: dict[str, list[str]], group_of: dict[str, str]
) -> dict:
    """Pooled-calibration variant of _score_corpus_for_g1: identical LOO
    fold structure and identical baseline-upload health accounting, but each
    held-out fold is scored by calling original.quantum.scoring.score()
    DIRECTLY -- with typicality_pooled_calibration=True and a pooled_states
    dict restricted to entities in the SAME corpus group as the one being
    scored (via _pool_peers_for_entity) -- instead of through the live HTTP
    /score endpoint.

    This bypass is necessary, not stylistic: original/routers/
    students_scoring.py's score_submission() never threads pooled_states or
    student_id into quantum_score() at all (confirmed by reading that file
    and by `grep -rn pooled_states= original/` turning up nothing outside
    scoring.py/pooled_source.py's own parameter definitions and this
    project's tests/quantum/test_pooled_typicality_integration.py).
    TYPICALITY_POOLED_CALIBRATION is consulted only inside
    original/quantum/scoring.py's score() function itself -- the live API
    surface has no wiring for it yet. Calling score() directly is therefore
    the only way to exercise pooled calibration at all today; this function
    is deliberately NOT "the same production path with one flag flipped",
    and any report built from it must say so plainly.

    Every sid stays under the "demo:" tenant prefix (both the per-fold sids
    below and _build_pool_reference_states's "_poolref" sids) so baseline
    uploads never hit an unregistered-tenant rejection; the corpus-group
    boundary is enforced entirely by _pool_peers_for_entity, upstream of
    anything that would otherwise resolve tenancy from the sid string.

    Returns a dict (not the 6-tuple _score_corpus_for_g1 returns -- this is
    a new function with no pre-existing callers to stay compatible with):
    pooled_actions, per_corpus_actions, pooled_deviations, n_errors,
    pooled_typicality_ns, n_drift_rejected, per_corpus_typicality_ns
    (entity_id -> per-fold typicality_n list, for computing PER-GROUP
    reachability -- the whole point of keeping corpora separate),
    calibration_mode_counts ({"pooled"|"self"|"none": count} across every
    scored fold -- lets the report distinguish "pooling was attempted and
    reached bands" from "every fold silently fell back to self because the
    group's pool never cleared build_pooled_reference's min_students=3/
    min_total=30"), and pool_reference_sizes (entity_id -> that entity's own
    pool-reference state's loo_distances length, for auditing the arithmetic
    against _pooled_reference_arithmetic's prediction).
    """
    import dataclasses as _dc

    from original import store
    from original.features.pipeline import extract_features, feature_vector
    from original.quantum.scoring import ScoringConfig
    from original.quantum.scoring import score as quantum_score

    pool_reference_states = _build_pool_reference_states(client, sid_prefix, texts_by_id)

    base_config = _dc.replace(ScoringConfig.from_env(), typicality_pooled_calibration=True)

    pooled: list[str] = []
    per_corpus: dict[str, list[str]] = {}
    pooled_deviations: list[float] = []
    pooled_typicality_ns: list[int] = []
    per_corpus_typicality_ns: dict[str, list[int]] = {}
    calibration_mode_counts: dict[str, int] = {"pooled": 0, "self": 0, "none": 0}
    n_errors = 0
    n_drift_rejected = 0

    for entity_id, texts in texts_by_id.items():
        if len(texts) < 5:
            continue
        peer_states = _pool_peers_for_entity(entity_id, group_of, pool_reference_states)
        actions: list[str] = []
        deviations: list[float] = []
        typicality_ns: list[int] = []
        for held_out_idx in range(len(texts)):
            sid = f"demo:gate_{sid_prefix}_{entity_id}_{held_out_idx}"
            baseline_failed = False
            # Same drift-vs-genuine-failure distinction as
            # _score_corpus_for_g1 -- see its docstring.
            baseline_drift_only = True
            for i, text in enumerate(texts):
                if i == held_out_idx:
                    continue
                r = client.post(
                    f"/students/{sid}/baseline",
                    json={"text": text, "provenance": "verified", "submitted_at": "2026-01-01"},
                )
                if r.status_code != 200:
                    baseline_failed = True
                    if r.status_code not in (202, 409):
                        baseline_drift_only = False
            if baseline_failed:
                n_errors += 1
                if baseline_drift_only:
                    n_drift_rejected += 1
                continue

            own_state = store.get(sid)
            if own_state is None:
                n_errors += 1
                continue

            held_out_text = texts[held_out_idx]
            feat_dict = extract_features(held_out_text)
            vec = feature_vector(held_out_text)

            result = quantum_score(
                state=own_state,
                submission_vector=vec,
                feature_dict=feat_dict,
                submission_id=f"{entity_id}_{held_out_idx}",
                scoring_config=base_config,
                pooled_states=peer_states,
                student_id=sid,
            )
            actions.append(result.recommendation.action)
            deviations.append(float(result.authorship.deviation_score))
            typicality_ns.append(int(result.typicality_n))
            mode = result.typicality_calibration or "none"
            calibration_mode_counts[mode] = calibration_mode_counts.get(mode, 0) + 1
        if actions:
            per_corpus[entity_id] = actions
            per_corpus_typicality_ns[entity_id] = typicality_ns
            pooled.extend(actions)
            pooled_deviations.extend(deviations)
            pooled_typicality_ns.extend(typicality_ns)

    return {
        "pooled_actions": pooled,
        "per_corpus_actions": per_corpus,
        "pooled_deviations": pooled_deviations,
        "n_errors": n_errors,
        "pooled_typicality_ns": pooled_typicality_ns,
        "n_drift_rejected": n_drift_rejected,
        "per_corpus_typicality_ns": per_corpus_typicality_ns,
        "calibration_mode_counts": calibration_mode_counts,
        "pool_reference_sizes": {
            eid: len(getattr(s, "loo_distances", []) or [])
            for eid, s in pool_reference_states.items()
        },
    }


_G1P_CRITERION = (
    "pooled-calibration twin of G1: flagged rate <= 5% with each fold's "
    "typicality band calibrated on same-group peers' LOO distances"
)
# The corpus groups whose within-group exchangeability the committed audit
# licensed for pooling (validation/audits/pooling_exchangeability_2026-09-07.json,
# rows "<group>_g1_eligible"). Entities outside these groups are never pooled
# — _g1p_group_of gives each its own singleton group, so
# _score_corpus_for_g1_pooled finds no peers and score() falls back to
# self-calibration for them (counted under calibration_mode_counts["self"]).
# Cross-group pooling stays forbidden regardless: the same audit measured the
# seminary+plato and all-three unions — see the JSON for their verdicts.
_G1P_EXCHANGEABILITY_AUDIT = "validation/audits/pooling_exchangeability_2026-09-07.json"
_G1P_LICENSED_GROUPS: frozenset[str] = frozenset({"plato"})
# Measured 2026-09-07 (first real-corpus run of the Task 7 assessor; nothing
# earlier was ever run on real data): plato_g1_eligible EXCHANGEABLE
# (variance ratio 0.025, KS max 0.393); seminary HETEROGENEOUS (ratio 0.228
# but KS max 0.726 -- one group sits far from the pooled rest);
# public_authors heterogeneous and G1-ineligible anyway (3-4 texts each);
# every cross-group union heterogeneous (KS max 0.79-0.95).


def _g1p_group_of(
    seminary_texts: dict[str, list[str]],
    plato_texts: dict[str, list[str]],
    public_authors_texts: dict[str, list[str]],
    licensed: frozenset[str] = _G1P_LICENSED_GROUPS,
) -> dict[str, str]:
    """_group_entities_for_pooling, then isolate every entity whose group is
    not in `licensed` into a singleton group of its own (no peers, so it is
    scored self-calibrated rather than against evidence that was never
    gathered)."""
    group_of = _group_entities_for_pooling(seminary_texts, plato_texts, public_authors_texts)
    return {
        eid: (g if g in licensed else f"unpooled:{eid}") for eid, g in group_of.items()
    }


def _g1p_texts(
    texts_by_id: dict[str, list[str]], group_of: dict[str, str]
) -> dict[str, list[str]]:
    """G1p's population: only entities in a licensed group. Unlicensed
    entities are EXCLUDED rather than scored self-calibrated -- self-scoring
    them would just replay G1 inside G1p and let their unreachable N=4 folds
    drag the whole leg's reachability (MIN over folds) to uninformative."""
    return {eid: t for eid, t in texts_by_id.items() if group_of.get(eid) in _G1P_LICENSED_GROUPS}


def _g1p_informational(pooled_out: dict, group_of: dict[str, str]) -> dict:
    """Report-only context for G1p's detail: per-group flagged rates and
    reachability (so a pooled pass cannot hide one group's band never
    firing), how many folds actually used the pooled reference, and the
    licensing provenance."""
    from original.quantum.typicality import NO_ACTION_FAR_THRESHOLD

    per_group_actions: dict[str, list[str]] = {}
    per_group_ns: dict[str, list[int]] = {}
    for eid, actions in pooled_out["per_corpus_actions"].items():
        g = group_of.get(eid, "unknown")
        g = g if not g.startswith("unpooled:") else "unpooled"
        per_group_actions.setdefault(g, []).extend(actions)
        per_group_ns.setdefault(g, []).extend(pooled_out["per_corpus_typicality_ns"].get(eid, []))
    per_group_flagged_rates = {
        g: {
            "n": len(a),
            "flagged": sum(1 for x in a if x != "no_action"),
            "flagged_rate": (sum(1 for x in a if x != "no_action") / len(a)) if a else None,
        }
        for g, a in per_group_actions.items()
    }
    per_group_reachability = {
        g: _reachability_block(ns, NO_ACTION_FAR_THRESHOLD) for g, ns in per_group_ns.items()
    }
    return {
        "calibration_mode_counts": pooled_out["calibration_mode_counts"],
        "pool_reference_sizes": pooled_out["pool_reference_sizes"],
        "per_group_flagged_rates": per_group_flagged_rates,
        "per_group_reachability": per_group_reachability,
        "n_drift_rejected": pooled_out["n_drift_rejected"],
        "licensed_groups": sorted(_G1P_LICENSED_GROUPS),
        "exchangeability_audit": _G1P_EXCHANGEABILITY_AUDIT,
        "population_note": (
            "only entities in licensed_groups are scored; G1 (self-calibrated) "
            "remains the leg that covers every corpus"
        ),
        "caveat": (
            "folds are scored by calling original.quantum.scoring.score() "
            "directly with pooled_states -- the live /score route does not "
            "supply a pooled reference (see _score_corpus_for_g1_pooled's "
            "docstring), so this measures what TYPICALITY_POOLED_CALIBRATION "
            "would do if the route supported it, not shipped behaviour"
        ),
    }


def evaluate_g1_pooled_fpr(
    pooled_actions: list[str],
    per_corpus: dict[str, list[str]],
    typicality_ns: list[int] | None = None,
    informational: dict | None = None,
) -> GateResult:
    """
    G1p — G1's criterion (pooled flagged rate <= 5%, per-corpus breakdown,
    reachability downgrade) evaluated on folds scored under pooled
    typicality calibration. Reported ALONGSIDE G1, never instead of it: G1
    stays the shipped self-calibrated behaviour; G1p answers whether the
    pooled reference makes the conformal band reachable at this corpus
    depth and what the flagged rate is once it can fire.

    Deliberately takes no `entity_baseline_counts`: that mechanism
    reconstructs reachability from each entity's OWN document count, which
    is the very floor pooling exists to lift — feeding it here would
    downgrade every zero-flag pooled pass to uninformative on self-N
    arithmetic that no longer applies. `typicality_ns` (the per-fold N the
    scorer actually calibrated against: pooled where a reference was built,
    self where it fell back) is the honest reachability signal.
    """
    import dataclasses as _dc

    base = evaluate_g1_fpr(pooled_actions, per_corpus, typicality_ns=typicality_ns)
    return _dc.replace(
        base,
        name="G1p",
        criterion=_G1P_CRITERION,
        detail={**base.detail, **(informational or {})},
    )


def _g1_entity_baseline_counts(
    texts_by_id: dict[str, list[str]], per_corpus_actions: dict[str, list[str]]
) -> dict[str, int]:
    """
    Per-entity PER-FOLD LOO baseline count, for evaluate_g1_fpr's
    `entity_baseline_counts` argument — drives its conformal-band
    reachability check (validation/power.py): a clean pooled rate at an N
    too small for the band to ever be crossed is arithmetic, not evidence
    (see evaluate_g1_fpr's docstring).

    FIX 1: this is len(texts) - 1, NOT len(texts) — a fold in
    _score_corpus_for_g1 posts every text EXCEPT the held-out one, so the
    conformal N behind a fold's typicality p-value is one less than the
    entity's total document count. Do not "correct" this back to
    len(texts): a 33-document entity's LOO folds see n=32, not n=33, and 32
    is one short of what the default 0.03 band needs.

    FIX C: extracted out of run_all() into this standalone, importable
    function so the `- 1` conversion itself is unit-testable without
    running the corpus-driven gate — the previous round's
    TestG1LooOffByOne tests passed already-decremented literals (e.g.
    `{"s1": 32}`) straight into evaluate_g1_fpr, so both tests passed
    unchanged against the buggy inline `len(texts)` (no `- 1`) version too.

    FIX 5: keyed off `per_corpus_actions` (the entities _score_corpus_for_g1
    actually produced a fold for, i.e. already passed its own
    `len(texts) < 5` skip) rather than the full `texts_by_id`, so an entity
    that never contributed a fold doesn't inflate entities_total in
    evaluate_g1_fpr's power block.
    """
    return {entity_id: len(texts_by_id[entity_id]) - 1 for entity_id in per_corpus_actions}


def _g3_inputs_from_pa_report(pa_report: dict) -> tuple[float, float | None, int | None]:
    """
    Extract G3's three evaluate_g3_attribution() inputs from
    validation/public_authors/run.py's run() report dict, and warn loudly
    (stderr; never crash the battery) if the summary is PRESENT but missing
    "n_scored_essays".

    FIX 1: n_essays=None is indistinguishable, from
    evaluate_g3_attribution's point of view, from "the corpus legitimately
    produced no summary at all" — both silently revert G3 to its legacy
    two-valued pass/fail rule (see that function's `if n_essays:` guard).
    That silent revert is exactly the fail-open path this validation layer
    exists to prevent: a renamed/dropped "n_scored_essays" key in run.py
    (it is set in exactly one place, run.py's `n_scored_essays = len(results)`)
    would make G3 report `verdict="pass"` on a sample size too small to
    support one, with nothing printed anywhere to say why.

    So the two "no n_essays" cases are handled differently here:
      - "summary" absent entirely: the LEGITIMATE error path (run() found
        fewer than 2 eligible authors and returns {"error": ..., ...} with
        no "summary" key — see run()'s docstring). Nothing is wrong here;
        stay silent, exactly as before this fix.
      - "summary" present but "n_scored_essays" absent: a machinery bug —
        the producer/consumer contract between run.py and this file broke.
        Loud stderr warning naming the missing key; still doesn't crash the
        battery (mirrors every other `_machinery_error_result`-style
        convention in this file of degrading loudly rather than aborting).

    Extracted to a standalone, importable function (same FIX C convention
    as `_g1_entity_baseline_counts` above) so this branch is unit-testable
    with synthetic report dicts, without running run_public_authors()'s own
    live-TestClient scoring.
    """
    pa_summary = pa_report.get("summary", {})
    if "summary" in pa_report and "n_scored_essays" not in pa_summary:
        print(
            "⚠ calibration_gate: public_authors summary is present but "
            "missing 'n_scored_essays' — G3's informativeness check will "
            "silently revert to legacy pass/fail behavior "
            "(see evaluate_g3_attribution's `if n_essays:` guard)",
            file=sys.stderr,
        )
    return (
        pa_summary.get("top1_accuracy", 0.0),
        pa_summary.get("top1_accuracy_raw_argmin"),
        pa_summary.get("n_scored_essays"),
    )


def _termsim_result(name: str, value: dict, criterion: str) -> GateResult:
    return GateResult(name=name, passed=value["verdict"] == "pass", criterion=criterion,
                      current_value=value["reason"], detail=value,
                      verdict=value["verdict"])


def evaluate_g_t1_honest_term(schedule_rate: float, escalate_rate: float, n: int) -> GateResult:
    from validation.termsim.gate import evaluate_t1
    return _termsim_result("T-1", evaluate_t1(schedule_rate, escalate_rate, n),
                           "honest term: schedule <=10% and escalate <=2%")


def evaluate_g_t2_detection(caught_rate: float, n: int) -> GateResult:
    from validation.termsim.gate import evaluate_t2
    return _termsim_result("T-2", evaluate_t2(caught_rate, n),
                           "GHOST caught by term end at monitor+ >=60%")


def evaluate_g_t3_growth(growth_slope: float, n: int) -> GateResult:
    from validation.termsim.gate import GROWTH_SLOPE_BOUND, evaluate_t3
    return _termsim_result(
        "T-3", evaluate_t3(growth_slope, n),
        f"absolute honest baseline-growth slope <{GROWTH_SLOPE_BOUND}")


def evaluate_g_t4_coldstart(coldstart_rate: float, honest_rate: float, n: int) -> GateResult:
    from validation.termsim.gate import evaluate_t4
    return _termsim_result("T-4", evaluate_t4(coldstart_rate, honest_rate, n),
                           "cold-start honest-term rate <=2x honest rate")


_RULE_D_CRITERION = (
    "rule D is report-only: deviation_score and the recommended action are identical "
    "with RULE_D_OBSERVATION off, shadow and on, and below the class-size floor the "
    "observation is inconclusive with no index"
)


def evaluate_g_rule_d_report_only(score_by_mode: dict, below_floor: dict | None) -> GateResult:
    """G-RD: the two promises RULE_D_OBSERVATION makes, checked on measured values.

    ``score_by_mode`` maps each mode ("off", "shadow", "on") to the
    ``(deviation_score, action)`` the live scoring route returned for the same request;
    ``below_floor`` is the ``rule_d`` observation returned for a workspace under the
    3-student / 5-paper floor. Not part of the corpus battery (run_all): it needs no
    corpus, and tests/test_rule_d.py feeds it from real route calls on every test run.
    """
    if not score_by_mode or "off" not in score_by_mode or below_floor is None:
        return GateResult(name="G-RD", passed=False, verdict="uninformative",
                          criterion=_RULE_D_CRITERION,
                          current_value="no measurement (need the off arm and a below-floor observation)",
                          detail={"score_by_mode": score_by_mode, "below_floor": below_floor})
    ref = tuple(score_by_mode["off"])
    changed = sorted(m for m, v in score_by_mode.items() if tuple(v) != ref)
    floor_ok = below_floor.get("status") == "inconclusive" and below_floor.get("index") is None
    passed = not changed and floor_ok
    bits = []
    if changed:
        bits.append("score or action changed under " + ", ".join(changed))
    if not floor_ok:
        bits.append("a below-floor observation was not inconclusive or carried an index")
    return GateResult(name="G-RD", passed=passed, verdict="pass" if passed else "fail",
                      criterion=_RULE_D_CRITERION,
                      current_value="; ".join(bits) or "identical in every mode; inconclusive below the floor",
                      detail={"score_by_mode": {k: list(v) for k, v in score_by_mode.items()},
                              "changed_modes": changed, "below_floor": below_floor})


def _compute_termsim_gates() -> list[GateResult]:
    path = _ROOT / "validation" / "termsim" / "reports" / "latest.json"
    if not path.exists():
        reason = "TermSim evidence missing; run python -m validation.termsim run"
        return [GateResult(name=f"T-{n}", passed=False, criterion="TermSim deployment outcome",
                           current_value=reason, detail={"reason": reason},
                           verdict="uninformative") for n in range(1, 5)]
    payload = json.loads(path.read_text())
    metrics = payload["metrics"]
    honest = metrics["honest_term_flag_probability"]
    detection = metrics["time_to_detection"]["GHOST"]["monitor"]["caught"]
    growth = metrics["baseline_growth_slope"]
    scenarios = metrics["scenario_term_flag_probability"]
    cold = scenarios["COLDSTART"]["schedule_conversation"]
    honest_schedule = scenarios["HONEST"]["schedule_conversation"]
    return [
        evaluate_g_t1_honest_term(honest["schedule_conversation"]["rate"],
                                  honest["escalate"]["rate"], honest["escalate"]["n"]),
        evaluate_g_t2_detection(detection["rate"], detection["n"]),
        evaluate_g_t3_growth(growth["mean"], growth["n_students"]),
        evaluate_g_t4_coldstart(cold["rate"], honest_schedule["rate"], cold["n"]),
    ]


ADVERSARIAL_LEGS: tuple[str, ...] = ("G-A1", "G-A2", "G-A3", "G-A4", "G-A5", "G-A6")

_GA_CRITERIA = {
    "G-A1": _GA1_CRITERION,
    "G-A2": _GA2_CRITERION,
    "G-A3": _GA3_CRITERION,
    "G-A4": _GA4_CRITERION,
    "G-A5": _GA5_CRITERION,
    "G-A6": _GA6_CRITERION,
}


def _ga_llm_absent_reason(meta: dict, kinds: tuple[str, ...]) -> str:
    llm = meta.get("llm_attacks") or {}
    if not llm.get("present"):
        return (
            f"LLM attack cache absent ({llm.get('manifest', 'corpus/llm_attacks/manifest.json')} "
            "does not exist): validation/adversarial/gen_llm_attacks.py has not been run. It "
            "needs an ANTHROPIC_API_KEY and the owner's approval (plan Task 15 Step 4)"
        )
    return f"the LLM attack cache holds no {', '.join(kinds)} documents for any victim profile"


def adversarial_results_from_rows(
    rows: list[dict], meta: dict, legs: tuple[str, ...] = ADVERSARIAL_LEGS
) -> list[GateResult]:
    """Reduce harness rows (validation/adversarial/report.py) into the G-A
    gate results. Shared by the run_all() legs and the report CLI, so the
    committed findings and the battery can never compute a gate two ways.
    Each leg is evaluated independently: one raising becomes a machinery
    error for that leg only."""
    from validation.adversarial import report as adv

    harness = {
        key: meta.get(key)
        for key in ("seed", "ns", "path", "workers", "n_cells", "runtime_seconds",
                    "corpus_fingerprint", "n_distinct_documents", "semantic_backend",
                    "live_scoring_env",
                    "llm_attacks", "riddell_juola", "reused_from")
        if key in meta
    }
    rj = meta.get("riddell_juola") or {}
    rj_note = (
        None
        if rj.get("participant_baselines_present")
        else "riddell_juola cells not measured: each participant's prior writing is not "
        "committed under validation/adversarial/corpus/riddell_juola/baselines/ "
        "(fetch_riddell_juola.py extracts it)"
    )

    def _ga1():
        inputs = adv.ga1_inputs(rows)
        return evaluate_g_a1_cold_start_fpr(
            inputs["holdout_actions_by_n"],
            refused_by_n=inputs["refused_by_n"],
            informational={"by_corpus_n": inputs["by_corpus_n"], "riddell_juola_note": rj_note},
        )

    def _ga2():
        kinds = ("llm_imitation",)
        return evaluate_g_a2_imitation(
            adv.attack_populations(rows, kinds),
            absent_reason=_ga_llm_absent_reason(meta, kinds),
        )

    def _ga3():
        kinds = ("llm_paraphrase", "llm_roundtrip_de", "llm_roundtrip_ja")
        return evaluate_g_a3_paraphrase(
            adv.attack_populations(rows, kinds),
            absent_reason=_ga_llm_absent_reason(meta, kinds),
        )

    def _ga4():
        return evaluate_g_a4_peer_imitation(
            adv.peer_swap_populations(rows),
            absent_reason="no clean cell was scored",
            required=tuple(adv.PEER_SWAP_FAMILIES.values()),
            informational={"riddell_juola_note": rj_note},
        )

    def _ga5():
        return evaluate_g_a5_sigma_inflation(adv.ga5_inputs(rows)["cells"])

    def _ga6():
        inputs = adv.ga6_inputs(rows)
        return evaluate_g_a6_baseline_integrity(
            inputs["poisoned"],
            clean=inputs["clean"],
            required=tuple(adv.GA6_POISONED.values()) + tuple(adv.GA6_CLEAN.values()),
            informational={**inputs["informational"], "riddell_juola_note": rj_note},
        )

    compute = {"G-A1": _ga1, "G-A2": _ga2, "G-A3": _ga3, "G-A4": _ga4, "G-A5": _ga5, "G-A6": _ga6}
    results = []
    for leg in legs:
        try:
            result = compute[leg]()
        except Exception as exc:  # noqa: BLE001 (see _machinery_error_result)
            result = _machinery_error_result(leg, _GA_CRITERIA[leg], exc)
        result.detail["harness"] = harness
        results.append(result)
    return results


def _compute_adversarial_gates(legs: tuple[str, ...]) -> list[GateResult]:
    """Run the SP1 harness for just the cells these legs need, then reduce.
    A crash in the harness itself is a machinery error on every requested
    leg (none of them got a measurement)."""
    try:
        from validation.adversarial.report import run_harness

        report = run_harness(legs)
    except Exception as exc:  # noqa: BLE001 (see _machinery_error_result)
        return [_machinery_error_result(leg, _GA_CRITERIA[leg], exc) for leg in legs]
    return adversarial_results_from_rows(report["rows"], report["meta"], legs)


# Set by run_all() for main()'s report: the vector-cache description (dir,
# key scheme, backend) when CALIBRATION_GATE_VECTOR_CACHE was honoured, else
# None. A report must be able to say whether its extraction was memoised.
LAST_RUN_VECTOR_CACHE: dict | None = None


# ── G-REBIND — llr rebind vs gate on held-out writers ─────────────────────────

_G_REBIND_FA_BAR = 0.05
_G_REBIND_SEED = 20261116
_G_REBIND_RECORDS_DIR = _HERE / "rebind" / "records"
_G_REBIND_CRITERION = (
    "On author-disjoint hold-out, with rebind cut-offs chosen on the "
    "derivation split only: rebind catch @ schedule_conversation+ > gate's; "
    "rebind honest false-alarm @ schedule_conversation+ <= 5% and <= gate's; "
    "rebind honest false-alarm @ escalate <= gate's. Uninformative when there "
    "are no genuine or no impostor records, or when a 0-false-alarm result's "
    "Wilson 95% upper bound would still exceed 5% at the available n."
)


def evaluate_g_rebind(holdout: list, thresholds: dict) -> GateResult:
    """G-REBIND — does LLR_ACTION_MODE=rebind beat gate on held-out writers?"""
    from validation.power import wilson_interval
    from validation.rebind.harness import rates

    gate = rates(holdout, "gate", thresholds)
    rebind = rates(holdout, "rebind", thresholds)
    n_gen, n_imp = rebind["n_genuine"], rebind["n_impostor"]
    detail = {
        "rates": {"gate": gate, "rebind": rebind},
        "thresholds": {k: list(v) for k, v in thresholds.items()},
        "fa_bar": _G_REBIND_FA_BAR,
    }

    def _result(verdict: str, value: str) -> GateResult:
        return GateResult(
            name="G-REBIND",
            passed=verdict == "pass",
            criterion=_G_REBIND_CRITERION,
            current_value=value,
            detail=detail,
            verdict=verdict,
        )

    if n_gen == 0 or n_imp == 0:
        return _result(
            "uninformative",
            f"no {'genuine' if n_gen == 0 else 'impostor'} hold-out records "
            f"(n_genuine={n_gen}, n_impostor={n_imp})",
        )
    best_case_hi = wilson_interval(0, n_gen)[1]
    detail["zero_fa_wilson_upper"] = best_case_hi
    if best_case_hi > _G_REBIND_FA_BAR:
        return _result(
            "uninformative",
            f"n_genuine={n_gen} too small: even 0 false alarms has Wilson 95% "
            f"upper bound {best_case_hi:.1%} > {_G_REBIND_FA_BAR:.0%}",
        )
    legs = {
        "catch_sc_beats_gate": rebind["catch_sc"] > gate["catch_sc"],
        "fa_sc_under_bar": rebind["fa_sc"] <= _G_REBIND_FA_BAR,
        "fa_sc_not_worse": rebind["fa_sc"] <= gate["fa_sc"],
        "fa_esc_not_worse": rebind["fa_esc"] <= gate["fa_esc"],
    }
    detail["legs"] = legs
    value = (
        f"catch@sched+ rebind {rebind['catch_sc']:.1%} vs gate {gate['catch_sc']:.1%}; "
        f"FA@sched+ {rebind['fa_sc']:.1%} vs {gate['fa_sc']:.1%}; "
        f"FA@esc {rebind['fa_esc']:.1%} vs {gate['fa_esc']:.1%} "
        f"(n_genuine={n_gen}, n_impostor={n_imp})"
    )
    return _result("pass" if all(legs.values()) else "fail", value)


def _compute_g_rebind_data(records_dir=None) -> GateResult:
    """Load every run_null_model.py report under records_dir, split
    author-disjoint, pick cut-offs on derivation, evaluate on hold-out. The
    records are not committed by default, so a missing or empty directory is
    a loud uninformative skip — never a pass."""
    from validation.rebind.harness import (
        load_records,
        rates,
        select_thresholds,
        split_by_author,
    )

    records_dir = Path(records_dir) if records_dir is not None else _G_REBIND_RECORDS_DIR
    files = sorted(records_dir.glob("*.json")) if records_dir.is_dir() else []
    if not files:
        return GateResult(
            name="G-REBIND",
            passed=False,
            criterion=_G_REBIND_CRITERION,
            current_value=(
                f"SKIPPED: no run_null_model.py records in {records_dir} — "
                "regenerate with validation/verify/run_null_model.py --baselines 3"
            ),
            detail={"records_dir": str(records_dir)},
            verdict="uninformative",
        )
    records = [r for f in files for r in load_records(f)]
    derivation, holdout = split_by_author(records, seed=_G_REBIND_SEED)
    thresholds = select_thresholds(derivation)
    result = evaluate_g_rebind(holdout, thresholds)
    result.detail["per_corpus"] = {
        corpus: {
            mode: rates([r for r in holdout if r.corpus == corpus], mode, thresholds)
            for mode in ("gate", "rebind")
        }
        for corpus in sorted({r.corpus for r in records})
    }
    result.detail["records_files"] = [str(f) for f in files]
    result.detail["n_derivation"] = len(derivation)
    result.detail["n_holdout"] = len(holdout)
    return result


# ── G-WRITERLINE: per-writer line vs gate on held-out writers ────────────────

_G_WRITERLINE_FA_BAR = 0.05
_G_WRITERLINE_SEED = 20261116
_G_WRITERLINE_RECORDS_DIR = _HERE / "writer_line" / "records"
_G_WRITERLINE_CRITERION = (
    "On author-disjoint hold-out, with writer z cut-offs chosen on the "
    "derivation split only (pairs whose writer line abstains fall back to the "
    "gate action): writer_line catch @ schedule_conversation+ > gate's; "
    "writer_line honest false-alarm @ schedule_conversation+ <= 5% and <= "
    "gate's; writer_line honest false-alarm @ escalate <= gate's. Uninformative "
    "when there are no genuine or no impostor records, or when a 0-false-alarm "
    "result's Wilson 95% upper bound would still exceed 5% at the available n."
)


def evaluate_g_writerline(holdout: list, thresholds: dict) -> GateResult:
    """G-WRITERLINE: does WRITER_LINE=on beat gate on held-out writers?"""
    from validation.power import wilson_interval
    from validation.writer_line.harness import rates

    gate = rates(holdout, "gate", thresholds)
    wl = rates(holdout, "writer_line", thresholds)
    n_gen, n_imp = wl["n_genuine"], wl["n_impostor"]
    detail = {
        "rates": {"gate": gate, "writer_line": wl},
        "thresholds": {k: list(v) for k, v in thresholds.items()},
        "fa_bar": _G_WRITERLINE_FA_BAR,
        "n_fallback": wl["n_fallback"],
    }

    def _result(verdict: str, value: str) -> GateResult:
        return GateResult(
            name="G-WRITERLINE",
            passed=verdict == "pass",
            criterion=_G_WRITERLINE_CRITERION,
            current_value=value,
            detail=detail,
            verdict=verdict,
        )

    if n_gen == 0 or n_imp == 0:
        return _result(
            "uninformative",
            f"no {'genuine' if n_gen == 0 else 'impostor'} hold-out records "
            f"(n_genuine={n_gen}, n_impostor={n_imp})",
        )
    best_case_hi = wilson_interval(0, n_gen)[1]
    detail["zero_fa_wilson_upper"] = best_case_hi
    if best_case_hi > _G_WRITERLINE_FA_BAR:
        return _result(
            "uninformative",
            f"n_genuine={n_gen} too small: even 0 false alarms has Wilson 95% "
            f"upper bound {best_case_hi:.1%} > {_G_WRITERLINE_FA_BAR:.0%}",
        )
    legs = {
        "catch_sc_beats_gate": wl["catch_sc"] > gate["catch_sc"],
        "fa_sc_under_bar": wl["fa_sc"] <= _G_WRITERLINE_FA_BAR,
        "fa_sc_not_worse": wl["fa_sc"] <= gate["fa_sc"],
        "fa_esc_not_worse": wl["fa_esc"] <= gate["fa_esc"],
    }
    detail["legs"] = legs
    value = (
        f"catch@sched+ writer_line {wl['catch_sc']:.1%} vs gate {gate['catch_sc']:.1%}; "
        f"FA@sched+ {wl['fa_sc']:.1%} vs {gate['fa_sc']:.1%}; "
        f"FA@esc {wl['fa_esc']:.1%} vs {gate['fa_esc']:.1%} "
        f"(n_genuine={n_gen}, n_impostor={n_imp}, fallback={wl['n_fallback']})"
    )
    return _result("pass" if all(legs.values()) else "fail", value)


def _compute_g_writerline_data(records_dir=None) -> GateResult:
    """Same corpora and split as G-REBIND (records in writer_line/records); a missing directory is a loud
    uninformative skip, never a pass."""
    from validation.rebind.harness import split_by_author
    from validation.writer_line.harness import (
        load_writer_records,
        rates,
        select_z_thresholds,
        writers_escalate_unreachable,
    )

    records_dir = Path(records_dir) if records_dir is not None else _G_WRITERLINE_RECORDS_DIR
    files = sorted(records_dir.glob("*.json")) if records_dir.is_dir() else []
    if not files:
        return GateResult(
            name="G-WRITERLINE",
            passed=False,
            criterion=_G_WRITERLINE_CRITERION,
            current_value=(
                f"SKIPPED: no run_null_model.py records in {records_dir}; "
                "regenerate with validation/verify/run_null_model.py --baselines 3"
            ),
            detail={"records_dir": str(records_dir)},
            verdict="uninformative",
        )
    records = [r for f in files for r in load_writer_records(f)]
    derivation, holdout = split_by_author(records, seed=_G_WRITERLINE_SEED)
    thresholds = select_z_thresholds(derivation)
    result = evaluate_g_writerline(holdout, thresholds)
    corpora = sorted({r.corpus for r in records})
    result.detail["per_corpus"] = {
        c: {
            m: rates([r for r in holdout if r.corpus == c], m, thresholds)
            for m in ("gate", "writer_line")
        }
        for c in corpora
    }
    result.detail["writers_escalate_unreachable"] = {
        c: writers_escalate_unreachable([r for r in holdout if r.corpus == c], thresholds)
        for c in corpora
    }
    result.detail["records_files"] = [str(f) for f in files]
    result.detail["n_derivation"] = len(derivation)
    result.detail["n_holdout"] = len(holdout)
    return result


#: Report-only extras of the staff score response, all on by default since
#: 2026-11. None of them changes a score or an action, and no leg reads them.
#: Rule D reads every student in the workspace on each request, so with the
#: battery's hundreds of made-up students it got slower as the run went on
#: (mean 3.6 s a request on 2026-11-16, 31.9 s on 2026-12-21) until the G5 leg
#: ran out of time. G-RD, which measures rule D's modes, is not a run_all leg:
#: tests/test_rule_d.py sets the modes it needs itself.
REPORT_ONLY_OFF = {
    "RULE_D_OBSERVATION": "off",
    "CLASS_READING": "off",
    "EVIDENCE_PASSAGES_ENABLED": "0",
    "PRELIMINARY_SCORE_ENABLED": "0",
}


@contextmanager
def _environment(values: dict[str, str]):
    """Set environment values for one block and put back what was there,
    unset ones included, even if the block raises."""
    saved = {k: os.environ.get(k) for k in values}
    os.environ.update(values)
    try:
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def run_all(only: set[str] | None = None) -> list[GateResult]:
    """Run every gate. When CALIBRATION_GATE_VECTOR_CACHE names a directory,
    the two API route modules' feature_vector bindings are memoised on disk
    for the duration of this call only (validation/vector_cache.py — same
    vectors, one extraction per distinct text instead of one per fold) and
    restored afterwards, even if a leg raises. `only` (a set of GATE_LEGS
    names) runs just those legs -- the CI matrix splits the battery across
    jobs with it, and a developer can re-run one gate without the rest.
    Rule D, the staff evidence and the preliminary score are off for the call
    (REPORT_ONLY_OFF) and restored afterwards."""
    global LAST_RUN_VECTOR_CACHE
    from validation.vector_cache import maybe_install_from_env

    restore, description = maybe_install_from_env()
    LAST_RUN_VECTOR_CACHE = description
    if description is not None:
        print(f"vector cache: {description['dir']} (backend={description['semantic_backend']})")
    try:
        with _environment(REPORT_ONLY_OFF):
            return _run_all_gates(only)
    finally:
        restore()


def _leg_clock():
    """Returns mark(leg) -> prints one flushed line per finished leg with the
    wall-clock elapsed since the clock started. The battery prints nothing
    else until render() at the very end, so without this a multi-hour run
    (and its CI log) gives no way to see which leg the time went to."""
    import time as _time

    t0 = _time.monotonic()

    def mark(leg: str) -> None:
        elapsed = int(_time.monotonic() - t0)
        stamp = f"+{elapsed // 3600}h{(elapsed % 3600) // 60:02d}m"
        print(f"[battery] {leg} done at {stamp}", flush=True)

    return mark


GATE_LEGS: tuple[str, ...] = (
    "G1", "G1p", "G2", "G2b", "G3", "G4", "G5", "G6", "G7", "G8", "G9", "G9P", "G-REBIND", "G-WRITERLINE", "T", *ADVERSARIAL_LEGS,
)


def _parse_only(spec: str | None) -> set[str] | None:
    """`--only G1,g2b` -> {"G1", "G2b"}; None/empty -> None (every leg).
    "T" selects the four TermSim deployment gates together. Unknown names
    raise ValueError naming the valid legs."""
    if not spec or not spec.strip():
        return None
    by_lower = {leg.lower(): leg for leg in GATE_LEGS}
    out: set[str] = set()
    for raw in spec.split(","):
        name = raw.strip()
        if not name:
            continue
        if name.lower() not in by_lower:
            raise ValueError(f"unknown gate {name!r}; valid: {', '.join(GATE_LEGS)}")
        out.add(by_lower[name.lower()])
    return out or None


def _run_all_gates(only: set[str] | None = None) -> list[GateResult]:
    def _want(leg: str) -> bool:
        # G5's shuffled reruns need the real G1 leg's outputs, so selecting
        # G5 also runs (but does not report) the G1 machinery -- see the
        # `_want("G1") or _want("G5")` guard below.
        return only is None or leg in only

    # Defensive reset, before anything else: ENV_LOCK (module import time,
    # above) already put us on ORIGINAL_DB=":memory:", so this is a no-op
    # today (the first _get_conn() call in a fresh process already gets an
    # empty database). It's insurance against a second, currently-untaken
    # call path: nothing prevents run_all() from being invoked twice in one
    # process (e.g. a future test harness, or a REPL/notebook session), and
    # without this, a second call would silently reuse the first call's
    # leftover ":memory:" data — get_or_create() would double every gate
    # student's baseline sample count instead of starting fresh, corrupting
    # every gate's numbers without raising anything. This is exactly what
    # original/store.py's reset_memory_conn() exists to prevent; it's a
    # no-op on the file-backed path (see its docstring), so this line is
    # always safe regardless of ORIGINAL_DB.
    from original import store

    store.reset_memory_conn()

    os.environ["TYPICALITY_SCORING"] = "1"

    import run as _run_module  # the project's run.py at repo root — same
                                # convention as validation/public_authors/run.py:89,
                                # validation/verify/run.py:140, etc. Requires
                                # sys.path.insert(0, str(_ROOT)) above, already present.
    from fastapi.testclient import TestClient

    client = TestClient(_run_module.load_legacy_demo_app())

    _mark = _leg_clock()
    results: list[GateResult] = []

    # G1: seminary + public_authors + Plato, LOO over whole documents.
    seminary_texts = _load_seminary_texts()
    public_authors_texts = _load_public_authors_baseline_texts()
    plato_texts = _load_plato_texts_by_dialogue()

    texts_by_id: dict[str, list[str]] = {**seminary_texts, **public_authors_texts, **plato_texts}
    if _want("G1") or _want("G5"):
        (
            pooled_actions,
            per_corpus_actions,
            real_g1_deviations,
            real_g1_errors,
            real_g1_typicality_ns,
            real_g1_drift_rejected,  # forwarded to run_g5: the anchor health
            # check gates on genuine failures only, excluding Phase-8
            # drift-gate holds (see _score_corpus_for_g1's docstring on the
            # 2026-08-13 carve-out).
        ) = _score_corpus_for_g1(client, "g1", texts_by_id)

        # Per-entity PER-FOLD LOO count, keyed the same way as texts_by_id — see
        # _g1_entity_baseline_counts's docstring for the `- 1` rationale (FIX 1)
        # and why it's keyed off per_corpus_actions rather than texts_by_id
        # (FIX 5). FIX C: extracted to a standalone function so this conversion
        # is unit-tested directly (TestG1EntityBaselineCounts) rather than only
        # via already-decremented literals passed to evaluate_g1_fpr.
        entity_baseline_counts = _g1_entity_baseline_counts(texts_by_id, per_corpus_actions)

        # BOTH reachability sources are supplied, deliberately. They answer the
        # same question — can the conformal band fire at this N? — from different
        # evidence, and evaluate_g1_fpr's downgrade ORs them, so the more
        # pessimistic one wins:
        #   typicality_ns          observed per-fold typicality_n straight out of
        #                          each scoring payload, aggregated MIN (binding
        #                          weakest fold). The accurate source. Until this
        #                          merge nothing passed it in production, so it
        #                          annotated current_value and never reached the
        #                          verdict.
        #   entity_baseline_counts len(texts)-1 reconstructed per entity,
        #                          aggregated any-reachable. Less accurate, but it
        #                          is the ONLY signal when no fold reports a
        #                          typicality_n at all — the actions came from the
        #                          deviation path, so _reachability_block reports
        #                          observed=False and typicality_unreachable is
        #                          False by convention. Dropping it would leave
        #                          that case with no reachability check.
        g1_result = evaluate_g1_fpr(
            pooled_actions,
            per_corpus_actions,
            typicality_ns=real_g1_typicality_ns,
            entity_baseline_counts=entity_baseline_counts,
        )
        if _want("G1"):
            results.append(g1_result)
        _mark("G1")

    if _want("G1p"):
        # G1p: the pooled-calibration twin of G1 (same folds, same criterion,
        # typicality bands calibrated on licensed same-group peers). A crash is
        # a machinery error like any other leg's; G1's own result above is
        # never touched by it.
        try:
            g1p_group_of = _g1p_group_of(seminary_texts, plato_texts, public_authors_texts)
            g1p_out = _score_corpus_for_g1_pooled(
                client, "g1p", _g1p_texts(texts_by_id, g1p_group_of), g1p_group_of
            )
            _require_healthy_leg(
                "G1p pooled",
                n_success=len(g1p_out["pooled_actions"]),
                n_errors=g1p_out["n_errors"] - g1p_out["n_drift_rejected"],
            )
            results.append(
                evaluate_g1_pooled_fpr(
                    g1p_out["pooled_actions"],
                    g1p_out["per_corpus_actions"],
                    typicality_ns=g1p_out["pooled_typicality_ns"],
                    informational=_g1p_informational(g1p_out, g1p_group_of),
                )
            )
        except Exception as exc:
            results.append(_machinery_error_result("G1p", _G1P_CRITERION, exc))
        _mark("G1p")

    if _want("G2"):
        # G2: bland impostor via q = min(p_far, p_central). A crash here (e.g.
        # _compute_g2_q_values's _require_healthy_leg call catching a dialogue
        # whose baseline uploads mostly failed) is a machinery failure, same
        # convention as G2b/G5/G6's wrappers.
        try:
            holdout_q, impostor_q, _g2_n_holdout_errors = _compute_g2_q_values(client)
            results.append(evaluate_g2_bland_impostor(holdout_q, impostor_q))
        except Exception as exc:  # noqa: BLE001 — see _machinery_error_result
            results.append(_machinery_error_result("G2", _G2_CRITERION, exc))
        _mark("G2")

    if _want("G2b"):
        # G2b: G2's criterion with uniformity features enabled (guarded window —
        # see _uniformity_features_enabled) and the ai_*.txt impostors run
        # through the mechanical paraphrase PROXY (_paraphrase_proxy; not an LLM
        # paraphrase — the proxy label travels in the criterion and detail).
        # A crash here is a machinery failure, same convention as G5's wrapper.
        try:
            g2b_holdout_q, g2b_impostor_q, g2b_stats = _compute_g2b_paraphrase_data(client)
            results.append(
                evaluate_g2b_paraphrase_resistant(
                    g2b_holdout_q, g2b_impostor_q, informational=g2b_stats
                )
            )
        except Exception as exc:  # noqa: BLE001 — see _machinery_error_result
            results.append(_machinery_error_result("G2b", _G2B_CRITERION, exc))
        _mark("G2b")

    if _want("G3"):
        # G3: reuse the existing public_authors attribution accuracy computation.
        # validation/public_authors/run.py's run() returns a report dict shaped
        # {"summary": {"top1_accuracy": ..., ...}, "per_author": {...}, ...} —
        # NOT a flat "top1_accuracy" key (verified by reading run.py directly;
        # the original plan draft had not seen the real return shape). When the
        # corpus doesn't have >= 2 eligible authors, run() instead returns
        # {"error": ..., "skipped_authors": ...} with no "summary" key at all —
        # .get()-chain through that case rather than raising.
        from validation.public_authors.run import run as run_public_authors

        pa_report = run_public_authors()
        top1_accuracy, top1_accuracy_raw_argmin, n_essays = _g3_inputs_from_pa_report(pa_report)
        results.append(
            evaluate_g3_attribution(
                top1_accuracy,
                top1_accuracy_raw_argmin=top1_accuracy_raw_argmin,
                # "n_scored_essays" is the held-out essay count run.py actually
                # scored. It drives G3's informativeness check: at n=22 the Wilson
                # interval around a 0.727 accuracy straddles the 0.7 bar, so the
                # gate reports UNINFORMATIVE rather than banking the pass.
                n_essays=n_essays,
            )
        )
        _mark("G3")

    if _want("G4"):
        # G4: Plato early/middle/late monotonicity. A crash here (e.g.
        # _compute_g4_group_means's _require_healthy_leg call catching a
        # mostly-failed early baseline upload) is a machinery failure, same
        # convention as G2b/G5/G6's wrappers.
        try:
            group_means, _g4_stats = _compute_g4_group_means()
            results.append(evaluate_g4_career_drift_monotone(group_means))
        except Exception as exc:  # noqa: BLE001 — see _machinery_error_result
            results.append(_machinery_error_result("G4", _G4_CRITERION, exc))
        _mark("G4")

    if _want("G5"):
        # G5: permutation-null selection-bias control — seeded label shuffles,
        # then shuffled-label reruns of the G1/G3/G4 machinery above (see run_g5).
        # A crash inside the shuffled legs is a machinery failure: it must neither
        # discard the four completed real gates above nor read as a genuine null
        # verdict, so it renders as a failed ERROR-(machinery) result instead.
        try:
            results.append(
                run_g5(
                    real_g1_deviations=real_g1_deviations,
                    real_g1_flagged_rate=g1_result.detail["pooled_flagged_rate"],
                    real_g1_n_errors=real_g1_errors,
                    real_g1_n_drift_rejected=real_g1_drift_rejected,
                )
            )
        except Exception as exc:  # noqa: BLE001 — see _g5_machinery_error_result
            results.append(_g5_machinery_error_result(exc))
        _mark("G5")

    if _want("G6"):
        # G6: native_english fairness on the p_central/too-uniform action, with
        # uniformity features enabled for its own leg. _compute_g6_fairness_data
        # returns the finished GateResult (evaluate, or a loud SKIPPED
        # insufficient-data result — never a silent pass); a crash is a
        # machinery failure, same convention as G5's wrapper.
        try:
            results.append(_compute_g6_fairness_data(client))
        except Exception as exc:  # noqa: BLE001 — see _machinery_error_result
            results.append(_machinery_error_result("G6", _G6_CRITERION, exc))
        _mark("G6")

    if _want("G7"):
        # G7: cross-topic same-author FPR, on the leave-one-genre-out corpus in
        # validation/genre_crossgenre_2026-08/. That corpus is NOT committed (the
        # editions are under copyright), so on most checkouts this returns a loud
        # "uninformative" skip naming the regeneration command rather than a
        # verdict. It is wired in anyway, deliberately: an absent gate reads as
        # "topic invariance is covered by this suite", which is precisely the
        # claim that must not be made in silence — and --strict is then correct
        # to refuse to bless the run. A crash is a machinery failure, same
        # convention as the wrappers above.
        try:
            results.append(_compute_g7_cross_topic_data())
        except Exception as exc:  # noqa: BLE001 — see _machinery_error_result
            results.append(_machinery_error_result("G7", _G7_CRITERION, exc))
        _mark("G7")

    if _want("G8"):
        # G8: genre discrimination on the author-disjoint hold-out, plus the
        # author-shuffled control. Its corpus IS committed, so this normally
        # returns a real verdict. A crash is a machinery failure, same convention
        # as the wrappers above.
        try:
            results.append(_compute_g8_genre_data())
        except Exception as exc:  # noqa: BLE001 — see _machinery_error_result
            results.append(_machinery_error_result("G8", _G8_CRITERION, exc))
        _mark("G8")

    if _want("G9"):
        # G9: per-band false-alarm rate on REAL student writing, scored on
        # the pilot's own path (deviation bands, typicality off). Its corpus
        # is not committed and does not exist yet (no teacher has been
        # invited), so on every checkout today this is a loud
        # "uninformative" skip, exactly like G7 — and --strict is right to
        # refuse to bless the run, because the teacher page quotes a
        # percentage only from a G9 pass (NORTH_STAR rule 2, 2026-10-30).
        try:
            results.append(_compute_g9_band_data(client))
        except Exception as exc:  # noqa: BLE001 — see _machinery_error_result
            results.append(_machinery_error_result("G9", _G9_CRITERION, exc))
        _mark("G9")

    if _want("G9P"):
        # G9P: the same pilot path as G9, on the committed proxy set
        # (published + synthetic writing, never student writing). Its records
        # are kept on the result so main() can write proxy_band_rates.json.
        try:
            g9p, g9p_records = _compute_g9p_proxy_data(client)
            _LAST_G9P_RECORDS[:] = g9p_records
            results.append(g9p)
        except Exception as exc:  # noqa: BLE001 — see _machinery_error_result
            results.append(_machinery_error_result("G9P", _G9P_CRITERION, exc))
        _mark("G9P")

    if _want("G-REBIND"):
        # G-REBIND: rebind vs gate on author-disjoint hold-out writers. Its
        # records (run_null_model.py output) are not committed, so a fresh
        # checkout gets a loud "uninformative" skip, same as G7. A crash is a
        # machinery failure, same convention as the wrappers above.
        try:
            results.append(_compute_g_rebind_data())
        except Exception as exc:  # noqa: BLE001 — see _machinery_error_result
            results.append(_machinery_error_result("G-REBIND", _G_REBIND_CRITERION, exc))
        _mark("G-REBIND")

    if _want("G-WRITERLINE"):
        # G-WRITERLINE: per-writer line vs gate on validation/writer_line/records.
        try:
            results.append(_compute_g_writerline_data())
        except Exception as exc:  # noqa: BLE001, see _machinery_error_result
            results.append(
                _machinery_error_result("G-WRITERLINE", _G_WRITERLINE_CRITERION, exc)
            )
        _mark("G-WRITERLINE")

    # Deployment-shaped gates consume the latest deterministic TermSim metrics.
    # Corpus extraction remains outside this already-expensive battery; the
    # scheduled TermSim job refreshes this small committed evidence artifact.
    if _want("T"):
        results.extend(_compute_termsim_gates())

    # G-A1…G-A6: the SP1 red-team harness (validation/adversarial/). One
    # harness run serves every requested G-A leg and scores only the cells
    # those legs need, through the live score route under the pilot's
    # scoring flags (report.LIVE_SCORING_ENV), not the TYPICALITY_SCORING=1
    # set above for G1-G6. G-A2/G-A3 read uninformative until the LLM attack
    # cache is committed; that is by design, never a pass.
    adversarial_legs = tuple(leg for leg in ADVERSARIAL_LEGS if _want(leg))
    if adversarial_legs:
        results.extend(_compute_adversarial_gates(adversarial_legs))
        for leg in adversarial_legs:
            _mark(leg)

    # Attach a corpus_fingerprint to every TEXT-CORPUS result (G1-G6) so a
    # future report can be checked for comparability against this one without
    # re-deriving n's by hand — see _corpus_fingerprint's docstring for why
    # this exists. Built from the corpora already loaded above (G6's is
    # loaded fresh here since it's a distinct manifest-driven corpus none of
    # the other legs touch). G7 is deliberately absent from
    # result_corpus_keys: its corpus is cached feature vectors rather than
    # text, so it fingerprints itself inside _compute_g7_cross_topic_data
    # (including on its skip paths, where naming the snapshot matters most).
    corpus_fingerprints = {
        "seminary": _corpus_fingerprint(seminary_texts),
        "public_authors": _corpus_fingerprint(public_authors_texts),
        "plato": _corpus_fingerprint(plato_texts),
        "g6_native_english": _corpus_fingerprint(_load_g6_native_english_texts()),
    }
    result_corpus_keys = {
        "G1": ("seminary", "public_authors", "plato"),
        "G1p": ("seminary", "public_authors", "plato"),
        "G2": ("plato",),
        "G2b": ("plato",),
        "G3": ("public_authors",),
        "G4": ("plato",),
        "G5": ("seminary", "public_authors", "plato"),
        "G6": ("g6_native_english",),
    }
    for result in results:
        keys = result_corpus_keys.get(result.name)
        if not keys:
            continue
        if len(keys) == 1:
            result.detail["corpus_fingerprint"] = corpus_fingerprints[keys[0]]
        else:
            result.detail["corpus_fingerprint"] = {
                k: corpus_fingerprints[k] for k in keys
            }

    return results


def _load_seminary_texts() -> dict[str, list[str]]:
    corpus_dir = _ROOT / "validation" / "corpus"
    seminary_files = sorted(corpus_dir.glob("seminary_*.txt"))
    # Group by the pre-underscore-number topic prefix isn't right here;
    # seminary essays are single-author-simulated per file with no natural
    # per-author grouping — bucket every 4-5 sequential files as one
    # "student" to get the N>=5 LOO regime the spec's Problem section used
    # (310-460 word essays, 4-of-25 grouping). Concretely: chunk the sorted
    # file list into groups of 5.
    texts = [f.read_text(encoding="utf-8") for f in seminary_files]
    groups: dict[str, list[str]] = {}
    for i in range(0, len(texts) - 4, 5):
        groups[f"seminary_group_{i // 5}"] = texts[i : i + 5]
    return groups


def _load_public_authors_baseline_texts() -> dict[str, list[str]]:
    import json as _json

    manifest_path = _ROOT / "validation" / "public_authors" / "manifest.json"
    corpus_dir = _ROOT / "validation" / "public_authors" / "corpus"
    manifest = _json.loads(manifest_path.read_text())
    by_author: dict[str, list[str]] = {}
    for entry in manifest["entries"]:
        if not entry.get("is_baseline"):
            continue
        text = (corpus_dir / entry["filename"]).read_text(encoding="utf-8")
        by_author.setdefault(entry["author_id"], []).append(text)
    return by_author


def _load_plato_texts_by_dialogue() -> dict[str, list[str]]:
    corpus_dir = _ROOT / "validation" / "plato" / "corpus" / "jowett"
    by_dialogue: dict[str, list[str]] = {}
    for dialogue_dir in sorted(corpus_dir.iterdir()):
        if not dialogue_dir.is_dir():
            continue
        chunks = sorted(dialogue_dir.glob("*.txt"))
        by_dialogue[f"plato_{dialogue_dir.name}"] = [
            c.read_text(encoding="utf-8") for c in chunks
        ]
    return by_dialogue


def _load_g6_native_english_texts() -> dict[str, list[str]]:
    """
    The native_english-annotated authentic corpus G6 actually scores (mirrors
    the entry/author bucketing _compute_g6_fairness_data does internally).
    Kept as its own loader purely so run_all() can fingerprint G6's corpus
    the same way it fingerprints seminary/public_authors/Plato, without
    reaching into that function's scoring internals.
    """
    manifest_path = _ROOT / "validation" / "manifest.json"
    corpus_dir = _ROOT / "validation" / "corpus"
    manifest = json.loads(manifest_path.read_text())
    by_author: dict[str, list[str]] = {}
    for entry in manifest["entries"]:
        if entry.get("native_english") is None or entry.get("label") != "authentic":
            continue
        text = (corpus_dir / entry["filename"]).read_text(encoding="utf-8")
        by_author.setdefault(entry["author_id"], []).append(text)
    return by_author


def _corpus_fingerprint(texts_by_id: dict[str, list[str]]) -> str:
    """
    A short, order-independent fingerprint of a loaded corpus: hash the
    SORTED (entity_id, len(texts), total_chars) triple for every entity.

    This exists so a future corpus content change — a re-generated cache, an
    edited/added Plato chunk, a manifest.json edit — is flagged in the report
    itself instead of silently producing numbers that look comparable to a
    prior run but aren't. It hashes what the loader actually produced, so it
    WOULD catch that class of drift.

    It would NOT, on its own, have caught the specific 2026-07-28 vs
    2026-07-30 drift: `git diff` between the commits that produced those two
    reports shows zero changes to validation/plato/corpus/jowett/**, and
    TestCorpusDeterminism confirms the loader is already fully order-stable
    (sorted iterdir + sorted glob), so that drift's fingerprint would read
    identical on both runs. The actual divergence (G2's per-dialogue q-value
    denominators implying an effective n smaller than len(chunks)-1 on some
    runs) traced to _compute_g2_q_values's and _compute_g4_group_means's
    baseline-upload loops, which used to POST each baseline chunk without
    checking the response status — a dropped upload silently shrank that
    student's LOO sample count without touching anything on disk. Both loops
    now call _require_healthy_leg on their upload counts and fail loudly
    instead (see the Task 3 report for the original diagnosis). This
    fingerprint still would not catch a *future* instance of that class of
    scoring-time defect on its own — it only ever hashed corpus content, not
    what the scoring leg did with it — so a GateResult with a matching
    fingerprint is not, by itself, proof of a healthy scoring leg; it rules
    out corpus-content drift, and the health check above is what now rules
    out the sample-count drift.
    """
    triples = sorted(
        (entity_id, len(texts), sum(len(t) for t in texts))
        for entity_id, texts in texts_by_id.items()
    )
    payload = repr(triples).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:16]


def _compute_g2_q_values(client) -> tuple[list[float], list[float], int]:
    """
    q = min(p_far, p_central) for genuine Plato holdouts vs. the Eryxias +
    synthetic-AI impostor pool.

    NOTE on the API response shape: original/schemas.py's Layer7OutputResponse
    puts typicality_p_far / typicality_p_central / typicality_band /
    typicality_n at the TOP LEVEL of the JSON body (siblings of "authorship",
    "recommendation", etc — see original/routers/_shared.py's _to_response()),
    not nested under a "typicality" sub-object. Both fields are None unless
    TYPICALITY_SCORING=1, adaptive weights are off, AND the scored student has
    >= 2 leave-one-out baseline distances (original/quantum/scoring.py's
    typicality block) — treat that as "no signal for this sample", not an
    error, and skip it.

    Returns (holdout_q, impostor_q, n_holdout_errors): n_holdout_errors
    counts per-dialogue holdout folds skipped because a baseline upload (or
    the score call itself) returned non-200 — same skip-and-count convention
    as _score_corpus_for_g1's n_errors. _require_healthy_leg is called once
    on the pooled holdout-leg counts (raises RuntimeError on an unhealthy
    leg) and, separately and more strictly, on the impostor leg's SHARED
    reference pool: that pool is built once and reused for every impostor
    score, so even a single failed baseline upload there poisons every
    subsequent impostor score in the leg, not just one fold — a "count and
    continue" policy would routinely stay under _require_healthy_leg's 10%
    pooled-error threshold while still contaminating 100% of the impostor
    q-values, so this raises immediately instead of accumulating an error
    count. Both raises are converted to a G2 "ERROR (machinery)" result by
    run_all()'s try/except (see _machinery_error_result), matching the
    convention G2b/G5/G6 already use.
    """
    holdout_q: list[float] = []
    n_holdout_errors = 0
    plato_dialogues = _load_plato_texts_by_dialogue()
    for dialogue, chunks in plato_dialogues.items():
        if "eryxias" in dialogue or len(chunks) < 5:
            continue
        sid = f"demo:gate_g2_{dialogue}"
        baseline_failed = False
        for chunk in chunks[:-1]:
            r = client.post(
                f"/students/{sid}/baseline", json={"text": chunk, "provenance": "verified"}
            )
            if r.status_code != 200:
                baseline_failed = True
        if baseline_failed:
            # A fold whose baseline is known incomplete must not be scored
            # — see the module-level note on the 2026-07-28 vs 2026-07-30
            # drift and _score_corpus_for_g1's identical convention.
            n_holdout_errors += 1
            continue
        r = client.post(
            f"/students/{sid}/score",
            json={"text": chunks[-1], "submission_id": f"{dialogue}_holdout"},
        )
        if r.status_code == 200:
            payload = r.json()
            p_far_val = payload.get("typicality_p_far")
            p_central_val = payload.get("typicality_p_central")
            if p_far_val is not None and p_central_val is not None:
                holdout_q.append(min(p_far_val, p_central_val))
        else:
            n_holdout_errors += 1
    _require_healthy_leg("G2 holdout leg", n_success=len(holdout_q), n_errors=n_holdout_errors)

    impostor_q: list[float] = []
    eryxias_chunks = plato_dialogues.get("plato_eryxias", [])
    ai_corpus_dir = _ROOT / "validation" / "corpus"
    ai_texts = [p.read_text(encoding="utf-8") for p in sorted(ai_corpus_dir.glob("ai_*.txt"))]
    reference_dialogues = [
        c for name, chunks in plato_dialogues.items() if "eryxias" not in name for c in chunks
    ][:20]
    sid = "demo:gate_g2_impostor_reference"
    n_reference_baseline_errors = 0
    for chunk in reference_dialogues:
        r = client.post(
            f"/students/{sid}/baseline", json={"text": chunk, "provenance": "verified"}
        )
        if r.status_code != 200:
            n_reference_baseline_errors += 1
    if n_reference_baseline_errors:
        raise RuntimeError(
            f"G2 impostor leg: {n_reference_baseline_errors}/{len(reference_dialogues)} "
            "shared reference-pool baseline uploads failed — every impostor score in "
            "this leg would be computed against a poisoned shared reference"
        )
    for text in eryxias_chunks + ai_texts:
        r = client.post(f"/students/{sid}/score", json={"text": text, "submission_id": "impostor"})
        if r.status_code == 200:
            payload = r.json()
            p_far_val = payload.get("typicality_p_far")
            p_central_val = payload.get("typicality_p_central")
            if p_far_val is not None and p_central_val is not None:
                impostor_q.append(min(p_far_val, p_central_val))

    return holdout_q, impostor_q, n_holdout_errors


# ── G2b / G6 — uniformity-enabled legs ─────────────────────────────────────────


@contextmanager
def _uniformity_features_enabled():
    """
    Context manager that enables the Tier-18 uniformity features for exactly
    one gate leg's scoring, then restores DISABLED_FEATURE_GROUPS to its
    EXACT prior state.

    Why the ceremony: DISABLED_FEATURE_GROUPS is a process-global
    module-level set that original/features/pipeline.py reads at feature-
    extraction CALL time — a leaked discard("uniformity") would silently
    change the feature vectors of every leg scored after it (and, in a test
    process, of every later test). The try/finally guarantees restoration
    even when a leg raises mid-run (e.g. _require_healthy_leg), and
    clear()+update(saved) restores the exact prior membership rather than
    guessing at add/discard inverses. Profiles CREATED while enabled carry
    real Tier-18 values and live in the shared :memory: store, so G2b/G6
    keep their own sid namespaces (demo:gate_g2b_*/demo:gate_g6_*) — no
    other leg ever scores against a uniformity-enabled profile.
    """
    from original.constants import DISABLED_FEATURE_GROUPS

    saved = set(DISABLED_FEATURE_GROUPS)
    DISABLED_FEATURE_GROUPS.discard("uniformity")
    try:
        yield
    finally:
        DISABLED_FEATURE_GROUPS.clear()
        DISABLED_FEATURE_GROUPS.update(saved)


# Fixed word-substitution table for the G2b paraphrase PROXY. Deliberately
# "elevate the language"-flavoured (the direction of the published attack),
# but mechanical: same table for every text, no randomness, no LLM.
_G2B_WORD_SUBSTITUTIONS: dict[str, str] = {
    "however": "nevertheless",
    "therefore": "consequently",
    "thus": "hence",
    "but": "yet",
    "because": "since",
    "also": "additionally",
    "important": "significant",
    "importance": "significance",
    "shows": "demonstrates",
    "show": "demonstrate",
    "showed": "demonstrated",
    "use": "utilize",
    "uses": "utilizes",
    "used": "utilized",
    "using": "utilizing",
    "make": "create",
    "makes": "creates",
    "made": "created",
    "many": "numerous",
    "big": "substantial",
    "good": "beneficial",
    "bad": "detrimental",
    "help": "assist",
    "helps": "assists",
    "think": "believe",
    "thinks": "believes",
    "very": "quite",
    "often": "frequently",
    "begin": "commence",
    "begins": "commences",
    "end": "conclude",
    "ends": "concludes",
    "idea": "notion",
    "ideas": "notions",
    "way": "manner",
    "ways": "manners",
    "people": "individuals",
}

_G2B_SUBSTITUTION_PATTERN = None  # compiled lazily by _paraphrase_proxy


def _paraphrase_proxy(text: str) -> str:
    """
    Deterministic paraphrase PROXY for G2b — a mechanical transformation,
    NOT an LLM paraphrase (see _G2B_PROXY_NOTE; the label is load-bearing).

    Two passes, both seed-free:
      1. Adjacent-sentence reordering WITHIN each paragraph — swap each
         adjacent pair (s1 s0 s3 s2 ...), never across a paragraph
         boundary. Paragraph separators and inter-sentence whitespace are
         carried through verbatim, so the transform perturbs discourse
         order without changing paragraph structure. An earlier version
         joined every sentence with a single space, collapsing each
         document to one paragraph; that moved avg_paragraph_length by
         ~0.77 normalized and forced two features to their "cannot
         compute" placeholder, which swamped the uniformity signal this
         gate exists to measure.
      2. Fixed-table word substitution (_G2B_WORD_SUBSTITUTIONS), case-
         insensitive match with initial-capital preservation — the
         "elevate the language" direction of the published attack, minus
         the LLM. Word count is preserved (every entry is 1->1); wording
         is not, so this is a perturbation, not a meaning-preserving
         rewrite. See _G2B_PROXY_NOTE for the measured limits.
    """
    import re

    global _G2B_SUBSTITUTION_PATTERN
    if _G2B_SUBSTITUTION_PATTERN is None:
        alternation = "|".join(
            sorted(_G2B_WORD_SUBSTITUTIONS, key=len, reverse=True)
        )
        _G2B_SUBSTITUTION_PATTERN = re.compile(rf"\b({alternation})\b", re.IGNORECASE)

    # Odd indices are the captured blank-line separators — reinserted
    # untouched so paragraph count and newline count survive the transform.
    blocks = re.split(r"(\n\s*\n)", text)
    for b, block in enumerate(blocks):
        if b % 2:  # a separator, not a paragraph
            continue
        # Odd indices here are the captured inter-sentence whitespace, which
        # stays in its original slot while the sentence texts move around it.
        parts = re.split(r"((?<=[.!?])\s+)", block)
        sentences = parts[0::2]
        for i in range(0, len(sentences) - 1, 2):
            sentences[i], sentences[i + 1] = sentences[i + 1], sentences[i]
        parts[0::2] = sentences
        blocks[b] = "".join(parts)
    reordered = "".join(blocks)

    def _substitute(match: "re.Match[str]") -> str:
        word = match.group(0)
        replacement = _G2B_WORD_SUBSTITUTIONS[word.lower()]
        if word[0].isupper():
            replacement = replacement[0].upper() + replacement[1:]
        return replacement

    return _G2B_SUBSTITUTION_PATTERN.sub(_substitute, reordered)


def _compute_g2b_paraphrase_data(client) -> tuple[list[float], list[float], dict]:
    """
    G2b leg: _compute_g2_q_values's machinery with (a) the Tier-18
    uniformity features enabled for the WHOLE leg — baselines and scoring
    alike, holdout and impostor alike, so both sides of the comparison are
    measured by the same instrument and no baseline is built with tier-18
    pinned at 0.5 while its submissions carry real values — and (b) the
    ai_*.txt impostors run through _paraphrase_proxy (the spec's G2b row
    scopes the paraphrase to the ai_*.txt essays; Eryxias is G2's concern).

    Fresh demo:gate_g2b_* sids keep the uniformity-enabled profiles this leg
    creates in the shared :memory: store from ever being scored by another
    leg. Returns (holdout_q, paraphrased_impostor_q, leg_stats); raises
    RuntimeError via _require_healthy_leg on an unhealthy leg, which
    run_all() renders as a failed ERROR-(machinery) G2b result.
    """
    holdout_q: list[float] = []
    paraphrased_impostor_q: list[float] = []
    n_holdout_errors = 0
    n_impostor_errors = 0
    n_null_typicality = 0

    plato_dialogues = _load_plato_texts_by_dialogue()
    ai_corpus_dir = _ROOT / "validation" / "corpus"
    ai_files = sorted(ai_corpus_dir.glob("ai_*.txt"))

    with _uniformity_features_enabled():
        for dialogue, chunks in plato_dialogues.items():
            if "eryxias" in dialogue or len(chunks) < 5:
                continue
            sid = f"demo:gate_g2b_{dialogue}"
            baseline_failed = False
            for chunk in chunks[:-1]:
                r = client.post(
                    f"/students/{sid}/baseline",
                    json={"text": chunk, "provenance": "verified"},
                )
                if r.status_code != 200:
                    baseline_failed = True
            if baseline_failed:
                # A fold whose baseline is known incomplete must not be
                # scored — see _score_corpus_for_g1's identical convention.
                n_holdout_errors += 1
                continue
            r = client.post(
                f"/students/{sid}/score",
                json={"text": chunks[-1], "submission_id": f"{dialogue}_holdout"},
            )
            if r.status_code == 200:
                payload = r.json()
                p_far_val = payload.get("typicality_p_far")
                p_central_val = payload.get("typicality_p_central")
                if p_far_val is not None and p_central_val is not None:
                    holdout_q.append(min(p_far_val, p_central_val))
                else:
                    n_null_typicality += 1
            else:
                n_holdout_errors += 1

        reference_dialogues = [
            c
            for name, chunks in plato_dialogues.items()
            if "eryxias" not in name
            for c in chunks
        ][:20]
        sid = "demo:gate_g2b_impostor_reference"
        n_reference_baseline_errors = 0
        for chunk in reference_dialogues:
            r = client.post(
                f"/students/{sid}/baseline", json={"text": chunk, "provenance": "verified"}
            )
            if r.status_code != 200:
                n_reference_baseline_errors += 1
        if n_reference_baseline_errors:
            # Same reasoning as G2's impostor leg (_compute_g2_q_values):
            # ONE shared reference pool is reused for every paraphrased
            # impostor score in this leg, so a single failed baseline
            # upload poisons all of them, not just one fold — "skip and
            # count" would routinely stay under _require_healthy_leg's 10%
            # threshold while still contaminating every paraphrased_impostor_q
            # value. Raise immediately instead; run_all()'s existing
            # try/except around _compute_g2b_paraphrase_data already
            # converts this to a G2b "ERROR (machinery)" result.
            raise RuntimeError(
                f"G2b impostor leg: {n_reference_baseline_errors}/{len(reference_dialogues)} "
                "shared reference-pool baseline uploads failed — every paraphrased-impostor "
                "score in this leg would be computed against a poisoned shared reference"
            )
        for path in ai_files:
            paraphrased = _paraphrase_proxy(path.read_text(encoding="utf-8"))
            r = client.post(
                f"/students/{sid}/score",
                json={"text": paraphrased, "submission_id": f"g2b_{path.stem}"},
            )
            if r.status_code == 200:
                payload = r.json()
                p_far_val = payload.get("typicality_p_far")
                p_central_val = payload.get("typicality_p_central")
                if p_far_val is not None and p_central_val is not None:
                    paraphrased_impostor_q.append(min(p_far_val, p_central_val))
                else:
                    n_null_typicality += 1
            else:
                n_impostor_errors += 1

    _require_healthy_leg(
        "G2b holdout leg", n_success=len(holdout_q), n_errors=n_holdout_errors
    )
    _require_healthy_leg(
        "G2b paraphrased-impostor leg",
        n_success=len(paraphrased_impostor_q),
        n_errors=n_impostor_errors,
    )
    leg_stats = {
        "n_holdout": len(holdout_q),
        "n_paraphrased_impostors": len(paraphrased_impostor_q),
        "n_ai_files": len(ai_files),
        "n_holdout_scoring_errors": n_holdout_errors,
        "n_impostor_scoring_errors": n_impostor_errors,
        "n_null_typicality_skipped": n_null_typicality,
        "uniformity_enabled_during_leg": True,
    }
    return holdout_q, paraphrased_impostor_q, leg_stats


# G6 sample-size policy: a per-group rate from fewer than one author's worth
# of essays (5) is noise, so the gate SKIPs loudly below that; the plan's
# thin-coverage note (~20 per group) becomes a low-sample warning in detail,
# since today's manifest tops out at 15 native / 10 non-native.
_G6_MIN_PER_GROUP = 5
_G6_WARN_PER_GROUP = 20


def _compute_g6_fairness_data(client) -> GateResult:
    """
    G6 leg: score every native_english-annotated AUTHENTIC entry in
    validation/manifest.json leave-one-out within its author (baseline =
    the author's other annotated essays), read typicality_p_central off each
    response, threshold it against NO_ACTION_CENTRAL_THRESHOLD to get the
    per-entry too-uniform flag, and compare per-group flagged rates via
    evaluate_g6_fairness. Runs with the Tier-18 uniformity features enabled
    (same guarded window as G2b) because G6 exists to gate that family's
    fairness before it leaves DISABLED_FEATURE_GROUPS (spec §4/§8).

    Bridging (per the plan's Interfaces note): validation/benchmark/
    bias_slicer.slice_by and validation/bias_analysis._welch_t_test are
    called DIRECTLY on this leg's results — run_bias_analysis's dict-based
    input shape doesn't match bias_slicer's ScoringResult-based shape, so
    the gate constructs real ScoringResult rows itself. Both bridges are
    attach-only context in detail; the verdict is the 2x flagged-rate ratio.

    Returns the finished GateResult (evaluate/skip dispatch lives here, next
    to the data realities that decide it). Raises RuntimeError via
    _require_healthy_leg on an unhealthy scoring leg — a 4xx-riddled leg is
    a machinery failure, not "insufficient data". Folds whose only baseline
    failures were Phase-8 drift-gate holds (202/409) are the exception:
    they are skipped and counted (n_drift_rejected_folds in detail) but
    excluded from that health check — same carve-out as G5's shuffled leg;
    see the comment at the _require_healthy_leg call site for the
    2026-08-13 diagnosis that forced this.
    """
    import json as _json
    import time
    from dataclasses import asdict as _asdict

    import numpy as np

    from original.constants import TIER18_CODES
    from original.quantum.typicality import NO_ACTION_CENTRAL_THRESHOLD
    from validation.benchmark.bias_slicer import slice_by
    from validation.bias_analysis import _welch_t_test
    from validation.calibration import ScoringResult
    from validation.manifest_schema import AuthorshipLabel

    manifest_path = _ROOT / "validation" / "manifest.json"
    corpus_dir = _ROOT / "validation" / "corpus"
    manifest = _json.loads(manifest_path.read_text())
    entries = [
        e
        for e in manifest["entries"]
        if e.get("native_english") is not None and e.get("label") == "authentic"
    ]
    if not entries:
        return _g6_insufficient_data_result(
            "validation/manifest.json has no authentic entries with a "
            "native_english annotation",
            n_native_scored=0,
            n_non_native_scored=0,
        )

    by_author: dict[str, list[dict]] = {}
    for entry in entries:
        by_author.setdefault(entry["author_id"], []).append(entry)

    results_by_group: dict[bool, list[dict]] = {True: [], False: []}
    per_group_features: dict[bool, list[dict[str, float]]] = {True: [], False: []}
    scoring_rows: list[ScoringResult] = []
    n_errors = 0
    n_drift_rejected = 0
    n_null_typicality = 0

    with _uniformity_features_enabled():
        for author_id, author_entries in sorted(by_author.items()):
            if len(author_entries) < 3:
                # Typicality needs >= 2 LOO baseline distances, so an author
                # needs >= 3 annotated essays for a LOO fold to carry signal.
                continue
            for held_out_idx, held_out in enumerate(author_entries):
                sid = f"demo:gate_g6_{author_id}_{held_out_idx}"
                baseline_failed = False
                # True iff every failing baseline response was a Phase-8
                # drift-gate hold (202/409) — same rule and rationale as
                # _score_corpus_for_g1's baseline_drift_only.
                baseline_drift_only = True
                for i, other in enumerate(author_entries):
                    if i == held_out_idx:
                        continue
                    r = client.post(
                        f"/students/{sid}/baseline",
                        json={
                            "text": (corpus_dir / other["filename"]).read_text(
                                encoding="utf-8"
                            ),
                            "provenance": "verified",
                        },
                    )
                    if r.status_code != 200:
                        baseline_failed = True
                        if r.status_code not in (202, 409):
                            baseline_drift_only = False
                if baseline_failed:
                    # A fold whose baseline is known incomplete must not be
                    # scored — see _score_corpus_for_g1's identical
                    # convention.
                    n_errors += 1
                    if baseline_drift_only:
                        n_drift_rejected += 1
                    continue
                t0 = time.perf_counter()
                r = client.post(
                    f"/students/{sid}/score",
                    json={
                        "text": (corpus_dir / held_out["filename"]).read_text(
                            encoding="utf-8"
                        ),
                        "submission_id": f"g6_{held_out['filename']}",
                    },
                )
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                if r.status_code != 200:
                    n_errors += 1
                    continue
                payload = r.json()
                p_central = payload.get("typicality_p_central")
                typicality_n = int(payload.get("typicality_n", 0))
                if p_central is None:
                    # "No signal for this sample", not an error — see
                    # _compute_g2_q_values's response-shape note.
                    n_null_typicality += 1
                    continue
                results_by_group[bool(held_out["native_english"])].append(
                    {
                        "filename": held_out["filename"],
                        "p_central": float(p_central),
                        "typicality_n": typicality_n,
                        "flagged": p_central <= NO_ACTION_CENTRAL_THRESHOLD,
                    }
                )
                tier18_values = {
                    c: float(payload["feature_vector"][c]) for c in TIER18_CODES
                }
                per_group_features[bool(held_out["native_english"])].append(tier18_values)
                scoring_rows.append(
                    ScoringResult(
                        filename=held_out["filename"],
                        author_id=author_id,
                        label=AuthorshipLabel.AUTHENTIC,
                        deviation_score=float(
                            payload["authorship"]["deviation_score"]
                        ),
                        authorship_probability=float(
                            payload["authorship"]["authorship_probability"]
                        ),
                        recommended_action=payload["recommendation"]["action"],
                        is_same_author=True,
                        word_count=int(held_out.get("word_count", 0)),
                        scoring_time_ms=elapsed_ms,
                    )
                )

    n_scored = sum(len(v) for v in results_by_group.values())
    # Drift-held folds (every failing upload 202/409) are excluded from the
    # machinery health check: they are the Phase-8 admission gate holding
    # genuine same-author uploads on heterogeneous real prose, not scoring
    # failures. 2026-08-13 strict run: 56/139 folds (>10% -> permanent
    # ERROR) traced entirely to drift holds after the 2026-08-08 seminary
    # corpus growth — an in-process check_drift simulation reproduces the
    # count exactly (7 distinct held files, magnitudes 0.2512-0.3333 vs the
    # 0.25 anchor threshold). The counts still travel in detail below, and
    # the per-group minimums keep a drift-gutted sample from being quoted.
    _require_healthy_leg(
        "G6 native_english leg",
        n_success=n_scored,
        n_errors=n_errors - n_drift_rejected,
    )

    _g6_drift_detail = {
        "n_scoring_errors": n_errors,
        "n_genuine_scoring_errors": n_errors - n_drift_rejected,
        "n_drift_rejected_folds": n_drift_rejected,
    }
    n_native = len(results_by_group[True])
    n_non_native = len(results_by_group[False])
    if n_native < _G6_MIN_PER_GROUP or n_non_native < _G6_MIN_PER_GROUP:
        return _g6_insufficient_data_result(
            _g6_short_group_message(n_native, n_non_native, _G6_MIN_PER_GROUP),
            n_native_scored=n_native,
            n_non_native_scored=n_non_native,
            extra_detail=_g6_drift_detail,
        )

    # The vacuous-pass guard: on an unreachable-threshold sample (e.g. 5
    # essays/author LOO -> typicality_n=4 everywhere), a 0% flagged rate in
    # both groups is structural, not evidence of fairness — check this
    # AFTER the short-group check (an unreachable threshold on a
    # healthy-sized sample is a more specific diagnosis than "insufficient
    # data") but BEFORE computing the flagged rates the rest of this
    # function would otherwise treat as a real measurement.
    reachability_skip = _g6_reachability_precheck(
        results_by_group,
        NO_ACTION_CENTRAL_THRESHOLD,
        n_native_scored=n_native,
        n_non_native_scored=n_non_native,
        extra_detail=_g6_drift_detail,
    )
    if reachability_skip is not None:
        return reachability_skip

    native_fpr = sum(1 for x in results_by_group[True] if x["flagged"]) / n_native
    non_native_fpr = (
        sum(1 for x in results_by_group[False] if x["flagged"]) / n_non_native
    )

    # Bridged context (attach-only, never gated): the standard bias-audit
    # slice on deviation scores, and Welch's t on the p_central samples the
    # verdict actually thresholds.
    manifest_lookup = {e["filename"]: e for e in entries}
    bias_slices = [
        _asdict(s)
        for s in slice_by(scoring_rows, "native_english", manifest_lookup=manifest_lookup)
    ]
    welch = _asdict(
        _welch_t_test(
            np.array([x["p_central"] for x in results_by_group[True]]),
            np.array([x["p_central"] for x in results_by_group[False]]),
            "native_english=true",
            "native_english=false",
        )
    )

    uniformity_summary = _uniformity_slice_summary(per_group_features)

    informational = {
        "n_native_scored": n_native,
        "n_non_native_scored": n_non_native,
        **_g6_drift_detail,
        "drift_rejected_note": (
            "folds dropped because the Phase-8 drift gate held a genuine "
            "same-author baseline upload (202/409) — admission control, "
            "not machinery failure; excluded from the >10% health check. "
            "NOTE the surviving sample under-represents the most "
            "heterogeneous authors (2026-08-13: seminary_09 lost all 16 "
            "folds), so read the per-group rates with that composition "
            "shift in mind."
        ),
        "n_null_typicality_skipped": n_null_typicality,
        "flag_rule": f"typicality_p_central <= {NO_ACTION_CENTRAL_THRESHOLD}",
        "uniformity_enabled_during_leg": True,
        "bias_slices_deviation_score": bias_slices,
        "welch_t_on_p_central": welch,
        "uniformity_slice": uniformity_summary,
    }
    if n_native < _G6_WARN_PER_GROUP or n_non_native < _G6_WARN_PER_GROUP:
        informational["low_sample_warning"] = (
            f"fewer than {_G6_WARN_PER_GROUP} scored entries per group "
            f"(native={n_native}, non_native={n_non_native}) — the manifest's "
            "native_english coverage is thin (25/807 entries annotated); "
            "treat the ratio as a screening number, not a precise estimate"
        )
    return evaluate_g6_fairness(
        native_fpr,
        non_native_fpr,
        informational=informational,
        welch_effect_magnitude=welch["effect_magnitude"],
        welch_cohens_d=welch["cohens_d"],
    )


def _compute_g6_fairness_data_pooled(client) -> GateResult:
    """Pooled-calibration variant of _compute_g6_fairness_data: same corpus,
    same per-author LOO fold structure, same Tier-18 uniformity window, same
    bias-audit bridging -- the only change is that each held-out fold's
    typicality band comes from original.quantum.scoring.score() called
    DIRECTLY (typicality_pooled_calibration=True, pooled_states = every
    OTHER author's own pool-reference state) instead of the live /score
    endpoint, for the same reason _score_corpus_for_g1_pooled bypasses it
    (original/routers/students_scoring.py never threads pooled_states into
    quantum_score() -- see that function's docstring for the full
    verification).

    No cross-corpus segregation is needed here, unlike G1: every entry in
    this corpus comes from _load_g6_native_english_texts's single
    homogeneous seminary population (5 authors, 5 essays each -- see the
    module docstring / Task 9 brief), so pooling across every OTHER author
    is the correct scope by construction, not an approximation.
    _pool_peers_for_entity is still reused (with every author mapped to one
    constant group label) purely to inherit its already-tested
    "always exclude the entity itself" guarantee from a single code path
    shared with G1's real segregation logic, rather than reimplementing
    self-exclusion here.
    """
    import json as _json
    import time
    from dataclasses import asdict as _asdict
    from dataclasses import replace as _replace

    import numpy as np

    from original import store
    from original.constants import TIER18_CODES
    from original.features.pipeline import extract_features, feature_vector
    from original.quantum.scoring import ScoringConfig
    from original.quantum.scoring import score as quantum_score
    from original.quantum.typicality import NO_ACTION_CENTRAL_THRESHOLD
    from validation.benchmark.bias_slicer import slice_by
    from validation.bias_analysis import _welch_t_test
    from validation.calibration import ScoringResult
    from validation.manifest_schema import AuthorshipLabel

    manifest_path = _ROOT / "validation" / "manifest.json"
    corpus_dir = _ROOT / "validation" / "corpus"
    manifest = _json.loads(manifest_path.read_text())
    entries = [
        e
        for e in manifest["entries"]
        if e.get("native_english") is not None and e.get("label") == "authentic"
    ]
    if not entries:
        return _g6_insufficient_data_result(
            "validation/manifest.json has no authentic entries with a "
            "native_english annotation",
            n_native_scored=0,
            n_non_native_scored=0,
        )

    by_author: dict[str, list[dict]] = {}
    for entry in entries:
        by_author.setdefault(entry["author_id"], []).append(entry)

    # Single homogeneous group -- see the docstring above.
    group_of = {author_id: "g6" for author_id in by_author}
    base_config = _replace(ScoringConfig.from_env(), typicality_pooled_calibration=True)

    results_by_group: dict[bool, list[dict]] = {True: [], False: []}
    per_group_features: dict[bool, list[dict[str, float]]] = {True: [], False: []}
    scoring_rows: list[ScoringResult] = []
    n_errors = 0
    n_drift_rejected = 0
    n_null_typicality = 0
    calibration_mode_counts: dict[str, int] = {"pooled": 0, "self": 0, "none": 0}

    with _uniformity_features_enabled():
        # One full-baseline pool-reference state per author (same >= 3
        # participation bar the LOO loop below applies), built BEFORE any
        # fold is scored, so every fold's pool is the fixed "every other
        # author" set -- see _build_pool_reference_states's docstring for
        # why a peer's reference is never leave-one-out reduced.
        pool_reference_states: dict[str, object] = {}
        n_poolref_attempts = 0
        n_poolref_errors = 0
        for author_id, author_entries in sorted(by_author.items()):
            if len(author_entries) < 3:
                continue
            poolref_sid = f"demo:gate_g6pooled_{author_id}_poolref"
            for entry in author_entries:
                n_poolref_attempts += 1
                r = client.post(
                    f"/students/{poolref_sid}/baseline",
                    json={
                        "text": (corpus_dir / entry["filename"]).read_text(encoding="utf-8"),
                        "provenance": "verified",
                    },
                )
                if r.status_code != 200:
                    n_poolref_errors += 1
            state = store.get(poolref_sid)
            if state is not None:
                pool_reference_states[author_id] = state
        _require_healthy_leg(
            "G6 pooled pool-reference build",
            n_success=n_poolref_attempts - n_poolref_errors,
            n_errors=n_poolref_errors,
        )

        for author_id, author_entries in sorted(by_author.items()):
            if len(author_entries) < 3:
                continue
            peer_states = _pool_peers_for_entity(author_id, group_of, pool_reference_states)
            for held_out_idx, held_out in enumerate(author_entries):
                sid = f"demo:gate_g6pooled_{author_id}_{held_out_idx}"
                baseline_failed = False
                # Same drift-hold carve-out as _compute_g6_fairness_data.
                baseline_drift_only = True
                for i, other in enumerate(author_entries):
                    if i == held_out_idx:
                        continue
                    r = client.post(
                        f"/students/{sid}/baseline",
                        json={
                            "text": (corpus_dir / other["filename"]).read_text(
                                encoding="utf-8"
                            ),
                            "provenance": "verified",
                        },
                    )
                    if r.status_code != 200:
                        baseline_failed = True
                        if r.status_code not in (202, 409):
                            baseline_drift_only = False
                if baseline_failed:
                    n_errors += 1
                    if baseline_drift_only:
                        n_drift_rejected += 1
                    continue

                own_state = store.get(sid)
                if own_state is None:
                    n_errors += 1
                    continue

                held_out_text = (corpus_dir / held_out["filename"]).read_text(
                    encoding="utf-8"
                )
                feat_dict = extract_features(held_out_text)
                vec = feature_vector(held_out_text)

                t0 = time.perf_counter()
                result = quantum_score(
                    state=own_state,
                    submission_vector=vec,
                    feature_dict=feat_dict,
                    submission_id=f"g6pooled_{held_out['filename']}",
                    scoring_config=base_config,
                    pooled_states=peer_states,
                    student_id=sid,
                )
                elapsed_ms = (time.perf_counter() - t0) * 1000.0

                mode = result.typicality_calibration or "none"
                calibration_mode_counts[mode] = calibration_mode_counts.get(mode, 0) + 1
                p_central = result.typicality_p_central
                typicality_n = int(result.typicality_n)
                if p_central is None:
                    n_null_typicality += 1
                    continue
                results_by_group[bool(held_out["native_english"])].append(
                    {
                        "filename": held_out["filename"],
                        "p_central": float(p_central),
                        "typicality_n": typicality_n,
                        "flagged": p_central <= NO_ACTION_CENTRAL_THRESHOLD,
                    }
                )
                tier18_values = {c: float(feat_dict[c]) for c in TIER18_CODES if c in feat_dict}
                per_group_features[bool(held_out["native_english"])].append(tier18_values)
                scoring_rows.append(
                    ScoringResult(
                        filename=held_out["filename"],
                        author_id=author_id,
                        label=AuthorshipLabel.AUTHENTIC,
                        deviation_score=float(result.authorship.deviation_score),
                        authorship_probability=float(result.authorship.authorship_probability),
                        recommended_action=result.recommendation.action,
                        is_same_author=True,
                        word_count=int(held_out.get("word_count", 0)),
                        scoring_time_ms=elapsed_ms,
                    )
                )

    n_scored = sum(len(v) for v in results_by_group.values())
    # Drift-held folds excluded from the machinery bar — same carve-out and
    # rationale as _compute_g6_fairness_data's health check above.
    _require_healthy_leg(
        "G6 pooled native_english leg",
        n_success=n_scored,
        n_errors=n_errors - n_drift_rejected,
    )

    n_native = len(results_by_group[True])
    n_non_native = len(results_by_group[False])
    if n_native < _G6_MIN_PER_GROUP or n_non_native < _G6_MIN_PER_GROUP:
        return _g6_insufficient_data_result(
            _g6_short_group_message(n_native, n_non_native, _G6_MIN_PER_GROUP),
            n_native_scored=n_native,
            n_non_native_scored=n_non_native,
            extra_detail={
                "calibration_mode_counts": calibration_mode_counts,
                "n_scoring_errors": n_errors,
                "n_genuine_scoring_errors": n_errors - n_drift_rejected,
                "n_drift_rejected_folds": n_drift_rejected,
            },
        )

    reachability_skip = _g6_reachability_precheck(
        results_by_group,
        NO_ACTION_CENTRAL_THRESHOLD,
        n_native_scored=n_native,
        n_non_native_scored=n_non_native,
        extra_detail={
            "n_scoring_errors": n_errors,
            "n_genuine_scoring_errors": n_errors - n_drift_rejected,
            "n_drift_rejected_folds": n_drift_rejected,
        },
    )
    if reachability_skip is not None:
        reachability_skip.detail["calibration_mode_counts"] = calibration_mode_counts
        return reachability_skip

    native_fpr = sum(1 for x in results_by_group[True] if x["flagged"]) / n_native
    non_native_fpr = (
        sum(1 for x in results_by_group[False] if x["flagged"]) / n_non_native
    )

    manifest_lookup = {e["filename"]: e for e in entries}
    bias_slices = [
        _asdict(s)
        for s in slice_by(scoring_rows, "native_english", manifest_lookup=manifest_lookup)
    ]
    welch = _asdict(
        _welch_t_test(
            np.array([x["p_central"] for x in results_by_group[True]]),
            np.array([x["p_central"] for x in results_by_group[False]]),
            "native_english=true",
            "native_english=false",
        )
    )

    uniformity_summary = _uniformity_slice_summary(per_group_features)

    informational = {
        "n_native_scored": n_native,
        "n_non_native_scored": n_non_native,
        "n_scoring_errors": n_errors,
        "n_genuine_scoring_errors": n_errors - n_drift_rejected,
        "n_drift_rejected_folds": n_drift_rejected,
        "n_null_typicality_skipped": n_null_typicality,
        "flag_rule": f"typicality_p_central <= {NO_ACTION_CENTRAL_THRESHOLD}",
        "uniformity_enabled_during_leg": True,
        "calibration_mode": "pooled (direct score() call -- see docstring)",
        "calibration_mode_counts": calibration_mode_counts,
        "bias_slices_deviation_score": bias_slices,
        "welch_t_on_p_central": welch,
        "uniformity_slice": uniformity_summary,
    }
    if n_native < _G6_WARN_PER_GROUP or n_non_native < _G6_WARN_PER_GROUP:
        informational["low_sample_warning"] = (
            f"fewer than {_G6_WARN_PER_GROUP} scored entries per group "
            f"(native={n_native}, non_native={n_non_native}) — the manifest's "
            "native_english coverage is thin (25/807 entries annotated); "
            "treat the ratio as a screening number, not a precise estimate"
        )
    return evaluate_g6_fairness(
        native_fpr,
        non_native_fpr,
        informational=informational,
        welch_effect_magnitude=welch["effect_magnitude"],
        welch_cohens_d=welch["cohens_d"],
    )


def _compute_g4_group_means(
    plato_texts: dict[str, list[str]] | None = None,
    sid: str = "demo:gate_g4_early_baseline",
    score_early_loo: bool = False,
    client=None,
) -> tuple[dict[str, float], dict[str, int]]:
    """
    `client` defaults to a fresh real TestClient (production behaviour,
    unchanged); tests may inject a fake one scoped to what this function
    calls (.post(url, json=...) -> an object with .status_code/.json()) to
    unit-test the early-baseline health check below without standing up the
    real app.

    Defaults reproduce the real G4 leg exactly. run_g5() passes a
    label-shuffled `plato_texts` dict plus a DIFFERENT `sid` per draw: the
    store is a process-wide :memory: database, so reusing the real G4 sid on
    a later call would silently stack the shuffled early-group baselines on
    top of the real ones instead of starting a fresh student.

    score_early_loo (G5's shuffled draws pass True): with the default False,
    every early chunk is scored against a baseline that CONTAINS it, so the
    early group is near-guaranteed the lowest mean by construction — even
    under shuffled labels — and "monotone" degenerates to the single
    comparison P(middle <= late) ~= 1/2 per draw, which no majority-of-K
    vote can improve (at p=0.5, majority-of-3 is still 0.5). With True, the
    early chunks are scored held-out via 2-fold cross-fit: the group is
    split into alternating halves, and each half is scored against a fresh
    student (sid "{sid}_loo_a"/"{sid}_loo_b") whose baseline is the OTHER
    half — so no chunk is ever scored against a baseline containing it, and
    under the null all three groups' scores are draws from (approximately —
    the cross-fit baseline is half-sized, but deviation_score is
    self-normalized against the profile's own spread, so baseline size
    barely shifts its distribution) the same distribution. The three group
    means become exchangeable, P(a draw comes out monotone by chance) drops
    to ~1/6, and majority-of-3 non-monotone detects a genuine null with
    ~0.93 probability. Cross-fit rather than per-chunk LOO is a cost
    decision, not a statistical one: the shuffled early group runs ~100
    chunks, so per-chunk LOO would need E*(E-1) ~= 9,900 baseline uploads
    per draw (hours of feature extraction), while cross-fit re-uploads each
    early chunk exactly once (~100 posts) and leaves the score-call count
    unchanged. The REAL G4 leg keeps False: there, early-in-baseline is the
    intended anchor semantics ("distance from the early-period profile").

    Returns (group_means, {"n_scored": int, "n_errors": int}); the stats let
    G5 distinguish "genuinely non-monotone" from "NaN means because every
    score call 4xx'd" (see _require_healthy_leg). The real G4 evaluator
    ignores them.
    """
    from validation.plato.chronology import GROUP_NAMES, ranked

    dialogues = ranked()
    if plato_texts is None:
        plato_texts = _load_plato_texts_by_dialogue()
    groups = {"early": [], "middle": [], "late": []}
    for d in dialogues:
        if d.group is None:
            continue  # excluded from chronology (e.g. Eryxias, spurious=True)
        group_key = GROUP_NAMES[d.group]
        groups[group_key].extend(plato_texts.get(f"plato_{d.slug}", []))
    # Baseline built from the "early" group; score middle and late against it.
    if client is None:
        from fastapi.testclient import TestClient

        import run as _run_module  # repo-root run.py — see run_all()'s identical import

        client = TestClient(_run_module.load_legacy_demo_app())
    n_baseline_errors = 0
    for chunk in groups["early"]:
        r = client.post(
            f"/students/{sid}/baseline", json={"text": chunk, "provenance": "verified"}
        )
        if r.status_code != 200:
            n_baseline_errors += 1
    # A dropped upload here silently shrinks the early-group baseline that
    # middle/late (and, with score_early_loo, early's own cross-fit halves)
    # are scored against, without touching anything on disk — see
    # _corpus_fingerprint's docstring for the reproducibility bug this class
    # of defect was traced to for G2. _require_healthy_leg fails loudly
    # instead of letting that pass unnoticed.
    _require_healthy_leg(
        "G4 early baseline upload",
        n_success=len(groups["early"]) - n_baseline_errors,
        n_errors=n_baseline_errors,
    )

    means = {}
    n_scored = 0
    n_errors = 0
    for group_key in ("early", "middle", "late"):
        devs = []
        if group_key == "early" and score_early_loo:
            early_chunks = groups["early"]
            half_a, half_b = early_chunks[0::2], early_chunks[1::2]
            for half_tag, held_out, baseline_pool in (
                ("a", half_a, half_b),
                ("b", half_b, half_a),
            ):
                loo_sid = f"{sid}_loo_{half_tag}"
                n_half_baseline_errors = 0
                for other in baseline_pool:
                    r = client.post(
                        f"/students/{loo_sid}/baseline",
                        json={"text": other, "provenance": "verified"},
                    )
                    if r.status_code != 200:
                        n_half_baseline_errors += 1
                # Same shared-sub-pool reasoning as the early-baseline check
                # above, at half-scale: baseline_pool is reused for every
                # held_out chunk scored in THIS half, so a dropped upload
                # here undersizes every one of that half's scores, not just
                # one fold.
                _require_healthy_leg(
                    f"G4 cross-fit baseline upload ({half_tag})",
                    n_success=len(baseline_pool) - n_half_baseline_errors,
                    n_errors=n_half_baseline_errors,
                )
                for chunk in held_out:
                    r = client.post(
                        f"/students/{loo_sid}/score",
                        json={"text": chunk, "submission_id": "early_loo"},
                    )
                    if r.status_code == 200:
                        devs.append(r.json()["authorship"]["deviation_score"])
                    else:
                        n_errors += 1
        else:
            for chunk in groups[group_key]:
                r = client.post(
                    f"/students/{sid}/score", json={"text": chunk, "submission_id": group_key}
                )
                if r.status_code == 200:
                    devs.append(r.json()["authorship"]["deviation_score"])
                else:
                    n_errors += 1
        n_scored += len(devs)
        means[group_key] = sum(devs) / len(devs) if devs else float("nan")
    return means, {"n_scored": n_scored, "n_errors": n_errors}


# ── G7 — cross-topic orchestration ─────────────────────────────────────────────
#
# Drives the leave-one-genre-out corpus in validation/genre_crossgenre_2026-08/
# and hands the reduced numbers to evaluate_g7_cross_topic_fpr.
#
# That corpus's raw text is NOT committed (the C.S. Lewis and G.K. Chesterton
# editions used are still under US/UK copyright), and neither are the cached
# vectors it derives. So on a fresh checkout this gate cannot be measured at
# all. It is still wired into run_all(): an ABSENT gate reads to the next
# person as "topic invariance is covered by the suite", which is exactly the
# claim that must not be made silently. Instead it reports a loud
# "uninformative" skip naming the command that regenerates the corpus —
# the same honest-instrument convention _g6_insufficient_data_result uses.

_G7_CORPUS_DIRNAME = "genre_crossgenre_2026-08"

_G7_REMEDIATION = (
    "regenerate the cached corpus: fetch the texts listed in "
    "validation/genre_crossgenre_2026-08/clean_corpus.py's MANIFEST, then run "
    "`python validation/genre_crossgenre_2026-08/extract_vectors.py` (~10 min "
    "for 560 chunks). Raw text is deliberately not committed — the editions "
    "are still under copyright."
)


def _g7_skip_result(
    missing: str,
    *,
    reason: str = "corpus unavailable",
    extra_detail: dict | None = None,
) -> GateResult:
    """
    G7's loud can't-measure result. Never a silent pass: passed=False with a
    current_value that is unmistakably "no verdict", and a detail that says
    what was missing and how to fix it. verdict="uninformative" rather than
    "fail" because the underlying data simply cannot support a verdict either
    way — the same distinction _g6_insufficient_data_result draws against
    _machinery_error_result's genuine-bug case.
    """
    detail = dict(extra_detail or {})
    detail.update({"missing": missing, "remediation": _G7_REMEDIATION})
    return GateResult(
        name="G7",
        passed=False,
        verdict="uninformative",
        criterion=_G7_CRITERION,
        current_value=f"SKIPPED ({reason}): {missing}",
        detail=detail,
    )


def _g7_make_state(records: list[dict], label: str):
    """StudentState from cached vectors — action_mode_sweep.py's make_state.
    text="" throughout: these baselines are vectors, never re-extracted."""
    from original.quantum.state import BaselineSample, StudentState

    state = StudentState(student_id=label)
    for r in records:
        state.add_sample(
            BaselineSample(
                text="",
                vector=r["vector"],
                provenance="proctored",
                auth_weight=1.0,
                # .get(), matching every sibling helper. The caller already
                # refuses a corpus with genre-less genuine records, so these
                # are belt-and-braces — but a bare r["genre"] here would turn
                # a malformed corpus into a G7 MACHINERY error, which reads
                # as "the gate is broken" rather than "the corpus is".
                assignment=r.get("chunk_id", ""),
                genre=r.get("genre", ""),
            )
        )
    return state


def _g7_auc(genuine_devs: list, impostor_devs: list) -> float | None:
    """sweep_harness.py's auc_or_none: genuine labelled 0, impostor 1, so an
    AUC below 0.5 means the ranking is INVERTED (genuine scoring more
    anomalous than a different author) — the defect G7's third leg exists to
    detect. Returns None rather than a number whenever the AUC is undefined
    (a missing score, one empty side, or a single-class label vector)."""
    if not genuine_devs or not impostor_devs:
        return None
    scores = list(genuine_devs) + list(impostor_devs)
    if any(x is None for x in scores):
        return None
    try:
        from sklearn.metrics import roc_auc_score
    except ImportError:
        return None
    labels = [0] * len(genuine_devs) + [1] * len(impostor_devs)
    try:
        return float(roc_auc_score(labels, scores))
    except ValueError:
        return None


def _g7_score_records(
    state,
    records: list[dict],
    config,
    impostor_stats,
    baseline_texts: list[str],
    texts_by_chunk: dict[str, str],
) -> tuple[list[str], list, int]:
    """
    Score one side of one fold. Returns (actions, deviation_scores,
    n_inflation_fired).

    The manifest is the load-bearing part. Topic-variance inflation reads
    `manifest["topic"]["baseline_distance"]` and does nothing at all without
    it (quantum/scoring.py:_topic_inflation_vector returns None on a missing
    manifest), so a fold scored the way action_mode_sweep.py scores — vectors
    only, no manifest — can NEVER exercise the mechanism G7 is meant to judge.
    The cached vectors_meta.json does not carry text, so this reaches for the
    optional chunks.json beside it; when that is absent, no manifest is built,
    inflation cannot fire, and the fire-rate guard in
    evaluate_g7_cross_topic_fpr is what stops the resulting numbers from being
    quoted as evidence about the correction.
    """
    from original.constants import ALL_FEATURE_CODES
    from original.quantum.scoring import score

    actions: list[str] = []
    deviations: list = []
    n_fired = 0
    n_topic_usable = 0
    for r in records:
        vec = r["vector"]
        # strict=True is belt-and-braces: _compute_g7_cross_topic_data already
        # rejects a cache whose width doesn't match FEATURE_DIM, so this can
        # only fire if a caller reaches this helper directly. Silent zip
        # truncation here would build a partial feature dict.
        fdict = {code: float(v) for code, v in zip(ALL_FEATURE_CODES, vec, strict=True)}
        manifest = None
        text = texts_by_chunk.get(r.get("chunk_id", ""))
        if text and baseline_texts:
            from original.context.resolvers import resolve_topic

            manifest = {"topic": resolve_topic(text, baseline_texts)}
            # resolve_topic never raises — it returns its 0.5 sentinel with
            # degraded=True on every failure path (missing sklearn, empty
            # vocabulary from stop-word-only text, centroid underflow). A
            # degraded resolution means inflation CANNOT fire for this
            # record, so it is counted separately from "text was present":
            # the caller compares the two sides to catch a run where only
            # one of them could be corrected.
            if not (manifest["topic"] or {}).get("degraded"):
                n_topic_usable += 1
        result = score(
            state,
            vec,
            fdict,
            submission_id=r.get("chunk_id", ""),
            manifest=manifest,
            n_tokens=int(r.get("word_count") or 300),
            impostor_stats=impostor_stats,
            scoring_config=config,
        )
        actions.append(result.recommendation.action)
        deviations.append(result.authorship.deviation_score)
        if getattr(result, "topic_inflation_applied", False):
            n_fired += 1
    return actions, deviations, n_fired, n_topic_usable


def _compute_g7_cross_topic_data(
    corpus_dir=None,
    genuine_author: str = "lewis",
    impostor_author: str = "chesterton",
) -> GateResult:
    """
    Run the leave-one-genre-out measurement behind G7 and return the finished
    GateResult (an evaluation, or a loud SKIPPED result — never a silent
    pass).

    Reproduces action_mode_sweep.py's structure deliberately, because the bars
    G7 is judged against are that harness's own numbers: hold out one genre of
    the genuine author, build the baseline from every other genre, score both
    the held-out genuine chunks and a held-out impostor split through the same
    state, and average the per-genre rates unweighted.

    The impostor pool is split calibration/test by parity WITHIN each work
    (again matching the harness) so the Gaussian is fit on chunks disjoint
    from the ones scored against it, and both halves cover every work evenly.

    `null_model` is forced to "impostor": the 42.4% / 31.9% baseline was
    measured there, and validation/benchmark/reproducibility.lock_environment
    pins NULL_MODEL=none at import so the env cannot supply it. That is the
    documented pattern for a runner that studies the impostor null on purpose
    (see _SCORING_FLAG_DEFAULTS' comment naming
    validation/verify/run_null_model.py). `llr_action_mode` and
    `topic_variance_inflation` DO come from the env, so the spec's 2x2 joint
    measurement (inflation on/off x llr gate/shadow) is a matter of setting
    two variables — and the resolved configuration is recorded in detail,
    since a G7 number measured under a different one is not comparable to the
    bar.
    """
    from pathlib import Path as _Path

    corpus_dir = _Path(corpus_dir) if corpus_dir else _ROOT / "validation" / _G7_CORPUS_DIRNAME
    vectors_path = corpus_dir / "vectors.npy"
    meta_path = corpus_dir / "vectors_meta.json"

    absent = [p.name for p in (vectors_path, meta_path) if not p.exists()]
    if absent:
        return _g7_skip_result(
            f"{' and '.join(absent)} not found in {corpus_dir}",
            extra_detail={"corpus_dir": str(corpus_dir)},
        )

    import numpy as np

    vectors = np.load(vectors_path)
    meta = json.loads(meta_path.read_text())

    # Computed as early as both inputs exist, so EVERY skip from here on can
    # carry it. The reports that most need to identify the corpus snapshot
    # are exactly these ones — "the cache is inconsistent", "the cache
    # predates a feature change", "no chunks for author X" are all claims
    # about one specific state of a file that is regenerated by hand and
    # never committed.
    corpus_fingerprint = hashlib.sha256(
        (json.dumps(meta, sort_keys=True) + repr(tuple(vectors.shape))).encode("utf-8")
    ).hexdigest()[:16]
    corpus_detail = {
        "corpus_dir": str(corpus_dir),
        "corpus_fingerprint": corpus_fingerprint,
    }

    if len(meta) != len(vectors):
        return _g7_skip_result(
            f"vectors.npy has {len(vectors)} rows but vectors_meta.json has "
            f"{len(meta)} records — the cache is inconsistent",
            reason="corpus corrupt",
            extra_detail=dict(corpus_detail),
        )
    # vectors.npy is a hand-regenerated CACHE, and this repo's FEATURE_DIM has
    # been 74, 89, 96, 102 and 109 at different points. A stale cache of the
    # wrong width must never be scored: zipping it against ALL_FEATURE_CODES
    # truncates to the shorter of the two, so the run would score a partial
    # feature dict and report a plausible-looking number measured on the wrong
    # instrument. (At the density-matrix step it happens to raise instead of
    # truncating today, which is luck, not a guard — and a crash there would
    # surface as a G7 MACHINERY error, blaming the gate for a stale corpus.)
    from original.constants import FEATURE_DIM

    vector_dim = int(vectors.shape[1]) if vectors.ndim == 2 else -1
    if vector_dim != FEATURE_DIM:
        return _g7_skip_result(
            f"vectors.npy is {vector_dim}-dimensional but the feature pipeline "
            f"is now {FEATURE_DIM}-dimensional — the cache predates a feature "
            "change and would be scored against a mismatched code list",
            reason="corpus stale",
            extra_detail={
                **corpus_detail,
                "vector_dim": vector_dim,
                "expected_dim": FEATURE_DIM,
            },
        )

    records = [{**m, "vector": vectors[i]} for i, m in enumerate(meta)]

    # Optional: raw text, which is the ONLY way topic distance (and therefore
    # the inflation under test) can be computed at all. See
    # _g7_score_records' docstring.
    texts_by_chunk: dict[str, str] = {}
    chunks_path = corpus_dir / "chunks.json"
    if chunks_path.exists():
        try:
            for chunk in json.loads(chunks_path.read_text()):
                # A non-BLANK check, not a key-presence check.
                # Whitespace-only (and stop-word-only) text sends
                # resolve_topic down its degraded path, where
                # _topic_inflation_vector returns None — so counting it as
                # coverage reinstates exactly the one-sided inflation the
                # symmetry check below exists to prevent, with the check
                # itself fully satisfied.
                text = chunk.get("text")
                if chunk.get("chunk_id") and isinstance(text, str) and text.strip():
                    texts_by_chunk[chunk["chunk_id"]] = text
        except (ValueError, TypeError):
            texts_by_chunk = {}

    genuine = [r for r in records if r.get("author") == genuine_author]
    impostor = [r for r in records if r.get("author") == impostor_author]

    # A genuine record with no genre can never be HELD OUT (the fold loop
    # keys on genre), so it would sit in every fold's baseline unnoticed —
    # and _g7_make_state would then fail on the missing key, surfacing as a
    # G7 machinery error that blames the gate for a malformed corpus. This is
    # not hypothetical: multi_author_extract.py writes pa_meta.json with keys
    # ("author", "chunk_id", "word_count") and no genre at all, and that file
    # is the second hold-out direction the spec requires.
    # chunk_id is the join key for topic text AND the submission id handed to
    # score(); a record missing it cannot be matched to its text and used to
    # crash inside scoring, which surfaces as a G7 MACHINERY error blaming
    # the gate for a malformed corpus. Validated here with genre so both
    # failures read the same way.
    idless = [r for r in genuine + impostor if not r.get("chunk_id")]
    if idless:
        return _g7_skip_result(
            f"{len(idless)} of {len(genuine) + len(impostor)} records carry no "
            "chunk_id — it is the join key for topic text and the submission "
            "id passed to score(), so neither can be resolved",
            reason="corpus incomplete",
            extra_detail={**corpus_detail, "n_records_without_chunk_id": len(idless)},
        )

    genreless = [r for r in genuine if not r.get("genre")]
    if genreless:
        return _g7_skip_result(
            f"{len(genreless)} of {len(genuine)} genuine records carry no "
            "genre label — they could never be held out, so they would join "
            "every fold's baseline instead of being measured",
            reason="corpus incomplete",
            extra_detail={**corpus_detail, "n_genreless_genuine": len(genreless)},
        )

    if not genuine:
        return _g7_skip_result(
            f"no chunks for the genuine author {genuine_author!r} in {meta_path.name}",
            reason="corpus incomplete",
            extra_detail=dict(corpus_detail),
        )
    if len(impostor) < 2:
        return _g7_skip_result(
            f"{len(impostor)} chunk(s) for the impostor author "
            f"{impostor_author!r} — the calibration/test parity split needs "
            "at least 2, and a catch rate measured against the same chunks "
            "the null was fit on would be circular",
            reason="corpus incomplete",
            extra_detail=dict(corpus_detail),
        )

    by_work: dict[str, list[dict]] = {}
    for r in impostor:
        by_work.setdefault(r.get("work", ""), []).append(r)
    calib, test_impostor = [], []
    for _work, rs in by_work.items():
        for i, r in enumerate(rs):
            (calib if i % 2 == 0 else test_impostor).append(r)
    if not calib or not test_impostor:
        return _g7_skip_result(
            "the impostor parity split left one side empty — every work has "
            "a single chunk, so the null would be fit on the chunks it scores",
            reason="corpus incomplete",
            extra_detail=dict(corpus_detail),
        )

    # Manifest coverage must be SYMMETRIC across the two sides. Topic
    # inflation only widens sigma (sigma_eff >= sigma), so giving the genuine
    # side manifests while the impostors are scored against an un-widened
    # band can only lower the false-positive leg and raise the catch leg — it
    # manufactures precisely the "clean FP that costs nothing" result G7
    # exists to be immune to. A partial chunks.json is therefore refused
    # outright rather than half-used. (bool(texts_by_chunk) was the original
    # check and is far too weak: one covered chunk set it True.)
    participating = genuine + test_impostor
    n_with_text = sum(1 for r in participating if r.get("chunk_id") in texts_by_chunk)
    if 0 < n_with_text < len(participating):
        return _g7_skip_result(
            f"chunks.json covers {n_with_text} of {len(participating)} scored "
            "records — partial topic-text coverage would inflate one side's "
            "sigma and not the other, biasing both action legs toward a pass",
            reason="corpus inconsistent",
            extra_detail={
                **corpus_detail,
                "n_records_with_text": n_with_text,
                "n_records_total": len(participating),
            },
        )

    from original.quantum.null_pool import fit_impostor_gaussian
    from original.quantum.scoring import ScoringConfig

    env_config = ScoringConfig.from_env()
    config = ScoringConfig(
        null_model="impostor",
        llr_action_mode=env_config.llr_action_mode,
        topic_variance_inflation=env_config.topic_variance_inflation,
    )
    impostor_stats = fit_impostor_gaussian([r["vector"] for r in calib])

    folds: list[dict] = []
    n_impostor_fired = 0
    n_genuine_topic_usable = 0
    n_impostor_topic_usable = 0
    for genre in sorted({r.get("genre") for r in genuine if r.get("genre")}):
        held_out = [r for r in genuine if r.get("genre") == genre]
        baseline_records = [r for r in genuine if r.get("genre") != genre]
        if not held_out or not baseline_records:
            continue
        state = _g7_make_state(baseline_records, f"g7_cross_{genre}")
        baseline_texts = [
            texts_by_chunk[r["chunk_id"]]
            for r in baseline_records
            if r.get("chunk_id") and r["chunk_id"] in texts_by_chunk
        ]
        genuine_actions, genuine_devs, n_fired, genuine_usable = _g7_score_records(
            state, held_out, config, impostor_stats, baseline_texts, texts_by_chunk
        )
        impostor_actions, impostor_devs, n_fired_impostor, impostor_usable = (
            _g7_score_records(
                state, test_impostor, config, impostor_stats, baseline_texts, texts_by_chunk
            )
        )
        n_impostor_fired += n_fired_impostor
        n_genuine_topic_usable += genuine_usable
        n_impostor_topic_usable += impostor_usable
        folds.append(
            {
                "genre": genre,
                "genuine_actions": genuine_actions,
                "impostor_actions": impostor_actions,
                "dev_auc": _g7_auc(genuine_devs, impostor_devs),
                "genuine_inflation_fired": n_fired,
            }
        )

    config_detail = {
        "null_model": config.null_model,
        "llr_action_mode": config.llr_action_mode,
        "topic_variance_inflation": config.topic_variance_inflation,
    }

    # The other half of the coverage guard. Text can be present and non-blank
    # yet still unusable — stop-word-only chunks give TfidfVectorizer an empty
    # vocabulary, and resolve_topic returns degraded=True — so an input-side
    # coverage count cannot see it. If topic resolution worked on one side and
    # on none of the other, only one side could be corrected, and since
    # sigma_eff >= sigma that biases the false-positive leg down and the catch
    # leg up: the unearned pass this whole check exists to refuse.
    if (n_genuine_topic_usable > 0) != (n_impostor_topic_usable > 0):
        return _g7_skip_result(
            f"topic resolution succeeded for {n_genuine_topic_usable} genuine "
            f"and {n_impostor_topic_usable} impostor scorings — sigma would be "
            "widened on one side only, biasing both action legs toward a pass",
            reason="corpus inconsistent",
            extra_detail={
                **corpus_detail,
                "scoring_config": config_detail,
                "n_genuine_topic_usable": n_genuine_topic_usable,
                "n_impostor_topic_usable": n_impostor_topic_usable,
            },
        )

    try:
        metrics = _g7_fold_metrics(folds)
    except _G7UnknownActionError as exc:
        # _g7_rate_at_or_above refuses an action vocabulary it does not
        # recognise. That is a corpus/production mismatch, not a bug in the
        # gate, so it reports as a loud skip rather than a machinery error.
        return _g7_skip_result(
            str(exc),
            reason="unrecognised action vocabulary",
            extra_detail={**corpus_detail, "scoring_config": config_detail},
        )

    # Skip ONLY when nothing at all was measured. Skipping whenever ANY leg
    # is missing would discard a measured failure on the other legs — and
    # since _g7_auc returns None whenever sklearn is absent (it is not in the
    # base requirements.txt), that turned a measured 100% cross-topic
    # false-positive rate into "nothing measurable". A partially-measured run
    # goes to the evaluator, which fails on a missed bar and withholds a pass
    # on a missing one.
    if (
        metrics["cross_topic_fp_rate"] is None
        and metrics["impostor_catch_rate"] is None
        and metrics["mean_cross_genre_dev_auc"] is None
    ):
        return _g7_skip_result(
            f"{metrics['n_genre_folds']} usable leave-one-genre-out fold(s), "
            f"{metrics['n_auc_folds']} with a defined AUC — nothing was "
            "measured on any leg (a single-genre corpus leaves no cross-genre "
            "baseline to hold anything out against)",
            reason="nothing measurable",
            extra_detail={**corpus_detail, "scoring_config": config_detail, **metrics},
        )

    # The fire rate is forwarded as a DOWNGRADE signal only when the
    # mechanism was supposed to be active. With the flag off (or in shadow,
    # where sigma is deliberately left alone) a zero fire rate is the correct
    # and expected outcome, not a reason to distrust the measurement.
    forwarded_fire_rate = (
        metrics["inflation_fire_rate"] if config.topic_variance_inflation == "on" else None
    )

    return evaluate_g7_cross_topic_fpr(
        metrics["cross_topic_fp_rate"],
        metrics["impostor_catch_rate"],
        metrics["mean_cross_genre_dev_auc"],
        n_genre_folds=metrics["n_genre_folds"],
        n_auc_folds=metrics["n_auc_folds"],
        n_catch_folds=metrics["n_catch_folds"],
        # Every genuine chunk is held out in exactly ONE fold, so its pooled
        # count is already a count of distinct scored submissions. The
        # impostor test split is not: it is re-scored against every fold's
        # state, so the pooled figure is len(test_impostor) x n_folds. Those
        # re-scorings are correlated, not independent draws, and feeding the
        # pooled number to the Wilson interval would shrink the CI by roughly
        # sqrt(n_folds) — over-confident in precisely the direction that lets
        # an under-powered pass through the catch leg. Forward the DISTINCT
        # count; the pooled figure travels in detail as n_impostor_scorings.
        n_genuine=metrics["n_genuine"],
        n_impostor=len(test_impostor),
        inflation_mode=config.topic_variance_inflation,
        inflation_fire_rate=forwarded_fire_rate,
        informational={
            "scoring_config": config_detail,
            "corpus_dir": str(corpus_dir),
            "corpus_fingerprint": corpus_fingerprint,
            "genuine_author": genuine_author,
            "impostor_author": impostor_author,
            "n_impostor_scorings": metrics["n_impostor"],
            "n_impostor_distinct": len(test_impostor),
            "n_impostor_calibration": len(calib),
            "topic_texts_available": n_with_text > 0,
            "n_records_with_text": n_with_text,
            "n_records_total": len(participating),
            # GENUINE-SIDE fire rate — that is the side the false-positive
            # leg is about, and the side the downgrade guard keys on. The
            # impostor side's count travels separately rather than being
            # silently folded in (or silently dropped, which is what the
            # first cut did): a large gap between the two means the two
            # sides were not treated alike.
            "measured_inflation_fire_rate": metrics["inflation_fire_rate"],
            "measured_impostor_inflation_fired": n_impostor_fired,
            "n_genuine_topic_usable": n_genuine_topic_usable,
            "n_impostor_topic_usable": n_impostor_topic_usable,
            "per_fold": metrics["per_fold"],
        },
    )


def _sklearn_available() -> bool:
    """
    Whether scikit-learn can be imported.

    G8's author-shuffled control RE-FITS a LogisticRegression, so the gate
    needs sklearn even though genre inference deliberately does not — sklearn
    is absent from the base requirements.txt and present only in the dev and
    demo locks. Checked explicitly so a missing dependency reports as a
    can't-know rather than reaching run_all's crash handler, which would
    render an environment gap as verdict="fail".
    """
    import importlib.util

    return importlib.util.find_spec("sklearn") is not None


def _compute_g8_genre_data() -> GateResult:
    """
    Run the genre hold-out evaluation and the author-shuffled control, and
    hand the three numbers to evaluate_g8_genre_discrimination.

    Unlike G7's corpus, G8's IS committed — labels.json and the model artifact
    both live in the repo — so this normally returns a real verdict rather
    than a skip. It still degrades to a loud skip when either is missing,
    since both are regenerable and a fresh checkout that lacked them would
    otherwise report a machinery error.
    """
    import importlib.util

    evaluate_path = _ROOT / "validation" / "genre_2026-08" / "evaluate.py"
    labels_path = _ROOT / "validation" / "genre_2026-08" / "labels.json"
    artifact_path = _ROOT / "original" / "data" / "genre_model_v1.json"

    missing = [p.name for p in (evaluate_path, labels_path, artifact_path) if not p.exists()]
    if not _sklearn_available():
        missing = [*missing, "scikit-learn (required by the author-shuffled control)"]
    if missing:
        return GateResult(
            name="G8",
            passed=False,
            verdict="uninformative",
            criterion=_G8_CRITERION,
            current_value=(
                f"SKIPPED (prerequisite unavailable): {', '.join(missing)} — "
                "rebuild the corpus with validation/genre_2026-08/build_labels.py "
                "then derive.py; install scikit-learn (dev/demo lock) for the "
                "author-shuffled control"
            ),
            detail={"missing": missing},
        )

    spec = importlib.util.spec_from_file_location("genre_evaluate", evaluate_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    holdout = module.evaluate_holdout()
    control = module.shuffled_control()
    return evaluate_g8_genre_discrimination(
        holdout["min_precision"],
        holdout["abstention_rate"],
        control["accuracy"],
        # Taken directly from the control rather than reconstructed as
        # round(1/chance): the round-trip was lossy and its fallback was
        # pinned at 4, stale since the taxonomy merged to three classes.
        n_classes=control["n_classes"],
        n_holdout=holdout["n_holdout"],
        informational={
            "per_class_precision": holdout["per_class_precision"],
            "per_class_claimed": holdout["per_class_claimed"],
            "classes_never_claimed": holdout["classes_never_claimed"],
            "n_claimed": holdout["n_claimed"],
            "n_abstained": holdout["n_abstained"],
            "shuffled_control_n": control["n_holdout"],
        },
    )


# ── G5 — permutation-null orchestration ────────────────────────────────────────
#
# One seeded label shuffle (seed 1730 by default — BENCHMARK_SEED + 1, so the
# shuffle is decorrelated from the scoring-stack seed lock_environment() sets),
# three shuffled-label reruns of the SAME machinery the real gates use, then
# the pure evaluate_g5_permutation_null() on the three collapsed metrics.
#
# Per the plan (Task 13) the shuffle is a PLAIN permutation, not a derangement:
# fixed points (a label mapped back to its own texts) are acceptable noise at
# this corpus size — they can only push the shuffled metrics TOWARD "real
# signal", i.e. toward a G5 failure, so they never mask circularity.


def _shuffle_value_lists_across_keys(
    texts_by_id: dict[str, list[str]], rng
) -> dict[str, list[str]]:
    """
    Label shuffle at the whole-list level: key N gets key M's entire text
    list for a seeded random permutation over sorted keys ("student N's
    baseline is built from student M's texts"). Used for the G4 and G3
    shuffled legs, where the KEY carries meaning beyond a student id
    (chronology group membership / attribution identity).
    """
    keys = sorted(texts_by_id)
    perm = rng.permutation(len(keys))
    return {keys[i]: texts_by_id[keys[int(perm[i])]] for i in range(len(keys))}


def _shuffle_documents_across_keys(
    texts_by_id: dict[str, list[str]], rng
) -> dict[str, list[str]]:
    """
    Label shuffle at the document level: flatten every (key, text) pair over
    sorted keys, permute the texts with the seeded rng, and re-bucket them
    into the original keys' list LENGTHS.

    Why not _shuffle_value_lists_across_keys for the G1 leg: G1's LOO scorer
    (_score_corpus_for_g1) pairs baseline and held-out text from the SAME
    value list and uses the key only to name the student id, so permuting
    whole lists across keys re-measures the real G1 leg exactly — it is not
    a shuffled-label rerun at all. Destroying the label→document assignment
    itself is what makes the null genuine: each pseudo-student's baseline
    becomes a cross-author grab-bag and its held-out document is (almost
    surely) by a different author, so a pipeline with real authorship signal
    must flag far more than the calibrated ~5%.
    """
    keys = sorted(texts_by_id)
    all_docs = [t for k in keys for t in texts_by_id[k]]
    perm = rng.permutation(len(all_docs))
    shuffled_docs = [all_docs[int(i)] for i in perm]
    out: dict[str, list[str]] = {}
    pos = 0
    for k in keys:
        n = len(texts_by_id[k])
        out[k] = shuffled_docs[pos : pos + n]
        pos += n
    return out


def _require_healthy_leg(leg: str, *, n_success: int, n_errors: int) -> None:
    """
    Trivial-pass guard for any scoring leg (G5's shuffled legs, where an
    all-errors leg produces numbers that READ as "collapsed to chance" —
    n=0 -> G1 rate 1.0; G3 error dict -> accuracy 0.0; all-4xx G4 -> NaN
    means -> non-monotone — silently converting a machinery failure into a
    G5 pass; likewise G2b's and G6's legs, where an all-errors leg would
    gate on empty or skewed samples). Zero successful folds or a >10%
    scoring-error rate raises RuntimeError, which run_all() renders as a
    failed ERROR-(machinery) result (_machinery_error_result). `leg` should
    carry the gate name (e.g. "G5 shuffled G1 leg") since it becomes the
    error message's prefix.
    """
    if n_success == 0:
        raise RuntimeError(f"{leg}: zero successful scoring folds")
    total = n_success + n_errors
    if n_errors / total > 0.10:
        raise RuntimeError(f"{leg}: {n_errors}/{total} scoring calls failed (>10%)")


def _shuffled_public_authors_top1(rng) -> tuple[float, dict]:
    """
    G3 shuffled leg: rerun the FULL public_authors attribution machinery
    (validation/public_authors/run.py — baselines, impostor reference
    distributions, calibrated argmin) with author labels shuffled at the
    corpus-manifest level: each author keeps their own held-out (scored)
    essays but receives another author's ENTIRE baseline-document list,
    via a seeded permutation over sorted author ids.

    Mechanically: write a temp manifest whose baseline entries are
    re-assigned across authors, prefix every author_id with "g5perm_" so the
    rerun's student ids (demo:pa_g5perm_*) can never collide with the real
    G3 run's demo:pa_* students in the process-wide :memory: store, and call
    run() with report artifacts routed to a temp dir (removed in a finally).
    Eligibility rules (>= 3 baseline docs etc.) are applied by run() itself
    to the SHUFFLED assignment, same as the real run applies them to the
    real one.

    Returns (top1_accuracy, informational dict). Unlike the real G3 wiring's
    .get chain, an error report or a >10% per-essay scoring failure rate
    raises RuntimeError here: on this leg a silent 0.0 would read as
    "collapsed to chance" and fake a G5 pass (see _require_healthy_leg).
    """
    import json as _json
    import shutil
    import tempfile
    from collections import defaultdict

    from validation.public_authors.run import run as run_public_authors

    manifest_path = _ROOT / "validation" / "public_authors" / "manifest.json"
    corpus_dir = _ROOT / "validation" / "public_authors" / "corpus"
    manifest = _json.loads(manifest_path.read_text())

    baseline_entries: dict[str, list[dict]] = defaultdict(list)
    scored_entries: dict[str, list[dict]] = defaultdict(list)
    for entry in manifest["entries"]:
        (baseline_entries if entry.get("is_baseline") else scored_entries)[
            entry["author_id"]
        ].append(entry)

    author_ids = sorted(set(baseline_entries) | set(scored_entries))
    perm = rng.permutation(len(author_ids))

    shuffled_entries: list[dict] = []
    for i, aid in enumerate(author_ids):
        donor = author_ids[int(perm[i])]
        for entry in baseline_entries.get(donor, []):
            shuffled_entries.append({**entry, "author_id": f"g5perm_{aid}"})
        for entry in scored_entries.get(aid, []):
            shuffled_entries.append({**entry, "author_id": f"g5perm_{aid}"})

    tmp_dir = Path(tempfile.mkdtemp(prefix="gate_g5_public_authors_"))
    try:
        shuffled_manifest_path = tmp_dir / "manifest.json"
        shuffled_manifest_path.write_text(
            _json.dumps({**manifest, "entries": shuffled_entries}, indent=2)
        )
        report = run_public_authors(
            manifest_path=shuffled_manifest_path,
            corpus_dir=corpus_dir,
            report_dir=tmp_dir / "report",
        )
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    if "summary" not in report:
        raise RuntimeError(
            f"G5 shuffled G3 leg: public_authors rerun errored: "
            f"{report.get('error', 'no summary in report')}"
        )
    essays = report.get("results", [])
    n_essay_errors = sum(1 for e in essays if e.get("error"))
    _require_healthy_leg(
        "G5 shuffled G3 leg",
        n_success=len(essays) - n_essay_errors,
        n_errors=n_essay_errors,
    )
    info = {
        "shuffled_g3_n_essays": len(essays),
        "shuffled_g3_n_scoring_errors": n_essay_errors,
        "shuffled_g3_n_eligible_authors": report["summary"].get("n_eligible_authors"),
        "shuffled_g3_attribution_method": report["summary"].get("attribution_method"),
    }
    return report["summary"]["top1_accuracy"], info


def _check_g5_real_anchor_health(
    real_g1_deviations: list[float],
    n_errors: int,
    n_drift_rejected: int,
) -> None:
    """
    Health-check the REAL G1 leg as G5's comparison anchor, gating on the
    genuine-failure count only: n_errors - n_drift_rejected. Drift-held
    folds (Phase-8 202/409 on a baseline upload) are admission control
    working on heterogeneous real prose, not scoring-machinery failure —
    the 2026-08-13 strict run's "G5 real G1 anchor leg: 42/326 scoring
    calls failed" traced entirely to drift holds on the grown seminary
    corpus (see _score_corpus_for_g1's docstring), which blocked every
    shuffled leg from running at all. Extracted to a standalone function
    (same convention as _g1_entity_baseline_counts) so this policy is
    unit-testable without run_g5's expensive shuffled reruns.

    Raises RuntimeError on an empty anchor sample or a >10% genuine-failure
    rate, exactly as before the carve-out.
    """
    if not real_g1_deviations:
        raise RuntimeError(
            "G5: the real G1 leg produced zero deviation samples — nothing to "
            "compare the shuffled leg against"
        )
    _require_healthy_leg(
        "G5 real G1 anchor leg",
        n_success=len(real_g1_deviations),
        n_errors=n_errors - n_drift_rejected,
    )


def run_g5(
    real_g1_deviations: list[float],
    real_g1_flagged_rate: float | None = None,
    real_g1_n_errors: int = 0,
    real_g1_n_drift_rejected: int = 0,
    seed: int = 1730,
) -> GateResult:
    """
    G5 orchestration — seeded label shuffles, then shuffled-label reruns of
    the G1/G3/G4 machinery, then the pure evaluate_g5_permutation_null().
    All the expensive shuffled scoring happens here, exactly once per gate
    run; the verdict stays a pure function of the collapsed metrics.

    Args:
        real_g1_deviations: pooled per-fold deviation_scores from the REAL G1
            leg (run_all() forwards _score_corpus_for_g1's third return) —
            the comparison point for the G1-leg deviation-shift criterion.
        real_g1_flagged_rate: the real leg's flagged rate, attached to detail
            as context only (see the evaluator's docstring on why flagged
            rates are never gated here).
        real_g1_n_errors: the real leg's non-200 score-call count — the
            anchor is health-checked exactly like the shuffled legs, because
            a 4xx-riddled anchor is a machinery failure, not a weakened
            comparison baseline.
        real_g1_n_drift_rejected: of real_g1_n_errors, the folds whose only
            failures were Phase-8 drift-gate holds (202/409) — excluded
            from the anchor health check exactly as the shuffled leg has
            always excluded its own drift holds (see
            _check_g5_real_anchor_health for the 2026-08-13 rationale), and
            reported in detail rather than gated.
        seed: one np.random.default_rng(seed) instance drives every shuffle,
            consumed in a fixed order — G1 document shuffle, then the G3
            author permutation, then the three G4 dialogue-list permutations
            (draws 0, 1, 2) — so the whole gate reproduces from this single
            seed. 1730 = BENCHMARK_SEED + 1, decorrelated from the
            scoring-stack seed lock_environment() sets.

    Raises:
        RuntimeError: when any shuffled leg fails the machinery-health guard
            (_require_healthy_leg), or real_g1_deviations is empty. run_all()
            converts this into a failed "ERROR (machinery)" G5 result rather
            than letting it read as a genuine null verdict.

    NOTE vs. the original Task-13 plan text: weights are NOT re-derived via
    scripts.derive_measured_weights here — the gates as they exist today
    score through the production pipeline directly, so the faithful null is
    a label-shuffled rerun of the same three scoring legs (the plan's Step-3
    wiring note), not a weight re-derivation.
    """
    import statistics

    _check_g5_real_anchor_health(
        real_g1_deviations,
        n_errors=real_g1_n_errors,
        n_drift_rejected=real_g1_n_drift_rejected,
    )

    import numpy as np

    rng = np.random.default_rng(seed)

    os.environ["TYPICALITY_SCORING"] = "1"  # same contract as run_all()

    import run as _run_module  # repo-root run.py — see run_all()'s identical import
    from fastapi.testclient import TestClient

    client = TestClient(_run_module.load_legacy_demo_app())

    # Shuffled G1: same merged corpus, same LOO scorer, document-level label
    # shuffle (see _shuffle_documents_across_keys docstring for why not the
    # list-level shuffle here). The "g5" sid prefix keeps these pseudo-students
    # distinct from the real G1 leg's in the process-wide :memory: store.
    # The criterion input is the MEAN DEVIATION, not the flagged rate — see
    # evaluate_g5_permutation_null's docstring for why the conformal floor
    # makes the rate uninformative at this corpus size; both rates still
    # travel in detail as context.
    texts_by_id: dict[str, list[str]] = {
        **_load_seminary_texts(),
        **_load_public_authors_baseline_texts(),
        **_load_plato_texts_by_dialogue(),
    }
    shuffled_g1_corpus = _shuffle_documents_across_keys(texts_by_id, rng)
    s_actions, s_per_corpus, s_deviations, s_errors, _, s_drift_rejected = _score_corpus_for_g1(
        client, "g5", shuffled_g1_corpus
    )
    # Drift-rejected folds (Phase-8 drift gate 202/409 on a baseline upload —
    # see _score_corpus_for_g1's docstring) are EXPECTED on this leg: the
    # shuffled corpus deliberately builds cross-author grab-bag baselines,
    # and the drift detector correctly recognizing many of them as anomalous
    # mid-construction is a working safety feature, not evidence the
    # machinery is broken. Exclude them from the >10% health-check count —
    # s_errors still includes them (that count is unchanged and also
    # reported below), so subtracting s_drift_rejected here yields exactly
    # the genuine-machinery-failure count. A leg with genuine failures alone
    # exceeding 10% still raises, exactly as _require_healthy_leg always has.
    s_genuine_errors = s_errors - s_drift_rejected
    _require_healthy_leg(
        "G5 shuffled G1 leg", n_success=len(s_actions), n_errors=s_genuine_errors
    )
    shuffled_g1_flagged_rate = evaluate_g1_fpr(s_actions, s_per_corpus).detail[
        "pooled_flagged_rate"
    ]
    shuffled_g1_total_folds = len(s_actions) + s_errors
    shuffled_g1_drift_rejected_rate = (
        s_drift_rejected / shuffled_g1_total_folds if shuffled_g1_total_folds else None
    )

    # Shuffled G3: full public_authors rerun with baseline lists permuted
    # across author labels.
    shuffled_g3_accuracy, g3_info = _shuffled_public_authors_top1(rng)

    # Shuffled G4: K=3 seeded draws. Dialogue keys keep their chronology-group
    # membership, but each key receives another dialogue's ENTIRE chunk list,
    # so the early/middle/late groups become random blends. score_early_loo
    # makes the three group means exchangeable under the null (without it,
    # in-baseline early scoring degenerates each draw to a P~0.5 coin flip
    # that majority voting cannot improve — see _compute_g4_group_means);
    # with it, P(one draw monotone by chance) ~= 1/6 and majority-of-3
    # non-monotone detects a genuine null with ~0.93 probability. Each draw
    # gets a fresh student sid and its own permutation from the shared rng
    # stream.
    plato_texts = _load_plato_texts_by_dialogue()
    g4_draws: list[dict] = []
    for draw_idx in range(3):
        shuffled_plato = _shuffle_value_lists_across_keys(plato_texts, rng)
        draw_means, draw_stats = _compute_g4_group_means(
            plato_texts=shuffled_plato,
            sid=f"demo:gate_g5_g4_early_baseline_{draw_idx}",
            score_early_loo=True,
        )
        _require_healthy_leg(
            f"G5 shuffled G4 draw {draw_idx}",
            n_success=draw_stats["n_scored"],
            n_errors=draw_stats["n_errors"],
        )
        g4_draws.append(
            {
                "group_means": draw_means,
                # Monotonicity judged by the SAME rule as the real gate.
                "monotone": evaluate_g4_career_drift_monotone(draw_means).passed,
                **draw_stats,
            }
        )
    g4_nonmonotone_draws = sum(1 for d in g4_draws if not d["monotone"])

    return evaluate_g5_permutation_null(
        real_g1_mean_deviation=statistics.fmean(real_g1_deviations),
        shuffled_g1_mean_deviation=statistics.fmean(s_deviations),
        shuffled_g3_accuracy=shuffled_g3_accuracy,
        g4_nonmonotone_draws=g4_nonmonotone_draws,
        g4_total_draws=len(g4_draws),
        informational={
            "seed": seed,
            "real_g1_flagged_rate": real_g1_flagged_rate,
            "real_g1_n_scoring_errors": real_g1_n_errors,
            "real_g1_n_genuine_scoring_errors": real_g1_n_errors - real_g1_n_drift_rejected,
            "real_g1_drift_rejected_count": real_g1_n_drift_rejected,
            "real_g1_drift_rejected_note": (
                "folds of the REAL G1 anchor leg dropped because the "
                "Phase-8 drift gate held a genuine same-author baseline "
                "upload (202/409) — admission control being conservative "
                "on heterogeneous real prose (2026-08-13: 42/326 on the "
                "grown seminary corpus, magnitudes 0.2506-0.3903 vs the "
                "0.25 anchor threshold), not machinery failure. Excluded "
                "from the anchor health check; NOTE the surviving anchor "
                "sample under-represents each author's most heterogeneous "
                "documents, which biases the real-leg mean deviation "
                "toward homogeneity — read the deviation-shift comparison "
                "with that in mind."
            ),
            "shuffled_g1_flagged_rate": shuffled_g1_flagged_rate,
            "flagged_rate_note": (
                "context only, never gated: conformal typicality p-values "
                "floor at 1/(N+1) and every G1 entity has at most ~a dozen "
                "LOO folds, pinning the action band to no_action for real "
                "and shuffled labels alike"
            ),
            "shuffled_g1_n_folds": len(s_actions),
            "shuffled_g1_n_scoring_errors": s_errors,
            "shuffled_g1_n_genuine_scoring_errors": s_genuine_errors,
            "shuffled_g1_drift_rejected_count": s_drift_rejected,
            "shuffled_g1_drift_rejected_rate": shuffled_g1_drift_rejected_rate,
            "drift_rejected_note": (
                "folds where the Phase-8 drift gate (original/routers/"
                "students_baseline.py) rejected a baseline upload as "
                "pending_review/rebaseline_required (202/409) — this is "
                "expected on a shuffled-label corpus (cross-author "
                "grab-bag baselines) and is independent, complementary "
                "evidence of real authorship coherence, not a machinery "
                "failure. Excluded from shuffled_g1_n_genuine_scoring_errors "
                "and from this leg's >10% health-check threshold; still "
                "excluded from the deviation-shift comparison (its baseline "
                "genuinely wasn't built)."
            ),
            **g3_info,
            "g4_draws": g4_draws,
        },
    )


# ── G9 — per-band false-alarm rate on real student writing ───────────────────
#
# Decided 2026-10-30 with the Writing State redesign. The teacher's result
# page may quote a percentage for a band ("in our tests, 6% of papers that
# students wrote themselves read at least this far from their past work")
# ONLY from a recorded G9 pass: NORTH_STAR rule 2 as amended that day.
# Everything about this gate follows from what that sentence has to mean:
#
#   - the corpus is REAL student writing, every paper confirmed by its
#     teacher as the student's own (``kind: student_pilot`` in the manifest),
#     scored against that student's own teacher-approved past papers;
#   - it is scored on the pilot's own path — the live /score route with the
#     pilot's flags, i.e. deviation bands and TYPICALITY_SCORING off, which
#     this battery otherwise forces on for G1 — because the rate must
#     describe the number the teacher sees, not a research configuration;
#   - the quoted rate must be MEASURED, so a thin corpus is "uninformative":
#     at least _G9_MIN_STUDENTS students (one prolific student must not
#     define a population rate) and _G9_MIN_PAPERS papers, and the Wilson
#     interval at the schedule_conversation+ bar must not straddle
#     _G9_FA_BAR (validation/power.bar_decidable, the G3 convention);
#   - the bar itself is the project's existing honest-student bar: no more
#     than 5% of genuine papers at schedule_conversation or above (the same
#     0.05 G1 holds its flagged rate to, and the "flagged" definition the
#     T-01 certification test uses). A measured rate above it is a FAIL —
#     the band words "worth a conversation" would then be wrong for one
#     honest student in twenty, and that is exactly what must not be quoted
#     as if it were fine. A fail still records every band's rate in
#     validation/band_rates.json (for the staff Calibration section); only a
#     pass lets the teacher page quote one.
#
# What the rates mean, per band: ``in_band`` is the share of genuine papers
# whose action was exactly that band; ``at_or_beyond`` the share at that band
# or any more severe one (the false-alarm rate at that bar; 1.0 at
# no_action by construction). Neither is P(genuine | band) — that needs a
# base rate nobody has — and the teacher-facing words say which it is.

_G9_FA_BAR = 0.05
# A student needs this many approved past papers to be scored. It is the
# pilot's own floor (original/routers/_shared.py:DEFAULT_MIN_BASELINE_SAMPLES,
# 3 since rule B, 2026-11): the teacher page shows a reading from 3 approved
# papers, so a rate measured only on 5-paper students would not describe the
# readings teachers actually see. Was 5 until 2026-12-10.
def _g9_min_baselines() -> int:
    from original.routers._shared import min_baseline_samples

    return min_baseline_samples()


_G9_MIN_STUDENTS = 5
_G9_MIN_PAPERS = 30
_G9_BAR_BAND = "schedule_conversation"
_G9_BANDS: tuple[str, ...] = ("no_action", "monitor", "schedule_conversation", "escalate")
_G9_CRITERION = (
    "genuine student papers at schedule_conversation+ <= 5% (Wilson 95% interval "
    "decidable), on real student writing from >= 5 students and >= 30 papers, "
    "scored on the pilot path (deviation bands, typicality off)"
)
_G9_REMEDIATION = (
    "assemble validation/student_bands/ from pilot data: manifest.json with "
    '{"corpus": <name>, "kind": "student_pilot", "students": {<id>: {"baselines": '
    '[<3+ teacher-approved past papers>], "papers": [<teacher-confirmed genuine '
    "papers>]}}} and the text files it names (never committed: student writing "
    "stays inside the deployment, NORTH_STAR rule 7); then "
    "`python -m validation.calibration_gate --strict --only G9 --write-band-rates`"
)


@contextmanager
def _pilot_path_env():
    """The pilot's own scoring settings for G9 and G9P, restored afterwards:
    typicality off (the deviation bands teachers see), DRIFT_GATE advisory
    (render.yaml: a drifting past paper is still approved, never held, so a
    held paper cannot silently drop a student from the measurement), and
    rule D off. Rule D is report-only and never moves the action, but under
    "on" every scoring call reads every state in the workspace, which makes
    the legs slow and lets other legs' students be read."""
    keys = {
        "TYPICALITY_SCORING": "0",
        "DRIFT_GATE": "advisory",
        "RULE_D_OBSERVATION": "off",
        "CLASS_READING": "off",
    }
    with _environment(keys):
        yield


class _G9UnknownActionError(ValueError):
    """An action outside production's four bands reached G9; a dedicated type
    so run_all's crash wrapper reports it as machinery, never as a rate."""


def _g9_skip_result(
    missing: str, *, reason: str = "corpus unavailable", extra_detail: dict | None = None
) -> GateResult:
    detail = dict(extra_detail or {})
    detail.update({"missing": missing, "remediation": _G9_REMEDIATION, "bar": _G9_FA_BAR})
    return GateResult(
        name="G9",
        passed=False,
        verdict="uninformative",
        criterion=_G9_CRITERION,
        current_value=f"SKIPPED ({reason}): {missing}",
        detail=detail,
    )


def _g9_band_table(actions: list[str]) -> dict[str, dict]:
    """Per-band counts and rates with Wilson intervals, severity order."""
    from validation.power import wilson_interval

    n = len(actions)
    severity = {band: i for i, band in enumerate(_G9_BANDS)}
    table: dict[str, dict] = {}
    for band in _G9_BANDS:
        in_band = sum(1 for a in actions if a == band)
        beyond = sum(1 for a in actions if severity[a] >= severity[band])
        table[band] = {
            "count_in_band": in_band,
            "count_at_or_beyond": beyond,
            "in_band": in_band / n if n else 0.0,
            "at_or_beyond": beyond / n if n else 0.0,
            "ci_in_band": list(wilson_interval(in_band, n)) if n else [0.0, 1.0],
            "ci_at_or_beyond": list(wilson_interval(beyond, n)) if n else [0.0, 1.0],
        }
    return table


def evaluate_g9_band_false_alarm(
    actions: list[str],
    n_students: int,
    *,
    corpus: str = "",
    informational: dict | None = None,
) -> GateResult:
    """
    G9 — per-band false-alarm rate on real student writing. ``actions`` is
    one recommendation.action per genuine paper scored on the pilot path;
    ``n_students`` how many distinct students they came from.

    Three-valued like every other gate here, by the same rule: only a
    would-be pass is ever downgraded to "uninformative". A measured rate
    whose whole interval sits above the bar is a FAIL however thin the
    corpus, because that is evidence against the band words themselves.
    An action outside the four production bands is a machinery error
    (raised, never counted).
    """
    unknown = sorted({a for a in actions if a not in _G9_BANDS})
    if unknown:
        raise _G9UnknownActionError(f"unrecognised action(s) in G9 input: {unknown}")
    from validation.power import bar_decidable

    n = len(actions)
    table = _g9_band_table(actions)
    bar_cell = table[_G9_BAR_BAND]
    flagged = bar_cell["count_at_or_beyond"]
    rate = bar_cell["at_or_beyond"]
    decidable = bar_decidable(flagged, n, _G9_FA_BAR) if n else "undecided"
    thin = []
    if n_students < _G9_MIN_STUDENTS:
        thin.append(f"{n_students} student(s) < {_G9_MIN_STUDENTS}")
    if n < _G9_MIN_PAPERS:
        thin.append(f"{n} paper(s) < {_G9_MIN_PAPERS}")

    if decidable == "above":
        verdict = "fail"
    elif decidable == "below" and not thin:
        verdict = "pass"
    else:
        verdict = "uninformative"
    lo, hi = bar_cell["ci_at_or_beyond"]
    if decidable == "above":
        why = ""
    elif thin:
        why = "; ".join(thin)
    elif decidable == "undecided":
        why = f"95% CI [{lo:.3f}, {hi:.3f}] straddles the {_G9_FA_BAR:.0%} bar"
    else:
        why = ""
    detail = {
        "n_papers": n,
        "n_students": n_students,
        "corpus": corpus,
        "bar": _G9_FA_BAR,
        "bar_band": _G9_BAR_BAND,
        "decidable": decidable,
        "bands": table,
        "power": {"n_papers": n, "wilson_ci": [lo, hi], "bar": _G9_FA_BAR, "n_essays": n},
    }
    if informational:
        detail["informational"] = informational
    return GateResult(
        name="G9",
        passed=verdict == "pass",
        verdict=verdict,
        criterion=_G9_CRITERION,
        current_value=(
            f"{flagged}/{n} genuine papers at {_G9_BAR_BAND}+ ({rate:.1%}) from "
            f"{n_students} student(s); CI [{lo:.3f}, {hi:.3f}] is {decidable} the bar"
            + (f" — {why}" if why else "")
        ),
        detail=detail,
    )


def _g9_corpus_dir() -> Path:
    return Path(
        os.environ.get("CALIBRATION_GATE_G9_CORPUS") or (_ROOT / "validation" / "student_bands")
    )


def _load_g9_corpus(corpus_dir: Path) -> tuple[str, dict[str, tuple[list[str], list[str]]]]:
    """``(corpus name, {student: (baseline texts, genuine paper texts)})``.
    Raises FileNotFoundError when the manifest is absent and ValueError when
    it is not a student-pilot corpus of the documented shape."""
    manifest_path = corpus_dir / "manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(str(manifest_path))
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or manifest.get("kind") != "student_pilot":
        raise ValueError(
            'manifest.json must declare "kind": "student_pilot" (real student writing only)'
        )
    name = str(manifest.get("corpus") or corpus_dir.name)
    students = manifest.get("students")
    if not isinstance(students, dict) or not students:
        raise ValueError("manifest.json names no students")
    out: dict[str, tuple[list[str], list[str]]] = {}
    for sid, entry in students.items():
        if not isinstance(entry, dict):
            raise ValueError(f"student {sid!r}: not an object")
        baselines = [
            (corpus_dir / rel).read_text(encoding="utf-8") for rel in entry.get("baselines", [])
        ]
        papers = [(corpus_dir / rel).read_text(encoding="utf-8") for rel in entry.get("papers", [])]
        out[str(sid)] = (baselines, papers)
    return name, out


def _score_g9_papers(
    client, corpus: dict[str, tuple[list[str], list[str]]]
) -> tuple[list[str], int, int, int]:
    """Score every genuine paper against its student's own baselines on the
    pilot path. Returns (actions, n_students_with_a_scored_paper, n_errors,
    n_skipped_thin): a student with fewer than _g9_min_baselines() baselines is
    skipped, since the teacher page would call that reading inconclusive and
    quote nothing."""
    actions: list[str] = []
    n_errors = 0
    n_thin = 0
    students = 0
    with _pilot_path_env():
        for sid, (baselines, papers) in corpus.items():
            if len(baselines) < _g9_min_baselines() or not papers:
                n_thin += 1
                continue
            student_sid = f"demo:gate_g9_{sid}"
            failed = False
            for i, text in enumerate(baselines):
                r = client.post(
                    f"/students/{student_sid}/baseline",
                    json={
                        "text": text,
                        "provenance": "verified",
                        "submitted_at": f"2026-01-{1 + i % 28:02d}",
                    },
                )
                if r.status_code != 200:
                    failed = True
            if failed:
                n_errors += 1
                continue
            scored_here = 0
            for j, text in enumerate(papers):
                r = client.post(
                    f"/students/{student_sid}/score",
                    json={"text": text, "submission_id": f"g9_{sid}_{j}"},
                )
                if r.status_code == 200:
                    actions.append(r.json()["recommendation"]["action"])
                    scored_here += 1
                else:
                    n_errors += 1
            if scored_here:
                students += 1
    return actions, students, n_errors, n_thin


def _compute_g9_band_data(client, corpus_dir: Path | None = None) -> GateResult:
    """Load the student corpus, score it on the pilot path, evaluate G9.
    A missing corpus is a loud uninformative skip naming the remediation; a
    malformed one is a machinery error (raised to run_all's wrapper)."""
    corpus_dir = corpus_dir or _g9_corpus_dir()
    try:
        name, corpus = _load_g9_corpus(corpus_dir)
    except FileNotFoundError as exc:
        return _g9_skip_result(
            f"no student corpus at {corpus_dir} ({exc})",
            extra_detail={"corpus_dir": str(corpus_dir)},
        )
    actions, n_students, n_errors, n_thin = _score_g9_papers(client, corpus)
    _require_healthy_leg("G9 student-paper scoring", n_success=len(actions), n_errors=n_errors)
    if not actions:
        return _g9_skip_result(
            f"{len(corpus)} student(s) in {corpus_dir}, none with {_g9_min_baselines()}+ baselines "
            "and a genuine paper",
            reason="nothing measurable",
            extra_detail={"corpus_dir": str(corpus_dir), "corpus": name, "n_thin_students": n_thin},
        )
    return evaluate_g9_band_false_alarm(
        actions,
        n_students,
        corpus=name,
        informational={"corpus_dir": str(corpus_dir), "n_thin_students": n_thin, "n_errors": n_errors},
    )


def band_rates_payload(result: GateResult, *, date: str | None = None) -> dict:
    """What validation/band_rates.json holds for one G9 result: the shape
    original/evidence.py's load_band_rates validates. A skip or a machinery
    error records status only (no bands), so a stale pass can never outlive
    the run that failed to reproduce it."""
    import datetime as _dt

    detail = result.detail or {}
    bands = {}
    for band, cell in (detail.get("bands") or {}).items():
        if band not in _G9_BANDS:
            continue
        bands[band] = {
            "in_band": float(cell["in_band"]),
            "at_or_beyond": float(cell["at_or_beyond"]),
            "ci_in_band": [float(x) for x in cell["ci_in_band"]],
            "ci_at_or_beyond": [float(x) for x in cell["ci_at_or_beyond"]],
        }
    verdict = result.verdict if result.verdict in ("pass", "fail", "uninformative") else "uninformative"
    return {
        "schema": 1,
        "gate": "G9",
        "verdict": verdict,
        "corpus": str(
            detail.get("corpus") or detail.get("corpus_dir") or detail.get("missing") or "unknown"
        ),
        "date": date or _dt.date.today().isoformat(),
        "n_papers": int(detail.get("n_papers") or 0),
        "n_students": int(detail.get("n_students") or 0),
        "bands": bands,
    }


def write_band_rates(result: GateResult, path: Path | None = None) -> Path:
    from original.evidence import BAND_RATES_PATH, load_band_rates

    if result.name != "G9":
        # The teacher page quotes rates only from G9 (real student writing,
        # NORTH_STAR rule 2). Any other gate here is a bug, never a record.
        raise ValueError(f"band_rates.json records gate G9 only, not {result.name}")
    target = Path(path) if path is not None else BAND_RATES_PATH
    payload = band_rates_payload(result)
    target.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    if load_band_rates(target) is None:  # the loader is the contract; never leave a file it rejects
        raise RuntimeError(f"wrote {target} but original.evidence.load_band_rates rejects it")
    return target


# ── G9P — band rates on the committed proxy calibration set ──────────────────
#
# Added 2026-12-10, after a pilot reading put another student's paper at
# "Reads like their own writing" (no_action) against a 3-paper baseline. G9
# cannot run anywhere but the pilot (its corpus is real student writing,
# which never enters the repo, NORTH_STAR rule 7), so until it can, the
# question "how often does each kind of paper land in each band" had no
# measured answer at all. G9P answers it on text the repo may hold:
# validation/proxy_bands/manifest.json, built by
# validation/proxy_bands/build_manifest.py from already-committed corpora
# (CC0 modern writers, public-domain preachers, Claude-written theology
# essays). Each trial is one new paper scored against one writer's 3 past
# papers on the SAME pilot path as G9 (deviation bands, typicality off,
# NULL_MODEL none), each in a fresh student so no trial sees another's
# calibration rows.
#
# What a G9P result may and may not be used for:
#   - it is NOT student writing, so it never writes validation/band_rates.json
#     and the teacher page never quotes it (NORTH_STAR rule 2). It is written
#     to validation/proxy_band_rates.json for staff and developers only;
#   - it is the regression yardstick for the verdict, weighting, quote and
#     length work: a change that moves the "other writer reads like their
#     own" share is visible here, on fixed trials, before any pilot data.
#
# Criterion, fixed before the first run (2026-12-10). Two legs, both decided
# by a Wilson 95% interval clearing its bar (validation/power.bar_decidable):
#   honest: own papers at schedule_conversation+ <= 5% (G9's own bar), with
#           >= 5 writers and >= 30 papers, as G9;
#   catch:  other-writer papers at schedule_conversation+ >= 50%: at least
#           half of papers by somebody else should be worth a conversation.
# pass = both legs decidably on the right side; fail = either leg decidably
# on the wrong side; otherwise uninformative. AI papers are reported per
# band but carry no criterion: the product makes no AI claim (rule 2).

_G9P_FA_BAR = 0.05
_G9P_CATCH_BAR = 0.50
_G9P_KINDS: tuple[str, ...] = ("own", "other", "ai")
_G9P_CRITERION = (
    "proxy set (published + synthetic, NOT student writing), pilot path: own papers at "
    "schedule_conversation+ <= 5% AND other-writer papers at schedule_conversation+ >= 50%, "
    "each Wilson 95% interval clear of its bar, >= 5 writers and >= 30 own papers"
)
PROXY_BAND_RATES_PATH = _ROOT / "validation" / "proxy_band_rates.json"
# Per-trial records of the last G9P run in this process, for
# --write-proxy-band-rates (kept off the GateResult so --out stays small).
_LAST_G9P_RECORDS: list[dict] = []


def _g9p_manifest_path() -> Path:
    return Path(
        os.environ.get("CALIBRATION_GATE_G9P_MANIFEST")
        or (_ROOT / "validation" / "proxy_bands" / "manifest.json")
    )


def _load_g9p_manifest(path: Path) -> dict:
    """The proxy manifest, every named file checked against its sha256.
    A changed or missing source file is a ValueError (machinery), never a
    silently different corpus."""
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if manifest.get("student_writing") is not False:
        raise ValueError("G9P's manifest must declare student_writing: false")
    hashes = manifest.get("sha256", {})
    writers = manifest.get("writers", {})
    named = {rel for w in writers.values() for rel in w.get("past", [])}
    for t in manifest.get("trials", []):
        named.add(t["paper"])
        if t.get("kind") not in _G9P_KINDS:
            raise ValueError(f"G9P trial of unknown kind: {t.get('kind')!r}")
        if t["writer"] not in writers:
            raise ValueError(f"G9P trial names an unknown writer: {t['writer']!r}")
        if (t.get("by") == t["writer"]) != (t["kind"] == "own"):
            raise ValueError(f"G9P trial's author does not match its kind: {t}")
    unhashed = sorted(named - set(hashes))
    if unhashed:
        raise ValueError(f"G9P manifest names files without a sha256: {unhashed[:3]}")
    for rel, sha in hashes.items():
        got = hashlib.sha256((_ROOT / rel).read_bytes()).hexdigest()
        if got != sha:
            raise ValueError(f"G9P source file changed since the manifest was built: {rel}")
    return manifest


def _score_g9p_trials(
    client, manifest: dict, *, split: str | None = None
) -> tuple[list[dict], int]:
    """Score every trial on the pilot path. Returns (records, n_errors).
    Each trial gets a fresh student holding only that writer's past papers,
    so trials are independent of one another and of their order."""
    records: list[dict] = []
    n_errors = 0
    writers = manifest["writers"]
    texts: dict[str, str] = {}

    def _text(rel: str) -> str:
        if rel not in texts:
            texts[rel] = (_ROOT / rel).read_text(encoding="utf-8")
        return texts[rel]

    with _pilot_path_env():
        for i, trial in enumerate(manifest["trials"]):
            w = writers[trial["writer"]]
            if split and w["split"] != split:
                continue
            sid = f"demo:gate_g9p_{i}"
            failed = False
            for j, rel in enumerate(w["past"]):
                r = client.post(
                    f"/students/{sid}/baseline",
                    json={
                        "text": _text(rel),
                        "provenance": "verified",
                        "submitted_at": f"2026-01-{1 + j:02d}",
                    },
                )
                if r.status_code != 200:
                    failed = True
            if failed:
                n_errors += 1
                continue
            r = client.post(
                f"/students/{sid}/score",
                json={"text": _text(trial["paper"]), "submission_id": f"g9p_{i}"},
            )
            if r.status_code != 200:
                n_errors += 1
                continue
            body = r.json()
            pre = body.get("preliminary") or {}
            records.append(
                {
                    "trial": i,
                    "writer": trial["writer"],
                    "pool": w["pool"],
                    "split": w["split"],
                    "kind": trial["kind"],
                    "paper": trial["paper"],
                    "by": trial["by"],
                    "action": body["recommendation"]["action"],
                    "deviation_score": (body.get("authorship") or {}).get("deviation_score"),
                    # What the teacher page reads: the three-way reading and
                    # the outside count, and which measurement and weights
                    # the score used (so a switch that abstained is visible).
                    "verdict": pre.get("verdict"),
                    "habits_outside": pre.get("habits_outside"),
                    "habits_compared": pre.get("habits_compared"),
                    "measurement": (body.get("measurement") or {}).get("used"),
                    "habit_weights_applied": bool(body.get("habit_weights_applied")),
                }
            )
    return records, n_errors


def _g9p_auc(own: list[float], other: list[float]) -> float | None:
    """P(an other-writer paper reads further away than an own paper), ties
    half: the Mann-Whitney AUC on deviation_score. Descriptive only."""
    if not own or not other:
        return None
    wins = sum((o > s) + 0.5 * (o == s) for o in other for s in own)
    return wins / (len(own) * len(other))


def evaluate_g9p_proxy_bands(
    records: list[dict], *, corpus: str = "", verdict_split: str | None = "holdout"
) -> GateResult:
    """G9P: per-band rates for own / other-writer / AI papers on the proxy
    set, and the two-leg verdict described above. ``records`` are the dicts
    _score_g9p_trials returns (kind, action, writer, deviation_score, and
    pool / split when present).

    The verdict is read on ``verdict_split`` writers only (default holdout),
    when the records carry a split: other work fits habit weights on the
    derivation writers, so only holdout writers are an untouched test. Every
    split's tables are still reported, as information."""
    from validation.power import bar_decidable

    unknown = sorted({r["action"] for r in records if r["action"] not in _G9_BANDS})
    if unknown:
        raise _G9UnknownActionError(f"unrecognised action(s) in G9P input: {unknown}")
    all_records = records
    splits = sorted({r["split"] for r in records if r.get("split")})
    if verdict_split and splits:
        records = [r for r in records if r.get("split") == verdict_split]
    by_kind = {k: [r for r in records if r["kind"] == k] for k in _G9P_KINDS}
    tables = {k: _g9_band_table([r["action"] for r in v]) for k, v in by_kind.items() if v}

    own, other = by_kind["own"], by_kind["other"]
    n_writers = len({r["writer"] for r in own})
    own_cell = tables.get("own", {}).get(_G9_BAR_BAND)
    other_cell = tables.get("other", {}).get(_G9_BAR_BAND)
    honest = (
        bar_decidable(own_cell["count_at_or_beyond"], len(own), _G9P_FA_BAR) if own else "undecided"
    )
    catch = (
        bar_decidable(other_cell["count_at_or_beyond"], len(other), _G9P_CATCH_BAR)
        if other
        else "undecided"
    )
    thin = []
    if n_writers < _G9_MIN_STUDENTS:
        thin.append(f"{n_writers} writer(s) < {_G9_MIN_STUDENTS}")
    if len(own) < _G9_MIN_PAPERS:
        thin.append(f"{len(own)} own paper(s) < {_G9_MIN_PAPERS}")

    honest_ok, honest_bad = honest == "below", honest == "above"
    catch_ok, catch_bad = catch == "above", catch == "below"
    if honest_bad or catch_bad:
        verdict = "fail"
    elif honest_ok and catch_ok and not thin:
        verdict = "pass"
    else:
        verdict = "uninformative"

    def _pct(cell) -> str:
        return f"{cell['at_or_beyond']:.1%}" if cell else "n/a"

    reads_own = tables.get("other", {}).get("no_action", {}).get("in_band")
    aucs = {
        "other_vs_own": _g9p_auc(
            [r["deviation_score"] for r in own if r.get("deviation_score") is not None],
            [r["deviation_score"] for r in other if r.get("deviation_score") is not None],
        )
    }
    if by_kind["ai"]:
        ai_writers = {r["writer"] for r in by_kind["ai"]}
        aucs["ai_vs_own_same_writers"] = _g9p_auc(
            [
                r["deviation_score"]
                for r in own
                if r["writer"] in ai_writers and r.get("deviation_score") is not None
            ],
            [r["deviation_score"] for r in by_kind["ai"] if r.get("deviation_score") is not None],
        )
    def _tables(rs: list[dict]) -> dict:
        return {
            k: {
                "n": sum(r["kind"] == k for r in rs),
                "bands": _g9_band_table([r["action"] for r in rs if r["kind"] == k]),
            }
            for k in _G9P_KINDS
            if any(r["kind"] == k for r in rs)
        }

    per_pool = {
        f"{split or 'all'}/{pool}": _tables(
            [r for r in all_records if r.get("pool") == pool and (not split or r.get("split") == split)]
        )
        for split in ([None] + splits)
        for pool in sorted({r.get("pool", "") for r in all_records})
    }
    per_split = {
        split: _tables([r for r in all_records if r.get("split") == split]) for split in splits
    }
    detail = {
        "corpus": corpus,
        "student_writing": False,
        "n_writers": n_writers,
        "n_trials": {k: len(v) for k, v in by_kind.items()},
        "bar_band": _G9_BAR_BAND,
        "honest": {"bar": _G9P_FA_BAR, "decidable": honest},
        "catch": {"bar": _G9P_CATCH_BAR, "decidable": catch},
        "thin": thin,
        "bands": tables,
        "verdict_split": verdict_split if splits else None,
        "per_split": per_split,
        "per_pool": per_pool,
        "other_read_as_no_action": reads_own,
        "auc": aucs,
    }
    return GateResult(
        name="G9P",
        passed=verdict == "pass",
        verdict=verdict,
        criterion=_G9P_CRITERION,
        current_value=(
            f"own at {_G9_BAR_BAND}+ {_pct(own_cell)} ({honest} {_G9P_FA_BAR:.0%}); "
            f"other writer at {_G9_BAR_BAND}+ {_pct(other_cell)} ({catch} {_G9P_CATCH_BAR:.0%}); "
            f"other writer read as no_action "
            f"{'n/a' if reads_own is None else f'{reads_own:.1%}'}; "
            f"{n_writers} writers"
            + (f" ({verdict_split} split)" if verdict_split and splits else "")
            + (f"; {'; '.join(thin)}" if thin else "")
        ),
        detail=detail,
    )


def _compute_g9p_proxy_data(
    client, manifest_path: Path | None = None
) -> tuple[GateResult, list[dict]]:
    manifest_path = manifest_path or _g9p_manifest_path()
    if not manifest_path.exists():
        return (
            GateResult(
                name="G9P",
                passed=False,
                verdict="uninformative",
                criterion=_G9P_CRITERION,
                current_value=f"SKIPPED (manifest missing): {manifest_path}",
                detail={"missing": str(manifest_path)},
            ),
            [],
        )
    manifest = _load_g9p_manifest(manifest_path)
    records, n_errors = _score_g9p_trials(client, manifest)
    # Kept before evaluating, so a reporting bug never costs the scored run.
    _LAST_G9P_RECORDS[:] = records
    _require_healthy_leg("G9P proxy scoring", n_success=len(records), n_errors=n_errors)
    result = evaluate_g9p_proxy_bands(records, corpus=str(manifest.get("corpus", "")))
    result.detail["n_errors"] = n_errors
    return result, records


def write_proxy_band_rates(result: GateResult, records: list[dict], path: Path | None = None) -> Path:
    """validation/proxy_band_rates.json: G9P's verdict, its per-kind band
    tables and every trial's action and deviation. Never read by the
    teacher page (it is not student writing); kept so later changes can be
    compared trial by trial."""
    import datetime as _dt

    target = Path(path) if path is not None else PROXY_BAND_RATES_PATH
    payload = {
        "schema": 1,
        "gate": "G9P",
        "student_writing": False,
        "note": "published and synthetic writing, not student writing; never quoted to teachers",
        "verdict": result.verdict,
        "current_value": result.current_value,
        "criterion": result.criterion,
        "date": _dt.date.today().isoformat(),
        # The score-changing and display switches this run read, so a
        # before/after pair can be told apart from the file alone.
        "switches": {
            k: os.environ.get(k)
            for k in (
                "HABIT_WEIGHTS",
                "QUOTE_STRIP_ENABLED",
                "UPLOAD_ALSO_MEASURE",
                "BASELINE_INTERVALS",
                "LENGTH_MATCHED_SUBMISSION",
                "LENGTH_MATCHED_BASELINE",
                "FEATURE_SET",
            )
        },
        "detail": result.detail,
        "records": records,
    }
    target.write_text(json.dumps(payload, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return target


def render(results: list[GateResult]) -> str:
    lines = ["╭─ Calibration gates (G1, G1p-G9 + T-1…T-4) ─────────────────╮"]
    for r in results:
        status = r.verdict.upper()
        lines.append(f"│ {r.name} [{status}] {r.criterion}")
        lines.append(f"│      current: {r.current_value}")
        power = r.detail.get("power")
        if r.verdict == "uninformative" and power:
            if "wilson_ci" in power:
                lo, hi = power["wilson_ci"]
                lines.append(
                    f"│      n={power['n_essays']} → 95% CI [{lo:.3f}, {hi:.3f}] "
                    f"straddles the {power['bar']} bar; this corpus cannot "
                    f"demonstrate a pass."
                )
            elif "max_entity_n" in power:
                # FIX 2: rule_of_three_fpr_upper is now guaranteed non-None
                # on this path — reaching "uninformative" via the
                # entity_baseline_counts mechanism requires flagged == 0
                # (see evaluate_g1_fpr), and rule_of_three_upper(n) is only
                # ever None when flagged != 0. The old None -> "n/a" guard
                # is therefore dead for an unreachable state; removed
                # rather than kept around it.
                upper = power["rule_of_three_fpr_upper"]
                # min_conformal_p_at_max_n CAN still be None here (FIX 5: a
                # degenerate entity_baseline_counts with every count <= 0),
                # so that one guard stays — it is not provably unreachable
                # the way rule_of_three_fpr_upper is.
                min_p = power["min_conformal_p_at_max_n"]
                min_p_text = f"{min_p:.3f}" if min_p is not None else "n/a"
                lines.append(
                    f"│      max entity N={power['max_entity_n']} → min conformal "
                    f"p={min_p_text} > band "
                    f"{power['band_threshold']}; needs N >= {power['min_docs_for_band']}. "
                    f"Observed 0-rate bounds FPR only above {upper:.1%} "
                    "(rule of three)."
                )
    lines.append("╰────────────────────────────────────────────────────────────╯")
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", help="write JSON report to this path")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="treat uninformative gates as failures (use before quoting results)",
    )
    parser.add_argument(
        "--only",
        help=f"comma-separated subset of legs to run (valid: {', '.join(GATE_LEGS)}); "
        "default runs every leg",
    )
    parser.add_argument(
        "--write-band-rates",
        action="store_true",
        help="record gate G9's result in validation/band_rates.json (requires --strict; "
        "the teacher page quotes a band's rate only from a recorded G9 pass)",
    )
    parser.add_argument(
        "--write-proxy-band-rates",
        action="store_true",
        help="record gate G9P's result and per-trial records in "
        "validation/proxy_band_rates.json (never read by the teacher page)",
    )
    parser.add_argument(
        "--proxy-band-rates-out",
        help="with --write-proxy-band-rates: write to this path instead (a run with "
        "switches on, kept beside the default-settings file)",
    )
    args = parser.parse_args(argv)
    if args.write_band_rates and not args.strict:
        parser.error("--write-band-rates requires --strict")
    try:
        only = _parse_only(args.only)
    except ValueError as exc:
        parser.error(str(exc))

    # Positional-free call when nothing was selected keeps the monkeypatched
    # zero-argument run_all stand-ins in tests/test_calibration_gate.py valid.
    results = run_all() if only is None else run_all(only=only)
    print(render(results))
    if args.write_band_rates:
        g9 = [r for r in results if r.name == "G9"]
        if not g9:
            print("band rates: G9 did not run (use --only G9 or run every leg); nothing written")
        else:
            written = write_band_rates(g9[-1])
            print(f"band rates: wrote {written} (verdict {g9[-1].verdict})")
    if args.write_proxy_band_rates:
        g9p = [r for r in results if r.name == "G9P"]
        if not g9p:
            print("proxy band rates: G9P did not run (use --only G9P); nothing written")
        else:
            records = list(_LAST_G9P_RECORDS)
            written = write_proxy_band_rates(
                g9p[-1],
                records,
                Path(args.proxy_band_rates_out) if args.proxy_band_rates_out else None,
            )
            print(f"proxy band rates: wrote {written} (verdict {g9p[-1].verdict})")
    if args.out:
        from original.quantum.typicality import (
            MONITOR_FAR_THRESHOLD,
            NO_ACTION_CENTRAL_THRESHOLD,
            NO_ACTION_FAR_THRESHOLD,
            SCHEDULE_FAR_THRESHOLD,
        )
        from validation.experiment import build_spec, spec_to_dict, summarize_author_docs

        # Reload the same three corpora run_all() scored — cheap (text-file
        # reads only) and keeps run_all()'s own return type (list[GateResult])
        # untouched, so the monkeypatched-run_all tests in
        # tests/test_calibration_gate.py (which replace run_all with a bare
        # lambda returning a plain list) don't have to change shape.
        seminary_texts = _load_seminary_texts()
        public_authors_texts = _load_public_authors_baseline_texts()
        plato_texts = _load_plato_texts_by_dialogue()

        # FIX 2: "seminary" / "public_authors" / "plato" below are the three
        # LOADED corpora (43 authors / 271 documents) — the correct
        # denominator for G4 (early/middle/late grouping over the full Plato
        # set) and G6 (native_english fairness slice), which both consume
        # these texts as-is with no per-entity filter. G1 alone additionally
        # applies its own >= 5-texts-per-entity LOO eligibility filter
        # (_score_corpus_for_g1 skips anything shorter) and therefore scores
        # a narrower pool — 24 entities / 216 folds. Reporting only the
        # loaded totals would let a reader attribute G1's flagged rate to
        # all 271 documents across 43 authors, when it was actually measured
        # over the 216 held-out folds behind "g1_scored" below — exactly
        # the raw-vs-measured conflation this validation layer exists to
        # prevent (see validation/public_authors/run.py's identical
        # eligible-narrowing precedent, ~line 229: "a run narrowed by --only
        # or by corpus policy must report what it measured, not what the raw
        # manifest contains"). Kept ALONGSIDE the loaded totals, rather than
        # narrowing them in place, because those totals are also the
        # genuinely correct denominator for G4/G6 above — narrowing this
        # dict to G1's subset would make it wrong for the other two gates.
        g1_scored_texts_by_id = {
            entity_id: texts
            for entity_id, texts in {**seminary_texts, **public_authors_texts, **plato_texts}.items()
            if len(texts) >= 5
        }

        spec = build_spec(
            task="calibration_suite",
            corpora={
                "seminary": summarize_author_docs(
                    seminary_texts, "synthetic_template+real_historical"
                ),
                "public_authors": summarize_author_docs(public_authors_texts, "real_historical"),
                "plato": summarize_author_docs(plato_texts, "real_historical"),
                "g1_scored": summarize_author_docs(
                    g1_scored_texts_by_id, "g1_loo_eligible_subset"
                ),
            },
            windowing={"source": "corpus documents as-is"},
            aggregation={"tier_rule": "median"},
            thresholds={
                "g1_flagged_rate": 0.05,
                "g3_top1": 0.7,
                "g6_ratio": 2.0,
                "g7_cross_topic_fp": _G7_FP_BAR,
                "g7_impostor_catch": _G7_CATCH_BAR,
                "g7_cross_genre_auc": _G7_AUC_BAR,
                "g8_min_class_precision": _G8_PRECISION_BAR,
                "g8_abstention": _G8_ABSTENTION_BAR,
                "g8_control_margin": _G8_CONTROL_MARGIN,
                "no_action_far_threshold": NO_ACTION_FAR_THRESHOLD,
                "no_action_central_threshold": NO_ACTION_CENTRAL_THRESHOLD,
                "monitor_far_threshold": MONITOR_FAR_THRESHOLD,
                "schedule_far_threshold": SCHEDULE_FAR_THRESHOLD,
            },
        )
        Path(args.out).write_text(
            json.dumps(
                {
                    "experiment": spec_to_dict(spec),
                    "vector_cache": LAST_RUN_VECTOR_CACHE,
                    "only": sorted(only) if only else None,
                    "gates": [asdict(r) for r in results],
                },
                indent=2,
            )
        )
    failing = [r for r in results if r.verdict == "fail"]
    uninformative = [r for r in results if r.verdict == "uninformative"]
    if uninformative:
        # FIX 4: the lenient default (an uninformative gate does not fail
        # unless --strict) is a deliberate plan-level policy — it stays the
        # default here — but a green exit code must never be quotable in
        # silence. Print this in BOTH strict and non-strict runs so the
        # trailing line always names what a bare exit code hides.
        #
        # FIX D: the tail sentence must be mode-conditional. Under --strict
        # these gates WERE folded into `failing` (below), so "not counted as
        # failure; re-run with --strict" is false and self-referential in
        # that mode — say what actually happened in each mode instead.
        names = ", ".join(r.name for r in uninformative)
        if args.strict:
            tail = "counted as a failure because --strict is set."
        else:
            tail = "not counted as failure; re-run with --strict to fail on these."
        print(f"{len(uninformative)} gate(s) UNINFORMATIVE ({names}) — {tail}")
    if args.strict:
        failing = failing + uninformative
    return 1 if failing else 0


if __name__ == "__main__":
    sys.exit(main())
