"""
quantum/state.py — Student quantum state: density matrix + trajectory.

The student's writing identity is a mixed state described by a density
matrix ρ ∈ ℝ^(D×D) built from weighted outer products of normalised
feature vectors drawn from authenticated baseline samples.

Mathematics
───────────
Given N baseline samples with normalised feature vectors v₁…vₙ ∈ ℝᴰ
and composite weights w₁…wₙ (auth_weight × recency_decay):

    ρ = Σᵢ wᵢ vᵢ vᵢᵀ / Σᵢ wᵢ          (density matrix, tr(ρ) = 1)

Purity  = tr(ρ²)  ∈ [1/D, 1.0]
  → 1.0  for a single proctored sample (pure state)
  → 1/D  for maximally mixed state (D independent samples)

The trajectory vector δψ is the slope of a linear fit through the
sequence of normalised state vectors, giving the direction in which
the student's writing identity is evolving.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass, field

import numpy as np

from ..constants import (
    ALL_FEATURE_CODES,
    FEATURE_DIM,
    RECENCY_DECAY,
    TRAJECTORY_MIN_SAMPLES,
)
from ..features.baseline_scope import NOT_COMPUTED_FOR_BASELINES_MASK


@dataclass
class BaselineSample:
    """One authenticated writing sample."""

    text: str
    vector: np.ndarray  # normalised feature vector, shape (D,)
    provenance: str  # "proctored" | "verified" | "unverified"
    auth_weight: float  # AUTH_WEIGHTS[provenance]
    assignment: str = ""
    submitted_at: str = ""  # ISO date string
    # Additive longitudinal metadata.  None preserves legacy rows; callers may
    # derive it from ``text`` when absent.
    word_count: int | None = None

    # ── Phase 4 context metadata (additive — None for legacy samples) ─────────
    # Lazily backfilled by ensure_sample_context_metadata() on first adaptive
    # scoring call against a student. None = "not yet computed"; empty
    # string / array indicates the value has been computed and is empty.
    genre: str | None = None  # rule-based genre label
    topic_centroid: np.ndarray | None = None  # TF-IDF centroid, shape (K,)
    context_manifest: dict | None = None  # captured at the time of ingestion

    # ── Tier 17 readiness (additive — None for every sample ingested before
    # this field existed, and for any non-proctored / keystroke-less sample).
    # Raw Bbook stylemetry JSON (keystrokes, pauses, revisions, deletionRate,
    # wordCount), stored as-is so scripts/tier17_report.py can measure
    # readiness. This does NOT enable Tier 17 scoring — the six features stay
    # in DISABLED_FEATURE_GROUPS regardless of whether this blob is present.
    keystroke_data: dict | None = None

    # ── ADR-010: macro-only composition timing (additive — None for every
    # sample ingested before this field existed, and for non-proctored /
    # summary-less samples). Session-level metrics only (session_seconds,
    # word_count, paste_attempts, focus_losses, revision_count, started_at,
    # ended_at, exam_config) — no per-key timing. Frozen shape: threat-model
    # spec §5.3. Replaces keystroke_data as what Bluebook's exam client
    # posts. Stored for audit only: no resolver or scorer reads it, and the
    # score request's own summary is ignored too (client-supplied; T-81).
    composition_summary: dict | None = None

    # ── Versioned measurements (additive — None for every sample stored
    # before this field existed). ``vector`` is always the default "v1"
    # measurement; this holds the same paper measured another way, keyed by
    # measurement id ("fs2", "matter", "fs2+matter"; features/feature_flags.py
    # MEASUREMENTS). Written by scripts/backfill_measurements.py or, when
    # UPLOAD_ALSO_MEASURE is set, at upload. Read only by original/measurement.py.
    extra_vectors: dict[str, np.ndarray] | None = None
    # The rules-version stamp (features/rules_stamp.py: the splitter's and
    # the paragraph rule's versions) each measurement in ``extra_vectors``
    # that uses either was made under, keyed the same way. None, or a key
    # missing, means unstamped (stored before stamps existed; taken as each
    # rule set's UNSTAMPED_RULES_VERSION). Read only by original/measurement.py.
    extra_vector_rules: dict[str, int | str] | None = None
    # The habits each FEATURE_SET=3 measurement in ``extra_vectors`` found
    # nothing to measure in (fewer opportunities than their floor,
    # features/opportunity.py), as sorted feature codes, keyed the same way.
    # Their stored value is only the bounds midpoint, so scoring leaves them
    # out of that habit's past-paper mean and spread (original/measurement.py).
    # An fs3 measurement without its entry is served as missing. None for
    # every other measurement and every sample stored before this existed.
    extra_unmeasured: dict[str, list[str]] | None = None

    # ── A teacher's own choice of parts (additive: None for every sample
    # with no choice made). ``{"exclude_ranges": [[start, end], ...],
    # "include_ranges": [...]}`` in this sample's ``text``; applied whenever
    # the paper is measured (features/part_overrides.py). Set only by
    # PUT /students/{id}/samples/{index}/parts.
    part_overrides: dict | None = None

    # Which counters measured ``vector`` (additive: None for every sample stored
    # before this existed, which reads as "unknown"). measurement_stamp.py.
    vector_rules: dict | None = None


@dataclass
class TrajectoryResult:
    direction: str  # "growth" | "lateral" | "regressive" | "insufficient_data"
    alignment: float  # cosine similarity of submission with trajectory, −1…1
    confidence: float  # R² of linear fit, 0…1
    vector: np.ndarray | None = None  # normalised trajectory direction, shape (D,)
    adjustment_factor: float = 1.0


# ── Phase 8: Baseline Drift Detection ────────────────────────────────────────


@dataclass
class DriftResult:
    """
    Outcome of comparing a new baseline sample against the existing baseline.

    Returned by ``StudentState.check_drift()`` when a sample is being
    considered for ingestion. The instructor / API uses ``recommendation``
    to decide whether to add the sample, hold it for review, or trigger a
    rebaseline workflow.

    Recommendation semantics
    ------------------------
    accept           — drift below threshold (or first sample); add sample
    flag_for_review  — first outlier; HOLD the sample, request review
    rebaseline       — consecutive outliers exceed the threshold; the
                       student's writing has genuinely shifted, the existing
                       baseline is no longer valid
    """

    drift_detected: bool
    drift_magnitude: float  # mean abs deviation across anchor tiers
    anchor_tier_deviations: dict[int, float]  # per-tier mean |delta|
    recommendation: str  # "accept" | "flag_for_review" | "rebaseline"
    consecutive_drift_count: int  # state's counter AFTER this check

    def to_dict(self) -> dict:
        # Tier-keyed dict needs str keys for JSON safety.
        return {
            "drift_detected": self.drift_detected,
            "drift_magnitude": self.drift_magnitude,
            "anchor_tier_deviations": {str(k): v for k, v in self.anchor_tier_deviations.items()},
            "recommendation": self.recommendation,
            "consecutive_drift_count": self.consecutive_drift_count,
        }


@dataclass
class StudentState:
    """
    Full quantum state of a student's writing identity.

    Maintains the density matrix, trajectory, and the ordered list
    of baseline samples. Unverified submissions are excluded from
    the density matrix update (auth_weight == 0).

    Also maintains the Tension Arc baseline: a running mean of the
    catastrophe index κ across all verified submissions.
    """

    student_id: str
    samples: list[BaselineSample] = field(default_factory=list)

    # Tension Arc baseline — updated when a submission is marked authentic
    baseline_kappa: float | None = field(default=None)
    kappa_log: list[float] = field(default_factory=list)

    # Cached computed values — invalidated on each update
    _rho: np.ndarray | None = field(default=None, repr=False)
    _purity: float | None = field(default=None, repr=False)
    _trajectory: TrajectoryResult | None = field(default=None, repr=False)
    _loo_distances: list[float] | None = field(default=None, repr=False)

    # Phase 8: drift detection — running count of consecutive baseline
    # ingestion attempts whose anchor-tier deviation exceeded the threshold.
    # Reset to 0 on the first accept. Persisted via store._serialize so the
    # workflow survives restarts (a single outlier today + a single outlier
    # next week should still trigger rebaseline). Underscore prefix matches
    # the convention used for cached values; check_drift mutates it.
    _consecutive_drift_count: int = field(default=0, repr=False)

    # FEATURE_SET=3 only (original/measurement.py ``_view``): shape
    # (len(samples), D), True where that past paper gave the habit nothing to
    # measure. The view has already put the measured papers' weighted mean in
    # those places, so the mean and the density matrix see no difference;
    # this lets the spread (``baseline_std``, ``active_feature_mask``) be
    # taken over the measured papers only. None everywhere else, which is
    # bit-for-bit the behaviour before it existed.
    _unmeasured_rows: np.ndarray | None = field(default=None, repr=False)

    # ── Mutation ─────────────────────────────────────────────────────────────

    def add_sample(self, sample: BaselineSample) -> None:
        """Append a baseline sample and invalidate the cached state."""
        self.samples.append(sample)
        self._rho = None
        self._purity = None
        self._trajectory = None
        self._loo_distances = None

    def remove_sample(self, index: int) -> BaselineSample:
        """Remove one baseline sample and invalidate the cached state.

        Invalidates the cached density matrix, purity, trajectory, and
        leave-one-out distances. On next access, they are recomputed from
        the remaining samples. Also resets the drift counter to 0 and clears
        the TF-IDF vectorizer, as both are tied to the baseline composition.

        DOES NOT rewind the tension-arc baseline (kappa_log, baseline_kappa):
        they are not index-aligned with samples and cannot be rolled back by
        removal alone. A caller that removes an authenticated sample must
        rebuild these from the remaining samples as needed (e.g., the
        baseline-approval router during professor-removal workflows)."""
        sample = self.samples.pop(index)
        self._rho = None
        self._purity = None
        self._trajectory = None
        self._loo_distances = None
        self._consecutive_drift_count = 0
        self.__dict__.pop("_tfidf_vectorizer", None)
        return sample

    # ── Density matrix ───────────────────────────────────────────────────────

    @property
    def density_matrix(self) -> np.ndarray:
        if self._rho is None:
            self._rho = self._build_density_matrix()
        return self._rho

    def _build_density_matrix(self) -> np.ndarray:
        """
        Build ρ from all samples with auth_weight > 0 (contributing samples).

        Each sample i gets composite weight:
            composite_i = auth_weight_i × recency_decay^(N-1-i)
        where i is the index in the contributing-samples list (oldest → 0).

        When ``RANK_REMEDIATION=shrinkage`` is set, the raw estimator ρ is
        blended toward the isotropic target I/D via Ledoit-Wolf shrinkage
        (see ``_ledoit_wolf_shrink``) before being returned. Default OFF —
        omitting the env var (or any other value) preserves the exact
        byte-for-byte ρ this method has always produced.
        """
        contributing = [s for s in self.samples if s.auth_weight > 0]
        N = len(contributing)

        if N == 0:
            # No authenticated samples — return uniform prior (identity/D)
            return np.eye(FEATURE_DIM, dtype=np.float64) / FEATURE_DIM

        weights = np.array(
            [s.auth_weight * (RECENCY_DECAY ** (N - 1 - i)) for i, s in enumerate(contributing)],
            dtype=np.float64,
        )

        rho = np.zeros((FEATURE_DIM, FEATURE_DIM), dtype=np.float64)
        for i, s in enumerate(contributing):
            v = _unit(s.vector)
            rho += weights[i] * np.outer(v, v)

        rho /= weights.sum()

        # ── Rank remediation (additive, default OFF) ──────────────────────────
        # The block above is UNCHANGED from the original implementation —
        # every byte of rho above this line is identical whether or not
        # RANK_REMEDIATION is set. Shrinkage only touches the return value.
        if os.environ.get("RANK_REMEDIATION", "none") == "shrinkage":
            vectors = np.stack([_unit(s.vector) for s in contributing])  # (N, D)
            norm_weights = weights / weights.sum()  # Σw_i = 1
            rho = _ledoit_wolf_shrink(rho, vectors, norm_weights)

        return rho

    # ── Purity ───────────────────────────────────────────────────────────────

    @property
    def purity(self) -> float:
        """tr(ρ²) — measures how concentrated the identity state is."""
        if self._purity is None:
            rho = self.density_matrix
            self._purity = float(np.trace(rho @ rho))
        return self._purity

    @property
    def von_neumann_entropy(self) -> float:
        """
        Von Neumann entropy S = −Tr(ρ log ρ), normalised to [0, 1] by log(D).

        Complements ``purity`` (tr(ρ²)) with an information-theoretic measure:
        - S ≈ 0 → pure state (single proctored sample or highly consistent
                  baseline) — high baseline confidence
        - S ≈ 1 → maximally mixed (D orthogonal, equally-weighted samples)
                  — low baseline confidence

        Computed via eigvalsh (symmetric fast path, O(D²), ~1 ms at the current D).
        Eigenvalues are clipped to [ε, 1] and renormalised before log to
        avoid numerical -inf for near-zero eigenvalues.
        """
        rho = self.density_matrix
        eigenvalues = np.linalg.eigvalsh(rho)
        eigenvalues = np.clip(eigenvalues, 1e-12, 1.0)
        eigenvalues = eigenvalues / eigenvalues.sum()  # renormalise
        S = -float(np.sum(eigenvalues * np.log(eigenvalues)))
        return float(np.clip(S / math.log(FEATURE_DIM), 0.0, 1.0))

    @property
    def baseline_std(self) -> np.ndarray:
        """
        Per-feature standard deviation across baseline samples (shape D,).

        Floor scales with baseline size: floor = 0.15 / sqrt(N).
        Rationale: with N=3 docs, almost every feature has σ≈0 (floored),
        which drove z-scores of 100–240 and tanh saturation at 1.0 on every
        submission. Scaling the floor with N means:
            N=3  → floor ≈ 0.087  (permissive — we don't know the variance yet)
            N=8  → floor ≈ 0.053
            N=15 → floor ≈ 0.039
            N=30 → floor ≈ 0.027  (tight — genuine identity signal)
        This lets the system get progressively stricter as the baseline matures,
        which matches the intuition that a 3-doc baseline should not fire
        z=200 on any deviation.

        Hard minimum: 0.005 (prevents division-by-zero regardless of N).
        """
        contributing = [s for s in self.samples if s.auth_weight > 0]
        N = len(contributing)
        if N < 2:
            return np.full(FEATURE_DIM, 0.15)  # flat uncertainty prior
        V = np.stack([s.vector for s in contributing])
        adaptive_floor = max(0.005, 0.15 / math.sqrt(N))
        std = np.maximum(V.std(axis=0), adaptive_floor)
        if self._unmeasured_rows is None:
            return std
        # FEATURE_SET=3: a habit some past papers did not measure takes its
        # spread, and its floor, from the papers that did; with fewer than two
        # it gets the flat prior, as a whole baseline of one paper does.
        spread, n = self._measured_spread(V)
        partial = n < N
        floor = np.maximum(0.005, 0.15 / np.sqrt(np.maximum(n, 1)))
        measured_std = np.where(n < 2, 0.15, np.maximum(spread, floor))
        return np.where(partial, measured_std, std)

    def _measured_spread(self, V: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """(standard deviation over the measured contributing papers, how many
        there are), per feature, for ``V`` = the contributing papers' vectors.
        Only called when ``_unmeasured_rows`` is set."""
        rows = self._unmeasured_rows[[i for i, s in enumerate(self.samples) if s.auth_weight > 0]]
        measured = ~rows
        n = measured.sum(axis=0)
        safe = np.maximum(n, 1)
        mean = np.where(measured, V, 0.0).sum(axis=0) / safe
        var = np.where(measured, (V - mean) ** 2, 0.0).sum(axis=0) / safe
        return np.sqrt(var), n

    @property
    def active_feature_mask(self) -> np.ndarray:
        """
        Boolean mask (shape D,) — True for features with genuine variance
        in the baseline, False for features that are uninformative.

        Excluded dimensions:
          1. Stuck-neutral (≈0.5): features that cannot be computed return 0.5
             as a placeholder (Tier 17 behavioral, Tier 10 without torch, etc.)
          2. Zero-baseline: features where every baseline doc returns 0.0.
             These produce unbounded z-scores (z=200) if ANY test doc produces
             a non-zero value — chiasmus_rate, structural_centrist_penalty, etc.
             A feature never observed in baseline is not an identity marker;
             its presence in a test doc tells us nothing about authorship.

          3. Not computed for past papers: the comparison measurements
             (features/baseline_scope.py). A past paper's vector never has a
             value for them, by how it is made, so they are never compared,
             whatever the stored numbers are and however many samples exist.

        Note: we exclude zero-frequency features (all-zero baseline) but NOT
        features with low positive values — those may be genuine identity markers
        (e.g. comma_splice_rate=0.01 ± 0.005 is informative, chiasmus=0.00 is not).
        """
        compared = ~NOT_COMPUTED_FOR_BASELINES_MASK
        contributing = [s for s in self.samples if s.auth_weight > 0]
        if len(contributing) < 2:
            return compared.copy()
        V = np.stack([s.vector for s in contributing])  # (N, D)

        # Condition 1: stuck at neutral placeholder
        stuck_at_neutral = np.all(np.abs(V - 0.5) < 0.002, axis=0)

        # Condition 2: zero-frequency (all baseline values are exactly 0.0)
        # Use a small epsilon to catch near-zero values from rounding
        zero_frequency = np.all(V < 0.005, axis=0)

        # Condition 3: constant-at-any-value — features that return the same
        # value across every baseline sample contribute zero discriminative signal
        # and generate unbounded z-scores (sigma=0 → floor) against any test
        # document that differs even slightly.  Threshold: std < 0.008, which
        # is well below the adaptive sigma floor (min ~0.005 for large N) but
        # above float rounding noise.  Examples caught: that_which_ratio=1.0 for
        # all samples, source_integration_style=0.0, arc_resolution_score=0.51.
        spread = V.std(axis=0)
        if self._unmeasured_rows is not None:
            # FEATURE_SET=3: over the papers that measured the habit (one or
            # none of them reads 0, so the habit is left out).
            measured_spread, n = self._measured_spread(V)
            spread = np.where(n < len(contributing), measured_spread, spread)
        constant_value = spread < 0.008

        return ~(stuck_at_neutral | zero_frequency | constant_value) & compared

    @property
    def effective_sample_count(self) -> float:
        """
        Kish effective sample size: (Σwᵢ)² / Σwᵢ².
        Accounts for authentication-weight and recency-decay skew.
        """
        contributing = [s for s in self.samples if s.auth_weight > 0]
        N = len(contributing)
        if N == 0:
            return 0.0
        weights = np.array(
            [s.auth_weight * (RECENCY_DECAY ** (N - 1 - i)) for i, s in enumerate(contributing)]
        )
        return float(weights.sum() ** 2 / (weights**2).sum())

    @property
    def baseline_mean(self) -> np.ndarray:
        """Weighted mean feature vector of the baseline (shape D,)."""
        contributing = [s for s in self.samples if s.auth_weight > 0]
        if not contributing:
            return np.full(FEATURE_DIM, 0.5)
        N = len(contributing)
        weights = np.array(
            [s.auth_weight * (RECENCY_DECAY ** (N - 1 - i)) for i, s in enumerate(contributing)]
        )
        vectors = np.stack([s.vector for s in contributing])  # (N, D)
        return (weights[:, None] * vectors).sum(axis=0) / weights.sum()

    # ── Phase 8: drift detection ─────────────────────────────────────────────

    def check_drift(
        self,
        new_sample: BaselineSample,
        threshold: float = 0.30,
        consecutive_required: int = 2,
    ) -> DriftResult:
        """
        Compare ``new_sample`` against the existing baseline on anchor tiers
        and decide whether to accept, flag, or rebaseline.

        Parameters
        ----------
        new_sample : BaselineSample
            The candidate sample being considered for ingestion.
        threshold : float
            Drift magnitude above which a sample is treated as an outlier.
            Calibrated at ``0.30`` against real single-author corpora
            (``validation/drift_calibration_2026-08/``, 2026-08-13): the old
            ``0.25`` default held 3.4 % of genuine same-author uploads
            (6.4 % on seminary-register prose; one real-sermon author lost
            28 % of uploads) while catching only 6.7 % of same-register
            impostor uploads — and 0.9 % of AI-generated ones. ``0.30``
            cuts the genuine false-hold rate ~6x (0.5 % pooled / 0.9 %
            seminary) and keeps the gate as what the measurement shows it
            can honestly be: an extreme-outlier hygiene rail, not an
            impostor detector (the scoring path owns that job).
        consecutive_required : int
            How many consecutive outliers it takes to flip the
            recommendation from ``flag_for_review`` to ``rebaseline``.
            Default 2: one outlier could be a fluke, two in a row is a
            shift.

        Returns
        -------
        DriftResult
            Always populated; ``recommendation`` is the actionable field.

        Anchor tier selection
        ---------------------
        T4 (char/punctuation) and T6 (idiosyncratic) are ALWAYS treated as
        anchor tiers — they're cross-genre stable identity signals. T8
        (tension-arc) and T13 (prosodic-depth) are added when the new
        sample's ``context_manifest`` was tagged as an academic/exegesis/
        sermon genre at ingestion time, matching the manifest derivation
        rules from Phase 3. Falling back to {4, 6} alone is fine for legacy
        samples that never went through the manifest pipeline.

        Bootstrap behaviour
        -------------------
        The first authenticated sample (no prior baseline to compare to)
        cannot be checked — there's no baseline_mean yet. We return
        ``accept`` with magnitude 0 and ``drift_detected=False``. The
        counter is NOT incremented on accept; it's reset.

        Side effects
        ------------
        Mutates ``self._consecutive_drift_count``:
            - increments by 1 on outlier
            - resets to 0 on accept
        Does NOT add the sample to ``self.samples`` — that's the caller's
        responsibility, gated on ``recommendation``.
        """
        from ..constants import (
            TIER4_CODES,
            TIER6_CODES,
            TIER8_CODES,
            TIER13_CODES,
        )

        # ── Bootstrap: nothing to compare against → accept ───────────────────
        contributing = [s for s in self.samples if s.auth_weight > 0]
        if not contributing:
            self._consecutive_drift_count = 0
            return DriftResult(
                drift_detected=False,
                drift_magnitude=0.0,
                anchor_tier_deviations={},
                recommendation="accept",
                consecutive_drift_count=0,
            )

        # ── Anchor tier selection ────────────────────────────────────────────
        anchor_tiers: list[int] = [4, 6]
        manifest = getattr(new_sample, "context_manifest", None) or {}
        # Manifest may be stored as the dataclass dict; check the genre that
        # was assigned at ingestion time (matches Phase 3's derivation rules).
        new_genre = (
            (manifest.get("genre") or {}).get("primary") if isinstance(manifest, dict) else None
        )
        if new_genre in {"academic_exegesis", "scholarly_essay", "sermon"}:
            anchor_tiers.extend([8, 13])

        # Collect (tier, list-of-feature-indices) for each anchor tier.
        # Build the index list once from ALL_FEATURE_CODES so vector access
        # is positional and matches everywhere else in the codebase.
        tier_codes: dict[int, list[str]] = {
            4: list(TIER4_CODES),
            6: list(TIER6_CODES),
            8: list(TIER8_CODES),
            13: list(TIER13_CODES),
        }
        code_to_index = {c: i for i, c in enumerate(ALL_FEATURE_CODES)}

        # ── Compute per-tier mean |delta| against baseline mean ──────────────
        mu = self.baseline_mean  # already weighted (shape D,)
        per_tier: dict[int, float] = {}
        for tier in anchor_tiers:
            indices = [code_to_index[c] for c in tier_codes[tier] if c in code_to_index]
            if not indices:
                continue
            delta = np.abs(new_sample.vector[indices] - mu[indices])
            per_tier[tier] = round(float(delta.mean()), 4)

        if not per_tier:
            # No anchor tier had any codes (shouldn't happen with the
            # default {4, 6} but defensive). Treat as accept.
            self._consecutive_drift_count = 0
            return DriftResult(
                drift_detected=False,
                drift_magnitude=0.0,
                anchor_tier_deviations={},
                recommendation="accept",
                consecutive_drift_count=0,
            )

        magnitude = float(np.mean(list(per_tier.values())))

        # ── Decision: accept / flag_for_review / rebaseline ──────────────────
        if magnitude <= threshold:
            # Sample looks like the existing baseline — accept and reset.
            self._consecutive_drift_count = 0
            return DriftResult(
                drift_detected=False,
                drift_magnitude=round(magnitude, 4),
                anchor_tier_deviations=per_tier,
                recommendation="accept",
                consecutive_drift_count=0,
            )

        # Outlier: bump the counter and decide review vs rebaseline.
        self._consecutive_drift_count += 1
        if self._consecutive_drift_count >= consecutive_required:
            recommendation = "rebaseline"
        else:
            recommendation = "flag_for_review"

        return DriftResult(
            drift_detected=True,
            drift_magnitude=round(magnitude, 4),
            anchor_tier_deviations=per_tier,
            recommendation=recommendation,
            consecutive_drift_count=self._consecutive_drift_count,
        )

    # ── Trajectory ───────────────────────────────────────────────────────────

    @property
    def trajectory(self) -> TrajectoryResult:
        if self._trajectory is None:
            self._trajectory = self._compute_trajectory()
        return self._trajectory

    def _compute_trajectory(self) -> TrajectoryResult:
        contributing = [s for s in self.samples if s.auth_weight > 0]
        if len(contributing) < TRAJECTORY_MIN_SAMPLES:
            return TrajectoryResult(
                direction="insufficient_data",
                alignment=0.0,
                confidence=0.0,
                vector=None,
                adjustment_factor=1.0,
            )

        # Stack vectors chronologically (oldest first)
        V = np.stack([_unit(s.vector) for s in contributing])  # (N, D)
        N = len(contributing)
        t = np.arange(N, dtype=np.float64)

        # Per-dimension linear fit: slope = δψ[d]
        t_mean = t.mean()
        t_var = ((t - t_mean) ** 2).sum()
        # t = arange(N) for N >= TRAJECTORY_MIN_SAMPLES (guarded above), so
        # t_var = N*(N**2-1)/12 (sum-of-squared-deviations of consecutive
        # integers). At the smallest reachable N == TRAJECTORY_MIN_SAMPLES
        # == 3: t=[0,1,2], mean=1, t_var = (0-1)^2+(1-1)^2+(2-1)^2 = 2.0,
        # and it only grows with N. 2.0 is nowhere near the 1e-12 floor, so
        # this guard cannot fire through the public API — dead by construction,
        # not merely untested. Kept as defensive float-paranoia (matches the
        # `gamma > 0` guard in _ledoit_wolf_shrink below).
        if t_var < 1e-12:  # pragma: no cover
            delta = np.zeros(FEATURE_DIM)
            r2 = 0.0
        else:
            slopes = ((t - t_mean)[:, None] * V).sum(axis=0) / t_var  # (D,)
            delta = slopes

            # R² averaged across dimensions (confidence in the trajectory)
            ss_tot = np.var(V, axis=0).mean()
            predicted = t[:, None] * slopes[None, :] + (V.mean(axis=0) - t_mean * slopes)[None, :]
            ss_res = ((V - predicted) ** 2).mean()
            r2 = max(0.0, 1.0 - ss_res / (ss_tot + 1e-9))

        return TrajectoryResult(
            direction="computed",
            alignment=0.0,  # filled in by scoring.py when a submission arrives
            confidence=float(np.clip(r2, 0.0, 1.0)),
            vector=_unit(delta) if np.linalg.norm(delta) > 1e-12 else None,
            adjustment_factor=1.0,
        )

    # ── Leave-one-out distances ──────────────────────────────────────────────

    @property
    def loo_distances(self) -> list[float]:
        """Leave-one-out rms_z distances, one per contributing baseline sample."""
        if self._loo_distances is None:
            self._loo_distances = self._compute_loo_distances()
        return self._loo_distances

    def _compute_loo_distances(self) -> list[float]:
        contributing = [s for s in self.samples if s.auth_weight > 0]
        N = len(contributing)
        if N < 2:
            return []

        vectors = np.stack([s.vector for s in contributing])  # (N, D)
        distances: list[float] = []
        for i in range(N):
            held_out = vectors[i]
            rest = np.delete(vectors, i, axis=0)  # (N-1, D)
            rest_n = rest.shape[0]

            weights = np.array(
                [
                    contributing[j].auth_weight * (RECENCY_DECAY ** (rest_n - 1 - k))
                    for k, j in enumerate(idx for idx in range(N) if idx != i)
                ]
            )
            mean = (weights[:, None] * rest).sum(axis=0) / weights.sum()

            if rest_n < 2:
                std = np.full(FEATURE_DIM, 0.15)
            else:
                adaptive_floor = max(0.005, 0.15 / math.sqrt(rest_n))
                std = np.maximum(rest.std(axis=0), adaptive_floor)

            z = (held_out - mean) / std
            z_capped = np.clip(z, -4.0, 4.0)
            rms_z = float(np.sqrt(np.mean(z_capped**2)))
            distances.append(rms_z)
        return distances

    # ── State summary ─────────────────────────────────────────────────────────

    @property
    def sample_count(self) -> int:
        return len(self.samples)

    @property
    def authenticated_count(self) -> int:
        return sum(1 for s in self.samples if s.auth_weight > 0)


# ── Utilities ─────────────────────────────────────────────────────────────────


def _unit(v: np.ndarray) -> np.ndarray:
    """Return L2-unit normalised vector; return v unchanged if near-zero."""
    norm = np.linalg.norm(v)
    return v / norm if norm > 1e-12 else v


def _ledoit_wolf_shrink(
    rho: np.ndarray,
    vectors: np.ndarray,
    norm_weights: np.ndarray,
) -> np.ndarray:
    """
    Blend ``rho`` toward the isotropic target I/D via weighted Ledoit-Wolf
    (2004) shrinkage — the standard fix for rank-deficient covariance
    estimators when the sample count N is small relative to the dimension D.

    At N=3 baseline samples in a D=FEATURE_DIM feature space, ``rho`` has rank ≤3:
    all but 3 of the D eigen-directions carry exactly zero probability mass, so the
    Born-rule projection ⟨ξ|ρ|ξ⟩ is blind to any submission feature that
    varies outside the 3-dim subspace the baseline happened to span. The
    shrunk estimator

        ρ' = (1 − α)·ρ + α·(tr(ρ)/D)·I

    assigns every dimension nonzero (if small) mass, trading a controlled
    amount of bias for a large reduction in estimator variance — the
    textbook bias-variance argument that makes shrinkage the standard
    remedy for N≪D covariance estimation (portfolio theory, forensic
    speaker verification, and here).

    ``tr(ρ)/D`` is exactly 1/D for any weighted sum of outer products of
    unit vectors (each ``outer(v,v)`` has trace 1, and the weights sum to
    1), so the target is the maximally-mixed state I/D — "no information":
    every feature equally likely, matching the N=0 fallback already used
    elsewhere in this module.

    The shrinkage intensity α is estimated from the data, not a tunable
    constant — the weighted generalisation of Ledoit-Wolf's closed-form
    formula (their eq. 5, adapted from uniform 1/N weights to our
    recency/auth-weighted w_i, Σw_i=1):

        target   F  = (tr(ρ)/D) · I
        distance γ̂ = ‖ρ − F‖²_F          (how far the raw estimator sits
                                            from the target — large when
                                            the sample is concentrated in
                                            a small subspace, i.e. N≪D)
        variance π̂ = Σᵢ wᵢ² · ‖vᵢvᵢᵀ − ρ‖²_F
                                           (how much each individual sample
                                            disagrees with the pooled
                                            estimator — the weighted analogue
                                            of Ledoit-Wolf's (1/N²)Σ‖XₖXₖᵀ−S‖²_F;
                                            reduces to their exact formula
                                            when wᵢ = 1/N for all i)
        α*        = min(1, π̂ / γ̂)         (large when the individual samples
                                            are noisy relative to how far
                                            they already are from uniform —
                                            shrink hard when the estimator
                                            is unreliable, shrink little
                                            once N is large enough that ρ
                                            is a trustworthy estimate)

    Args:
        rho: the raw (un-shrunk) density matrix, shape (D, D), tr(rho)=1.
        vectors: unit-normalised baseline feature vectors, shape (N, D).
        norm_weights: composite weights, Σ = 1, shape (N,).

    Returns:
        The shrunk density matrix, same shape as ``rho``, still tr=1
        (a convex combination of two tr=1 matrices has tr=1).
    """
    D = rho.shape[0]
    target_scale = float(np.trace(rho)) / D  # == 1/D exactly, computed
    # generally in case a
    # caller ever passes an
    # un-normalised rho.
    target = target_scale * np.eye(D, dtype=np.float64)

    gamma = float(np.sum((rho - target) ** 2))  # ‖ρ − F‖²_F
    if gamma < 1e-18:
        return rho  # ρ already equals the target — nothing to shrink toward

    pi_hat = 0.0
    for i in range(vectors.shape[0]):
        outer_i = np.outer(vectors[i], vectors[i])
        pi_hat += (norm_weights[i] ** 2) * float(np.sum((outer_i - rho) ** 2))

    alpha = min(1.0, pi_hat / gamma) if gamma > 0 else 1.0  # pragma: no branch
    # (gamma > 0 is guaranteed by the early return above; the else arm is
    # float-paranoia kept for safety, unreachable by construction)
    alpha = max(0.0, alpha)  # guard against float noise pushing <0

    return (1.0 - alpha) * rho + alpha * target
