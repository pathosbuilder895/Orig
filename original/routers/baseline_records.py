"""Taking a past paper out of a student's baseline, the same way everywhere (R5).

Three routes remove papers: the Remove button on Voice baseline, undoing an
exam approval and undoing a shared paper's approval. Replacing a near copy is a
fourth. Each picks its own samples; everything that hangs on a removed paper is
cleaned up here, so no route can forget a part:

* the audit row carries the removed texts' hashes, which
  ``approved_papers.py`` replays, so a later upload of the same text by the
  student never counts as approved by a teacher;
* a shared paper that has no sample left waits for approval again;
* the tension-arc baseline is rebuilt from the papers that remain;
* Rule D rows and the fused score's in-memory profile of the text go.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from .. import principal as principal_mod
from ..quantum.state import StudentState
from ..tension_arc import analyze_tension_arc, update_student_baseline_kappa
from ..upload_utils import text_digest
from ._shared import _persist_or_503, _repo
from .language_guard import require_language_model

log = logging.getLogger(__name__)


def hashes_from_samples(samples: Iterable) -> set[str]:
    """SHA-256 hashes of a sample iterable's text for dedup, covering both
    batch-uploaded samples (which carry .text_hash) and paste-added ones
    (hashed from .text here). Pure: takes samples directly so a caller that
    already holds a fetched StudentState can dedup without a second repo
    round-trip."""
    hashes: set[str] = set()
    for s in samples:
        h = getattr(s, "text_hash", None)
        if not h and getattr(s, "text", None):
            h = text_digest(s.text)
        if h:
            hashes.add(h)
    return hashes


def _kappa_of(sample) -> float:
    return analyze_tension_arc(sample.text).catastrophe_index


def _counts_for_kappa(sample) -> bool:
    return sample.provenance in ("proctored", "verified") and bool(sample.text)


def read_kappas(state: StudentState) -> dict[str, float]:
    """The tension-arc κ of every paper that has one, by text hash. Slow, so it
    is read before the record is locked."""
    return {text_digest(s.text): _kappa_of(s) for s in state.samples if _counts_for_kappa(s)}


def rebuild_kappa(state: StudentState, known: dict[str, float] | None = None) -> None:
    """Recompute the tension-arc κ baseline from the remaining samples with
    the admission rule (authenticated provenance, κ > 0)."""
    known = known or {}
    history: list[float] = []
    mean = None
    for sample in state.samples:
        if _counts_for_kappa(sample):
            kappa = known.get(text_digest(sample.text))
            if kappa is None:  # added since ``known`` was read
                kappa = _kappa_of(sample)
            if kappa > 0:
                mean = update_student_baseline_kappa(history, kappa)
    state.kappa_log = history
    state.baseline_kappa = mean


@dataclass
class Removed:
    """What a removal took out of the record."""

    count: int = 0
    text_hashes: list[str] = field(default_factory=list)


def remove_in_place(
    state: StudentState, indices: Iterable[int], known: dict[str, float] | None = None
) -> Removed:
    """Take these positions out of ``state``. Runs under the record's lock;
    call :func:`after_removal` once it is saved."""
    picked = sorted(set(indices), reverse=True)
    if not picked:
        return Removed()
    hashes = sorted(hashes_from_samples([state.samples[i] for i in picked]))
    for i in picked:
        state.remove_sample(i)
    rebuild_kappa(state, known)
    return Removed(len(picked), hashes)


def after_removal(
    state: StudentState,
    removed: Removed,
    *,
    action: str,
    actor: str,
    details: dict | None = None,
    **audit,
) -> None:
    """Everything that hangs on papers just taken out of the saved ``state``.
    The audit row is first: without it a removed approval would still stand."""
    student_id = state.student_id
    repo = _repo()
    repo.log_audit(
        action=action,
        student_id=student_id,
        actor=actor,
        details={
            **(details or {}),
            "samples_removed": removed.count,
            "sample_count_after": state.sample_count,
            "text_hashes": removed.text_hashes,
        },
        **audit,
    )
    gone = set(removed.text_hashes) - hashes_from_samples(state.samples)
    tenant = principal_mod.tenant_of(student_id)
    if gone and tenant:
        for paper in repo.list_past_papers(tenant, student_id):
            if paper.get("status") == "approved" and text_digest(paper.get("text") or "") in gone:
                repo.set_past_paper_status(paper["paper_id"], "pending", actor)
    # The fused score keeps a per-student profile of raw baseline text in
    # process (FUSED_SCORE_* flags); drop it, as delete_student does.
    fusion_peers = sys.modules.get("original.fusion.peers")
    if fusion_peers is not None:
        fusion_peers.clear_student(student_id)
    # Rule D keeps derived statistics per approved paper (RULE_D_OBSERVATION);
    # a removed paper's row goes with it, whatever the flag says.
    try:
        from ..rule_d.service import prune_profiles

        prune_profiles(repo, state)
    except Exception:  # the next rule D run drops stale rows too
        log.exception("rule_d profile prune failed after a past paper was removed")


def take_out(
    student_id: str, pick: Callable[[StudentState], Iterable[int]], **audit
) -> tuple[StudentState, Removed]:
    """Remove the samples ``pick`` chooses from the record as it is under the
    lock, then clean up. ``pick`` may raise to refuse; choosing nothing writes
    nothing. ``audit``: see :func:`after_removal`."""
    require_language_model()  # the tension arc is measured again
    before = _repo().get(student_id)
    known = read_kappas(before) if before is not None else {}
    removed = Removed()

    def change(current: StudentState) -> bool:
        nonlocal removed
        removed = remove_in_place(current, pick(current), known)
        return bool(removed.count)

    state = _persist_or_503(student_id, change)
    if removed.count:
        after_removal(state, removed, **audit)
    return state, removed
