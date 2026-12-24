"""
quantum/scoring.py — Born-rule deviation scoring + Layer 7 output.

Core equations
──────────────
  Born probability:  P = ξᵀ ρ ξ         ∈ (0, 1]
  Raw deviation:     D_raw = 1 − P

Trajectory adjustment
─────────────────────
  cos_sim = (δψ · ξ) / (‖δψ‖ ‖ξ‖)
  growth    (cos > +0.25) → D_adj = D_raw × 0.75   (dampened)
  lateral   (|cos| < 0.25) → D_adj = D_raw × 1.0
  regressive(cos < −0.20) → D_adj = D_raw × 1.15   (amplified)

  Phase 2 (IDENTITY_AXIS=1): the growth × 0.75 dampening above is disabled
  (factor becomes 1.0) — the identity axis's (too-far, distinctively-theirs)
  -> monitor cell handles the same benign-growth-vs-fraud distinction with
  actual evidence instead of an unconditional discount. The trajectory
  direction/alignment/confidence are still computed and reported either way.

Interference decomposition
──────────────────────────
  Contribution of feature i to Born probability:
      c_i = (ρ ξ)[i] × ξ[i]        (sums to P)

  Expected contribution per feature if uniform: P / D
  Constructive: c_i > P/D (co-varying as expected)
  Destructive:  c_i < P/D (breaking expected pattern)

  Cross-feature entanglement anomaly for pair (i, j):
      expected = ρ[i,j]         (baseline co-variance)
      observed = ξ[i] × ξ[j]   (submission product)
      anomaly  = |expected − observed| × max(|ρ[i,j]|, 0.01)
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, ClassVar

if TYPE_CHECKING:
    from original.ai_likelihood import AiLikelihoodResult
    from original.baseline_integrity import BaselineIntegrity
    from original.fusion.expert import FusedScoreResult
    from original.quantum.longitudinal import DriftAnalysis, TrendAwareTypicality
    from original.style_authorship import StyleAuthorshipResult
    from original.tension_arc import TensionArcResult

import numpy as np

from ..constants import (
    ACTION_THRESHOLDS,
    ALL_FEATURE_CODES,
    FEATURE_DIM,
    FEATURE_NAMES,
    FEATURE_TIER,
    LENGTH_BUCKETS_BY_TOKENS,
    LENGTH_WEIGHT_SCHEDULE,
    TIER_WEIGHTS,
    TOPIC_INFLATE_GAIN,
    TOPIC_NOVELTY_BOUNDS,
    TOPIC_SENSITIVITY,
    TRAJECTORY_GROWTH_THRESHOLD,
    TRAJECTORY_REGRESSIVE_THRESHOLD,
)
from ..features.baseline_scope import NOT_COMPUTED_FOR_BASELINES_MASK
from ..features.feature_flags import is_text_v3
from . import pattern_distance as _pd
from . import writing_mixes as _wm
from .families_fs3 import apply_families
from .fs3_thresholds import action_thresholds_for
from .habit_weights import habit_weight_factor, preserve_sum_of_squares, reference_reading
from .length_match import (
    LENGTH_MATCHED_ACTION_THRESHOLDS,
    LengthMatchedState,
    LengthMatchedSubmission,
)
from .state import StudentState, _unit

log = logging.getLogger(__name__)

# Submissions under this many words get a provisional-confidence note in the
# recommendation rationale and the professor confidence note. Chosen from the
# length-stability study (validation/stability/): feature discriminability
# degrades sharply below ~300 words. Prose only — never changes the action.
SHORT_SUBMISSION_TOKENS = 300

# Divisor that maps rms_z → deviation_score via tanh(rms_z / D). Governs where
# the ACTION_THRESHOLDS bands (flag floor = schedule_conversation at 0.60) fall
# on the rms_z scale: flagging begins at rms_z ≈ D · arctanh(0.60) = 0.693·D.
#
# Cold-start de-saturation recalibration (gap T-01, 2026-09-15)
# ─────────────────────────────────────────────────────────────
# The prior 1.5 was calibrated against an assumed genuine rms_z ≈ 0.6, which is
# roughly HALF the value a genuine author's own cross-work holdout actually
# produces at the pilot's 3–5 authenticated baselines. Measured at the live
# API cert path (flags off, validation/public_authors, 11 authors, N=3 & N=5):
#     genuine cross-work rms_z : range 0.78–1.58, median ≈ 1.2   (adj_factor 1.0)
#     impostor (diff-author)   : median ≈ 1.65 at N=5
# Under /1.5 the flag floor sits at rms_z ≈ 1.04 — INSIDE the genuine range — so
# 10/11 genuine holdouts were crushed to 0.62–0.78 (schedule/escalate): the
# saturation false-positive defect. tanh is monotone, so raising D preserves the
# impostor-over-genuine ordering by construction; it only slides the flag floor.
#
# D = 2.35 puts the flag floor at rms_z ≈ 1.63 — ABOVE the whole measured
# genuine cross-work range (so genuine holdouts land in no_action/monitor) and
# BELOW the impostor median (so > 50% of impostors still reach schedule+). The
# viable window is a PLATEAU, not a fitted point: every D in [2.30, 2.375]
# yields the identical cert verdict (0/11 genuine flagged at N=3/5/10; 7/11
# impostors flagged at N=5). Below ≈2.28 genuine false positives reappear;
# above ≈2.38 this corpus's weak same-era-human impostor signal (median rms_z
# only ~1.65, NOT the 3–4 an AI ghostwriter would show) drops below the 50%
# witness bar — which is why 3.0/4.0/5.0 are NOT usable here. 2.35 is the plateau
# centre, maximally clear of both cliffs. ⚠️ The ABSOLUTE false-positive rate is
# NOT validated against real student writing (pilot data is Postgres on Render,
# unavailable here); this corpus certifies "saturation removed AND genuine/
# impostor discrimination preserved", nothing about the true operating point.
#
# NOT the fusion channel divisor: original/fusion/channels.py:_TANH_DIVISOR = 1.5
# is baked into original/data/fused_score_v1.json and must stay 1.5 — that is an
# independent path and the two are not required to match.
_DEVIATION_TANH_DIVISOR = 2.35

# Pre-built per-feature tier-weight vector (shape D,) — applied to z-scores
# so that high-identity tiers (6=idiosyncratic, 11=error ecology, 4=char/punct)
# dominate the deviation score over noisier tiers (3=rhetorical, 9=argument).
_TIER_WEIGHT_VECTOR = np.array(
    [TIER_WEIGHTS.get(FEATURE_TIER[code], 1.0) for code in ALL_FEATURE_CODES],
    dtype=np.float64,
)


# ── Length-adaptive scaling (Phase 2 of length-stability work) ───────────────
#
# When LENGTH_ADAPTIVE_WEIGHTS=1, the deviation-score weight vector is
# multiplied by a per-tier factor chosen from the bucket that contains the
# submission's n_tokens. The buckets + factors live in
# original/constants.py:LENGTH_WEIGHT_SCHEDULE; this module just plumbs
# them into the score() math.
#
# Pre-build one length-scale vector per bucket so the per-call cost is a
# single np multiply, not a FEATURE_DIM-feature Python loop.
def _build_length_scale_vector(bucket: str) -> np.ndarray:
    factors = LENGTH_WEIGHT_SCHEDULE[bucket]
    return np.array(
        [factors.get(FEATURE_TIER.get(code, 0), 1.0) for code in ALL_FEATURE_CODES],
        dtype=np.float64,
    )


_LENGTH_SCALE_VECTORS: dict[str, np.ndarray] = {
    b: _build_length_scale_vector(b) for b in LENGTH_WEIGHT_SCHEDULE
}


def _length_bucket_for(n_tokens: int) -> str:
    """Map a word count to the matching LENGTH_BUCKETS_BY_TOKENS key."""
    for name, (lo, hi) in LENGTH_BUCKETS_BY_TOKENS.items():
        if lo <= n_tokens < hi:
            return name
    return "long"  # safety net: anything past the last bucket reads as 'long'


# ── Topic-adaptive variance inflation ────────────────────────────────────────
#
# Pre-build the per-feature sensitivity vector once. An absent code reads as
# 1.0 (median sensitivity), so the shipped empty TOPIC_SENSITIVITY table
# yields an all-ones vector and the multiplier reduces to 1 + GAIN * d_eff.
_TOPIC_SENSITIVITY_VECTOR = np.array(
    [TOPIC_SENSITIVITY.get(code, 1.0) for code in ALL_FEATURE_CODES],
    dtype=np.float64,
)

# Below this topic distance the correction is a no-op. Reusing the already-
# calibrated "low novelty" bound rather than inventing a second threshold.
_TOPIC_NOVELTY_FLOOR = float(TOPIC_NOVELTY_BOUNDS["low"])


def _topic_inflation_vector(manifest: dict | None) -> np.ndarray | None:
    """
    Per-feature sigma multiplier derived from the manifest's topic distance.

    Returns None — rather than an all-ones array — whenever the multiplier
    would be exactly 1.0: no manifest, no usable ``baseline_distance``, or a
    distance at or below ``_TOPIC_NOVELTY_FLOOR``. The caller skips the
    multiply entirely on None, which is what makes ``d <= 0.25`` bit-for-bit
    identical to flag-off rather than merely numerically close.

    Also returns None whenever ``manifest["topic"]["degraded"]`` is truthy.
    ``resolve_topic`` (context/resolvers.py) returns its 0.5 sentinel on
    every failure path (missing sklearn, empty baseline_texts, centroid
    underflow, internal exception) WITHOUT raising, so those failures never
    reach ``run_resolvers``' ``_errors`` list — this is the only place that
    can catch them. 0.5 is the maximum reachable ``baseline_distance`` (see
    resolve_topic's docstring: TF-IDF cosine_sim ∈ [0, 1] bounds distance to
    [0, 0.5]), so treating a degraded resolution as ordinary input would
    apply the single strongest possible sigma widening to every resolver
    failure — the opposite of failing safe. The ``degraded`` flag is checked
    instead of, not in addition to, changing what 0.5 means: the sentinel
    value itself is untouched so ``manifest._derive_directives``'s
    ``novelty == "medium"`` behaviour for ADAPTIVE_WEIGHTS_ENABLED users is
    unaffected.
    """
    if not manifest:
        return None
    topic = manifest.get("topic") or {}
    if topic.get("degraded"):
        return None
    distance = topic.get("baseline_distance")
    # bool is an int subclass; reject it explicitly so True can't read as 1.0.
    if isinstance(distance, bool) or not isinstance(distance, int | float):
        return None
    distance = float(distance)
    if not np.isfinite(distance):
        return None
    distance = min(max(distance, 0.0), 1.0)

    d_eff = (distance - _TOPIC_NOVELTY_FLOOR) / (1.0 - _TOPIC_NOVELTY_FLOOR)
    if d_eff <= 0.0:
        return None

    return 1.0 + TOPIC_INFLATE_GAIN * d_eff * _TOPIC_SENSITIVITY_VECTOR


# ── Characteristic per-student feature weighting ─────────────────────────────
#
# Every other weighting mechanism in this module is POPULATION-derived: the
# static TIER_WEIGHTS vector, the manifest's context-adaptive weights, the
# per-tier length schedule. None of them ask which features are characteristic
# of THIS student. The classic representative-and-distinctive criterion from
# the stylometry literature is the ratio of between-author spread to
# within-author spread, and both quantities are already in scope at the
# weight-selection site: the impostor pool's sigma_null (null_pool.
# build_impostor_stats) and the student's own baseline_std.
#
#     w_char_i  ∝  sigma_null_i / max(baseline_std_i, floor)
#
# Large ratio  = peers are all over the place on this feature but the student
#                is consistent  → identity signal, weight it up.
# Small ratio  = the student varies as much as the population does → noise.
#
# Floor: 0.005, the SAME value as null_pool.SIGMA_FLOOR and the hard minimum
# inside state.baseline_std (and the same literal _llr_deviation floors
# sigma_null with a few dozen lines below). state.baseline_std is in fact
# ALREADY floored at max(0.005, 0.15/sqrt(N)) — strictly above this floor for
# any real N — so the np.maximum here is defensive against a hand-built or
# overridden std array, not load-bearing on the production path. A third
# convention was deliberately not introduced.
_CHARACTERISTIC_SIGMA_FLOOR = 0.005

# The median-normalised ratio is clipped to the same [0.5, 2.0] band
# LENGTH_WEIGHT_SCHEDULE's raw factors are clipped to. Without it a single
# feature whose baseline_std sits at the floor while the peer pool is wide
# can take a ratio in the tens and dominate rms_z on its own — the exact
# single-feature-dominance failure the +-4 winsorisation exists to prevent
# on the z side. Same ordering as LENGTH_WEIGHT_SCHEDULE: clip FIRST, then
# Σ(w²)-rescale — so the RETURNED factors are the clipped band times a single
# uniform alpha and can sit slightly outside [0.5, 2.0] (alpha < 1 whenever
# the redistribution added variance). The bound constrains the RATIO spread,
# not the post-rescale amplitude; letting the clip win instead would break
# the Σ(w²) guarantee, which is the more important of the two.
_CHARACTERISTIC_CLIP_LO = 0.5
_CHARACTERISTIC_CLIP_HI = 2.0


def _characteristic_weight_factor(
    state: StudentState,
    impostor_stats: tuple[np.ndarray, np.ndarray] | None,
    base_weight_vec: np.ndarray,
    active: np.ndarray,
) -> np.ndarray | None:
    """
    Per-feature multiplier for ``base_weight_vec``, or None to abstain.

    Returns None — rather than an all-ones array — on every ill-defined
    input, so the caller can skip the multiply entirely and stay bit-for-bit
    identical to flag-off rather than merely numerically close. Abstains when:

      * ``impostor_stats`` is None (no peer pool — NULL_MODEL may be off, or
        the tenant is below null_pool's cohort floors),
      * the student has < 2 contributing baseline samples, where
        ``state.baseline_std`` is the flat 0.15 uncertainty PRIOR rather than
        a measurement of the student (the ratio would then be a statement
        about the peer pool alone),
      * shapes disagree with FEATURE_DIM, any input is non-finite or
        negative, the active mask selects nothing, or the base weight vector
        is degenerate over the active set (Σ(w²) == 0, which makes the
        rescale 0/0).

    ``active`` is ``state.active_feature_mask`` as the caller already
    computed it, and it is NOT an optional refinement — see "which feature
    set" below.

    Normalisation: the raw ratios are divided by their median and clipped,
    then rescaled so that ``sum((base_weight_vec × factor)²)`` equals
    ``sum(base_weight_vec²)``. That Σ(w²) preservation is the load-bearing
    part and is NOT interchangeable with the naive "mean factor = 1.0"
    normalisation — see the block comment on LENGTH_WEIGHT_SCHEDULE in
    original/constants.py, which records that the mean-1.0 fix left Σ(w²)
    inflated (variance adds to a sum of squares), shifted mean deviation
    0.796 → 0.893 on a 717-sample corpus, and collapsed threshold-based
    classification. Preserving Σ(w²) means this flag RE-DISTRIBUTES weight
    across features without inflating or deflating the tanh-calibrated rms_z
    on average. The median division is therefore only there to centre the
    ratios before the clip (a uniform rescale is absorbed by the Σ(w²) step
    regardless).

    WHICH feature set Σ(w²) is preserved over: the ACTIVE one. Every
    consumer of the weight vector (``_rms_z_from_z``, ``_llr_deviation``,
    ``encode_amplitudes``) multiplies by ``active`` and divides by
    ``n_active``, so the only sum of squares that reaches rms_z is the one
    taken over active features. Normalising over all FEATURE_DIM features
    instead does NOT hold rms_z fixed on average, and the error is not
    random: the inactive set is systematically at the clip FLOOR. Tier 17 +
    Tier 18 (12 features, and the two highest tier weights — ~18% of the
    static Σ(w²)) are in DISABLED_FEATURE_GROUPS by default, so every
    baseline sample carries exactly 0.5 there; the peer pool is equally
    constant, which pins sigma_null at null_pool.SIGMA_FLOOR while
    baseline_std sits at its own adaptive floor, and the ratio lands
    deterministically on _CHARACTERISTIC_CLIP_LO. Releasing that energy and
    handing it to the live features through one uniform alpha measured
    +16% active Σ(w²) and a ×1.08 rms_z on a realistic profile (5 baselines,
    4 peers, n_active = 95/109) — i.e. a uniform upward false-positive bias
    unrelated to how characteristic anything is, which is the same regression
    class constants.py records for the mean-1.0 normalisation. Both sums are
    preserved here in fact, because inactive features are left at exactly
    1.0 and the rescale only touches the active ones; the active set is the
    one that is load-bearing.

    The rescale is relative to the vector actually SELECTED by the caller
    (static tier weights or the Phase-5 adaptive vector), which is why that
    vector is a parameter rather than assumed to be _TIER_WEIGHT_VECTOR.

    Denominator caveat: the within-student spread in the ratio is
    ``state.baseline_std`` — the student's OWN measured spread. When
    BAYESIAN_PRIOR_ENABLED=1 and the student is cold-start, the `sigma` that
    standardises z at the call site is a blend of that and the cohort prior's
    std, so the two are not the same quantity. That is deliberate: the factor
    is a claim about how internally consistent THIS student is relative to
    peers, and blending peer spread into the denominator would partially
    cancel the numerator (sigma_null is drawn from the same peer population).
    It does mean the factor is not exactly ``sigma_null / sigma_used_for_z``
    under that flag combination.
    """
    if impostor_stats is None:
        return None
    if state.authenticated_count < 2:
        return None
    try:
        _mu_null, sigma_null = impostor_stats
    except (TypeError, ValueError):
        return None

    sigma_null = np.asarray(sigma_null, dtype=np.float64)
    base = np.asarray(base_weight_vec, dtype=np.float64)
    baseline_std = np.asarray(state.baseline_std, dtype=np.float64)
    active_mask = np.asarray(active).astype(bool)
    if not (
        sigma_null.shape == (FEATURE_DIM,)
        and base.shape == (FEATURE_DIM,)
        and baseline_std.shape == (FEATURE_DIM,)
        and active_mask.shape == (FEATURE_DIM,)
    ):
        return None
    if not (
        np.all(np.isfinite(sigma_null))
        and np.all(np.isfinite(base))
        and np.all(np.isfinite(baseline_std))
    ):
        return None
    if np.any(sigma_null < 0.0):
        return None
    if not active_mask.any():
        return None

    ratio = sigma_null / np.maximum(baseline_std, _CHARACTERISTIC_SIGMA_FLOOR)
    # Median over ACTIVE features only, for the same reason as the rescale:
    # the inactive ratios are pinned constants, so including them drags the
    # centring point by an amount that depends on how many features happen to
    # be disabled rather than on the student.
    median = float(np.median(ratio[active_mask]))
    if not np.isfinite(median) or median <= 0.0:
        return None

    # Inactive features keep an exact 1.0. They are masked out of every
    # consumer anyway, so the value is inert — but pinning it means Σ(w²) is
    # preserved over the full vector as well as the active set, and it keeps
    # dead features out of characteristic_factor_dispersion's arithmetic.
    factor = np.ones(FEATURE_DIM, dtype=np.float64)
    factor[active_mask] = np.clip(
        ratio[active_mask] / median, _CHARACTERISTIC_CLIP_LO, _CHARACTERISTIC_CLIP_HI
    )

    numer = float(np.sum(base[active_mask] ** 2))
    denom = float(np.sum((base[active_mask] * factor[active_mask]) ** 2))
    if not (np.isfinite(numer) and np.isfinite(denom)) or numer <= 0.0 or denom <= 0.0:
        return None
    factor[active_mask] *= float(np.sqrt(numer / denom))
    return factor


def _rms_z_from_z(
    z: np.ndarray,
    weight_vec: np.ndarray,
    active: np.ndarray,
    n_active: int,
) -> float:
    """
    Winsorise, weight, mask, and reduce a z-vector to a single rms_z.

    Extracted so the shadow-mode second pass under an inflated sigma uses
    the identical sequence rather than a copy that can drift. The +-4 cap is
    applied BEFORE weighting — see the block comment at the call site for why
    that ordering matters.
    """
    z_capped = np.clip(z, -4.0, 4.0)
    z_weighted = z_capped * weight_vec * active.astype(np.float64)
    if n_active > 0:
        return float(np.sqrt(np.sum(z_weighted**2) / n_active))
    return 0.0


# ── Output dataclasses ────────────────────────────────────────────────────────


@dataclass
class FeatureContribution:
    code: str
    name: str
    tier: int
    contribution: float  # normalised contribution to Born prob, can be negative
    direction: str  # "constructive" | "destructive" | "neutral"
    baseline_value: float  # mean feature value in baseline
    submission_value: float  # feature value in submission
    delta: float  # submission − baseline


@dataclass
class EntanglementAnomaly:
    feature_a: str
    feature_b: str
    tier_a: int
    tier_b: int
    expected_correlation: float
    observed_product: float
    anomaly_score: float
    label: str  # human-readable e.g. "T2–T3 discourse-rhetorical"


@dataclass
class InterferenceDecomposition:
    total_probability: float
    constructive_features: list[FeatureContribution]  # top 5
    destructive_features: list[FeatureContribution]  # top 5
    broken_entanglements: list[EntanglementAnomaly]  # top 3
    tier_breakdown: dict[str, float]  # fraction of prob by tier
    # Report-only: habit code -> how much it moved the distance, for every
    # habit the score used and no other. A ClassVar, set per instance by
    # _decompose, so it is not a dataclass field: nothing that serialises a
    # score (snapshots, reports) changes because it exists.
    score_sizes: ClassVar[dict[str, float] | None] = None


@dataclass
class AuthorshipSignal:
    authorship_probability: float
    deviation_score: float
    # ── Production Phase 6: amplitude-based signals ───────────────────────────
    # Both default to 0.0/None so existing callers see byte-identical output
    # when AMPLITUDE_SCORING_ENABLED is off.
    quantum_fidelity: float = field(default=0.0)
    # |⟨ψ_b|ψ_s⟩|² ∈ [0,1]; 1.0 = perfectly authentic, 0.0 = anomalous.
    fidelity_conformal_pvalue: float | None = field(default=None)
    # Conformal p-value from corrections feedback loop.
    # None when calibration set is empty (no historical authentic fidelities).
    # ── Rank-and-null work: explicit likelihood-ratio deviation ──────────────
    # None unless NULL_MODEL=impostor is set AND the caller supplied
    # impostor_stats to score(). deviation_score above answers "how far is
    # this from the claimed author's baseline?" (absolute distance).
    # llr_deviation_score answers "how much MORE like the claimed author is
    # this than like a typical OTHER author?" (relative distance — a proper
    # log-likelihood-ratio proxy). 0.5 = as consistent with one as the
    # other; → 1.0 = fits the impostor pool much better than the claimed
    # author (suspicious); → 0.0 = fits the claimed author much better
    # (genuine). See _llr_deviation() for the derivation.
    llr_deviation_score: float | None = field(default=None)


@dataclass
class TrajectoryConformance:
    direction: str
    alignment: float
    confidence: float
    adjustment_factor: float


@dataclass
class BaselineConfidence:
    purity: float
    sample_count: int
    authenticated_count: int
    effective_sample_count: float
    trajectory_confidence: float
    # Von Neumann entropy S = −Tr(ρ log ρ)/log(D) ∈ [0,1].
    # 0 = pure state (consistent baseline, high confidence).
    # 1 = maximally mixed (variable baseline, low confidence).
    von_neumann_entropy: float = field(default=0.0)


@dataclass
class DomainSignal:
    theological_register_score: float
    register_anomaly: bool
    confessional_balance: str  # "confessional" | "critical" | "balanced"


@dataclass
class RecommendedAction:
    action: str  # "no_action"|"monitor"|"schedule_conversation"|"escalate"
    confidence: float
    rationale: str


_TOPIC_INFLATION_MODES = frozenset({"off", "shadow", "on"})
_WRITER_LINE_MODES = frozenset({"off", "shadow", "on"})


def _parse_writer_line_mode(raw: str) -> str:
    """Map WRITER_LINE to a mode; anything unrecognised is "off"."""
    mode = (raw or "").strip().lower()
    return mode if mode in _WRITER_LINE_MODES else "off"


def _parse_topic_inflation_mode(raw: str) -> str:
    """
    Map TOPIC_VARIANCE_INFLATION to a mode. "1" is accepted as an alias for
    "on" so the flag reads like every other boolean flag in the table.
    Anything unrecognised falls back to "off" — an unparseable value must
    never silently enable a score-changing correction.
    """
    value = (raw or "").strip().lower()
    if value == "1":
        return "on"
    if value in _TOPIC_INFLATION_MODES:
        return value
    return "off"


_CHARACTERISTIC_MODES = frozenset({"off", "shadow", "on"})


def _parse_characteristic_mode(raw: str) -> str:
    """
    Map CHARACTERISTIC_WEIGHTS to a mode. Deliberately the same shape as
    _parse_topic_inflation_mode above, including "1" as an alias for "on" and
    the fall-back-to-"off" treatment of anything unrecognised: an unparseable
    value must never silently enable a score-changing reweighting.
    """
    value = (raw or "").strip().lower()
    if value == "1":
        return "on"
    if value in _CHARACTERISTIC_MODES:
        return value
    return "off"


_OPPORTUNITY_MASK_MODES = frozenset({"off", "shadow", "on"})
_HABIT_WEIGHTS_MODES = frozenset({"off", "shadow", "on"})


def _parse_habit_weights_mode(raw: str) -> str:
    """Map HABIT_WEIGHTS to a mode. Same rules as the parsers around it: "1"
    is an alias for "on", and anything unrecognised is "off", so a typo can
    never turn on a score-changing reweighting."""
    value = (raw or "").strip().lower()
    if value == "1":
        return "on"
    return value if value in _HABIT_WEIGHTS_MODES else "off"


_PATTERN_DISTANCE_MODES = frozenset({"off", "shadow", "on"})


def _parse_pattern_distance_mode(raw: str) -> str:
    """Map PATTERN_DISTANCE to a mode. Same rules as the parsers around it:
    "1" is an alias for "on", and anything unrecognised is "off", so a typo
    can never turn on a score-changing reading."""
    value = (raw or "").strip().lower()
    if value == "1":
        return "on"
    return value if value in _PATTERN_DISTANCE_MODES else "off"


_WRITING_MIXES_MODES = frozenset({"off", "shadow", "on"})


def _parse_writing_mixes_mode(raw: str) -> str:
    """Map WRITING_MIXES to a mode. Same rules as the parsers around it."""
    value = (raw or "").strip().lower()
    if value == "1":
        return "on"
    return value if value in _WRITING_MIXES_MODES else "off"


def _length_match_preview(run) -> tuple[float | None, str | None]:
    """The deviation_score and recommended action ``run()`` produces under
    "on", or (None, None) if it raised. Shadow must never fail a request that
    off would have served."""
    try:
        res = run()
        return float(res.authorship.deviation_score), res.recommendation.action
    except Exception:
        log.exception("length-match shadow preview failed: reported without it")
        return None, None


def _parse_length_matched_baseline_mode(raw: str) -> str:
    """
    Map LENGTH_MATCHED_BASELINE to a mode. Same rules as the parsers around
    it: "1" is an alias for "on", and anything unrecognised is "off", so a
    typo can never enable a score-changing correction.
    """
    value = (raw or "").strip().lower()
    if value == "1":
        return "on"
    if value in _OPPORTUNITY_MASK_MODES:
        return value
    return "off"


def _parse_length_matched_submission_mode(raw: str) -> str:
    """
    Map LENGTH_MATCHED_SUBMISSION to a mode. Same rules as the parsers around
    it: "1" is an alias for "on", and anything unrecognised is "off".
    """
    value = (raw or "").strip().lower()
    if value == "1":
        return "on"
    if value in _OPPORTUNITY_MASK_MODES:
        return value
    return "off"


def _parse_opportunity_mask_mode(raw: str) -> str:
    """
    Map OPPORTUNITY_MASK to a mode. Same shape as the two parsers above,
    including "1" as an alias for "on" and the fall-back-to-"off" treatment
    of anything unrecognised: an unparseable value must never silently enable
    a score-changing correction.
    """
    value = (raw or "").strip().lower()
    if value == "1":
        return "on"
    if value in _OPPORTUNITY_MASK_MODES:
        return value
    return "off"


@dataclass(frozen=True)
class ScoringConfig:
    """
    Every input to ``score()`` that used to be read live from ``os.environ``
    or fetched from ``store`` inside the function body (WS-7 step 1). This is
    the ONE place those eleven env vars are read (via :meth:`from_env`) — the
    scoring math itself is now a pure function of its arguments.

    ``ScoringConfig()`` (all defaults) reproduces the flags-OFF, no-calibration-
    data Phase 1 behaviour exactly, so a no-arg ``score()`` call stays
    byte-identical. Callers that need live env/store state must build one
    explicitly with :meth:`from_env` and pass persistence lookups in — this
    module never imports ``store`` itself.
    """

    # ── formerly os.environ.get() reads inside score() ────────────────────────
    bayesian_prior_enabled: bool = False  # was BAYESIAN_PRIOR_ENABLED, :512
    prior_weight: float = 3.0  # was PRIOR_WEIGHT, :524
    length_adaptive_weights: bool = False  # was LENGTH_ADAPTIVE_WEIGHTS, :553
    null_model: str = "none"  # was NULL_MODEL, :586
    amplitude_scoring_enabled: bool = False  # was AMPLITUDE_SCORING_ENABLED, :597
    secret_key: str = ""  # was SECRET_KEY, :602
    typicality_scoring_enabled: bool = False  # was TYPICALITY_SCORING
    typicality_pooled_calibration: bool = False  # was TYPICALITY_POOLED_CALIBRATION
    # Phase 2: promotes llr_deviation_score to a co-equal "identity" axis,
    # combined with the typicality axis via a 3x3 action matrix
    # (_identity_axis_action). Only takes effect when null_model == "impostor"
    # AND a typicality band is available — see _recommend()'s wiring.
    identity_axis_enabled: bool = False  # was IDENTITY_AXIS
    # How llr_deviation_score (NULL_MODEL=impostor) is allowed to influence
    # the recommended action. A 2026-08 leave-one-genre-out study (C.S. Lewis
    # corpus vs a Chesterton impostor pool, see
    # validation/genre_crossgenre_2026-08/) found the raw deviation_score
    # alone WORSE than chance (mean AUC 0.39) at telling a genuine cross-
    # genre submission from a different author's writing, while
    # llr_deviation_score alone scored 0.86 — this flag is how that signal
    # graduates from observation to actually changing a verdict.
    #   "gate"    — DEFAULT as of 2026-08. llr may only DOWNGRADE an action
    #               one severity step (targets the genre-driven false-
    #               positive failure mode). Validated on the Lewis/Chesterton
    #               corpus (cuts the false-positive rate at
    #               schedule_conversation+ 50%→42%, escalate 11%→7%, with
    #               only a 1–2pt cost to the impostor catch rate at the same
    #               bars) and confirmed safe-generalizing on the 10-author
    #               validation/public_authors/ corpus. NOT yet validated
    #               against real student submissions — a deliberate accepted
    #               risk, not an oversight; re-check against real pilot data
    #               as it becomes available.
    #   "shadow"  — log-only, action unchanged byte-for-byte (the previous
    #               default; still the safest choice for a caller that wants
    #               zero behavior change while observing what "gate" would
    #               have decided).
    #   "trigger" — llr may only UPGRADE no_action→monitor (adds sensitivity;
    #               measured as a no-op on the cross-genre corpus — not yet
    #               validated for the scenario it would actually help).
    #   "blend"   — action tier is re-derived from a 50/50 blend of
    #               deviation_score and llr_deviation_score. DO NOT ENABLE:
    #               looked best on false-positive rate alone, but collapsed
    #               genuine-impostor severity when checked at a matched bar.
    #   "rebind"  — action tier is set from llr_deviation_score alone, via
    #               LLR_REBIND_THRESHOLDS (can raise or lower any number of
    #               steps). Only applies with null_model="impostor" and a real
    #               llr_deviation_score. Thresholds are placeholders pending
    #               calibration; off unless explicitly selected.
    llr_action_mode: str = "gate"  # was LLR_ACTION_MODE
    # Per-writer verdict line (WRITER_LINE): "off" (default) never computes
    # it; "shadow" attaches writer_line_z / writer_line_action without
    # touching recommendation; "on" replaces the base tier from _recommend()
    # with the writer-line tier before the LLR step and catastrophic drift.
    writer_line: str = "off"  # was WRITER_LINE
    # Topic-adaptive variance inflation (see original/constants.py's
    # TOPIC_SENSITIVITY block and the 2026-08 topic-invariance spec).
    #   "off"    — DEFAULT. Byte-identical to Phase 1.
    #   "shadow" — compute the corrected score and attach it as
    #              deviation_score_inflated; deviation_score and
    #              recommendation are untouched. Stage 1 of rollout, and the
    #              only way to learn the real distribution of topic distance
    #              in pilot traffic.
    #   "on"     — inflate sigma for real. CHANGES SCORES. Gated on gate G7
    #              passing in both hold-out directions.
    topic_variance_inflation: str = "off"
    # Characteristic per-student feature weighting (see
    # _characteristic_weight_factor above). Weights each feature by the ratio
    # of between-student spread (the impostor pool's sigma_null) to
    # within-student spread (this student's baseline_std), Σ(w²)-preserving
    # OVER THE ACTIVE FEATURE SET (the only one rms_z sums over — see the
    # helper's docstring; normalising over all 109 inflates every score).
    #   "off"    — DEFAULT. Byte-identical to Phase 1.
    #   "shadow" — weight_vec is NOT touched; the reweighted rms_z and the
    #              deviation score it would produce are attached report-only
    #              as characteristic_rms_z_preview /
    #              characteristic_deviation_preview, alongside
    #              characteristic_factor_dispersion. The only way to learn
    #              whether the factor is non-trivial on real traffic before
    #              letting it move a verdict.
    #   "on"     — CHANGES SCORES. Not validated: gate G-P3 requires the
    #              leave-one-genre-out corpus in
    #              validation/genre_crossgenre_2026-08/ and has not been run.
    characteristic_weights: str = "off"
    # Leave out of the comparison any measurement the paper being scored gave
    # no chance to occur (see original/features/opportunity.py). A share such
    # as that_which_ratio returns a placeholder when the paper has no eligible
    # construction; without this, that placeholder is compared with the
    # student's real past values as if the student had changed.
    #   "off"    : DEFAULT. Byte-identical, whatever mask the caller passes.
    #   "shadow" : nothing is left out; the score that "on" would produce is
    #              attached report-only as opportunity_deviation_preview,
    #              with the list of unmeasured features.
    #   "on"     : CHANGES SCORES. Unmeasured features leave the active set
    #              for this paper, and rms_z is averaged over what remains.
    #              Not validated on real student writing.
    # Only takes effect when the caller passes score(unmeasured_mask=...).
    opportunity_mask: str = "off"
    # Compare a paper much shorter than the student's past papers with those
    # papers re-measured in pieces of its own length (see
    # original/quantum/length_match.py). Whole long papers give a mean and a
    # spread that a short paper cannot match whoever wrote it.
    #   "off"    : DEFAULT. Byte-identical, whatever state the caller passes.
    #   "shadow" : nothing changes; the score "on" would produce is attached
    #              report-only as length_match_deviation_preview.
    #   "on"     : CHANGES SCORES. Mean, spread and active set come from the
    #              pieces. Not validated on real student writing.
    # Only takes effect when the caller passes score(length_matched_state=...).
    length_matched_baseline: str = "off"
    # Weight each habit by how well it tells writers apart
    # (original/quantum/habit_weights.py; original/data/habit_reference_v1.json
    # for FEATURE_SET=1 ids, habit_reference_fs3_v1.json for FEATURE_SET=3 ids,
    # none for FEATURE_SET=2, which abstains).
    #   "off"    : DEFAULT. Byte-identical.
    #   "shadow" : nothing changes; the score "on" would produce is attached
    #              report-only as habit_weights_deviation_preview /
    #              habit_weights_action_preview, with habit_reference (which
    #              reference group the paper sits nearest on the best habits).
    #   "on"     : CHANGES SCORES. Weight moves between habits (sum of
    #              squared weights over the compared habits kept). Not
    #              validated on real student writing.
    habit_weights: str = "off"
    # The mirror case: compare a paper much LONGER than the student's past
    # papers using the mean of its own pieces, each about the length of a
    # typical past paper (length_match.build_length_matched_submission).
    #   "off"    : DEFAULT. Byte-identical, whatever the caller passes.
    #   "shadow" : nothing changes; the score "on" would produce is attached
    #              report-only as length_match_submission_deviation_preview.
    #   "on"     : CHANGES SCORES. The submission vector is the piece mean.
    #              Not validated on real student writing.
    # Only takes effect when the caller passes
    # score(length_matched_submission=...), and never on a paper the
    # length-matched baseline (above) was handed for.
    length_matched_submission: str = "off"
    # Read the paper by the pattern of its habits (cosine Delta with
    # steadiness weights; original/quantum/pattern_distance.py,
    # original/data/pattern_distance_v1.json).
    #   "off"    : DEFAULT. Byte-identical.
    #   "shadow" : nothing changes; the pattern distance and the score and
    #              action "on" would produce are attached report-only.
    #   "on"     : CHANGES SCORES. deviation_score is the pattern distance
    #              mapped onto the product's bands, read against the
    #              product's cut points ahead of an admin-tuned set. Not
    #              validated on real student writing.
    # Abstains to exactly off under another measurement than v1, an applied
    # length match (either direction) or fewer than 3 contributing past papers.
    pattern_distance: str = "off"
    # Join the balance of small everyday words and of grammar pairs to the
    # score (original/quantum/writing_mixes.py, writing_mixes_v1.json).
    #   "off"    : DEFAULT. Byte-identical, whatever the caller passes.
    #   "shadow" : nothing changes; the two distances and the score and action
    #              "on" would produce are attached report-only.
    #   "on"     : CHANGES SCORES. Not validated on real student writing.
    # Only takes effect when the caller passes score(writing_mixes=...).
    # Abstains to exactly off under an applied length match (either
    # direction) or a measurement the reference has no formula for.
    writing_mixes: str = "off"
    # The measurement this score actually used (original/measurement.py,
    # ``plan.used``), set by the score route; never read from the environment.
    # Under a FEATURE_SET=3 id ("fs3", "fs3+matter", ...) the action is read
    # against FS3_ACTION_THRESHOLDS (original/quantum/fs3_thresholds.py),
    # since ACTION_THRESHOLDS were set on v1 scores. "v1" (the default) and
    # every fs2/splitter/paragraph id leave the action exactly as before.
    measurement: str = "v1"

    # ── formerly call-time `from ..store import ...` ──────────────────────────
    # Confirmed-authentic fidelity scores for this student, for the conformal
    # p-value (was ``store.get_authentic_fidelities(student_id)``).
    authentic_fidelities: list[float] | None = None
    # Cross-student genre prior {"mean": ndarray, "std": ndarray, "n_samples": int}
    # already resolved for the CURRENT submission's genre (was
    # ``store.get_genre_stats(genre, tenant, exclude_student_id)``) — the caller must do the genre
    # and tenant lookups since only it knows which genre applies and which
    # student is being scored before calling score().
    genre_stats: dict | None = None
    # Admin calibration-lab "Apply thresholds" result (was
    # ``store.get_active_tuned_thresholds()``) — a dict with at least
    # ``no_action``/``monitor``/``escalate`` cut points, or None if no tuned
    # set has ever been applied. When present, ``_recommend()`` prefers these
    # cut points over the static ``ACTION_THRESHOLDS`` bands for the
    # deviation-only action selection (the branch that runs when the
    # typicality axis is off or produced no band); see ``_recommend()`` and
    # ``_tuned_action_bands()`` for the exact precedence and the monotonicity
    # guard that falls back to ``ACTION_THRESHOLDS`` on malformed data.
    tuned_action_thresholds: dict | None = None

    @classmethod
    def from_env(cls) -> ScoringConfig:
        """Build a config from the current environment. The ONE place these twelve vars are read."""
        return cls(
            bayesian_prior_enabled=os.environ.get("BAYESIAN_PRIOR_ENABLED", "0") == "1",
            prior_weight=float(os.environ.get("PRIOR_WEIGHT", "3.0")),
            length_adaptive_weights=os.environ.get("LENGTH_ADAPTIVE_WEIGHTS", "0") == "1",
            null_model=os.environ.get("NULL_MODEL", "none"),
            amplitude_scoring_enabled=os.environ.get("AMPLITUDE_SCORING_ENABLED", "0") == "1",
            secret_key=os.environ.get("SECRET_KEY", ""),
            typicality_scoring_enabled=os.environ.get("TYPICALITY_SCORING", "0") == "1",
            typicality_pooled_calibration=os.environ.get("TYPICALITY_POOLED_CALIBRATION", "0")
            == "1",
            identity_axis_enabled=os.environ.get("IDENTITY_AXIS", "0") == "1",
            llr_action_mode=os.environ.get("LLR_ACTION_MODE", "gate"),
            writer_line=_parse_writer_line_mode(os.environ.get("WRITER_LINE", "off")),
            topic_variance_inflation=_parse_topic_inflation_mode(
                os.environ.get("TOPIC_VARIANCE_INFLATION", "0")
            ),
            characteristic_weights=_parse_characteristic_mode(
                os.environ.get("CHARACTERISTIC_WEIGHTS", "0")
            ),
            opportunity_mask=_parse_opportunity_mask_mode(os.environ.get("OPPORTUNITY_MASK", "0")),
            length_matched_baseline=_parse_length_matched_baseline_mode(
                os.environ.get("LENGTH_MATCHED_BASELINE", "0")
            ),
            habit_weights=_parse_habit_weights_mode(os.environ.get("HABIT_WEIGHTS", "off")),
            length_matched_submission=_parse_length_matched_submission_mode(
                os.environ.get("LENGTH_MATCHED_SUBMISSION", "0")
            ),
            pattern_distance=_parse_pattern_distance_mode(
                os.environ.get("PATTERN_DISTANCE", "off")
            ),
            writing_mixes=_parse_writing_mixes_mode(os.environ.get("WRITING_MIXES", "off")),
        )


@dataclass
class Layer7Output:
    student_id: str
    submission_id: str

    authorship: AuthorshipSignal
    trajectory: TrajectoryConformance
    interference: InterferenceDecomposition
    baseline_confidence: BaselineConfidence
    domain: DomainSignal
    recommendation: RecommendedAction

    # Raw feature values for UI visualisation
    feature_vector: dict[str, float]  # submission (normalised 0–1)
    baseline_vector: dict[str, float]  # baseline mean (normalised 0–1)

    # ── Item 100: Catastrophic Drift Alert ────────────────────────────────────
    # Fires when RMS z-score across all features exceeds 3 SDs from baseline,
    # overriding the normal action threshold regardless of the deviation score.
    # Signals a submission so unlike prior authentic work that immediate review
    # is warranted independent of any AI-detection signal.
    catastrophic_drift: bool = field(default=False)
    catastrophic_drift_rms_z: float = field(default=0.0)  # raw RMS z-score

    # ── Two-axis verification: typicality (conformal, LOO-distance-based) ────
    # None/0 unless config.typicality_scoring_enabled and the student has
    # >= 2 contributing baseline samples (state.loo_distances). See
    # original/quantum/typicality.py and score()'s typicality computation
    # block for the semantics of each field.
    typicality_p_far: float | None = field(default=None)
    typicality_p_central: float | None = field(default=None)
    typicality_band: str | None = field(default=None)
    typicality_n: int = field(default=0)
    # Which tail produced typicality_band, when it's "schedule_conversation" —
    # that value is emitted by BOTH the moderate-drift far-side band and the
    # too-central band (see typicality.py's band_from_p), so this field
    # disambiguates which row of the Phase 2 identity-axis matrix applies.
    # "far" | "central" | None (insufficient N, same gate as the other four).
    typicality_source: str | None = field(default=None)
    # Which reference produced typicality_p_far/typicality_p_central:
    # "self" (per-student LOO distances, today's behaviour) or "pooled"
    # (tenant-wide reference, see pooled_calibration.py). None when
    # typicality scoring itself didn't run. See ScoringConfig.
    # typicality_pooled_calibration and score()'s typicality block.
    typicality_calibration: str | None = field(default=None)

    # Tension arc (orthogonal signal, set at API layer after quantum score)
    tension_arc: TensionArcResult | None = field(default=None)

    # Phase 3+: auditable adaptive-context manifest, attached at the API layer
    # after scoring when CONTEXT_MANIFEST_ENABLED=1. Stored as a plain dict
    # (not the dataclass) to keep this module free of an `original.context`
    # import cycle. None when the manifest flag is off — preserves byte-
    # identical Phase 1 responses by default.
    context_manifest: dict[str, object] | None = field(default=None)

    # ── Topic-adaptive variance inflation (audit trail) ───────────────────────
    # All three stay at their defaults unless
    # config.topic_variance_inflation is "on"/"shadow" AND the manifest
    # carried a topic distance above the novelty floor.
    topic_inflation_applied: bool = field(default=False)
    topic_distance: float | None = field(default=None)
    topic_mean_inflation: float | None = field(default=None)

    # Shadow-mode preview: what deviation_score WOULD be under inflation.
    # None unless config.topic_variance_inflation == "shadow" and the topic
    # distance cleared the novelty floor. Never influences `recommendation`.
    deviation_score_inflated: float | None = field(default=None)

    # ── Characteristic per-student feature weighting (audit trail) ───────────
    # All five stay at their defaults unless config.characteristic_weights is
    # "on"/"shadow" AND the factor was computable (impostor pool present, >= 2
    # contributing baseline samples — see _characteristic_weight_factor).
    #
    # True only in "on" mode with a real factor: the reported deviation_score
    # was produced under reweighted weights.
    characteristic_weighting_applied: bool = field(default=False)
    # "on" | "shadow" — which mode actually computed a factor. None when the
    # flag is off OR the mechanism abstained, so a None here is the signal
    # that a shadow soak learned nothing from this submission.
    characteristic_mode: str | None = field(default=None)
    # mean(|factor − 1|) over the ACTIVE features (state.active_feature_mask)
    # — not all FEATURE_DIM. The instrumentation that answers "how far from
    # 1.0 is this factor actually getting?" — populated in BOTH shadow and
    # on. 0.0 would mean the mechanism is inert in practice regardless of
    # what a corpus study says about it (the GENRE_INVARIANT_WEIGHTS_ENABLED
    # failure mode), which is exactly why inactive features must be excluded:
    # they cannot move any score, so counting them makes the flag look less
    # inert than it is.
    characteristic_factor_dispersion: float | None = field(default=None)
    # Shadow-mode previews: the reweighted rms_z, and the deviation_score it
    # would have produced. None in "on" mode (where the live score already IS
    # that number) and None when off/abstaining. Never influence
    # `recommendation`.
    characteristic_rms_z_preview: float | None = field(default=None)
    characteristic_deviation_preview: float | None = field(default=None)

    # ── Features left out of the comparison (audit trail) ─────────────────────
    # Two sources leave a feature out: the opportunity mask (OPPORTUNITY_MASK
    # "on"/"shadow" AND the caller's mask marked at least one feature that
    # would otherwise have been compared) and the block-quote transition
    # guard (score(leave_out=...), features/block_quotes.py, whenever its
    # mask marks such a feature, whatever the flag says). With neither, all
    # five stay at their defaults.
    #
    # Opportunity mask only. True only in "on" mode: the reported
    # deviation_score left the unmeasured features out.
    opportunity_mask_applied: bool = field(default=False)
    # Opportunity mask only. "on" | "shadow": which mode found something to
    # leave out. None when the flag is off or nothing was unmeasured, so a
    # None here in a shadow soak means this paper taught the soak nothing.
    opportunity_mode: str | None = field(default=None)
    # Every feature left out of this comparison, in ALL_FEATURE_CODES order:
    # the opportunity mask's (left out under "on", or that "on" would leave
    # out under "shadow") and the guard's. None when neither left anything.
    unmeasured_features: list[str] | None = field(default=None)
    # Opportunity mask only. Shadow only: the deviation_score "on" would have
    # produced (with the guard's features left out too, as "on" would).
    # Never influences `recommendation`.
    opportunity_deviation_preview: float | None = field(default=None)
    # True when the block-quote transition guard left a feature out of this
    # comparison, as "on" above would; `unmeasured_features` lists it.
    quote_guard_applied: bool = field(default=False)

    # ── Length-matched baseline (audit trail) ─────────────────────────────────
    # All four stay at their defaults unless config.length_matched_baseline
    # is "on"/"shadow" AND the caller supplied a length-matched state (one or
    # more past papers were at least twice the length of this paper).
    #
    # True only in "on" mode: the reported deviation_score compared this
    # paper with pieces of its own length.
    length_match_applied: bool = field(default=False)
    # "on" | "shadow". None when the flag is off or no past paper was long
    # enough to cut, so a None in a shadow soak means the paper taught the
    # soak nothing.
    length_match_mode: str | None = field(default=None)
    # How many pieces the reference was built from (uncut papers count one).
    length_match_pieces: int | None = field(default=None)
    # Shadow only: the deviation_score "on" would have produced. Never
    # influences `recommendation`.
    length_match_deviation_preview: float | None = field(default=None)
    # Shadow only: the recommended action "on" would have produced, read
    # against LENGTH_MATCHED_ACTION_THRESHOLDS. Never influences
    # `recommendation`.
    length_match_action_preview: str | None = field(default=None)

    # ── Habit weights (HABIT_WEIGHTS, audit trail) ────────────────────────────
    # All stay at their defaults unless config.habit_weights is "on"/"shadow"
    # and the committed reference loaded (it fails closed to None).
    # True only in "on" mode: the reported deviation_score used habit weights.
    habit_weights_applied: bool = field(default=False)
    # "on" | "shadow"; None when off or the reference is missing.
    habit_weights_mode: str | None = field(default=None)
    # Shadow only: what "on" would have produced. Never influence
    # `recommendation`.
    habit_weights_deviation_preview: float | None = field(default=None)
    habit_weights_action_preview: str | None = field(default=None)
    # Report-only, staff-only (cleared by the score route for a student
    # session and for in-process calls, and in voice.STAFF_ONLY_KEYS): on the habits that
    # tell writers apart best, whether this paper sits nearest the student's
    # own papers, general writers, theology writers or AI-written papers
    # (habit_weights.reference_reading). Never changes a score.
    habit_reference: dict | None = field(default=None)
    # ── Pattern distance (PATTERN_DISTANCE, audit trail) ──────────────────────
    # All stay at their defaults unless config.pattern_distance is
    # "on"/"shadow", the committed reference loaded and the reading did not
    # abstain. Staff-only: the score route clears the distance and the
    # previews for a student session (voice.STAFF_ONLY_KEYS).
    # True only in "on" mode: deviation_score is the mapped pattern distance.
    pattern_distance_applied: bool = field(default=False)
    pattern_distance_mode: str | None = field(default=None)
    # The cosine distance itself (0 to 2), in both modes.
    pattern_distance: float | None = field(default=None)
    # Shadow only: what "on" would have produced. Never influence
    # `recommendation`.
    pattern_deviation_preview: float | None = field(default=None)
    pattern_action_preview: str | None = field(default=None)
    # ── Writing mixes (WRITING_MIXES, audit trail) ────────────────────────────
    # All stay at their defaults unless config.writing_mixes is "on"/"shadow"
    # and the reading did not abstain. Staff-only (voice.STAFF_ONLY_KEYS).
    # True only in "on" mode: deviation_score is the joined distance.
    writing_mixes_applied: bool = field(default=False)
    writing_mixes_mode: str | None = field(default=None)
    small_words_distance: float | None = field(default=None)
    grammar_pairs_distance: float | None = field(default=None)
    # Shadow only: what "on" would have produced. Never influence
    # `recommendation`.
    writing_mixes_deviation_preview: float | None = field(default=None)
    writing_mixes_action_preview: str | None = field(default=None)
    # ── Length-matched submission (audit trail) ───────────────────────────────
    # All five stay at their defaults unless config.length_matched_submission
    # is "on"/"shadow" AND the caller supplied a LengthMatchedSubmission (this
    # paper is at least twice the median past-paper length) AND no
    # length-matched baseline applied to it.
    #
    # True only in "on" mode: the reported deviation_score compared the mean
    # of this paper's pieces, not the whole paper.
    length_match_submission_applied: bool = field(default=False)
    # "on" | "shadow"; None when the flag is off or the paper was not cut.
    length_match_submission_mode: str | None = field(default=None)
    # How many pieces of this paper were measured.
    length_match_submission_pieces: int | None = field(default=None)
    # Shadow only: the deviation_score and recommended action "on" would have
    # produced. Never influence `recommendation`.
    length_match_submission_deviation_preview: float | None = field(default=None)
    length_match_submission_action_preview: str | None = field(default=None)

    # Corpus-level AI-likelihood (orthogonal signal, set at the API layer
    # after quantum score when AI_LIKELIHOOD_ENABLED=1). Report-only: never
    # feeds the deviation score or the recommended action. None when the
    # flag is off — preserves byte-identical responses by default.
    ai_likelihood: AiLikelihoodResult | None = field(default=None)

    # Peer-aligned modern authorship consistency expert. Default-off and
    # report-only; never feeds deviation_score or the recommendation.
    style_authorship: StyleAuthorshipResult | None = field(default=None)

    # Report-only baseline health diagnostic (T-70, original/baseline_
    # integrity.py). Unlike the other signals on this dataclass, there is no
    # enablement flag — it changes no score, only what is reported — so it
    # is computed unconditionally by the response-assembly layer
    # (routers/_shared.py) whenever a persisted state exists, never here.
    # Never feeds deviation_score, quantum_fidelity, or the recommendation.
    baseline_integrity: BaselineIntegrity | None = field(default=None)

    # Report-only fused stylometric score (original/fusion/). Set at the
    # students_scoring call site, never here — this module must stay unaware
    # the component exists, which is what makes the invariant testable.
    fused_score: FusedScoreResult | None = field(default=None)

    # Report-only chronological model.  Computed by the live API after the
    # production score so it cannot influence score math or recommendations.
    drift_analysis: DriftAnalysis | None = field(default=None)

    # Report-only candidate null model for the SEPARATE, TYPICALITY_SCORING-
    # gated typicality axis (typicality_p_far/typicality_p_central above,
    # calibrated against state.loo_distances). This computes the same
    # p_far/p_central against a trend-aware reference instead — see
    # trend_aware_typicality()'s docstring. Attached alongside drift_analysis
    # for the same reason: additive, cannot change deviation_score or the
    # recommendation, pending an institutional holdout per ADR-008.
    trend_aware_typicality: TrendAwareTypicality | None = field(default=None)
    # Per-writer line (WRITER_LINE). None unless the mode is "shadow" or
    # "on" and the line did not abstain. writer_line_action is the tier the
    # line gives (in shadow: what it would give).
    writer_line_z: float | None = field(default=None)
    writer_line_action: str | None = field(default=None)


# ── Amplitude scoring helper ──────────────────────────────────────────────────


def _amplitude_score(
    state: StudentState,
    z: np.ndarray,
    weight_vec: np.ndarray,
    active: np.ndarray,
    student_id: str,
    submission_id: str,
    n_tokens: int,
    secret_key: str = "",
    baseline_mean_override: np.ndarray | None = None,
    baseline_std_override: np.ndarray | None = None,
    authentic_fidelities: list[float] | None = None,
) -> tuple[float, float | None, dict]:
    """
    Compute quantum fidelity, conformal p-value, and 3-way interference.

    Called inside ``score()`` when AMPLITUDE_SCORING_ENABLED=1.  All imports
    are local so this module has no hard dependency on amplitude/conformal
    modules when the flag is off.

    Parameters
    ----------
    state                  : StudentState with baseline samples
    z                      : shape (D,), already-computed z-scores
    weight_vec             : shape (D,), tier-weight vector
    active                 : shape (D,), bool active-feature mask
    student_id             : used for keyed unitary seed
    submission_id          : used for keyed unitary seed
    n_tokens               : word count of submission text
    secret_key             : HMAC secret (empty → skip unitary projection)
    baseline_mean_override : when set (e.g. Bayesian prior blend), replaces
                             state.baseline_mean inside build_superposition_baseline
    baseline_std_override  : same for state.baseline_std
    authentic_fidelities   : confirmed-authentic fidelity calibration set for
                             this student (``ScoringConfig.authentic_fidelities``),
                             resolved by the caller — this module no longer
                             reaches into ``store`` for it.

    Returns
    -------
    (fidelity, conformal_pvalue_or_None, interference_dict)
    """
    from .amplitude import (
        apply_keyed_projection,
        build_superposition_baseline,
        encode_amplitudes,
        interference_components,
        quantum_fidelity,
    )
    from .conformal import conformal_pvalue

    contributing = [s for s in state.samples if s.auth_weight > 0]

    psi_s = encode_amplitudes(z, weight_vec, active, n_tokens)
    _bsl_mean = (
        baseline_mean_override if baseline_mean_override is not None else state.baseline_mean
    )
    _bsl_std = baseline_std_override if baseline_std_override is not None else state.baseline_std
    psi_b = build_superposition_baseline(
        contributing,
        weight_vec,
        active,
        _bsl_mean,
        _bsl_std,
        n_tokens,
    )

    if secret_key:
        psi_b, psi_s = apply_keyed_projection(psi_b, psi_s, secret_key, student_id, submission_id)

    F = quantum_fidelity(psi_b, psi_s)

    # Conformal p-value — caller-supplied confirmed-authentic fidelities
    # (WS-7 step 1: this module no longer reaches into store directly).
    p_val: float | None = None
    try:
        if authentic_fidelities:
            p_val = conformal_pvalue(F, authentic_fidelities)
    except Exception as exc:
        log.debug("conformal p-value skipped for %s: %s", submission_id, exc)

    components = interference_components(psi_b, psi_s)
    return F, p_val, components


def _llr_deviation(
    sub_raw: np.ndarray,
    impostor_stats: tuple[np.ndarray, np.ndarray],
    weight_vec: np.ndarray,
    active: np.ndarray,
    n_active: int,
    rms_z: float,
) -> float:
    """
    Relative (claimed-author vs impostor-pool) deviation — a bounded,
    monotonic proxy for the log-likelihood ratio

        Λ(X, A) = log P(ξ | H₁, baseline_A) − log P(ξ | H₀, impostor_pool)

    ``rms_z`` (the caller's already-computed distance from the CLAIMED
    author's baseline) plays the role of −2·log P(ξ|H₁) up to a constant.
    This function computes the analogous ``rms_z_null`` — distance from
    the IMPOSTOR POOL's per-feature mean/std, using the exact same
    weighting/capping/active-mask machinery as the primary computation so
    the two numbers are on the same footing — which plays the role of
    −2·log P(ξ|H₀).

    We report a bounded transform of the RMS DIFFERENCE (not the squared
    difference the exact LLR would use) because it reuses the existing
    tanh/1.5 calibration exactly, keeping the well-tested primary
    deviation_score untouched and this new score interpretable on the
    same scale:

        llr_deviation = 0.5 + 0.5·tanh( (rms_z − rms_z_null) / 1.5 )

    0.5   → as consistent with the claimed author as with the impostor
            pool (no information either way)
    → 1.0 → fits the impostor pool much better than the claimed author
            (this text looks like "generic other-author" writing —
            suspicious)
    → 0.0 → fits the claimed author much better than the impostor pool
            (genuinely this author's voice, not just "unremarkable")

    Args:
        sub_raw: raw normalised [0,1] submission feature vector, shape (D,).
        impostor_stats: (mu_null, sigma_null), each shape (D,) — per-feature
            mean/std fit from a cohort of OTHER authors' baseline vectors.
        weight_vec, active, n_active: identical to the values already
            computed for the primary rms_z, so both distances use the same
            tier weighting and the same active-feature mask.
        rms_z: the caller's already-computed distance from the claimed
            author's baseline.
    """
    mu_null, sigma_null = impostor_stats
    sigma_null_floored = np.maximum(sigma_null, 0.005)  # same floor as state.baseline_std
    z_null = (sub_raw - mu_null) / sigma_null_floored
    z_null_capped = np.clip(z_null, -4.0, 4.0)
    z_null_weighted = z_null_capped * weight_vec * active.astype(np.float64)

    if n_active > 0:
        rms_z_null = float(np.sqrt(np.sum(z_null_weighted**2) / n_active))
    else:
        rms_z_null = 0.0

    delta = rms_z - rms_z_null
    return float(np.clip(0.5 + 0.5 * np.tanh(delta / 1.5), 0.0, 1.0))


def _compared_part(
    mask: np.ndarray, active: np.ndarray, selected_weights: np.ndarray
) -> np.ndarray | None:
    """The features ``mask`` marks that this score compares: in ``active``
    and carrying weight in the selected weight vector. None for a wrong
    shape or a mask that marks none of them.

    Only features that can move the score. A feature the selected weight
    vector mutes (the manifest sets its weight to 0.0) adds nothing to the
    sum of squares but is still counted in n_active; dropping it would shrink
    the denominator alone and RAISE rms_z (x1.06 on a very short paper, where
    the manifest mutes most of the registered features). Whether a
    zero-weight feature was left out must be score-neutral, so it is left
    where it is."""
    candidate = np.asarray(mask)
    if candidate.shape != (FEATURE_DIM,):
        return None
    carries_weight = np.asarray(selected_weights, dtype=np.float64) != 0.0
    candidate = candidate.astype(bool) & active & carries_weight
    return candidate if candidate.any() else None


def _either(a: np.ndarray | None, b: np.ndarray | None) -> np.ndarray | None:
    """The union of two optional boolean masks; None when both are None."""
    if a is None:
        return b
    if b is None:
        return a
    return a | b


def _trajectory_adjustment(
    xi: np.ndarray, trajectory_vector: np.ndarray, identity_axis_enabled: bool
) -> tuple[str, float, float]:
    """
    (direction, alignment, adjustment factor) for a unit submission vector
    against the student's trajectory. Extracted so the opportunity-mask
    shadow preview applies the identical rule to the vector "on" would score.
    """
    alignment = float(np.dot(xi, trajectory_vector))  # cos sim (both unit-normalised)
    if alignment > TRAJECTORY_GROWTH_THRESHOLD:
        # Phase 2: under IDENTITY_AXIS, the unconditional growth dampening
        # is superseded by the identity-axis matrix's evidence-based
        # (too-far, distinctively-theirs) -> monitor cell — see design
        # spec §6. The trajectory result itself is still computed and
        # reported (direction/alignment/confidence); only the multiplier
        # applied to the deviation score is disabled.
        return "growth", alignment, (1.0 if identity_axis_enabled else 0.75)
    if alignment < TRAJECTORY_REGRESSIVE_THRESHOLD:
        return "regressive", alignment, 1.15
    return "lateral", alignment, 1.0


# ── Main scoring function ─────────────────────────────────────────────────────


def score(
    state: StudentState,
    submission_vector: np.ndarray,
    feature_dict: dict[str, float],
    submission_id: str = "",
    adaptive_weights: np.ndarray | None = None,
    manifest: dict | None = None,
    n_tokens: int = 300,
    impostor_stats: tuple[np.ndarray, np.ndarray] | None = None,
    scoring_config: ScoringConfig | None = None,
    pooled_states: dict | None = None,
    student_id: str = "",
    unmeasured_mask: np.ndarray | None = None,
    length_matched_state: StudentState | None = None,
    leave_out: np.ndarray | None = None,
    length_matched_submission: LengthMatchedSubmission | None = None,
    writing_mixes: _wm.MixDistances | None = None,
) -> Layer7Output:
    """
    Score a submission against a student's current quantum state.

    Parameters
    ----------
    state              : StudentState with at least one authenticated sample
    submission_vector  : normalised feature vector, shape (D,)
    feature_dict       : {code: normalised_value} for all 34 features
    submission_id      : identifier for this submission
    adaptive_weights   : optional per-feature weight vector, shape (FEATURE_DIM,).
                         When supplied, replaces the static ``_TIER_WEIGHT_VECTOR``
                         in the deviation-score computation. Phase 5 builds this
                         from the ContextManifest. None preserves Phase 1.
    manifest           : optional context manifest dict (audit trail). Attached
                         to ``Layer7Output.context_manifest`` for inspection;
                         does not influence scoring math itself — that's the
                         job of ``adaptive_weights``.
    n_tokens           : word count of the submission text. Threads into the
                         Gaussian wave packet reliability factor inside
                         encode_amplitudes so short texts produce proportionally
                         smaller amplitudes — reducing overconfident fidelity
                         scores. Defaults to 300 (≈ median essay length) when
                         not supplied by the caller.
    impostor_stats     : optional (mu_null, sigma_null) per-feature Gaussian,
                         each shape (FEATURE_DIM,), fit from a cohort of
                         OTHER authors' baseline vectors (see
                         validation/verify/null_models.py). Only used when
                         both this is supplied AND NULL_MODEL=impostor is
                         set — populates
                         ``Layer7Output.authorship.llr_deviation_score``, a
                         relative (claimed-author vs impostor-pool)
                         deviation measure alongside the existing absolute
                         ``deviation_score``. None preserves Phase 1
                         byte-identical behaviour; the primary
                         deviation_score / action / recommendation are
                         never touched by this parameter.
    scoring_config     : optional ``ScoringConfig`` (WS-7 step 1). Carries the six
                         flags that used to be read from ``os.environ`` inside this
                         function (bayesian/length-adaptive/null-model/amplitude/
                         secret-key) plus persistence-derived inputs (confirmed-
                         authentic fidelities for the conformal p-value, the
                         resolved genre prior for the Bayesian cold-start blend)
                         that the caller fetches from store. This module never
                         reads ``os.environ`` or imports ``store`` itself; omitting
                         it is exactly the flags-OFF, no-calibration-data Phase 1
                         path (``ScoringConfig()`` defaults).
    pooled_states      : optional ``{student_id: StudentState}`` for every student
                         in the caller's tenant pool (see
                         ``pooled_source.collect_tenant_distances``). Only
                         consulted when both this is supplied AND
                         ``config.typicality_pooled_calibration`` is set — used to
                         build a tenant-wide typicality reference so the
                         conformal p-value can reach its band thresholds at
                         pilot scale, where a single student's own LOO
                         distances are quantised too coarsely. None preserves
                         Phase 1 byte-identical, per-student self-calibration.
    student_id         : identifier for the student being scored, used only to
                         exclude their own distances from the pooled reference
                         (a student must never be measured against a reference
                         that includes their own submissions) and to resolve
                         their tenant. Defaults to "" — harmless when pooled
                         calibration is off.
    unmeasured_mask    : optional boolean vector, shape (FEATURE_DIM,), True
                         where THIS paper gave a measurement no chance to occur
                         (features/opportunity.py). Only read when
                         ``config.opportunity_mask`` is "on" or "shadow"; None,
                         a wrong shape, or a mask that marks nothing the
                         student would otherwise be compared on leaves every
                         output exactly as with the flag off.
    length_matched_state : optional ``LengthMatchedState`` for this student
                         and this paper's length (quantum/length_match.py).
                         Only read when ``config.length_matched_baseline`` is
                         "on" or "shadow"; None, another type, or another
                         student's state leaves every output exactly as with
                         the flag off.
    leave_out          : optional boolean vector, shape (FEATURE_DIM,), True
                         where this comparison must not compare a feature
                         whatever OPPORTUNITY_MASK says: the block-quote
                         transition guard (features/block_quotes.py
                         ``guard_mask``). A marked feature the student is
                         compared on is handled exactly as OPPORTUNITY_MASK=on
                         handles an unmeasured one (the past-paper mean stands
                         in for it, it leaves ``active``, and everything "on"
                         withholds is withheld); with the opportunity mask on
                         too, the union is left out. None, a wrong shape, or a
                         mask that marks nothing the student would otherwise be
                         compared on leaves every output exactly as with no
                         mask at all.
    length_matched_submission : optional ``LengthMatchedSubmission`` for this
                         paper (quantum/length_match.py): the mean of its
                         pieces, each about a past paper's length. Only read
                         when ``config.length_matched_submission`` is "on" or
                         "shadow" and no length-matched baseline applies to
                         this call; None, another type, another student's, or
                         a wrong shape leaves every output exactly as with the
                         flag off.
    writing_mixes      : optional ``MixDistances`` of this paper from the
                         student's past papers (quantum/writing_mixes.py).
                         Only read when ``config.writing_mixes`` is "on" or
                         "shadow"; None leaves every output exactly as with
                         the flag off.
    """
    config = scoring_config or ScoringConfig()

    # ── Length-matched reference (LENGTH_MATCHED_BASELINE) ────────────────────
    # Under "on" the caller's length-matched state replaces `state` for the
    # whole call: it carries the student's real papers (counts, trajectory,
    # density matrix) and overrides only the comparison reference. Under
    # "shadow" the preview is this same function run under "on", so it is
    # what "on" produces by construction, whatever other flags are set. It
    # runs here, before any argument is rebound below.
    # ── Habit weights shadow preview ─────────────────────────────────────────
    # The preview is this same function run under "on", with every argument
    # as given, so it is what "on" produces by construction.
    _habit_factor: np.ndarray | None = None
    if config.habit_weights in ("on", "shadow"):
        # Each reference was measured with one measurement family (v1 or
        # fs3, habit_weights.reference_family); a score whose measurement
        # has no family reference (FEATURE_SET=2) abstains to off.
        _habit_factor = habit_weight_factor(config.measurement)
    _habit_preview: float | None = None
    _habit_action_preview: str | None = None
    if config.habit_weights == "shadow" and _habit_factor is not None:
        _habit_preview, _habit_action_preview = _length_match_preview(
            lambda: score(
                state=state,
                submission_vector=submission_vector,
                feature_dict=feature_dict,
                submission_id=submission_id,
                adaptive_weights=adaptive_weights,
                manifest=manifest,
                n_tokens=n_tokens,
                impostor_stats=impostor_stats,
                scoring_config=replace(config, habit_weights="on"),
                pooled_states=pooled_states,
                student_id=student_id,
                unmeasured_mask=unmeasured_mask,
                length_matched_state=length_matched_state,
                leave_out=leave_out,
                length_matched_submission=length_matched_submission,
                writing_mixes=writing_mixes,
            )
        )

    # ── Pattern distance shadow preview ──────────────────────────────────────
    # Same device as the habit-weights preview: this function run under "on".
    _pattern_ref: dict | None = None
    if config.pattern_distance in ("on", "shadow"):
        _pattern_ref = _pd.load_reference(config.measurement)
    _pattern_preview: float | None = None
    _pattern_action_preview: str | None = None
    if config.pattern_distance == "shadow" and _pattern_ref is not None:
        _pattern_preview, _pattern_action_preview = _length_match_preview(
            lambda: score(
                state=state,
                submission_vector=submission_vector,
                feature_dict=feature_dict,
                submission_id=submission_id,
                adaptive_weights=adaptive_weights,
                manifest=manifest,
                n_tokens=n_tokens,
                impostor_stats=impostor_stats,
                scoring_config=replace(config, pattern_distance="on"),
                pooled_states=pooled_states,
                student_id=student_id,
                unmeasured_mask=unmeasured_mask,
                length_matched_state=length_matched_state,
                leave_out=leave_out,
                length_matched_submission=length_matched_submission,
                writing_mixes=writing_mixes,
            )
        )

    # ── Writing mixes shadow preview ─────────────────────────────────────────
    # Same device again: this function run under "on".
    _mix_ref: dict | None = None
    if config.writing_mixes in ("on", "shadow") and isinstance(writing_mixes, _wm.MixDistances):
        _mix_ref = _wm.load_reference()
    _mix_preview: float | None = None
    _mix_action_preview: str | None = None
    if config.writing_mixes == "shadow" and _mix_ref is not None:
        _mix_preview, _mix_action_preview = _length_match_preview(
            lambda: score(
                state=state,
                submission_vector=submission_vector,
                feature_dict=feature_dict,
                submission_id=submission_id,
                adaptive_weights=adaptive_weights,
                manifest=manifest,
                n_tokens=n_tokens,
                impostor_stats=impostor_stats,
                scoring_config=replace(config, writing_mixes="on"),
                pooled_states=pooled_states,
                student_id=student_id,
                unmeasured_mask=unmeasured_mask,
                length_matched_state=length_matched_state,
                leave_out=leave_out,
                length_matched_submission=length_matched_submission,
                writing_mixes=writing_mixes,
            )
        )

    _length_state: LengthMatchedState | None = None
    _length_applied = False
    _length_preview: float | None = None
    _length_action_preview: str | None = None
    if (
        config.length_matched_baseline in ("on", "shadow")
        and isinstance(length_matched_state, LengthMatchedState)
        and length_matched_state.student_id == state.student_id
    ):
        _length_state = length_matched_state
        if config.length_matched_baseline == "on":
            state = _length_state
            _length_applied = True
        else:
            _length_preview, _length_action_preview = _length_match_preview(
                lambda: score(
                    state=state,
                    submission_vector=submission_vector,
                    feature_dict=feature_dict,
                    submission_id=submission_id,
                    adaptive_weights=adaptive_weights,
                    manifest=manifest,
                    n_tokens=n_tokens,
                    impostor_stats=impostor_stats,
                    scoring_config=replace(config, length_matched_baseline="on"),
                    pooled_states=pooled_states,
                    student_id=student_id,
                    unmeasured_mask=unmeasured_mask,
                    length_matched_state=_length_state,
                    leave_out=leave_out,
                    writing_mixes=writing_mixes,
                    length_matched_submission=length_matched_submission,
                )
            )

    # ── Length-matched submission (LENGTH_MATCHED_SUBMISSION) ─────────────────
    # The mirror case: a paper much longer than the past papers is compared
    # through the mean of its own pieces. Never together with the
    # length-matched baseline above (the builder abstains on that case too;
    # this keeps score() safe whatever a caller hands it). Under "on" the
    # piece mean replaces the submission vector and, for the same habits,
    # feature_dict, so the listed differences and the reported values are the
    # ones compared. Under "shadow" the preview is this same function run
    # under "on", so it equals "on" by construction.
    _sub_match: LengthMatchedSubmission | None = None
    _sub_applied = False
    _sub_preview: float | None = None
    _sub_action_preview: str | None = None
    if (
        config.length_matched_submission in ("on", "shadow")
        and _length_state is None
        and isinstance(length_matched_submission, LengthMatchedSubmission)
        and length_matched_submission.student_id == state.student_id
        and np.shape(length_matched_submission.vector) == (FEATURE_DIM,)
        and np.shape(length_matched_submission.replaced) == (FEATURE_DIM,)
    ):
        _sub_match = length_matched_submission
        if config.length_matched_submission == "on":
            _replaced = np.asarray(_sub_match.replaced, dtype=bool)
            submission_vector = np.where(
                _replaced, np.asarray(_sub_match.vector, dtype=np.float64), submission_vector
            )
            feature_dict = dict(feature_dict)
            for _i in np.flatnonzero(_replaced):
                feature_dict[ALL_FEATURE_CODES[_i]] = float(submission_vector[_i])
            _sub_applied = True
        else:
            _sub_preview, _sub_action_preview = _length_match_preview(
                lambda: score(
                    state=state,
                    submission_vector=submission_vector,
                    feature_dict=feature_dict,
                    submission_id=submission_id,
                    adaptive_weights=adaptive_weights,
                    manifest=manifest,
                    n_tokens=n_tokens,
                    impostor_stats=impostor_stats,
                    scoring_config=replace(config, length_matched_submission="on"),
                    pooled_states=pooled_states,
                    student_id=student_id,
                    unmeasured_mask=unmeasured_mask,
                    length_matched_state=length_matched_state,
                    leave_out=leave_out,
                    writing_mixes=writing_mixes,
                    length_matched_submission=_sub_match,
                )
            )

    # ── Measurements this paper gave no chance to occur ──────────────────────
    # `_unmeasured` is None unless the flag is on/shadow AND the mask marks at
    # least one feature in the student's active set, so every abstaining path
    # below is the flag-off path, not a near copy of it.
    _selected = adaptive_weights if adaptive_weights is not None else _TIER_WEIGHT_VECTOR
    _unmeasured: np.ndarray | None = None
    if config.opportunity_mask in ("on", "shadow") and unmeasured_mask is not None:
        _unmeasured = _compared_part(unmeasured_mask, state.active_feature_mask, _selected)
    _opportunity_applied = _unmeasured is not None and config.opportunity_mask == "on"

    # ── Features this comparison must not compare (the block-quote guard) ────
    # Not a mode: whenever the caller's `leave_out` marks a feature this score
    # compares, it is left out of the live score, whatever OPPORTUNITY_MASK
    # says, exactly as "on" leaves out an unmeasured one. None otherwise, so
    # every abstaining path is the path with no mask at all.
    _left_out: np.ndarray | None = None
    if leave_out is not None:
        _left_out = _compared_part(leave_out, state.active_feature_mask, _selected)
    _guard_applied = _left_out is not None
    # What the live score leaves out: the guard's features, and the
    # opportunity mask's under "on" (the union, when both apply).
    _excluded = _either(_unmeasured if _opportunity_applied else None, _left_out)
    _exclusion_applied = _excluded is not None
    # What "on" would leave out: listed in `unmeasured_features`, and what the
    # opportunity shadow preview leaves out. Under OPPORTUNITY_MASK=shadow
    # with the guard applied, the live score leaves out the guard's features
    # only and the preview the union, so the preview still equals "on".
    _would_exclude = _either(_unmeasured, _left_out)

    # ── Measurements past papers have no value for ───────────────────────────
    # The comparison measurements (features/baseline_scope.py) are computed
    # for the paper being scored only; every past-paper vector holds a
    # placeholder for them, by how it is made. They are not compared: put the
    # past-paper mean in their place so z is 0 there and xi, the Born
    # probability and the trajectory alignment see the same vector they would
    # with no comparison value at all. `active` (state.active_feature_mask)
    # also leaves them out of rms_z and every weighted sum, and _decompose
    # leaves them out of the lists. `feature_dict` is reported unchanged.
    submission_vector = np.where(
        NOT_COMPUTED_FOR_BASELINES_MASK, state.baseline_mean, submission_vector
    )

    # What "on" compares: the past-paper mean stands in for a value left out,
    # exactly as it does for the comparison measurements just above, so xi,
    # the Born probability and the trajectory alignment see no difference
    # there. `_submission_masked` feeds only the opportunity shadow preview.
    _submission_masked: np.ndarray | None = None
    if _unmeasured is not None:
        _submission_masked = np.where(_would_exclude, state.baseline_mean, submission_vector)
    if _exclusion_applied:
        submission_vector = np.where(_excluded, state.baseline_mean, submission_vector)

    xi = _unit(submission_vector)  # ξ  (unit-normalised submission vector)
    rho = state.density_matrix  # ρ

    # ── Born probability (used for interference decomposition) ────────────────
    rho_xi = rho @ xi  # shape (D,)
    P = float(np.clip(float(xi @ rho_xi), 1e-6, 1.0))

    # ── Variance-weighted deviation (primary score) ───────────────────────────
    # 1. Standardise: z = (submission − baseline_mean) / baseline_std
    #    baseline_std is floored at 0.005 (down from 0.05) so tight identity
    #    markers generate proportionally larger z-scores when violated.
    #
    # 2. Active-feature mask: exclude features stuck at 0.5 (no-data placeholder)
    #    from the density matrix.  Dead dimensions (Tier 17 without keystroke
    #    data, Tier 10 without sentence-transformers, etc.) contribute only noise.
    #
    # 3. Tier-weight vector: multiply z by per-tier weights so that high-identity
    #    tiers (6=idiosyncratic 1.4×, 11=error ecology 1.4×, 4=char/punct 1.3×)
    #    dominate over noisier tiers (3=rhetorical 0.8×, 9=argument 0.9×).
    #    The weights already exist in TIER_WEIGHTS; previously only used for
    #    sorting destructive features — now applied to the deviation score itself.
    #
    # 4. tanh divisor reduced 2.5 → 1.0 to spread the usable score range.
    #    Old calibration: rms_z=1.5 → 0.54, rms_z=2.5 → 0.76 (usable band 0.22)
    #    New calibration: rms_z=1.0 → 0.76, rms_z=2.0 → 0.96 (full range used)
    mu = state.baseline_mean  # shape (D,)
    sigma = state.baseline_std  # shape (D,), floored at 0.005
    active = state.active_feature_mask  # shape (D,), bool
    # The set "on" averages over: the student's active features minus the
    # ones left out. Every consumer below (rms_z, the characteristic rescale,
    # the impostor-pool distance, the amplitude encoding) takes `active` and
    # `n_active` as arguments, so narrowing it here is the whole change. In
    # opportunity shadow, `active` loses only the guard's features (if any)
    # and `_active_measured` feeds only the preview.
    _active_measured: np.ndarray | None = None
    if _unmeasured is not None:
        _active_measured = active & ~_would_exclude
    if _exclusion_applied:
        active = active & ~_excluded

    # ── Hierarchical Bayesian prior (cold-start) ──────────────────────────────
    # When a student has few baseline samples, blend their personal mu/sigma
    # with the cross-student genre prior so cold-start z-scores are computed
    # against a less noisy reference distribution.
    #
    # Blend formula:  mu_eff = α·mu_student + (1−α)·mu_prior
    #                 α = N / (N + prior_weight)   (N = student sample count)
    # α → 1 as N grows, so the prior is washed out once enough personal data
    # accumulates. Default prior_weight=3 means 3 authentic baselines = 50%
    # personal / 50% genre prior; 10 baselines = 77% personal / 23% prior.
    #
    # Gated by config.bayesian_prior_enabled (default OFF) to preserve
    # Phase 1 byte-identical behaviour for existing callers.
    if config.bayesian_prior_enabled and state.sample_count < 10:
        try:
            _genre = (
                state.samples[-1].genre
                if state.samples and getattr(state.samples[-1], "genre", None)
                else None
            )
            # Caller resolves the genre-stats lookup (WS-7 step 1: this
            # module no longer imports store directly).
            _prior = config.genre_stats
            if _genre and _prior is not None:
                # The prior mean is itself an estimate, drawn from n_students
                # peers. Treating it as worth a flat `prior_weight` virtual
                # observations is only valid as n_students → ∞; for a small
                # cohort it imports peer-group noise faster than it removes
                # cold-start noise, and it does so at exactly the pool sizes
                # where the estimate deserves least trust. Damp the virtual
                # weight by pool size: self-normalising against prior_weight
                # (no new tuning constant), monotone in n_students, and
                # asymptotically the undamped blend.
                #
                #   n=3  → w = 0.50·prior_weight     n=30 → w = 0.91·prior_weight
                #   n=10 → w = 0.77·prior_weight     n→∞  → w = prior_weight
                #
                # n_students is absent from hand-built or pre-WS-7 genre_stats
                # dicts; fall back to the undamped weight there rather than
                # guessing a cohort size.
                _n_students = _prior.get("n_students")
                _weight = config.prior_weight
                if _n_students:
                    _weight *= _n_students / (_n_students + config.prior_weight)
                _alpha = state.sample_count / (state.sample_count + _weight)
                mu = _alpha * mu + (1.0 - _alpha) * _prior["mean"]
                sigma = _alpha * sigma + (1.0 - _alpha) * _prior["std"]
                log.debug(
                    "Bayesian prior blend: alpha=%.3f genre=%s n_prior=%d n_students=%s",
                    _alpha,
                    _genre,
                    _prior["n_samples"],
                    _n_students,
                )
        except Exception as _exc:
            log.debug("Bayesian prior blend skipped: %s", _exc)

    # ── Topic-adaptive variance inflation ────────────────────────────────────
    # Placed AFTER the Bayesian-prior blend so it widens the EFFECTIVE sigma
    # rather than racing it. `sigma` also feeds the amplitude path via
    # baseline_std_override, so the correction stays coherent across both
    # scoring routes instead of applying to rms_z alone.
    topic_inflation: np.ndarray | None = None
    if config.topic_variance_inflation in ("on", "shadow"):
        topic_inflation = _topic_inflation_vector(manifest)
    # Keep the pre-inflation sigma so _decompose() below can be fed an
    # un-inflated z (see the comment at the _decompose() call site for why).
    _sigma_pre_topic_inflation = sigma
    if topic_inflation is not None and config.topic_variance_inflation == "on":
        sigma = sigma * topic_inflation

    sub_raw = submission_vector  # raw normalised [0,1] vector
    z = (sub_raw - mu) / sigma  # standardised deviation, shape (D,)

    # z for the interference/explanation surface only (_decompose below) —
    # deliberately NOT inflated. Widening sigma shrinks z, which shrinks
    # |z| below _decompose's +-1.0 destructive threshold and can empty
    # destructive_features entirely (measured: 5 -> 0 destructive features
    # at d = 0.5 for a uniform z=1.15 submission). _recommend() requires
    # type_token_ratio and error_kl_divergence to be PRESENT in
    # destructive_features before ghostwriting_confirmed can force
    # action="escalate" — so an emptied list can silently drop that forced
    # escalate on exactly the cross-topic ghostwritten submissions this
    # feature targets, and the professor narrative loses its
    # destructive-feature explanation surface at the same time.
    #
    # destructive_features answers "which features moved"; inflation is a
    # claim about certainty, not about what moved. Widening the band should
    # change how alarmed rms_z/deviation_score make us (those DO use the
    # inflated `z` above), not what we tell the professor moved.
    z_for_decompose = z
    if topic_inflation is not None and config.topic_variance_inflation == "on":
        z_for_decompose = (sub_raw - mu) / _sigma_pre_topic_inflation

    # Apply tier weights then zero out inactive (no-data) features.
    # Phase 5: when an adaptive weight vector is supplied (built from the
    # ContextManifest), it replaces the static _TIER_WEIGHT_VECTOR. The
    # static vector is the unconditional fallback so Phase 1 callers see
    # byte-identical results.
    weight_vec = adaptive_weights if adaptive_weights is not None else _TIER_WEIGHT_VECTOR
    _selected_weight_vec = weight_vec

    # ── Characteristic per-student weighting ─────────────────────────────────
    # Order is deliberate and must stay select -> characteristic -> length.
    # The Σ(w²) rescale inside _characteristic_weight_factor is relative to
    # the vector just SELECTED above, so it has to run before the length
    # schedule multiplies in its own (separately Σ(w²)-preserving) factors;
    # running it after would rescale against a vector that already carries
    # the length redistribution and silently undo part of it.
    #
    # `active` is passed through because the Σ(w²) invariant has to hold over
    # the ACTIVE feature set — the only one rms_z actually sums over. See the
    # helper's docstring: normalising over all FEATURE_DIM features instead
    # inflates rms_z ~8% on the default config, because the disabled tiers
    # sit deterministically at the clip floor.
    #
    # _char_weight_vec is the "what would `on` produce" vector. In shadow mode
    # it survives to the preview block below and `weight_vec` is left
    # completely untouched — every downstream consumer of weight_vec
    # (_rms_z_from_z, _llr_deviation, _amplitude_score) therefore sees exactly
    # the flag-off vector, which is what makes shadow inert rather than
    # nearly-inert. In "on" mode the roles swap: weight_vec becomes the
    # reweighted vector and there is nothing left to preview.
    _char_factor: np.ndarray | None = None
    if config.characteristic_weights in ("on", "shadow"):
        _char_factor = _characteristic_weight_factor(state, impostor_stats, weight_vec, active)
    _char_weight_vec: np.ndarray | None = None
    if _char_factor is not None:
        _char_weight_vec = weight_vec * _char_factor
        if config.characteristic_weights == "on":
            weight_vec = _char_weight_vec
            _char_weight_vec = None
    _characteristic_applied = _char_factor is not None and config.characteristic_weights == "on"

    # ── Length-adaptive tier scaling ─────────────────────────────────────────
    # When config.length_adaptive_weights, scale the per-feature weight vector
    # by a per-tier factor that depends on the submission's word count. Tiers
    # that the stability study (validation/stability/) showed COLLAPSE on
    # short inputs get attenuated; tiers that HOLD get amplified. Default
    # OFF preserves byte-identical Phase 1 behaviour.
    if config.length_adaptive_weights:
        _bucket = _length_bucket_for(int(n_tokens))
        weight_vec = weight_vec * _LENGTH_SCALE_VECTORS[_bucket]
        # The shadow preview must mirror "on" exactly, and "on" reaches this
        # multiply with the characteristic factor already folded in.
        if _char_weight_vec is not None:
            _char_weight_vec = _char_weight_vec * _LENGTH_SCALE_VECTORS[_bucket]

    # ── Opportunity-mask shadow preview: the weight vector "on" would use ────
    # Identical to weight_vec except under CHARACTERISTIC_WEIGHTS=on, whose
    # Σ(w²) rescale is taken over the active set: "on" hands it the narrowed
    # set, so the preview has to redo that one step the same way (then the
    # same length scaling) or it would preview a number "on" never produces.
    _opp_weight_vec: np.ndarray | None = None
    if _unmeasured is not None and not _opportunity_applied:
        _opp_weight_vec = weight_vec
        # Keyed on the MODE, not on whether the live factor was computable:
        # "on" asks the helper about the narrowed set, and the helper can
        # abstain on one set and not the other.
        if config.characteristic_weights == "on":
            _opp_weight_vec = _selected_weight_vec
            _opp_factor = _characteristic_weight_factor(
                state, impostor_stats, _selected_weight_vec, _active_measured
            )
            if _opp_factor is not None:
                _opp_weight_vec = _selected_weight_vec * _opp_factor
            if config.length_adaptive_weights:
                _opp_weight_vec = _opp_weight_vec * _LENGTH_SCALE_VECTORS[_bucket]

    # ── Habit families counted once (fs3 measurement only) ───────────────────
    # Last step, so the order is select -> characteristic -> length -> family.
    # Each vector is reweighted over the active set its own rms_z sums over,
    # with that set's Σ(w²) preserved (quantum/families_fs3.py): the live
    # vector over `active` (a member left out of the comparison does not
    # count toward k), the characteristic shadow preview over the same set,
    # and the opportunity shadow preview over the set "on" would use, so each
    # preview still equals what its "on" produces. Not an fs3 id: nothing runs.
    _family_applied = False
    if is_text_v3(config.measurement):
        _family_vec = apply_families(weight_vec, active)
        _family_applied = _family_vec is not weight_vec
        weight_vec = _family_vec
        if _char_weight_vec is not None:
            _char_weight_vec = apply_families(_char_weight_vec, active)
        if _opp_weight_vec is not None:
            _opp_weight_vec = apply_families(_opp_weight_vec, _active_measured)

    # ── Habit weights (HABIT_WEIGHTS=on) ─────────────────────────────────────
    # Last step: select -> characteristic -> length -> family -> habit. Each
    # vector is reweighted over the active set its own rms_z sums over, with
    # that set's sum of squared weights kept, exactly like the family step,
    # so the other flags' shadow previews still equal what their "on" gives.
    _habit_applied = False
    if config.habit_weights == "on" and _habit_factor is not None:
        _hw = preserve_sum_of_squares(weight_vec, _habit_factor, active)
        if _hw is not None:
            weight_vec = _hw
            _habit_applied = True
        if _char_weight_vec is not None:
            _hw = preserve_sum_of_squares(_char_weight_vec, _habit_factor, active)
            _char_weight_vec = _char_weight_vec if _hw is None else _hw
        if _opp_weight_vec is not None:
            _hw = preserve_sum_of_squares(_opp_weight_vec, _habit_factor, _active_measured)
            _opp_weight_vec = _opp_weight_vec if _hw is None else _hw

    # Winsorise individual feature z-scores before weighting.
    # A single feature with |z| > 4 contributes 16× to the rms_z² sum —
    # far more than any neighbouring feature, regardless of tier weight.
    # This turns legitimate multi-feature drift (e.g. 20 features each at
    # z=2) invisible behind one noisy outlier (clausulae_consistency,
    # paragraph_topic_position, etc.) whose binary or discrete nature makes
    # it easy to produce extreme single-text values.
    #
    # Cap rationale: z=4 (4σ) is already an extreme per-feature deviation.
    # Capping here does NOT reduce sensitivity to AI text — ghostwritten
    # text typically pushes many features simultaneously above the cap, so
    # rms_z stays high.  It DOES prevent a single unlucky sentence-ending
    # coincidence from escalating a student's own writing.
    n_active = int(active.sum())
    rms_z = _rms_z_from_z(z, weight_vec, active, n_active)

    # ── Pattern distance (PATTERN_DISTANCE) ──────────────────────────────────
    # The new paper's habit pattern against the past papers' (cosine Delta),
    # over the same weights and active set as rms_z. Abstains (None) under an
    # applied length match in either direction, where the past side or the
    # paper is pieces the reference was not built on.
    _pattern_d: float | None = None
    if _pattern_ref is not None and not _length_applied and not _sub_applied:
        try:
            _past = [s.vector for s in state.samples if s.auth_weight > 0]
            if _past:
                _pattern_d = _pd.pattern_distance(
                    submission_vector, np.vstack(_past), weight_vec, active, _pattern_ref
                )
        except Exception:  # a reading must never fail a request off would serve
            log.exception("pattern distance failed: scored without it")
            _pattern_d = None
    _pattern_applied = _pattern_d is not None and config.pattern_distance == "on"

    # ── Writing mixes (WRITING_MIXES) ────────────────────────────────────────
    # Whether they can be joined here: not under an applied length match (the
    # formula was fitted on whole papers), and only with a formula for the
    # score they are joined to. The joining itself is at D_adjusted below.
    _mix_key = _wm.base_key(config.measurement, _pattern_applied)
    _mix_ready = (
        _mix_ref is not None
        and not _length_applied
        and not _sub_applied
        and _mix_key in _mix_ref["bases"]
    )
    _mix_applied = _mix_ready and config.writing_mixes == "on"

    # ── Shadow-mode preview (rms_z stage) ────────────────────────────────────
    # Recompute rms_z against an inflated sigma here, where sub_raw, mu, sigma,
    # weight_vec, active, and n_active are all in scope and sigma is still the
    # un-inflated value in shadow mode. The final score isn't produced until
    # after adj_factor exists below (Layer7Output.authorship.deviation_score
    # is D_adjusted, not D_raw -- see the trajectory-adjustment block), so
    # this only computes the intermediate rms_z; converting it through tanh
    # happens later, alongside D_adjusted's own conversion.
    _rms_z_inflated: float | None = None
    if topic_inflation is not None and config.topic_variance_inflation == "shadow":
        _z_inflated = (sub_raw - mu) / (sigma * topic_inflation)
        _rms_z_inflated = _rms_z_from_z(_z_inflated, weight_vec, active, n_active)

    # ── Shadow-mode preview (characteristic weighting) ───────────────────────
    # Same z, same active mask, same n_active — only the weight vector
    # differs, which is precisely what "on" would have changed. Non-None only
    # in shadow mode with a computable factor (_char_weight_vec was cleared
    # above in "on" mode). Converted through tanh alongside D_adjusted below,
    # for the same reason the topic preview is: deviation_score is D_adjusted,
    # not D_raw, and adj_factor does not exist yet here.
    _char_rms_z_preview: float | None = None
    if _char_weight_vec is not None:
        _char_rms_z_preview = _rms_z_from_z(z, _char_weight_vec, active, n_active)

    # ── Shadow-mode preview (opportunity mask) ───────────────────────────────
    # Same z and sigma as the live score; only the set averaged over (and the
    # weight vector, where characteristic weighting depends on that set)
    # differs. z at an unmeasured feature is whatever the placeholder gives,
    # but it is multiplied by zero here, as it is in "on".
    _opp_rms_z_preview: float | None = None
    if _opp_weight_vec is not None:
        _opp_rms_z_preview = _rms_z_from_z(
            z, _opp_weight_vec, _active_measured, int(_active_measured.sum())
        )

    # ── Two-axis verification: typicality axis (conformal, LOO-based) ────────
    # Gated by config.typicality_scoring_enabled (default OFF, preserves
    # byte-identical Phase 1 behaviour). See original/quantum/typicality.py
    # for p_far/p_central/band_from_p semantics.
    typicality_p_far: float | None = None
    typicality_p_central: float | None = None
    typicality_band: str | None = None
    typicality_n: int = 0
    typicality_source: str | None = None
    typicality_calibration: str | None = None

    # The new clause joins the existing `adaptive_weights is None` guard for
    # the same reason: state.loo_distances is computed under the UNWEIGHTED,
    # UN-INFLATED reference, so comparing a modified rms_z against that
    # distribution is apples-to-oranges. Withhold the band rather than report
    # a wrong one. See the NOTE a few lines below.
    #
    # Gated on mode == "on", NOT on `topic_inflation is not None`. In shadow
    # mode sigma is never multiplied, so rms_z is un-inflated and the
    # comparison against loo_distances stays valid — and typicality_band
    # feeds _recommend() when IDENTITY_AXIS is on, so withholding it in
    # shadow would let shadow change an action. Shadow must be inert.
    #
    # `_characteristic_applied` joins the same guard for the identical
    # reason, and is stated explicitly rather than left to the
    # `adaptive_weights is None` clause: characteristic weighting reweights
    # the STATIC tier vector too (adaptive_weights stays None on that path),
    # so implicit coverage would be no coverage at all. Same "on"-only
    # keying as _sigma_was_inflated — in shadow, weight_vec is never
    # modified, so rms_z stays comparable to loo_distances and withholding
    # the band would let shadow change an action via _recommend()'s
    # IDENTITY_AXIS wiring.
    _sigma_was_inflated = topic_inflation is not None and config.topic_variance_inflation == "on"
    if (
        config.typicality_scoring_enabled
        and adaptive_weights is None
        and not _sigma_was_inflated
        and not _characteristic_applied
        # Family weighting reweights the vector too (fs3 only).
        and not _family_applied
        # Same reason again: loo_distances are distances over the student's
        # full active set, and an rms_z averaged over fewer features is not
        # drawn from that distribution. "on" (or the block-quote guard) only;
        # opportunity shadow leaves `active` alone, so its rms_z stays
        # comparable and the band must survive.
        and not _exclusion_applied
        # And again: loo_distances are distances between WHOLE past papers,
        # not between pieces of this paper's length.
        and not _length_applied
        # And HABIT_WEIGHTS=on: loo_distances are unweighted by habit.
        and not _habit_applied
        # And PATTERN_DISTANCE=on: the score is no longer an rms_z.
        and not _pattern_applied
        # Nor under WRITING_MIXES=on.
        and not _mix_applied
        # Nor from a mean of pieces of a much longer paper, which is
        # smoother than any one paper.
        and not _sub_applied
        # And under fs3: when past papers carry habits with nothing to
        # measure, baseline_std is taken over the measured papers only, but
        # loo_distances are not, so the two are not comparable.
        and getattr(state, "_unmeasured_rows", None) is None
    ):
        from .typicality import NO_ACTION_CENTRAL_THRESHOLD, band_from_p, p_central
        from .typicality import p_far as p_far_fn

        loo = state.loo_distances
        typicality_calibration = "self"

        # Per-student references are quantised at 1/(N+1), so at pilot N no
        # band is reachable (see the reachability table in the Phase 1 plan).
        # A pooled tenant reference raises the floor; we fall back to self
        # whenever the tenant cannot support one, so a thin population
        # degrades to today's behaviour rather than to a confident number.
        if config.typicality_pooled_calibration and pooled_states is not None:
            from ..principal import DEMO_TENANT, tenant_of
            from .pooled_calibration import build_pooled_reference
            from .pooled_source import collect_tenant_distances

            pooled_ref = build_pooled_reference(
                collect_tenant_distances(
                    pooled_states,
                    tenant=tenant_of(student_id) or DEMO_TENANT,
                    exclude_sid=student_id,
                )
            )
            if pooled_ref is not None:
                loo = pooled_ref
                typicality_calibration = "pooled"

        typicality_n = len(loo)
        if typicality_n >= 2:
            # NOTE: state.loo_distances (state.py) is computed under the UNweighted
            # tier-weight vector. If ADAPTIVE_WEIGHTS_ENABLED or LENGTH_ADAPTIVE_WEIGHTS
            # are also on, rms_z above is computed under a DIFFERENT weight vector —
            # comparing the two is an apples-to-oranges LOO distribution. Gate G1
            # (validation/calibration_gate.py) must be re-run with both flags on
            # together before TYPICALITY_SCORING ships to any tenant with adaptive
            # weights enabled. Tracked, not fixed, in this task — see design spec §10.
            typicality_p_far = p_far_fn(rms_z, loo)
            typicality_p_central = p_central(rms_z, loo)
            typicality_band = band_from_p(typicality_p_far, typicality_p_central)
            # Phase 2: which tail produced the band, for the identity-axis
            # matrix's disambiguation of an ambiguous "schedule_conversation"
            # value (see band_from_p's docstring: this replicates its own
            # first branch condition exactly, so it stays in lockstep with
            # whatever band_from_p actually decided).
            typicality_source = (
                "central" if typicality_p_central <= NO_ACTION_CENTRAL_THRESHOLD else "far"
            )

    # ── Explicit null model (rank-and-null work) ──────────────────────────────
    # Gated by config.null_model == "impostor" AND the caller supplying
    # impostor_stats — both must be true, so this can never fire from an
    # existing call site that doesn't know about it. Computes a relative
    # (claimed-author vs impostor-pool) deviation alongside the absolute
    # one; does not modify rms_z, D_raw, or anything downstream of them.
    llr_deviation_score: float | None = None
    if config.null_model == "impostor" and impostor_stats is not None:
        llr_deviation_score = _llr_deviation(
            sub_raw,
            impostor_stats,
            weight_vec,
            active,
            n_active,
            rms_z,
        )

    # ── Amplitude scoring (Production Phase 6) ────────────────────────────────
    # Gated by config.amplitude_scoring_enabled (default OFF).
    # When OFF: fidelity=0.0, conformal_p=None — all downstream consumers
    # treat these as "no amplitude data" and fall back to deviation_score only.
    # n_tokens is threaded in from the caller so Gaussian wave packet
    # attenuation is proportional to the actual submission length.
    # Falls back to the parameter default (300) when not supplied.
    _n_tokens = n_tokens
    _secret_key = config.secret_key
    if config.amplitude_scoring_enabled:
        try:
            _fidelity, _conformal_p, _amp_components = _amplitude_score(
                state,
                z,
                weight_vec,
                active,
                state.student_id,
                submission_id,
                _n_tokens,
                _secret_key,
                baseline_mean_override=mu,
                baseline_std_override=sigma,
                authentic_fidelities=config.authentic_fidelities,
            )
        except Exception as _exc:
            log.warning(
                "amplitude scoring failed for %s: %s — fidelity set to 0",
                submission_id,
                _exc,
            )
            _fidelity, _conformal_p, _amp_components = 0.0, None, {}
    else:
        _fidelity, _conformal_p, _amp_components = 0.0, None, {}

    # ── Topic inflation: suppress the conformal p-value ───────────────────────
    # `conformal_pvalue(F, authentic_fidelities)` (inside _amplitude_score,
    # called above) compares the live fidelity F -- computed under sigma_eff
    # via baseline_std_override=sigma -- against a per-student calibration
    # set accumulated under UN-inflated sigma. That is structurally the
    # identical hazard the typicality guard a few dozen lines up exists for:
    # a live statistic compared against a reference computed under a
    # different sigma. Measured: F moves 0.536 -> 0.698 and conformal_p
    # moves 0.0 -> 0.923 under inflation. _recommend() below reads
    # conformal_p to nudge the action upward, so an uncorrected p-value here
    # could change a verdict on the strength of a stale comparison. Suppress
    # unconditionally (not just on the output field) so it can neither
    # mislead the audit trail nor the action logic -- mirrors the
    # typicality guard's "withhold rather than report wrong" precedent
    # exactly. Keyed on _sigma_was_inflated ("on" mode only, real inflation
    # vector present), so shadow mode -- which never multiplies sigma -- is
    # unaffected and stays inert.
    if _sigma_was_inflated:
        _conformal_p = None
    # The opportunity mask (and the block-quote guard) has the same hazard
    # from the other side: the fidelity above was encoded over fewer features
    # than every fidelity in the student's calibration set. Withhold, for the
    # same reason.
    if _exclusion_applied:
        _conformal_p = None
    # Length matching changes the mean and spread the fidelity is encoded
    # against; the stored calibration fidelities used whole papers.
    if _length_applied:
        _conformal_p = None
    # Habit weights change the weights the fidelity is encoded with, and a
    # piece mean is encoded where the stored calibration fidelities were
    # whole papers: the same rule for both.
    if _habit_applied or _sub_applied:
        _conformal_p = None

    # Map to [0,1] via tanh(rms_z / _DEVIATION_TANH_DIVISOR).
    #
    # Divisor calibration history (see _DEVIATION_TANH_DIVISOR's definition for
    # the full cold-start rationale and the measured genuine/impostor rms_z):
    #   2.5  (original)  : rms_z 1.5→0.54, 2.5→0.76  (narrow band)
    #   1.0  (v2)        : rms_z 1.0→0.76, 2.0→0.96  (too aggressive)
    #   1.5  (2026-08)   : assumed genuine rms_z ≈ 0.6; but a genuine author's
    #                       own cross-work holdout at N=3–5 actually sits at
    #                       rms_z ≈ 1.2 (median) / 1.58 (max), so the flag floor
    #                       at rms_z ≈ 1.04 crushed 10/11 genuine holdouts into
    #                       schedule/escalate — the cold-start saturation defect.
    #   2.35 (2026-09-15): flag floor at rms_z ≈ 1.63 — above the whole measured
    #                       genuine cross-work range (→ no_action/monitor) and
    #                       below the impostor median 1.65 (→ >50% impostors still
    #                       flagged). rms_z 1.2→0.47, 1.58→0.59, 1.65→0.61,
    #                       2.0→0.70. De-saturates without losing discrimination.
    D_raw = float(np.tanh(rms_z / _DEVIATION_TANH_DIVISOR))

    # ── Trajectory adjustment ─────────────────────────────────────────────────
    traj = state.trajectory
    direction = "insufficient_data"
    alignment = 0.0
    adj_factor = 1.0
    traj_confidence = traj.confidence

    if traj.vector is not None:
        direction, alignment, adj_factor = _trajectory_adjustment(
            xi, traj.vector, config.identity_axis_enabled
        )

    D_adjusted = float(np.clip(D_raw * adj_factor, 0.0, 1.0))
    # PATTERN_DISTANCE=on: the score is the pattern distance on the product's
    # scale. No trajectory adjustment: the study that set its cut points
    # read the distance as it is (validation/scoring_variants/).
    if _pattern_applied:
        D_adjusted = _pd.to_deviation_scale(_pattern_d, _pattern_ref)
    # WRITING_MIXES=on: the two balances joined to the score so far.
    # The three previews below start from other scores, so they are joined too.
    _d_before_mixes = D_adjusted

    def _with_mixes(d: float) -> float:
        if not _mix_applied:
            return d
        return _wm.combine(d, writing_mixes, _mix_ref["bases"][_mix_key])

    D_adjusted = _with_mixes(D_adjusted)

    # ── Shadow-mode preview (opportunity mask, final score) ──────────────────
    # Unlike the two previews below, this one cannot reuse adj_factor: "on"
    # changes xi (the past-paper mean stands in for each unmeasured value),
    # and the trajectory alignment is read from xi. Recompute the adjustment
    # from the vector "on" would have used.
    opportunity_deviation_preview: float | None = None
    if _opp_rms_z_preview is not None:
        _opp_adj = 1.0
        if traj.vector is not None:
            _, _, _opp_adj = _trajectory_adjustment(
                _unit(_submission_masked), traj.vector, config.identity_axis_enabled
            )
        opportunity_deviation_preview = _with_mixes(
            float(
                np.clip(np.tanh(_opp_rms_z_preview / _DEVIATION_TANH_DIVISOR) * _opp_adj, 0.0, 1.0)
            )
        )

    # ── Shadow-mode preview (final score) ────────────────────────────────────
    # Mirrors D_adjusted's arithmetic exactly -- same tanh(rms_z /
    # _DEVIATION_TANH_DIVISOR) calibration (the shared constant is what keeps
    # this preview equal to what "on" mode produces — see the equality tests in
    # tests/quantum/test_topic_variance_inflation.py), then the SAME adj_factor
    # from the trajectory block above
    # (adj_factor depends only on xi and state.trajectory.vector, neither of
    # which sigma inflation touches, so it is identical between shadow and
    # "on" mode). That coupling is deliberate: deviation_score_inflated must
    # always equal what "on" mode's deviation_score would be, for any
    # trajectory direction, or shadow is previewing the wrong number.
    deviation_score_inflated: float | None = None
    if _rms_z_inflated is not None:
        deviation_score_inflated = _with_mixes(
            float(
                np.clip(np.tanh(_rms_z_inflated / _DEVIATION_TANH_DIVISOR) * adj_factor, 0.0, 1.0)
            )
        )

    # Characteristic-weighting shadow preview, same coupling and for the same
    # reason: adj_factor depends only on xi and state.trajectory.vector,
    # neither of which reweighting touches, so applying it here is what makes
    # characteristic_deviation_preview equal to what "on" mode's
    # deviation_score would be for ANY trajectory direction.
    characteristic_deviation_preview: float | None = None
    if _char_rms_z_preview is not None:
        characteristic_deviation_preview = _with_mixes(
            float(
                np.clip(
                    np.tanh(_char_rms_z_preview / _DEVIATION_TANH_DIVISOR) * adj_factor, 0.0, 1.0
                )
            )
        )

    # ── Interference decomposition ────────────────────────────────────────────
    # Use local `mu` (potentially Bayesian-blended) so interference deltas
    # are computed against the same reference distribution as the z-scores.
    # Feed `z_for_decompose` (un-inflated), NOT `z` — see its definition
    # above for why: destructive_features is an explanation surface, and
    # topic inflation must not be able to empty it or suppress the forced
    # ghostwriting escalate that depends on it.
    interference = _decompose(
        xi,
        rho_xi,
        P,
        feature_dict,
        mu,
        z_for_decompose,
        excluded=_excluded,
        active=active,
        weight_vec=weight_vec,
    )

    # ── Baseline confidence ───────────────────────────────────────────────────
    bc = BaselineConfidence(
        purity=state.purity,
        von_neumann_entropy=state.von_neumann_entropy,
        sample_count=state.sample_count,
        authenticated_count=state.authenticated_count,
        effective_sample_count=state.effective_sample_count,
        trajectory_confidence=traj_confidence,
    )

    # ── Domain signal ─────────────────────────────────────────────────────────
    theol_sub = feature_dict.get("theological_register_score", 0.0)
    theol_base = state.baseline_mean[ALL_FEATURE_CODES.index("theological_register_score")]
    delta_theol = theol_sub - theol_base
    if theol_base > 0.5:
        balance = "confessional"
    elif theol_base < 0.25:
        balance = "critical"
    else:
        balance = "balanced"

    domain = DomainSignal(
        theological_register_score=theol_sub,
        # bool(...) because delta_theol is a numpy scalar, so the bare
        # comparison yields np.bool_ rather than the declared `bool` — which
        # pydantic flags as a DeprecationWarning when Layer7OutputResponse
        # validates a real scored result.
        register_anomaly=bool(abs(delta_theol) > 0.25),
        confessional_balance=balance,
    )

    # ── Item 100: Catastrophic Drift Alert ───────────────────────────────────
    # Fire if RMS z-score across all features exceeds 3 SDs.  This catches
    # submissions so globally unlike the baseline that immediate review is
    # warranted even if individual feature scores appear borderline.
    CATASTROPHIC_DRIFT_THRESHOLD = 3.0
    catastrophic_drift = bool(rms_z >= CATASTROPHIC_DRIFT_THRESHOLD)

    # ── Recommended action ────────────────────────────────────────────────────
    recommendation = _recommend(
        P,
        D_adjusted,
        interference,
        domain,
        bc,
        fidelity=_fidelity,
        conformal_p=_conformal_p,
        n_tokens=n_tokens,
        typicality_band=typicality_band,
        typicality_source=typicality_source,
        llr_deviation_score=llr_deviation_score,
        identity_axis_enabled=config.identity_axis_enabled,
        null_model=config.null_model,
        # A matched reference and an fs3 measurement read against their own
        # cut points: the product's and an admin-tuned set were both made for
        # whole-paper v1 references. Precedence: fs3_thresholds.py.
        # The pattern distance is mapped onto the product's bands, so it is
        # read against them, ahead of an admin-tuned set (made on rms_z).
        tuned_action_thresholds=(
            _pd.PATTERN_ACTION_THRESHOLDS
            if _pattern_applied or _mix_applied
            else action_thresholds_for(
                config.measurement,
                LENGTH_MATCHED_ACTION_THRESHOLDS if _length_applied else None,
                config.tuned_action_thresholds,
            )
        ),
    )

    # ── Per-writer line (WRITER_LINE) ─────────────────────────────────────────
    # "off" computes nothing. "shadow" only fills the two diagnostic fields.
    # "on" replaces the base tier, keeping the original confidence; the LLR
    # step and catastrophic drift below still apply on top of it.
    writer_line_z: float | None = None
    writer_line_tier: str | None = None
    # The reference is each baseline paper's leave-one-out deviation_score,
    # scored under the same weights and flags as this submission, so no
    # comparability guard is needed. Costs one score() call per paper.
    if config.writer_line in ("shadow", "on"):
        from .writer_line import loo_deviation_scores as _loo_deviation_scores
        from .writer_line import writer_line_action as _writer_line_action
        from .writer_line import writer_z as _writer_z

        _writer_ref = _loo_deviation_scores(
            state,
            score,
            adaptive_weights=adaptive_weights,
            manifest=manifest,
            n_tokens=n_tokens,
            impostor_stats=impostor_stats,
            scoring_config=config,
            pooled_states=pooled_states,
            student_id=student_id,
        )
        # Before the writing mixes: the past papers' own scores have none.
        writer_line_z = _writer_z(_d_before_mixes, _writer_ref)
        writer_line_tier = _writer_line_action(writer_line_z)
        if config.writer_line == "on" and writer_line_tier is not None:
            recommendation = RecommendedAction(
                action=writer_line_tier,
                confidence=recommendation.confidence,
                rationale=(
                    f"Per-writer line: this paper sits {writer_line_z:.2f} of the "
                    f"writer's own spreads from their past papers."
                ),
            )

    # ── LLR-informed action mode (2026-08 cross-genre study) ──────────────────
    # Gated the same way llr_deviation_score itself is: null_model=="impostor"
    # AND a real llr_deviation_score. config.llr_action_mode defaults to
    # "gate" (may downgrade an action one step on a confidently-genuine llr
    # reading) — a caller that wants the previous byte-identical attach-only
    # behavior must explicitly pass llr_action_mode="shadow".
    if config.null_model == "impostor" and llr_deviation_score is not None:
        recommendation = _apply_llr_action_mode(
            recommendation,
            D_adjusted,
            llr_deviation_score,
            config.llr_action_mode,
        )

    # Override to escalate on catastrophic drift regardless of scored action
    if catastrophic_drift and recommendation.action != "escalate":
        recommendation = RecommendedAction(
            action="escalate",
            confidence=min(recommendation.confidence + 0.15, 1.0),
            rationale=(
                f"Catastrophic drift detected: overall feature deviation is "
                f"{rms_z:.1f} SDs from baseline (threshold: "
                f"{CATASTROPHIC_DRIFT_THRESHOLD} SDs). Immediate review required."
            ),
        )

    # ── Build output ──────────────────────────────────────────────────────────
    baseline_dict = {
        code: float(state.baseline_mean[i]) for i, code in enumerate(ALL_FEATURE_CODES)
    }

    return Layer7Output(
        student_id=state.student_id,
        submission_id=submission_id,
        authorship=AuthorshipSignal(
            authorship_probability=P,
            deviation_score=D_adjusted,
            quantum_fidelity=_fidelity,
            fidelity_conformal_pvalue=_conformal_p,
            llr_deviation_score=llr_deviation_score,
        ),
        trajectory=TrajectoryConformance(
            direction=direction,
            alignment=alignment,
            confidence=traj_confidence,
            adjustment_factor=adj_factor,
        ),
        interference=interference,
        baseline_confidence=bc,
        domain=domain,
        recommendation=recommendation,
        feature_vector=feature_dict,
        baseline_vector=baseline_dict,
        catastrophic_drift=catastrophic_drift,
        catastrophic_drift_rms_z=rms_z,
        typicality_p_far=typicality_p_far,
        typicality_p_central=typicality_p_central,
        typicality_band=typicality_band,
        typicality_n=typicality_n,
        typicality_source=typicality_source,
        typicality_calibration=typicality_calibration,
        # Phase 3+: attach the adaptive context manifest (if any) for audit.
        # Stored as a plain dict so this module needs no original.context import.
        context_manifest=manifest,
        topic_inflation_applied=_sigma_was_inflated,
        topic_distance=(
            float(((manifest or {}).get("topic") or {})["baseline_distance"])
            if topic_inflation is not None
            else None
        ),
        topic_mean_inflation=(
            float(np.mean(topic_inflation)) if topic_inflation is not None else None
        ),
        deviation_score_inflated=deviation_score_inflated,
        characteristic_weighting_applied=_characteristic_applied,
        characteristic_mode=(config.characteristic_weights if _char_factor is not None else None),
        characteristic_factor_dispersion=(
            # ACTIVE features only. Inactive features are pinned at exactly
            # 1.0 by the helper, so averaging over all FEATURE_DIM would
            # dilute the number with a block of structural zeros that say
            # nothing about the student — and, before the active-set fix,
            # the same slots were pinned at the clip bound and INFLATED it
            # (measured on the realistic profile: 0.217 over all vs 0.155
            # over active, the 14 dead features averaging 0.480). This
            # metric is the whole basis
            # of the anti-inert-flag argument and of the prescribed shadow
            # soak, so it has to describe features that can move a score.
            float(np.mean(np.abs(_char_factor[active] - 1.0))) if _char_factor is not None else None
        ),
        characteristic_rms_z_preview=_char_rms_z_preview,
        characteristic_deviation_preview=characteristic_deviation_preview,
        writer_line_z=writer_line_z,
        writer_line_action=writer_line_tier,
        opportunity_mask_applied=_opportunity_applied,
        opportunity_mode=(config.opportunity_mask if _unmeasured is not None else None),
        unmeasured_features=(
            [c for i, c in enumerate(ALL_FEATURE_CODES) if _would_exclude[i]]
            if _would_exclude is not None
            else None
        ),
        quote_guard_applied=_guard_applied,
        opportunity_deviation_preview=opportunity_deviation_preview,
        length_match_applied=_length_applied,
        length_match_mode=(config.length_matched_baseline if _length_state is not None else None),
        length_match_pieces=(
            int(len(_length_state.piece_vectors)) if _length_state is not None else None
        ),
        length_match_deviation_preview=_length_preview,
        length_match_action_preview=_length_action_preview,
        habit_weights_applied=_habit_applied,
        habit_weights_mode=(config.habit_weights if _habit_factor is not None else None),
        habit_weights_deviation_preview=_habit_preview,
        habit_weights_action_preview=_habit_action_preview,
        habit_reference=_habit_reading(
            _habit_factor, submission_vector, state, active, config.measurement
        ),
        length_match_submission_applied=_sub_applied,
        length_match_submission_mode=(
            config.length_matched_submission if _sub_match is not None else None
        ),
        length_match_submission_pieces=(int(_sub_match.pieces) if _sub_match is not None else None),
        length_match_submission_deviation_preview=_sub_preview,
        length_match_submission_action_preview=_sub_action_preview,
        pattern_distance_applied=_pattern_applied,
        pattern_distance_mode=(config.pattern_distance if _pattern_d is not None else None),
        pattern_distance=_pattern_d,
        pattern_deviation_preview=(_pattern_preview if _pattern_d is not None else None),
        pattern_action_preview=(_pattern_action_preview if _pattern_d is not None else None),
        writing_mixes_applied=_mix_applied,
        writing_mixes_mode=config.writing_mixes if _mix_ready else None,
        small_words_distance=writing_mixes.small_words if _mix_ready else None,
        grammar_pairs_distance=writing_mixes.grammar_pairs if _mix_ready else None,
        writing_mixes_deviation_preview=_mix_preview if _mix_ready else None,
        writing_mixes_action_preview=_mix_action_preview if _mix_ready else None,
    )


def _habit_reading(factor, submission_vector, state, active, measurement="v1") -> dict | None:
    """Report-only reading for HABIT_WEIGHTS on/shadow; None otherwise or on
    any failure (a report must never fail a request off would have served)."""
    if factor is None:
        return None
    try:
        return reference_reading(
            submission_vector,
            state.baseline_mean,
            state.baseline_std,
            active,
            measurement=measurement,
        )
    except Exception:
        log.exception("habit reference reading failed: reported without it")
        return None


# ── Interference decomposition ────────────────────────────────────────────────


def _decompose(
    xi: np.ndarray,
    rho_xi: np.ndarray,
    P: float,
    feature_dict: dict[str, float],
    baseline_mean: np.ndarray,
    z_scores: np.ndarray | None = None,
    excluded: np.ndarray | None = None,
    active: np.ndarray | None = None,
    weight_vec: np.ndarray | None = None,
) -> InterferenceDecomposition:
    # Per-feature contribution: use z-score magnitude as the contribution signal.
    # Born contributions are preserved but z-score drives constructive/destructive.
    born_contribs = xi * rho_xi  # shape (D,)
    if z_scores is None:
        z_scores = np.zeros(FEATURE_DIM)

    feature_contribs: list[FeatureContribution] = []
    for i, code in enumerate(ALL_FEATURE_CODES):
        if NOT_COMPUTED_FOR_BASELINES_MASK[i]:
            # Past papers have no value for it (features/baseline_scope.py):
            # never a listed difference or similarity, never part of an
            # entanglement pair, and not in tier_breakdown. This also means
            # the vocabulary-spike + error-vanish pair below and the
            # ghostwriting_confirmed override in _recommend() can no longer
            # use error_kl_divergence / stumble_rate_consistency (ADR-013).
            continue
        if excluded is not None and excluded[i]:
            # OPPORTUNITY_MASK=on: this paper gave the measurement no chance
            # to occur, so it is neither a listed difference nor a listed
            # similarity. feature_dict still carries the extractor's
            # placeholder, which is why this has to be an explicit skip.
            continue
        c = float(born_contribs[i])
        z = float(z_scores[i])
        sub_val = feature_dict.get(code, float(xi[i]))
        base_val = float(baseline_mean[i])
        delta = sub_val - base_val

        # Direction based on z-score magnitude (more intuitive than Born contribution)
        if z < -1.0 or z > 1.0:
            direction = "destructive"  # significantly outside baseline range
        elif abs(z) < 0.5:
            direction = "constructive"  # well within baseline range
        else:
            direction = "neutral"

        feature_contribs.append(
            FeatureContribution(
                code=code,
                name=FEATURE_NAMES[code],
                tier=FEATURE_TIER[code],
                contribution=c,
                direction=direction,
                baseline_value=base_val,
                submission_value=sub_val,
                delta=delta,
            )
        )

    # The two shown lists hold only habits the score used, and the differing
    # ones stand in the score's own order: the capped z times the weight, the
    # term _rms_z_from_z squares and adds up. A habit whose past papers all
    # gave one number is not in the score, so naming it as a top difference
    # misled teachers. Only the lists are filtered: feature_contribs feeds the
    # entanglement pairs and tier_breakdown below and stays whole. Without
    # ``active`` and ``weight_vec`` (direct callers) every compared habit
    # counts as used, at its static tier weight.
    if weight_vec is None:
        weight_vec = _TIER_WEIGHT_VECTOR
    if active is None:
        active = ~NOT_COMPUTED_FOR_BASELINES_MASK
    used = active.astype(bool) & (weight_vec != 0.0)
    sizes = np.abs(np.clip(z_scores, -4.0, 4.0) * weight_vec)
    score_sizes = {c: float(sizes[i]) for i, c in enumerate(ALL_FEATURE_CODES) if used[i]}

    constructive = sorted(
        [f for f in feature_contribs if f.direction == "constructive" and f.code in score_sizes],
        key=lambda f: f.contribution,
        reverse=True,
    )[:5]
    destructive = sorted(
        [f for f in feature_contribs if f.direction == "destructive" and f.code in score_sizes],
        key=lambda f: score_sizes[f.code],
        reverse=True,
    )[:5]

    # Cross-feature entanglement anomalies (top off-diagonal terms)
    entanglements = _find_entanglement_anomalies(xi, feature_contribs)

    # Tier breakdown: fraction of total Born probability from each tier
    tier_totals: dict[int, float] = {}
    for fc in feature_contribs:
        tier_totals[fc.tier] = tier_totals.get(fc.tier, 0.0) + max(fc.contribution, 0.0)
    total_positive = sum(tier_totals.values()) + 1e-9
    tier_breakdown = {f"T{t}": v / total_positive for t, v in sorted(tier_totals.items())}

    out = InterferenceDecomposition(
        total_probability=P,
        constructive_features=constructive,
        destructive_features=destructive,
        broken_entanglements=entanglements,
        tier_breakdown=tier_breakdown,
    )
    out.score_sizes = score_sizes
    return out


def _find_entanglement_anomalies(
    xi: np.ndarray,
    feature_contribs: list[FeatureContribution],
) -> list[EntanglementAnomaly]:
    """
    Identify the most anomalous feature-pair co-variations.

    For each pair (i, j) where |ρ[i,j]| > 0.05:
        expected = ρ[i, j]
        observed = ξ[i] × ξ[j]
        anomaly  = (expected − observed)² × |expected|
    """
    # We don't have ρ here directly, but we can approximate the
    # cross-feature expected correlation from the contribution structure.
    # Use the product of per-feature deviations as a proxy.
    anomalies: list[EntanglementAnomaly] = []

    # Informative cross-tier pairs — where correlated baseline patterns should
    # hold but break under AI ghostwriting or stylistic fraud.
    # Expanded to include Tiers 8–12 "musical" relationships.
    _INFORMATIVE_TIER_PAIRS = {
        (2, 3),  # discourse structure ↔ rhetorical register
        (4, 6),  # char/punct fingerprint ↔ idiosyncratic patterns
        (1, 7),  # surface stylometrics ↔ AI detection markers
        (4, 7),  # char/punct ↔ AI detection
        (5, 6),  # POS/syntax ↔ idiosyncratic
        (2, 7),  # discourse ↔ AI detection
        (3, 7),  # rhetorical ↔ AI detection
        (1, 11),  # surface vocab ↔ error ecology (ghostwriting signal)
        (6, 11),  # idiosyncratic ↔ error ecology (should co-vary)
        (7, 12),  # AI markers ↔ tension arc (should co-vary for AI text)
        (8, 12),  # prosodic rhythm ↔ tension arc (rhythmic coherence)
    }
    cross_tier_pairs = [
        (a, b)
        for a in feature_contribs
        for b in feature_contribs
        if a.tier < b.tier and a.tier >= 1 and (a.tier, b.tier) in _INFORMATIVE_TIER_PAIRS
    ]

    for a, b in cross_tier_pairs[:80]:  # cap search for performance
        # Proxy: if both are destructive and highly correlated in baseline,
        # that's the strongest signal
        if a.direction == "destructive" and b.direction == "destructive":
            a_dev = abs(a.delta)
            b_dev = abs(b.delta)
            if a_dev > 0.15 and b_dev > 0.15:
                score = a_dev * b_dev * 2.0  # interaction term
                tier_label = f"T{a.tier}–T{b.tier}"
                name_a = a.name.split()[0].lower()
                name_b = b.name.split()[0].lower()
                anomalies.append(
                    EntanglementAnomaly(
                        feature_a=a.code,
                        feature_b=b.code,
                        tier_a=a.tier,
                        tier_b=b.tier,
                        expected_correlation=0.0,  # would come from ρ[i,j]
                        observed_product=float(
                            xi[ALL_FEATURE_CODES.index(a.code)]
                            * xi[ALL_FEATURE_CODES.index(b.code)]
                        ),
                        anomaly_score=float(np.clip(score, 0.0, 1.0)),
                        label=f"{tier_label} {name_a}–{name_b} entanglement",
                    )
                )

    # ── Special case: T1↔T11 vocabulary-spike + error-vanish ────────────────
    # If Tier 1 vocab features are CONSTRUCTIVE (rich vocabulary, within baseline)
    # but Tier 11 error features are DESTRUCTIVE (error fingerprint has vanished),
    # this is a strong indicator of AI ghostwriting — the ghostwriter replicated
    # the student's vocabulary range but not their error ecology.
    t1_vocab_codes = {"type_token_ratio", "hapax_legomena_rate"}
    t11_error_codes = {"error_kl_divergence", "stumble_rate_consistency"}
    # Magnitude thresholds (on delta, not Born direction) prevent noise (±0.04)
    # from triggering this signal. "Constructive"/"destructive" Born direction
    # is unreliable for this check because Born contributions cluster tightly;
    # the raw feature delta (submission − baseline) is the correct signal here.
    # AI ghostwriting produces large, unambiguous deltas; authentic variance does not.
    _TTR_SPIKE_THRESHOLD = 0.15  # TTR must be ≥ 0.15 above baseline mean
    _ERR_VANISH_THRESHOLD = -0.10  # error fingerprint ≥ 0.10 below baseline mean
    t1_constructive = any(
        f.code in t1_vocab_codes
        and f.delta >= _TTR_SPIKE_THRESHOLD  # delta only — no Born-direction filter
        for f in feature_contribs
    )
    t11_destructive = any(
        f.code in t11_error_codes and f.delta <= _ERR_VANISH_THRESHOLD for f in feature_contribs
    )
    if t1_constructive and t11_destructive:
        anomalies.insert(
            0,
            EntanglementAnomaly(
                feature_a="type_token_ratio",
                feature_b="error_kl_divergence",
                tier_a=1,
                tier_b=11,
                # Baseline co-variance: richer vocabulary typically co-occurs with
                # a richer, more idiosyncratic error fingerprint (r ≈ 0.6)
                expected_correlation=0.6,
                observed_product=float(
                    xi[ALL_FEATURE_CODES.index("type_token_ratio")]
                    * xi[ALL_FEATURE_CODES.index("error_kl_divergence")]
                ),
                anomaly_score=0.85,
                label="T1–T11 vocabulary-spike + error-vanish (AI ghostwriting signal)",
            ),
        )

    anomalies.sort(key=lambda x: x.anomaly_score, reverse=True)
    return anomalies[:3]


# ── Identity axis (Phase 2) ────────────────────────────────────────────────────


def _identity_axis_action(
    typicality_band: str | None,
    typicality_source: str | None,
    llr: float,
) -> str | None:
    """
    Typicality x identity action matrix (design spec §6). ``typicality_band``
    is collapsed to one of "typical" (no_action), "too-far" (monitor/
    schedule_conversation/escalate from drift), "too-central"
    (schedule_conversation from p_central), or None (insufficient N).

    ``typicality_band == "schedule_conversation"`` is ambiguous by
    construction — ``band_from_p`` (typicality.py) emits it for BOTH the
    moderate-drift far-side band and the too-central band. ``typicality_source``
    ("far" | "central", set alongside ``typicality_band`` in ``score()``)
    disambiguates which row applies; it is ignored for every other band value.

    Identity bands (provisional, per spec §6 — re-derived empirically by
    the gate runner before this flag ships): < .45 distinctively theirs,
    .45-.60 non-distinctive, > .60 fits others better.
    """
    if typicality_band is None:
        return None

    if typicality_band == "no_action":
        row = "typical"
    elif typicality_source == "central":
        row = "too-central"
    else:  # "far" (or unset, defensively) -> drift side
        row = "too-far"

    if llr < 0.45:
        col = "distinctive"
    elif llr <= 0.60:
        col = "non_distinctive"
    else:
        col = "fits_others"

    matrix = {
        ("typical", "distinctive"): "no_action",
        ("typical", "non_distinctive"): "monitor",
        ("typical", "fits_others"): "schedule_conversation",
        ("too-far", "distinctive"): "monitor",
        ("too-far", "non_distinctive"): "schedule_conversation",
        ("too-far", "fits_others"): "escalate",
        ("too-central", "distinctive"): "monitor",
        ("too-central", "non_distinctive"): "schedule_conversation",
        ("too-central", "fits_others"): "escalate",
    }
    return matrix[(row, col)]


# ── Recommended action ────────────────────────────────────────────────────────


def _tuned_action_bands(tuned: dict | None) -> dict[str, tuple[float, float]]:
    """Convert an admin-applied tuned-thresholds row into ``ACTION_THRESHOLDS``-
    shaped bands, or return ``ACTION_THRESHOLDS`` unchanged when ``tuned`` is
    None or malformed.

    ``tuned_thresholds_v2`` stores three cut points (``no_action``,
    ``monitor``, ``escalate``) rather than four explicit ``(lo, hi)`` bands —
    they're the same three boundaries ``ACTION_THRESHOLDS`` already uses
    (0.40/0.60/0.75 by default), just written as cut points instead of
    tuples. The admin API (``ApplyThresholdsRequest`` in ``schemas.py``)
    range-checks each value to ``[0, 1]`` but does not enforce
    ``no_action <= monitor <= escalate`` — so a malformed or manually-edited
    row could otherwise produce inverted or overlapping bands, which would
    silently misclassify every submission. Guard against that here rather
    than trusting the stored row: any non-monotonic set falls back to the
    static ``ACTION_THRESHOLDS`` bands exactly as if no tuned set existed.
    """
    if not tuned:
        return ACTION_THRESHOLDS
    try:
        no_action_hi = float(tuned["no_action"])
        monitor_hi = float(tuned["monitor"])
        escalate_hi = float(tuned["escalate"])
    except (KeyError, TypeError, ValueError):
        return ACTION_THRESHOLDS
    if not (0.0 <= no_action_hi <= monitor_hi <= escalate_hi <= 1.0):
        return ACTION_THRESHOLDS
    return {
        "no_action": (0.0, no_action_hi),
        "monitor": (no_action_hi, monitor_hi),
        "schedule_conversation": (monitor_hi, escalate_hi),
        "escalate": (escalate_hi, 1.0),
    }


def _recommend(
    born_prob: float,
    deviation: float,
    interference: InterferenceDecomposition,
    domain: DomainSignal,
    bc: BaselineConfidence,
    fidelity: float = 0.0,
    conformal_p: float | None = None,
    n_tokens: int | None = None,
    typicality_band: str | None = None,  # NEW — two-axis verification
    typicality_source: str | None = None,  # Phase 2 — "far" | "central" | None
    llr_deviation_score: float | None = None,  # Phase 2 — identity axis input
    identity_axis_enabled: bool = False,  # Phase 2 — IDENTITY_AXIS
    null_model: str = "none",  # Phase 2 — gate: matrix only under "impostor"
    tuned_action_thresholds: dict | None = None,  # store.get_active_tuned_thresholds()
) -> RecommendedAction:
    """Derive recommended action from the full probability object.

    Primary verdict signal: ``deviation`` (Mahalanobis-like RMS z-score
    passed through tanh).  Feature-specific z-scores correctly separate
    same-author variance from genuine cross-author drift.

    ``born_prob`` (ξᵀρξ) is retained as a secondary diagnostic.  It
    measures how well the submission vector *aligns* with the density matrix
    principal directions, but in high-dimensional [0,1]-normalised feature
    space all positive vectors cluster near the same angular neighbourhood,
    so it cannot serve as the primary verdict signal.  It IS useful as a
    consistency check: large gaps between the Born signal and the deviation
    signal flag edge cases worth human review.

    ``typicality_band``, when not None, comes from the two-axis conformal
    typicality computation in ``score()`` (gated by
    ``ScoringConfig.typicality_scoring_enabled``) and REPLACES the
    ACTION_THRESHOLDS-on-deviation selection below as the source of
    ``action`` for this call. Everything downstream — the entanglement
    override and the fidelity-conformal nudge — reads/writes the same
    ``action`` local variable regardless of which branch set it, so both
    continue to apply exactly as before on top of whichever source produced
    the initial action.

    ``tuned_action_thresholds``, when the typicality axis did NOT set an
    action, further replaces the static ``ACTION_THRESHOLDS`` bands with the
    admin calibration lab's currently-active tuned set (see
    ``_tuned_action_bands``) — ``None`` (no tuned set ever applied, or a
    malformed one) reproduces ``ACTION_THRESHOLDS`` exactly.

    Phase 2 (``identity_axis_enabled`` + ``null_model == "impostor"``):
    when both are true AND a typicality band AND an ``llr_deviation_score``
    are available, ``_identity_axis_action`` recombines them via the design
    spec §6 action matrix and SUPERSEDES the typicality-only ``action`` set
    above — still before the entanglement override and fidelity-conformal
    nudge, which apply unmodified on top of whichever value ``action`` holds
    at this point.
    """

    # Primary signal: deviation score (higher = more suspicious / anomalous),
    # UNLESS the typicality axis is active and produced a band for this call.
    if typicality_band is not None:
        action = typicality_band
    else:
        action = "no_action"
        _bands = _tuned_action_bands(tuned_action_thresholds)
        for act, (lo, hi) in _bands.items():
            if lo <= deviation < hi:
                action = act
                break
        if deviation >= 1.0:
            action = "escalate"

    # ── Identity axis (Phase 2) ────────────────────────────────────────────────
    # Only fires when the typicality axis is ALSO active (a band is present)
    # and an explicit null-model llr_deviation_score was computed for this
    # call. Supersedes the typicality-only action set above; everything
    # below (entanglement override, conformal nudge) is unmodified and
    # continues to read/write the same `action` local variable.
    if (
        identity_axis_enabled
        and null_model == "impostor"
        and typicality_band is not None
        and llr_deviation_score is not None
    ):
        matrix_action = _identity_axis_action(
            typicality_band, typicality_source, llr_deviation_score
        )
        # `_identity_axis_action` returns None ONLY when its own
        # `typicality_band is None` — impossible here, since this call site
        # is already gated on `typicality_band is not None` two lines above.
        # `row` is always one of {"typical","too-far","too-central"} and
        # `col` always one of {"distinctive","non_distinctive","fits_others"}
        # (both if/elif/else chains are exhaustive), and `matrix` covers all
        # 9 combinations, so the lookup can never miss either. The `is not
        # None` check is therefore structurally dead defensive code from
        # this call site — not reachable by any (typicality_band,
        # typicality_source, llr_deviation_score) input.
        if matrix_action is not None:  # pragma: no branch
            action = matrix_action

    # ── Entanglement override ─────────────────────────────────────────────────
    # The T1–T11 vocabulary-spike + error-vanish pattern is a high-specificity
    # AI ghostwriting signal. The detector now requires minimum delta magnitudes
    # (TTR ≥ +0.15, error ≤ −0.10) before labelling it, so noise won't trigger
    # it. We add a second magnitude guard here as defence in depth: check that
    # the actual feature values in the destructive/constructive feature lists
    # confirm large deltas before escalating.
    _GHOSTWRITING_LABEL = "T1–T11 vocabulary-spike + error-vanish (AI ghostwriting signal)"
    ghostwriting_detected = any(
        e.label == _GHOSTWRITING_LABEL for e in interference.broken_entanglements
    )
    # Defence-in-depth magnitude guard — use delta not Born direction
    # (Born contributions cluster tightly; delta is the reliable magnitude signal)
    _all_top_feats = interference.constructive_features + interference.destructive_features
    _ttr_spiked = any(f.code == "type_token_ratio" and f.delta >= 0.15 for f in _all_top_feats)
    _err_vanished = any(
        f.code == "error_kl_divergence" and f.delta <= -0.10 for f in _all_top_feats
    )
    ghostwriting_confirmed = ghostwriting_detected and _ttr_spiked and _err_vanished
    if ghostwriting_confirmed and action != "escalate":
        action = "escalate"

    # ── Conformal signal (when amplitude scoring is enabled + calibrated) ─────
    # conformal_p is a p-value: low = anomalous vs authentic calibration set.
    # We use it as a secondary signal to nudge action up or add rationale.
    # It NEVER overrides a higher-severity action and NEVER acts alone without
    # evidence from the deviation score (to avoid false positives on day 0).
    _conformal_nudge_note: str | None = None
    if conformal_p is not None:
        from .conformal import verdict_from_pvalue

        _conformal_verdict = verdict_from_pvalue(conformal_p)
        # Nudge up if conformal is more alarmed than deviation score
        _action_severity = {
            "no_action": 0,
            "monitor": 1,
            "schedule_conversation": 2,
            "escalate": 3,
        }
        if (
            _action_severity.get(_conformal_verdict, 0) > _action_severity.get(action, 0)
            and action != "escalate"
        ):
            action = _conformal_verdict
            _conformal_nudge_note = (
                f"Conformal calibration (p={conformal_p:.3f}) suggests "
                f"'{_conformal_verdict}' — action raised from deviation-score verdict."
            )
        elif conformal_p > 0.20 and action == "escalate" and not ghostwriting_confirmed:
            # Conformal calibration disagrees — add a note but keep action
            _conformal_nudge_note = (
                f"Note: conformal calibration (p={conformal_p:.3f}) suggests "
                "this fidelity is within the range of authentic submissions — "
                "verify manually before acting."
            )

    # Confidence: lower if baseline is thin or trajectory uncertain
    base_confidence = min(
        1.0,
        bc.effective_sample_count / 5.0,  # saturates at 5 effective samples
    )
    confidence = float(np.clip(base_confidence * (0.7 + 0.3 * bc.purity), 0.0, 1.0))
    if ghostwriting_confirmed:
        confidence = min(confidence, 0.80)  # cap: entanglement is high-specificity
        # but confirmation via baseline still helps

    # Secondary consistency check: if Born probability (cosine-alignment signal)
    # strongly disagrees with deviation score, reduce confidence and note it.
    # born_suspicion = 1 - born_prob  maps to same 0..1 scale as deviation.
    born_suspicion = 1.0 - born_prob
    signal_gap = abs(born_suspicion - min(deviation, 1.0))
    if signal_gap > 0.25:
        confidence = float(np.clip(confidence * 0.85, 0.0, 1.0))

    # Build rationale
    n_destructive = len(interference.destructive_features)
    top_destructive = (
        interference.destructive_features[0].name
        if interference.destructive_features
        else "unknown feature"
    )
    top_entanglement = (
        interference.broken_entanglements[0].label if interference.broken_entanglements else None
    )

    rationale_parts = [
        f"Deviation score {deviation:.3f} (primary verdict signal).",
        f"{n_destructive} destructive interference features detected.",
        f"Primary anomaly: {top_destructive}.",
    ]
    if ghostwriting_confirmed:
        rationale_parts.append(
            "AI ghostwriting signal detected: vocabulary-spike + error-vanish "
            "entanglement broken (T1–T11). Action escalated regardless of deviation score."
        )
    if top_entanglement and not ghostwriting_confirmed:
        rationale_parts.append(f"Broken entanglement: {top_entanglement}.")
    if domain.register_anomaly:
        rationale_parts.append("Theological register anomaly detected.")
    if bc.effective_sample_count < 3:
        rationale_parts.append(
            f"Note: baseline built on {bc.effective_sample_count:.1f} effective samples — "
            "confidence is limited."
        )
    # Length-stability work measured feature reliability degrading sharply
    # below ~300 words. Prose-only caution (mirrors the thin-baseline note
    # above): the action itself is never changed by submission length.
    if n_tokens is not None and n_tokens < SHORT_SUBMISSION_TOKENS:
        rationale_parts.append(
            f"Note: submission is only {n_tokens} words — short submissions "
            "reduce stylometric confidence; treat this result as provisional."
        )
    if _conformal_nudge_note:
        rationale_parts.append(_conformal_nudge_note)

    return RecommendedAction(
        action=action,
        confidence=confidence,
        rationale=" ".join(rationale_parts),
    )


# ── LLR-informed action modes (2026-08 cross-genre study) ────────────────────
#
# validation/genre_crossgenre_2026-08/ leave-one-genre-out study: build a
# baseline from an author's OTHER genres, score a held-out genre against it.
# The raw deviation_score alone scored WORSE than chance (mean AUC 0.39) at
# telling that genuine cross-genre submission apart from a different author's
# writing — genre shift alone can inflate rms_z enough to look more
# "anomalous" than an impostor. llr_deviation_score (relative to an impostor
# pool, NULL_MODEL=impostor) alone scored 0.86 on the same data. These modes
# let that signal graduate from "attached for display" to "changes the
# verdict" — one asymmetric step at a time, gated behind ScoringConfig.
# llr_action_mode so nothing here fires unless explicitly opted into.

_ACTION_SEVERITY = ["no_action", "monitor", "schedule_conversation", "escalate"]

# Symmetric around llr_deviation_score's documented 0.5 midpoint ("as
# consistent with one as the other") — see AuthorshipSignal.llr_deviation_score.
LLR_ACTION_GENUINE_THRESHOLD = 0.35  # below → confidently more like the claimed author
LLR_ACTION_IMPOSTOR_THRESHOLD = 0.65  # above → confidently more like the impostor pool

# Action bands applied directly to llr_deviation_score by LLR_ACTION_MODE=rebind.
# Keyed like constants.ACTION_THRESHOLDS. Selected 2026-11-16 by
# validation/rebind/run.py (seed 20261116) on the derivation split of
# seminary + public_authors + PAN20 cross-fandom records; see
# validation/rebind/report_2026-11-16.json. G-REBIND is UNINFORMATIVE
# (29 genuine hold-out pairs) and rebind caught fewer impostors than gate on
# that hold-out, so this mode is not validated. Off by default.
LLR_REBIND_THRESHOLDS: dict[str, tuple[float, float]] = {
    "no_action": (0.0, 0.5925641849220357),
    "monitor": (0.5925641849220357, 0.7425641849220357),
    "schedule_conversation": (0.7425641849220357, 0.7694367004049205),
    "escalate": (0.7694367004049205, 1.0),
}


def _rebind_action(
    llr_deviation_score: float,
    thresholds: dict[str, tuple[float, float]] = LLR_REBIND_THRESHOLDS,
) -> str:
    """Action tier read straight off llr_deviation_score (peer-relative)."""
    action = "no_action"
    for act, (lo, hi) in thresholds.items():
        if lo <= llr_deviation_score < hi:
            action = act
    if llr_deviation_score >= 1.0:
        action = "escalate"
    return action


def _llr_action_candidates(
    action: str,
    deviation: float,
    llr_deviation_score: float,
) -> dict[str, str]:
    """What each llr_action_mode WOULD produce, for the current action/scores.

    Pure function of (action, deviation, llr_deviation_score) — no I/O, no
    config — so shadow mode can log all three candidates regardless of which
    mode (if any) is actually applied.
    """
    idx = _ACTION_SEVERITY.index(action)

    gate_action = action
    if llr_deviation_score <= LLR_ACTION_GENUINE_THRESHOLD and idx > 0:
        gate_action = _ACTION_SEVERITY[idx - 1]

    trigger_action = action
    if llr_deviation_score >= LLR_ACTION_IMPOSTOR_THRESHOLD and idx == 0:
        trigger_action = _ACTION_SEVERITY[idx + 1]

    blended = 0.5 * deviation + 0.5 * llr_deviation_score
    blend_action = "no_action"
    for act, (lo, hi) in ACTION_THRESHOLDS.items():
        if lo <= blended < hi:
            blend_action = act
    if blended >= 1.0:
        blend_action = "escalate"

    return {
        "gate": gate_action,
        "trigger": trigger_action,
        "blend": blend_action,
        "rebind": _rebind_action(llr_deviation_score),
    }


def _apply_llr_action_mode(
    recommendation: RecommendedAction,
    deviation: float,
    llr_deviation_score: float,
    mode: str,
) -> RecommendedAction:
    """Let llr_deviation_score influence the recommended action, per `mode`.

    "gate" is the default (as of 2026-08) — may only downgrade an action one
    severity step on a confidently-genuine llr reading. "shadow" NEVER
    changes `recommendation` — it only logs what "gate"/"trigger"/"blend"
    would have decided, preserving the previous byte-identical attach-only
    contract for a caller that explicitly opts into it. See module comment
    above (ScoringConfig.llr_action_mode) for what motivated this.
    """
    candidates = _llr_action_candidates(recommendation.action, deviation, llr_deviation_score)

    if mode == "shadow":
        log.info(
            "llr_action_shadow live=%s gate_would=%s trigger_would=%s blend_would=%s "
            "rebind_would=%s llr=%.3f deviation=%.3f",
            recommendation.action,
            candidates["gate"],
            candidates["trigger"],
            candidates["blend"],
            candidates["rebind"],
            llr_deviation_score,
            deviation,
        )
        return recommendation

    if mode not in candidates:
        raise ValueError(f"unknown llr_action_mode: {mode!r}")

    new_action = candidates[mode]
    if new_action == recommendation.action:
        return recommendation

    _verbs = {"gate": "downgraded", "trigger": "raised", "blend": "re-derived", "rebind": "rebound"}
    _reasons = {
        "gate": (
            f"llr_deviation_score={llr_deviation_score:.3f} indicates this is more "
            "consistent with the claimed author than the impostor pool."
        ),
        "trigger": (
            f"llr_deviation_score={llr_deviation_score:.3f} indicates this is more "
            "consistent with the impostor pool than the claimed author."
        ),
        "blend": (
            f"action tier re-derived from a 50/50 blend of deviation_score and "
            f"llr_deviation_score={llr_deviation_score:.3f}."
        ),
        "rebind": (
            f"action tier set from llr_deviation_score={llr_deviation_score:.3f} (peer-relative)."
        ),
    }
    return RecommendedAction(
        action=new_action,
        confidence=recommendation.confidence,
        rationale=(
            f"{recommendation.rationale} [LLR {mode}: {_verbs[mode]} from "
            f"'{recommendation.action}' to '{new_action}' — {_reasons[mode]}]"
        ),
    )
