"""Versioned measurements: which way a paper was measured, and comparing like
with like.

The problem
-----------
``FEATURE_SET=2`` and ``MATTER_SPLITTER_ENABLED=1`` (features/feature_flags.py)
change what is measured. A past paper's ``vector`` was measured once, when it
was added, the default way ("v1"). Scoring a new paper measured another way
against those vectors would compare two different rulers.

What this module does
---------------------
* Past papers keep ``vector`` (always "v1") and may also carry
  ``extra_vectors[measurement]`` (written by ``scripts/backfill_measurements.py``
  or, if ``UPLOAD_ALSO_MEASURE`` names a measurement, at upload).
* ``plan_for(state)``: the environment asks for a measurement
  (``feature_flags.requested_measurement()``). It is *used* only when every
  past paper of that student has it; otherwise the score falls back to "v1"
  for the paper and the past papers alike. Never a mix.
* Scoring runs inside ``feature_flags.measuring(plan.used)``, so the new paper,
  the evidence pages' re-reading of the past papers, and any peer texts are
  all measured the same way as the stored vectors being compared.
* A measurement made with the splitter, the paragraph rule, the quote rule or
  the FEATURE_SET=3 text handling (every id but "v1" and "fs2") is stored with
  the version of each rule set it uses (``features/rules_stamp.py``:
  ``matter.RULES_VERSION``, ``paragraphs.RULES_VERSION``,
  ``quotes.RULES_VERSION``, ``text_rules.RULES_VERSION``;
  ``BaselineSample.extra_vector_rules``); one
  made under other rules is served as missing (``stored_vector``) until the
  backfill measures it again.
* ``plan.stamp()`` is attached to the score response (``measurement``) and to
  the staff evidence (``evidence["measurement"]``) whenever anything other
  than the default was asked for. No stamp means "v1": with both switches off
  the response is byte-identical to before.

Seam for other engines (for example a future ``original/consistency`` engine)
------------------------------------------------------------------------------
Read the version from a stored or returned score with ``measurement_of(obj)``
(dict or response model; ``"v1"`` when unstamped), and read a past paper's
vector for a measurement with ``vector_for(sample, measurement)`` (``None``
when that paper was not measured that way). Compare two results only when
``measurement_of`` agrees. See docs/adr/ADR-014-measurement-versions.md.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from typing import Any

import numpy as np

from .features import feature_flags as ff
from .features import rules_stamp as _rules

log = logging.getLogger(__name__)

DEFAULT = "v1"


@dataclass(frozen=True)
class MeasurementPlan:
    requested: str
    used: str
    state: Any  # StudentState to score against (a swapped view when used != v1)
    papers: int
    papers_measured: int

    def stamp(self) -> dict[str, Any] | None:
        """The version stamp for responses; None when only the default was asked for."""
        if self.requested == DEFAULT:
            return None
        stamp: dict[str, Any] = {
            "requested": self.requested,
            "used": self.used,
            "past_papers": self.papers,
            "past_papers_measured": self.papers_measured,
        }
        if self.used != self.requested:
            stamp["fallback"] = (
                f"{self.papers - self.papers_measured} of {self.papers} past papers are not "
                f"yet measured as {self.requested}, so this was measured the default way"
            )
        return stamp


def rules_stamps(extra: dict[str, Any] | None) -> dict[str, int | str] | None:
    """The rules-version stamps to store with freshly made ``extra_vectors``:
    today's ``rules_stamp.stamp`` for each measurement that uses the splitter
    or the paragraph rule, None when there is none (so a paper without one
    stores exactly as before)."""
    stamps = {k: _rules.stamp(k) for k in (extra or {}) if _rules.uses_rules(k)}
    return stamps or None


def stored_vector(sample: Any, measurement: str) -> np.ndarray | None:
    """The rules' own stored ``measurement`` of a past paper
    (``extra_vectors``), or None when it has none or, for a measurement made
    with the splitter or the paragraph rule, when it was made under other
    rules than today's (``rules_stamp.current``): a stale measurement is
    treated exactly as a missing one, and ``scripts/backfill_measurements.py``
    measures it again."""
    vector = (getattr(sample, "extra_vectors", None) or {}).get(measurement)
    if vector is None or not _rules.uses_rules(measurement):
        return vector
    if ff.is_text_v3(measurement) and measurement not in (
        getattr(sample, "extra_unmeasured", None) or {}
    ):
        return None  # an fs3 measurement must say which habits it could not measure
    stamps = getattr(sample, "extra_vector_rules", None) or {}
    return vector if _rules.current(measurement, stamps.get(measurement)) else None


def unmeasured_for(sample: Any, measurement: str) -> frozenset[str]:
    """The habits the ``measurement`` a score reads for this past paper
    (``vector_for``) found nothing to measure in. Empty for every measurement
    but the FEATURE_SET=3 ones, which store it (``extra_unmeasured``, and
    ``choice_unmeasured`` for a teacher's choice of parts)."""
    if not ff.is_text_v3(measurement) or stored_vector(sample, measurement) is None:
        return frozenset()
    if getattr(sample, "part_overrides", None):
        from .features import part_overrides

        chosen = part_overrides.served_unmeasured(sample, measurement)
        if chosen is not None:
            return chosen
    return frozenset((getattr(sample, "extra_unmeasured", None) or {}).get(measurement, ()))


def unmeasured_of(text: str, measurement: str) -> list[str] | None:
    """The habits ``text`` gives nothing to measure under ``measurement``
    (features/opportunity.py ``below_floor``, the rule the extractor uses to
    put their bounds midpoint in the vector), as sorted codes; None for a
    measurement that is not a FEATURE_SET=3 one. One more read of the text
    (the opportunity counts), made where a measurement is stored, never at
    scoring time."""
    if not ff.is_text_v3(measurement):
        return None
    from .features.opportunity import below_floor, opportunity_counts

    with ff.measuring(measurement):
        return sorted(below_floor(opportunity_counts(text)))


def unmeasured_at_upload(text: str, extra: dict[str, Any] | None) -> dict[str, list[str]] | None:
    """``extra_unmeasured`` to store with a new past paper's ``extra_vectors``
    (``extra_vectors_at_upload``): one entry per FEATURE_SET=3 measurement in
    it, None when there is none (so every other paper stores exactly as
    before). A failure is logged and gives None, which serves that fs3
    measurement as missing until the backfill measures it again."""
    keys = [k for k in (extra or {}) if ff.is_text_v3(k)]
    if not keys:
        return None
    try:
        return {k: unmeasured_of(text, k) for k in keys}
    except Exception:
        log.exception("measurement: unmeasured habits at upload failed; skipped")
        return None


def vector_for(sample: Any, measurement: str) -> np.ndarray | None:
    """A past paper's vector for ``measurement``, or None if it has none.

    A past paper with a teacher's stored choice of parts
    (``features/part_overrides.py``) gives its splitter measurement made with
    that choice only while both switches are on; otherwise, and always for a
    paper the rules' own measurement is missing from (or stale,
    ``stored_vector``), exactly what it gave before the choice
    (``extra_vectors``)."""
    if measurement == DEFAULT:
        return sample.vector
    vector = stored_vector(sample, measurement)
    if vector is not None and getattr(sample, "part_overrides", None):
        from .features import part_overrides

        return part_overrides.served_vector(sample, measurement, vector)
    return vector


def _view(state: Any, measurement: str) -> Any:
    """A copy of ``state`` whose samples carry the ``measurement`` vectors.
    Marked so the store refuses to persist it (store._refuse_measurement_view)."""
    from .quantum.state import StudentState

    samples = [replace(s, vector=vector_for(s, measurement)) for s in state.samples]
    rows = None
    if ff.is_text_v3(measurement):
        samples, rows = _without_unmeasured(
            samples, [unmeasured_for(s, measurement) for s in state.samples]
        )
    view = StudentState(
        student_id=state.student_id,
        samples=samples,
        baseline_kappa=state.baseline_kappa,
        kappa_log=list(state.kappa_log),
    )
    view._consecutive_drift_count = state._consecutive_drift_count
    view._unmeasured_rows = rows
    view._measurement_view = measurement
    # What CLASS_READING reads, whatever the score uses (its lines were set on it).
    view._standard_vectors = [s.vector for s in state.samples]
    return view


def standard_view(state: Any) -> Any:
    """``state`` as the v1 measurement gives it. The report-only class readings
    (``rule_d``, ``class_reading``) read v1 counts whatever a score uses: their
    lines were set on them, and their stored rows hold one set of counts."""
    vectors = getattr(state, "_standard_vectors", None)
    if vectors is None:
        return state
    from .quantum.state import StudentState

    view = StudentState(
        student_id=state.student_id,
        samples=[replace(s, vector=v) for s, v in zip(state.samples, vectors, strict=True)],
        baseline_kappa=state.baseline_kappa,
        kappa_log=list(state.kappa_log),
    )
    view._measurement_view = DEFAULT  # a rebuilt copy, so never saved
    return view


def _without_unmeasured(
    samples: list[Any], unmeasured: list[frozenset[str]]
) -> tuple[list[Any], np.ndarray | None]:
    """FEATURE_SET=3: leave each past paper's unmeasured habits out of that
    habit's mean and spread. In each such place the paper's stored value (the
    bounds midpoint, not a measurement) is replaced by the weighted mean of
    the contributing papers that did measure it, with the weights
    ``StudentState.baseline_mean`` uses, so the baseline mean is exactly the
    measured papers' mean; the returned rows (True = unmeasured) let
    ``StudentState`` take the spread over the measured papers only. A habit
    no contributing paper measured keeps the midpoint everywhere, which the
    active-feature mask leaves out (stuck at 0.5). (samples, None) when no
    paper has an unmeasured habit: bit-for-bit what it was."""
    from .constants import ALL_FEATURE_CODES, FEATURE_DIM, RECENCY_DECAY

    if not any(unmeasured):
        return samples, None
    index = {code: i for i, code in enumerate(ALL_FEATURE_CODES)}
    rows = np.zeros((len(samples), FEATURE_DIM), dtype=bool)
    for r, codes in enumerate(unmeasured):
        for code in codes:
            if code in index:
                rows[r, index[code]] = True
    contributing = [i for i, s in enumerate(samples) if s.auth_weight > 0]
    n = len(contributing)
    weights = np.array(
        [
            samples[i].auth_weight * (RECENCY_DECAY ** (n - 1 - k))
            for k, i in enumerate(contributing)
        ]
    )
    out = list(samples)
    if n:
        V = np.stack([np.asarray(samples[i].vector, dtype=np.float64) for i in contributing])
        measured = ~rows[contributing]
        w = weights[:, None] * measured
        total = w.sum(axis=0)
        mean = np.where(total > 0, (w * V).sum(axis=0) / np.where(total > 0, total, 1.0), 0.5)
        fill = rows.any(axis=0) & (total > 0)
        for r, s in enumerate(samples):
            here = rows[r] & fill
            if here.any():
                vector = np.array(s.vector, dtype=np.float64)
                vector[here] = mean[here]
                out[r] = replace(s, vector=vector)
    return out, rows


def plan_for(state: Any) -> MeasurementPlan:
    requested = ff.requested_measurement()
    papers = len(state.samples)
    if requested == DEFAULT:
        return MeasurementPlan(DEFAULT, DEFAULT, state, papers, papers)
    measured = sum(1 for s in state.samples if vector_for(s, requested) is not None)
    if papers and measured == papers:
        return MeasurementPlan(requested, requested, _view(state, requested), papers, measured)
    log.info(
        "measurement: %s requested but %d of %d past papers have it; using %s",
        requested,
        measured,
        papers,
        DEFAULT,
    )
    return MeasurementPlan(requested, DEFAULT, state, papers, measured)


def states_measured_as(states: Iterable[Any], measurement: str) -> list[Any]:
    """Peer states for the pool-based signals, measured as ``measurement``:
    as they are for "v1"; otherwise only students whose every past paper has
    it, swapped to it (a peer that cannot be compared like with like is left
    out rather than mixed in)."""
    if measurement == DEFAULT:
        return list(states)
    return [
        _view(st, measurement)
        for st in states
        if st.samples and all(vector_for(s, measurement) is not None for s in st.samples)
    ]


def extra_vectors_at_upload(
    text: str, keystroke_data: dict | None = None, extract: Callable | None = None
) -> dict[str, np.ndarray] | None:
    """The other measurement stored with a new past paper, or None (default).

    A new paper's ``vector`` is measured inside ``measuring("v1")`` by the
    upload route, whatever FEATURE_SET or the splitter say, so stored vectors
    never mix versions. This adds one more extraction only when
    UPLOAD_ALSO_MEASURE names a measurement, run after the first (one at a
    time, so the peak memory of a 512 MB instance stays where it was). A failed
    extra extraction is logged and skipped; the paper is still added and the
    backfill can fill it later. ``extract`` is the route's own
    ``feature_vector`` (so tests that replace it are honoured).
    """
    also = ff.upload_also_measure()
    if also is None:
        return None
    if extract is None:
        from .features.pipeline import feature_vector as extract
    try:
        with ff.measuring(also):
            if keystroke_data is None:
                vector = extract(text)
            else:
                vector = extract(text, keystroke_data=keystroke_data)
    except Exception:
        log.exception("measurement: %s extraction at upload failed; skipped", also)
        return None
    return {also: np.asarray(vector, dtype=np.float64)}


def measurement_of(obj: Any) -> str:
    """The measurement a stored or returned score used ("v1" when unstamped)."""
    stamp = obj.get("measurement") if isinstance(obj, dict) else getattr(obj, "measurement", None)
    if stamp is None:
        return DEFAULT
    used = stamp.get("used") if isinstance(stamp, dict) else getattr(stamp, "used", None)
    return used if used in ff.MEASUREMENTS else DEFAULT
