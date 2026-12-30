"""Baseline ingestion for a student.

Single-sample add, batch file upload, and the Bbook proctored-baseline request
surfaces. Moved verbatim from original/api.py; part of the /students* route
group split out of students.py for file size.
"""

from __future__ import annotations

import logging
from collections import Counter
from datetime import date as _date

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile

from .. import (
    baseline_requests,
    bbook_client,
    consumed_attestations,
    measurement_stamp,
    student_auth,
)
from .. import measurement as _measurement
from .. import principal as principal_mod
from ..approved_papers import approved_paper_count
from ..constants import AUTH_WEIGHTS, TRUSTED_PROVENANCE
from ..features import feature_flags as _ff
from ..features.matter import without_page_breaks
from ..features.pipeline import feature_vector
from ..quantum.state import BaselineSample
from ..schemas import AddSampleRequest, DriftPendingResponse, DriftResultOut
from ..tension_arc import analyze_tension_arc, update_student_baseline_kappa
from ..upload_utils import (
    ReadReport,
    read_upload,
    text_digest,
    word_count,
)
from ._shared import (
    _authorize_provenance,
    _caller_is_trusted,
    _persist_or_503,
    _repo,
    _require_guard,
    _require_staff,
    drift_gate_advisory,
    min_baseline_samples,
)
from .baseline_records import Removed, after_removal, read_kappas, remove_in_place, take_out
from .baseline_records import hashes_from_samples as _hashes_from_samples
from .language_guard import require_language_model
from .near_copy_gate import Choice, NearCopyGate, NearCopyRefused

router = APIRouter()


# ── Add baseline sample ───────────────────────────────────────────────────────


def _strip_raw_keystroke_arrays(keystroke_data: dict | None) -> dict | None:
    """ADR-010 (keystroke capture is macro-only): drop the raw per-key
    ``keystrokes`` and per-pause ``pauses`` arrays from an incoming
    ``keystroke_data`` blob before it is ever persisted.

    Every other key in the blob (``revisions``, ``deletionRate``,
    ``wordCount``, ``sessionDurationSec``, ``avgWpm``, etc. — see
    ``original/features/tier17.py``) is a macro/precomputed summary field,
    not raw per-key timing, and is kept. ``None`` passes through unchanged
    so a request without any keystroke telemetry stays that way. Returns a
    new dict — the caller's original ``keystroke_data`` (e.g. the request
    object, or whatever still needs the raw arrays for transient Tier 17
    feature extraction before this point) is never mutated.
    """
    if keystroke_data is None:
        return None
    stripped = dict(keystroke_data)
    stripped.pop("keystrokes", None)
    stripped.pop("pauses", None)
    return stripped


def _existing_text_hashes(student_id: str) -> set[str]:
    """SHA-256 hashes of every baseline sample's text for dedup. Fetches the
    student's state itself; missing student → empty set, never created.
    Callers that already have a fetched/created state in hand should call
    ``_hashes_from_samples(state.samples)`` directly instead, to avoid a
    redundant repo round-trip."""
    state = _repo().get(student_id)
    if state is None:
        return set()
    return _hashes_from_samples(state.samples)


def _consume_proctor_attestation_if_needed(
    request: Request | None, student_id: str, sample: BaselineSample, provenance: str
) -> tuple[str, bool, str | None]:
    """Single-use enforcement for proctor attestations (T-69).

    If ``sample`` was admitted at 'proctored' trust on the strength of an
    ``X-Proctor-Attestation`` header, consume the token's sitting; a second
    write for the same sitting (a replay, or a re-minted token) is
    retroactively downgraded rather than admitted at full weight again.
    Mutates ``sample`` in place on downgrade — safe because every baseline
    aggregate (``baseline_mean``/``baseline_std``/``loo_distances``) filters
    on ``auth_weight`` at READ time (quantum/state.py), never at admit time.

    No-op when there is no attestation header, the sample wasn't admitted
    at proctored trust, or the caller's own role already carries that trust
    (a staff write neither spends nor is limited by a student's sitting).

    Returns ``(effective_provenance, downgraded_here, consumed_jti)``;
    ``consumed_jti`` is set when this call spent a sitting, so a caller
    whose write then fails to persist can release it.
    """
    if provenance != "proctored" or request is None or _caller_is_trusted(request):
        return provenance, False, None
    attestation = request.headers.get("X-Proctor-Attestation", "")
    if not attestation:
        return provenance, False, None
    jti = student_auth.attestation_jti(attestation)
    exam = student_auth.attestation_exam(attestation)
    tenant_id = principal_mod.tenant_of(student_id)
    if consumed_attestations.mark_used(jti, tenant_id, exam, student_id):
        return provenance, False, jti
    sample.provenance = "unverified"
    sample.auth_weight = AUTH_WEIGHTS["unverified"]
    return "unverified", True, None


def _tension_kappa(text: str, provenance: str) -> float:
    """The tension-arc κ a paper adds to the baseline: supervised or
    teacher-verified writing only, 0.0 when there is none (or too little text)."""
    if provenance not in ("proctored", "verified"):
        return 0.0
    return analyze_tension_arc(text).catastrophe_index


def _note_kappa(state, kappa: float) -> None:
    if kappa > 0:  # skip insufficient-length samples
        state.baseline_kappa = update_student_baseline_kappa(state.kappa_log, kappa)


def _check_drift(state, sample):
    """The drift reading for ``sample``, or None when the check itself failed:
    that is logged (no student id) and the sample is then admitted."""
    try:
        return state.check_drift(sample)
    except Exception as e:
        logging.getLogger(__name__).warning(
            "drift check failed: %s; admitting the paper without it", type(e).__name__
        )
        return None


def _replaced_by(request: Request | None) -> dict:
    principal = getattr(getattr(request, "state", None), "principal", None)
    return {
        "actor": getattr(principal, "user_id", "") or "",
        "result": "removed",
        "details": {"replaced_by_near_copy": True},
    }


def drift_stands_out(result) -> bool:
    """Whether the drift check said anything but accept."""
    return result is not None and result.recommendation != "accept"


def paper_opening(text: str, words: int = 8) -> str:
    """The first words of a paper, for the teacher to recognise it by."""
    return " ".join(without_page_breaks(text).split()[:words])[:80]


def _sync_rule_d(student_id: str) -> None:
    """Rule D (RULE_D_OBSERVATION, report-only, on by default while testing):
    derive a new paper's statistics now so scoring does not have to. CLASS_READING
    (on by default too) reads the same rows, and WRITER_FINGERPRINT (off by default)
    keeps its numbers in them. Rule D and the class reading both off: nothing is computed
    or stored. Reads the record as saved, so a paper added at the same moment keeps its row, and leaves no row for a student erased
    meanwhile."""
    from .. import writer_fingerprint
    from ..class_reading import mode as _class_reading_mode
    from ..rule_d import mode as _rule_d_mode

    class_mode = _class_reading_mode()
    if _rule_d_mode() == "off" and class_mode == "off":
        return
    try:
        from ..rule_d.service import sync_profiles

        repo = _repo()
        state = repo.get(student_id)
        if state is not None:
            profiles = sync_profiles(repo, state, feature_vector)
            if class_mode != "off" and writer_fingerprint.mode() != "off":
                use = writer_fingerprint.model()
                if use is not None:
                    writer_fingerprint.ensure(repo, state, profiles, use)
            if repo.get(student_id) is None:
                repo.delete_rule_d_profiles(student_id)
    except Exception:  # never let a report-only mechanism fail an approval
        logging.getLogger(__name__).exception("rule_d profile build failed at baseline add")


PAPER_MOVED = (
    "This student's papers changed since the page was opened, so nothing was removed. "
    "Reload the page and try again."
)


@router.delete("/students/{student_id}/samples/{index}")
def remove_baseline_sample(
    student_id: str, index: int, request: Request, text_sha256: str = ""
) -> dict:
    """Take one past paper out of the student's baseline (R5). Staff only.

    ``text_sha256`` is the paper's own hash from the student's sample list: a
    position alone could name another paper once the list has changed, so a
    mismatch is refused (409) and nothing is removed. Every copy of exactly
    that text goes with it, as when an exam approval is undone."""
    _require_staff(request)
    state = _repo().get(student_id)
    if state is None:
        raise HTTPException(status_code=404, detail=f"Student '{student_id}' not found")

    def pick(current) -> list[int]:
        digests = [text_digest(s.text or "") for s in current.samples]
        if not 0 <= index < len(digests) or digests[index] != text_sha256:
            raise HTTPException(status_code=409, detail=PAPER_MOVED)
        if not current.samples[index].text:
            return [index]  # papers kept without text all share one hash
        return [i for i, digest in enumerate(digests) if digest == text_sha256]

    pick(state)
    state, removed = take_out(
        student_id,
        pick,
        action="baseline_sample_remove",
        actor=getattr(request.state.principal, "user_id", "") or "",
        tenant_id=principal_mod.tenant_of(student_id),
        result="removed",
    )
    return {
        "student_id": student_id,
        "removed": removed.count,
        "sample_count": state.sample_count,
        "approved_count": approved_paper_count(student_id, state.samples),
        "needed": min_baseline_samples(),
        "message": (
            "Removed. Earlier readings used this paper. Compare again to get a reading without it."
        ),
    }


@router.post("/students/{student_id}/baseline")
def add_baseline(student_id: str, req: AddSampleRequest, request: Request = None):
    """Add one paper to a student's baseline. 409 with ``near_copy`` when it is
    almost a paper already on file (``near_copy_gate``)."""
    try:
        return add_paper(student_id, req, request)
    except NearCopyRefused as exc:
        return exc.response()


def add_paper(student_id: str, req: AddSampleRequest, request: Request | None = None) -> dict:
    """:func:`add_baseline` for other routes: raises ``NearCopyRefused``."""
    if req.provenance not in AUTH_WEIGHTS:
        raise HTTPException(
            status_code=422, detail=f"provenance must be one of: {list(AUTH_WEIGHTS)}"
        )

    # Gate high-trust provenance behind staff/attestation (see _authorize_provenance).
    provenance, provenance_downgraded = _authorize_provenance(request, student_id, req.provenance)
    auth_weight = AUTH_WEIGHTS[provenance]
    require_language_model()  # before anything is measured or stored

    state = _repo().get_or_create(student_id)

    # Seal-replay guard (robustness spec §2, seal step 2): a retried baseline
    # upload carrying the same submission_uuid must not double-count an
    # identical text as a second sample. Asked here to save the measuring, and
    # again under the lock, where the answer counts.
    def already_on_file(current) -> bool:
        return bool(req.submission_uuid) and text_digest(req.text) in _hashes_from_samples(
            current.samples
        )

    def skipped(current) -> dict:
        return {
            "skipped": True,
            "reason": "duplicate_text",
            "student_id": student_id,
            "sample_index": current.sample_count - 1,
            "provenance": req.provenance,
            "authenticated_count": current.authenticated_count,
            "purity": current.purity,
        }

    if already_on_file(state):
        return skipped(state)
    gate = NearCopyGate(
        teacher=request is None or _caller_is_trusted(request),
        choice=req.near_copy,
        replace=req.replace_text_sha256,
    )
    known_kappas = read_kappas(state) if gate.check(req.text, state) else {}

    # Everything slow (measuring, the tension arc) happens here, before the
    # record is locked; ``admit`` below only decides and appends.
    # Stored vectors are always the default measurement (original/measurement.py).
    with _ff.measuring(_measurement.DEFAULT):
        vec = feature_vector(req.text, keystroke_data=req.keystroke_data)
    extra_vectors = _measurement.extra_vectors_at_upload(
        req.text, req.keystroke_data, extract=feature_vector
    )
    extra_unmeasured = _measurement.unmeasured_at_upload(req.text, extra_vectors)

    # Genre label — classify the text at ingestion time so the Hierarchical
    # Bayesian prior (BAYESIAN_PRIOR_ENABLED=1) has cross-student genre data.
    # Uses the same rule-based resolver as the context manifest pipeline.
    # Runs even when the manifest flag is off — genre metadata is cheap and
    # the prior needs it independent of the manifest subsystem.
    _sample_genre: str | None = None
    try:
        from ..context.resolvers import resolve_genre

        _genre_result = resolve_genre(req.text)
        _sample_genre = (_genre_result or {}).get("primary")
    except Exception:
        pass  # genre labeling is best-effort; don't fail baseline ingestion

    sample = BaselineSample(
        text=req.text,
        vector=vec,
        provenance=provenance,
        auth_weight=auth_weight,
        assignment=req.assignment,
        submitted_at=req.submitted_at,
        genre=_sample_genre,
        # ADR-010: never persist the raw per-key/per-pause arrays — only the
        # macro/summary fields (if any) inside the blob survive. `vec` above
        # was already extracted from the unstripped req.keystroke_data, so
        # Tier 17's (currently-disabled) feature extraction is unaffected.
        keystroke_data=_strip_raw_keystroke_arrays(req.keystroke_data),
        composition_summary=req.composition_summary,
        extra_vectors=extra_vectors,
        extra_vector_rules=_measurement.rules_stamps(extra_vectors),
        extra_unmeasured=extra_unmeasured,
        vector_rules=measurement_stamp.current_stamp(),
    )

    # Proctor attestations are single-use (T-69). Spent before the save, since
    # the ledger cannot be written while the student's record is locked, and
    # given back below when the paper was not added, so a held (202/409),
    # duplicate or failed attempt never burns the sitting.
    provenance, downgraded_by_replay, consumed_jti = _consume_proctor_attestation_if_needed(
        request, student_id, sample, provenance
    )
    if downgraded_by_replay:
        auth_weight = AUTH_WEIGHTS["unverified"]
        provenance_downgraded = True

    kappa = _tension_kappa(req.text, provenance)
    drift_result = None
    outcome = "added"
    sample_index = 0
    replaced = Removed()

    def admit(current):
        nonlocal drift_result, outcome, sample_index, replaced
        if already_on_file(current):
            outcome = "duplicate"
            return False
        to_replace = gate.check(req.text, current)
        # ── Phase 8: drift gate before adding to baseline ─────────────────────
        # Best-effort: a failure is logged and the sample is admitted as before
        # (Phase 1 behaviour).
        drift_result = _check_drift(current, sample)
        if drift_stands_out(drift_result) and not drift_gate_advisory():
            # Held for review: DO NOT admit to state.samples. check_drift moved
            # the counter, which is saved so the workflow is sticky.
            outcome = "held"
            return True
        replaced = remove_in_place(current, to_replace, known_kappas)
        current.add_sample(sample)
        sample_index = current.sample_count - 1
        _note_kappa(current, kappa)
        return True

    try:
        state = _persist_or_503(student_id, admit)
    except Exception:
        if consumed_jti:
            consumed_attestations.release(consumed_jti)
        raise
    if outcome != "added" and consumed_jti:
        consumed_attestations.release(consumed_jti)
    if outcome == "duplicate":
        return skipped(state)
    if outcome == "held":
        body = DriftPendingResponse(
            status="pending_review"
            if drift_result.recommendation == "flag_for_review"
            else "rebaseline_required",
            student_id=student_id,
            drift=DriftResultOut(**drift_result.to_dict()),
        )
        # 202 = Accepted but not applied (review pending);
        # 409 = Conflict (existing baseline is stale, rebaseline needed).
        status_code = 202 if drift_result.recommendation == "flag_for_review" else 409
        raise HTTPException(status_code=status_code, detail=body.model_dump())

    if replaced.count:
        after_removal(state, replaced, action="baseline_sample_remove", **_replaced_by(request))
    _sync_rule_d(student_id)

    # Audit log — record the baseline addition
    _repo().log_audit(
        action="baseline_add",
        student_id=student_id,
        details={
            "provenance": provenance,
            "auth_weight": auth_weight,
            "sample_count_after": state.sample_count,
            "genre": _sample_genre,
            **(
                {"requested_provenance": req.provenance, "provenance_downgraded": True}
                if provenance_downgraded
                else {}
            ),
        },
    )

    # Auto-complete any outstanding magic-link baseline requests for this
    # student (Phase 2). Only fires for trusted provenance — an unverified
    # self-upload (weight 0.5, still above zero) doesn't satisfy a
    # "proctored baseline" request.
    completed_requests: list = []
    if provenance in TRUSTED_PROVENANCE:
        try:
            completed_requests = baseline_requests.mark_completed_for_student(student_id)
        except Exception as e:
            logging.getLogger(__name__).warning(
                "baseline-request auto-complete failed: %s", type(e).__name__
            )

    response = {
        "student_id": student_id,
        "sample_index": sample_index,
        "provenance": provenance,
        "auth_weight": auth_weight,
        "authenticated_count": state.authenticated_count,
        "purity": state.purity,
        "words": word_count(req.text),
        "read_report": ReadReport(words_read=word_count(req.text)).as_dict(),
    }
    if replaced.count:
        response["replaced"] = replaced.count
    # Signal to the caller when a requested high-trust provenance was downgraded
    # for lack of staff/attestation, so a UI can explain it rather than silently
    # showing a weaker sample than asked for.
    if provenance_downgraded:
        response["provenance_downgraded"] = True
        response["requested_provenance"] = req.provenance
    # Include the drift result on accept too — useful for UIs that want to
    # show the trend even when no action was triggered.
    if drift_result is not None:
        response["drift"] = drift_result.to_dict()
    if completed_requests:
        response["completed_baseline_requests"] = [
            r.external_request_id for r in completed_requests
        ]
    return response


# ── Bbook integration: request a proctored baseline sitting ──────────────────
# Phase 2 (Original-first flow). The professor on professor.html clicks
# "Request proctored baseline" for a student. Original calls Bbook to
# provision a one-off magic-link exam and records the pending request here
# so the professor can see status. When Bbook later POSTs the resulting
# baseline back to /students/{id}/baseline (Phase 1 sync flow), the
# corresponding pending request is auto-marked completed.

from pydantic import BaseModel as _PydanticBaseModel  # local import to avoid disturbing top imports


class RequestBaselineRequest(_PydanticBaseModel):
    """Inbound shape for POST /students/{id}/request-baseline."""

    student_email: str
    student_name: str
    exam_title: str = "Proctored Baseline Sitting"
    institution_name: str | None = None
    requested_by: str | None = None  # free-form audit field
    duration_mins: int = 45
    min_word_count: int | None = None
    max_word_count: int | None = None
    prompt_text: str | None = None


@router.post("/students/{student_id}/request-baseline")
def request_proctored_baseline(student_id: str, req: RequestBaselineRequest, request: Request):
    """
    Provision a magic-link proctored baseline exam in Bbook for this student.

    Staff only: provisioning an exam is an instructor action, not something a
    student may trigger for themselves (T-68) — the guard runs before the
    Bbook-config check so an unauthorized caller is refused even when the
    integration is unconfigured. ``request`` has no ``= None`` default on
    purpose: FastAPI always injects it over HTTP, and ``_require_staff`` has
    no in-process ``None`` arm, so a default would only turn a scripted call
    into an AttributeError.

    Guard choice, recorded: this uses ``_require_staff`` (mirroring
    ``/baseline-requests/pending``), which admits the anonymous demo
    principal OFF a real deploy. The route emails a live magic-link bearer
    credential to a caller-supplied address, which is closer to
    ``_require_non_demo_staff``'s rationale; it is acceptable today only
    because Bbook (``BBOOK_API_URL``) is configured solely on the pilot
    service, where the demo principal is refused. Revisit if Bbook is ever
    enabled on the demo deploy.

    Returns the pending request record with the magic-link URL (only when
    SMTP delivery failed or is unconfigured — otherwise the student receives
    it by email). Idempotency is per-call: each invocation creates a new
    pending request with a fresh UUID.

    Requires BBOOK_API_URL and BBOOK_EXTERNAL_SECRET in the environment.
    Returns 503 if Bbook integration is not configured, 502 on Bbook errors.
    """
    _require_staff(request)

    if not bbook_client.is_enabled():
        raise HTTPException(
            status_code=503,
            detail="Bbook integration is not configured (set BBOOK_API_URL).",
        )

    external_id = baseline_requests.make_external_id()

    # Pre-record the pending request so the UI sees it immediately, even
    # before the Bbook round-trip completes. We'll update with the magic
    # link and Bbook exam id once the response arrives.
    import time as _time

    pending = baseline_requests.BaselineRequest(
        external_request_id=external_id,
        student_id=student_id,
        student_email=req.student_email,
        student_name=req.student_name,
        exam_title=req.exam_title,
        bbook_exam_id=None,
        magic_link=None,
        requested_at=_time.time(),
        expires_at=None,
        requested_by=req.requested_by,
    )
    baseline_requests.record(pending)

    try:
        result = bbook_client.request_baseline(
            student_email=req.student_email,
            student_name=req.student_name,
            exam_title=req.exam_title,
            institution_name=req.institution_name,
            requested_by=req.requested_by,
            duration_mins=req.duration_mins,
            min_word_count=req.min_word_count,
            max_word_count=req.max_word_count,
            prompt_text=req.prompt_text,
            external_request_id=external_id,
        )
    except Exception as e:
        baseline_requests.mark_failed(external_id, str(e))
        logging.getLogger(__name__).exception("Bbook baseline-request call failed")
        raise HTTPException(status_code=502, detail=f"Bbook call failed: {e}") from e

    # Update the pending record with the Bbook exam id + magic link + expiry.
    pending.bbook_exam_id = result.examId
    pending.magic_link = result.magicLink
    pending.email_delivered = result.emailDelivered
    if result.expiresAt:
        # Parse "2026-05-18T..." to epoch seconds for the registry
        from datetime import datetime

        try:
            pending.expires_at = datetime.fromisoformat(
                result.expiresAt.replace("Z", "+00:00")
            ).timestamp()
        except Exception:
            pending.expires_at = None
    baseline_requests.record(pending)

    return pending.to_dict()


@router.get("/baseline-requests/pending")
def list_pending_baseline_requests(request: Request):
    """List currently-pending proctored baseline requests for the caller's tenant.

    Previously unauthenticated and unscoped: any caller, staff or not, could
    read every institution's pending requests, including student emails and
    live (unredeemed) magic-link bearer credentials. Staff now see only
    their own tenant's pending requests; SUPER_ROLES keep the cross-tenant
    "all schools" view, matching ``list_all_baseline_requests`` below and
    ``principal_mod.assert_tenant_access``'s convention.
    """
    principal = _require_staff(request)
    visible = []
    for r in baseline_requests.list_pending():
        try:
            principal_mod.assert_student_access(principal, r.student_id)
        except principal_mod.TenantAccessError:
            continue
        visible.append(r)
    return {"requests": [r.to_dict() for r in visible]}


@router.get("/baseline-requests")
def list_all_baseline_requests(request: Request):
    """
    List every proctored baseline request, regardless of status.
    When GUARD_DESTRUCTIVE=1, requires X-Guard-Token header (admin only).
    """
    _require_guard(request)
    return {"requests": [r.to_dict() for r in baseline_requests.list_all()]}


# ── Batch file upload → baseline ──────────────────────────────────────────────


@router.post("/students/{student_id}/baseline/upload-batch")
def upload_baseline_batch(
    student_id: str,
    files: list[UploadFile] = File(...),
    provenance: str = Form("verified"),
    assignment: str = Form(""),
    submitted_at: str = Form(""),
    near_copy: Choice | None = Form(None),
    replace_text_sha256: list[str] = Form([]),
    request: Request = None,
):
    """
    Upload one or more files (PDF, DOCX, TXT) as baseline samples in a single
    request. Used by the Import Papers drawer in the professor demo.

    High-trust provenance is gated the same way ``add_baseline`` gates it:
    a non-staff caller without a valid proctor attestation is downgraded to
    ``unverified`` (never rejected), so the batch route can no longer be used
    to self-assert ``verified`` for uploaded files (T-67). The anonymous demo
    principal keeps its requested provenance OFF a real deploy, exactly as
    ``add_baseline`` does — the sandbox path is byte-identical.

    The response always carries ``provenance`` / ``requested_provenance`` /
    ``provenance_downgraded`` (``add_baseline`` emits the latter two only on
    a downgrade). ``provenance`` is the effective provenance after any
    downgrade; ``provenance_counts`` counts admitted files per provenance,
    since a batch under one attestation admits only its first file as
    proctored.

    A file that is almost a paper already on file, or almost another file of
    the batch, is left out and listed in ``near_copies``. A teacher answers for
    one file at a time by sending that file again with ``near_copy``.
    """
    if near_copy and len(files) != 1:
        raise HTTPException(
            status_code=422, detail="Choose what to do about a similar paper one file at a time."
        )
    if provenance not in AUTH_WEIGHTS:
        raise HTTPException(
            status_code=422, detail=f"provenance must be one of: {list(AUTH_WEIGHTS)}"
        )
    # The date the papers were written, recorded with each one exactly as the
    # single add records it (it never changes a weight). Without it every
    # imported paper read "date not recorded" wherever it is quoted.
    submitted_at = submitted_at.strip()
    if submitted_at:
        try:
            _date.fromisoformat(submitted_at)
        except ValueError:
            raise HTTPException(
                status_code=422, detail="submitted_at must be a date, YYYY-MM-DD"
            ) from None

    # Gate high-trust provenance behind staff/attestation (see
    # _authorize_provenance) — the batch route previously skipped this.
    requested_provenance = provenance
    provenance, provenance_downgraded = _authorize_provenance(request, student_id, provenance)
    require_language_model()  # before anything is measured or stored

    state = _repo().get_or_create(student_id)
    skipped_duplicates = 0
    errors: list[str] = []
    # Dedup before measuring: every hash already on record for this student
    # (from .text: BaselineSample has no stored hash), grown as files are read
    # so a duplicate within this batch is caught too. Asked again under the
    # lock for papers that arrived meanwhile.
    seen_hashes = _hashes_from_samples(state.samples)
    # Files read and measured, waiting for the one save at the end:
    # (filename, text hash, sample, tension-arc κ).
    ready: list[tuple[str, str, BaselineSample, float]] = []
    gate = NearCopyGate(
        teacher=request is None or _caller_is_trusted(request),
        choice=near_copy,
        replace=replace_text_sha256,
    )
    near_copies: list[dict] = []
    known_kappas: dict[str, float] = {}
    reports: dict[str, dict] = {}  # what was read of each file, for the teacher

    for upload in files:
        filename = upload.filename or "unknown"
        ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
        raw = upload.file.read()

        # ── Text extraction ───────────────────────────────────────────────────
        try:
            if ext in ("txt", "docx", "pdf"):
                text, report = read_upload(raw, f"upload.{ext}")
            else:
                errors.append(f"{filename}: unsupported type '.{ext}' — use .txt, .docx, or .pdf")
                continue
        except Exception as exc:
            # The library's own message, as before the shared extractor (it
            # chains its ValueError to the library's exception).
            exc = exc.__cause__ or exc  # noqa: PLW2901
            errors.append(f"{filename}: extraction error — {exc}")
            continue

        if not text.strip():
            errors.append(f"{filename}: no text extracted (empty or image-only file?)")
            continue

        # ── Deduplication ─────────────────────────────────────────────────────
        # Page markers dropped, so a file uploaded before they were kept and
        # the same file uploaded now are the same paper (upload_utils).
        text_hash = text_digest(text)
        if text_hash in seen_hashes:
            skipped_duplicates += 1
            continue

        try:
            if gate.check(text, state):
                known_kappas = read_kappas(state)
        except NearCopyRefused as exc:
            near_copies.append(exc.row(filename=filename))
            continue

        # ── Feature extraction & store ────────────────────────────────────────
        try:
            with _ff.measuring(_measurement.DEFAULT):
                vec = feature_vector(text)
            extra_vectors = _measurement.extra_vectors_at_upload(text, extract=feature_vector)
            extra_unmeasured = _measurement.unmeasured_at_upload(text, extra_vectors)
        except Exception as exc:
            errors.append(f"{filename}: feature extraction failed — {exc}")
            continue

        label = assignment.strip() or filename.rsplit(".", 1)[0]
        sample = BaselineSample(
            text=text,
            vector=vec,
            provenance=provenance,
            auth_weight=AUTH_WEIGHTS[provenance],
            assignment=label,
            submitted_at=submitted_at,
            extra_vectors=extra_vectors,
            extra_vector_rules=_measurement.rules_stamps(extra_vectors),
            extra_unmeasured=extra_unmeasured,
            vector_rules=measurement_stamp.current_stamp(),
        )
        seen_hashes.add(text_hash)
        reports[text_hash] = report.as_dict()
        ready.append((filename, text_hash, sample, _tension_kappa(text, provenance)))

    # T-69: a proctor attestation authorizes ONE document. It is spent once,
    # before the save (the ledger cannot be written while the record is
    # locked), on the first file admitted; every later file of the batch, and
    # every file when it was spent already, is recorded as unverified. Given
    # back when nothing was added.
    needs_attestation = provenance == "proctored" and not (
        request is None or _caller_is_trusted(request)
    )
    consumed_jti: str | None = None
    if ready and needs_attestation:
        _, _, consumed_jti = _consume_proctor_attestation_if_needed(
            request, student_id, ready[0][2], provenance
        )
        # Which file it covers is settled below, once each is admitted.
        ready[0][2].provenance, ready[0][2].auth_weight = provenance, AUTH_WEIGHTS[provenance]

    imported = 0
    arrived_meanwhile = 0
    # Phase 8: per-file drift outcomes, surfaced on the batch response so
    # an instructor can see which files were held without aborting the batch.
    drift_holds: list[dict] = []
    # DRIFT_GATE=advisory: the check never holds a paper, so its reading is
    # passed on with the paper that was added (R5b). It cannot tell whose
    # paper it is, only that the paper looks unlike the others.
    drift_notes: list[dict] = []
    # The papers added, so the page can name them and offer to remove one.
    added: list[dict] = []
    # Per admitted file: an attestation authorizes one proctored file, so a
    # batch can mix provenances and one batch-level value cannot describe it.
    provenance_counts: Counter[str] = Counter()
    replaced = Removed()

    def admit_all(current):
        nonlocal imported, arrived_meanwhile, replaced
        on_file = _hashes_from_samples(current.samples)
        for filename, text_hash, sample, kappa in ready:
            if text_hash in on_file:
                arrived_meanwhile += 1
                continue
            try:
                to_replace = gate.check(sample.text, current)
            except NearCopyRefused as exc:
                near_copies.append(exc.row(filename=filename))
                continue
            # ── Phase 8: per-file drift gate (best-effort) ────────────────────
            # Batch ingestion does NOT 202/409 on drift: that would block the
            # whole upload. Individual outliers are held and reported instead.
            dr = _check_drift(current, sample)
            if drift_stands_out(dr) and not drift_gate_advisory():
                drift_holds.append({"filename": filename, "drift": dr.to_dict()})
                continue  # the drift counter already moved, and is saved
            if needs_attestation and (imported or not consumed_jti):
                sample.provenance = "unverified"
                sample.auth_weight = AUTH_WEIGHTS["unverified"]
            if to_replace:  # one file only, see above
                replaced = remove_in_place(current, to_replace, known_kappas)
            current.add_sample(sample)
            added.append(
                {
                    "filename": filename,
                    "sample_index": current.sample_count - 1,
                    "text_sha256": text_hash,
                    "words": word_count(sample.text),
                    "starts": paper_opening(sample.text),
                    "read_report": reports[text_hash],
                }
            )
            if drift_stands_out(dr):
                drift_notes.append({"filename": filename, "drift": dr.to_dict()})
            provenance_counts[sample.provenance] += 1
            if sample.provenance in ("proctored", "verified"):
                _note_kappa(current, kappa)
            imported += 1
        # Nothing admitted and no counter moved: nothing to write.
        return bool(imported or drift_holds)

    if ready:
        try:
            state = _persist_or_503(student_id, admit_all)
        except Exception:
            if consumed_jti:
                consumed_attestations.release(consumed_jti)
            raise
        if consumed_jti and not imported:
            consumed_attestations.release(consumed_jti)
        if replaced.count:
            after_removal(state, replaced, action="baseline_sample_remove", **_replaced_by(request))
        skipped_duplicates += arrived_meanwhile
        if provenance_counts["unverified"] and provenance != "unverified":
            provenance = "unverified"
            provenance_downgraded = True

    # Audit log — mirrors add_baseline's shape so a provenance downgrade on
    # this route leaves the same forensic trace (attack 7 in the threat
    # model: the batch route is a detection surface, not just an ingest).
    _repo().log_audit(
        action="baseline_batch_upload",
        student_id=student_id,
        details={
            "provenance": provenance,
            "auth_weight": AUTH_WEIGHTS[provenance],
            "imported": imported,
            "provenance_counts": dict(provenance_counts),
            "skipped_duplicates": skipped_duplicates,
            "drift_holds": len(drift_holds),
            "near_copies": len(near_copies),
            "sample_count_after": state.sample_count,
            **(
                {"requested_provenance": requested_provenance, "provenance_downgraded": True}
                if provenance_downgraded
                else {}
            ),
        },
    )

    return {
        "imported": imported,
        "skipped_duplicates": skipped_duplicates,
        "errors": errors,
        "drift_holds": drift_holds,
        "drift_notes": drift_notes,
        "near_copies": near_copies,
        "added": added,
        "provenance": provenance,
        "provenance_counts": dict(provenance_counts),
        "requested_provenance": requested_provenance,
        "provenance_downgraded": provenance_downgraded,
    }
