"""Roster/submission import surfaces: Turnitin CSV and the (unimplemented)
Canvas baseline import. Moved verbatim from original/api.py."""

from __future__ import annotations

import csv
import io
from functools import partial

import anyio
from fastapi import APIRouter, File, HTTPException, Request, UploadFile

from .. import measurement as _measurement
from .. import measurement_stamp
from ..constants import AUTH_WEIGHTS
from ..features import feature_flags as _ff
from ..features.pipeline import feature_vector
from ..quantum.state import BaselineSample
from ..upload_utils import text_digest
from ._shared import (
    _authorize_provenance,
    _persist_or_503,
    _repo,
    _require_non_demo_staff,
    _require_staff,
)
from .baseline_records import Removed, after_removal, read_kappas, remove_in_place
from .language_guard import require_language_model
from .near_copy_gate import NearCopyGate, NearCopyRefused
from .students_baseline import (
    _check_drift,
    _existing_text_hashes,
    _hashes_from_samples,
    _replaced_by,
)

router = APIRouter()


def _measure_default(text: str):
    """``feature_vector`` measured the default way (stored vectors never mix versions)."""
    with _ff.measuring(_measurement.DEFAULT):
        return feature_vector(text)


# ── Turnitin CSV import ───────────────────────────────────────────────────────


@router.post("/import/courses/{course_id}/turnitin-csv")
def import_turnitin_csv(course_id: str, file: UploadFile = File(...), request: Request = None):
    """
    Parse a Turnitin admin CSV export and create student/submission stubs.

    Expected columns (Turnitin default export):
      Last Name, First Name, Student ID, Assignment Title, Date Submitted,
      Similarity, File Name

    Every created student id is prefixed with the importing staff member's
    own tenant. Flat, tenant-less ids are a demo-sandbox-only convention
    (``principal.assert_student_access`` treats them that way); a roster
    import minting flat ids on a real deploy would make those students
    readable by the anonymous demo principal and by any staff account
    regardless of institution.
    """
    principal = _require_staff(request)
    raw = file.file.read()
    try:
        text = raw.decode("utf-8-sig", errors="replace")  # handle BOM
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Could not decode CSV: {exc}") from exc

    reader = csv.DictReader(io.StringIO(text))
    # Normalise header keys: lowercase, strip whitespace
    rows = []
    for row in reader:
        rows.append({k.strip().lower(): v.strip() for k, v in row.items()})

    if not rows:
        raise HTTPException(status_code=422, detail="CSV is empty or has no data rows.")

    total_rows = len(rows)
    matched_students = 0
    created_students = 0
    flagged_submissions = 0
    unmatched_rows = 0
    errors: list[str] = []

    # Possible column names across Turnitin export versions
    def _col(row: dict, *candidates: str) -> str:
        for c in candidates:
            if c in row and row[c]:
                return row[c]
        return ""

    for i, row in enumerate(rows, 1):
        last = _col(row, "last name", "lastname", "surname")
        first = _col(row, "first name", "firstname")
        sid = _col(row, "student id", "studentid", "id", "user id")
        name = f"{first} {last}".strip() or sid or f"Student_{i}"

        if not (last or first or sid):
            unmatched_rows += 1
            errors.append(f"Row {i}: could not identify student (no name or ID)")
            continue

        raw_id = sid or name.lower().replace(" ", "_")
        student_id = f"{principal.tenant_id}:{raw_id}"

        state = _repo().get(student_id)
        if state is None:
            state = _repo().get_or_create(student_id)
            created_students += 1
        else:
            matched_students += 1

        flagged_submissions += 1  # stub — no text yet, needs file upload

    return {
        "total_rows": total_rows,
        "matched_students": matched_students,
        "created_students": created_students,
        "flagged_submissions": flagged_submissions,
        "unmatched_rows": unmatched_rows,
        "errors": errors,
    }


# ── Canvas baseline import ───────────────────────────────────────────────────


def _canvas_required_ids(body: dict) -> tuple[str, str]:
    course_id = str(body.get("canvas_course_id") or "").strip()
    user_id = str(body.get("canvas_user_id") or "").strip()
    if not course_id or not user_id:
        raise HTTPException(
            status_code=422,
            detail="canvas_course_id and canvas_user_id are required",
        )
    return course_id, user_id


@router.post("/canvas/baseline/{student_id}/list-canvas-submissions")
async def list_canvas_submissions(
    student_id: str, req: dict | None = None, request: Request = None
):
    """List usable Canvas submissions and mark already-imported texts."""
    from ..canvas import live_import as canvas_live

    _require_non_demo_staff(request)
    body = req or {}
    canvas_url, access_token = canvas_live.resolve_canvas_config(
        body.get("canvas_url"), body.get("access_token")
    )
    course_id, user_id = _canvas_required_ids(body)
    existing_hashes = _existing_text_hashes(student_id)
    previews = []
    async with canvas_live.make_client() as client:
        submissions = await canvas_live.fetch_submissions(
            client, canvas_url, access_token, course_id, user_id
        )
        for submission in submissions:
            text = await canvas_live.get_submission_text(submission, access_token, client)
            if not text or len(text.split()) < canvas_live.MIN_WORDS:
                continue
            digest = text_digest(text)
            previews.append(
                {
                    "canvas_submission_id": str(submission.get("id", "")),
                    "assignment_name": canvas_live.assignment_name_of(submission),
                    "submitted_at": submission.get("submitted_at"),
                    "word_count": len(text.split()),
                    "preview": text[:200].strip() + ("..." if len(text) > 200 else ""),
                    "already_imported": digest in existing_hashes,
                }
            )
    return {"submissions": previews, "total": len(previews)}


@router.post("/canvas/baseline/{student_id}/import-baseline")
async def import_canvas_baseline(student_id: str, req: dict | None = None, request: Request = None):
    """Import selected Canvas submissions with deduplication and drift holds."""
    from ..canvas import live_import as canvas_live

    _require_non_demo_staff(request)
    body = req or {}
    canvas_url, access_token = canvas_live.resolve_canvas_config(
        body.get("canvas_url"), body.get("access_token")
    )
    course_id, user_id = _canvas_required_ids(body)
    submission_ids = [str(value) for value in body.get("submission_ids", []) if str(value)]
    if not submission_ids:
        raise HTTPException(status_code=422, detail="submission_ids is required")
    choice = body.get("near_copy")
    if choice not in (None, "add", "replace"):
        raise HTTPException(status_code=422, detail="near_copy must be 'add' or 'replace'")
    if choice and len(submission_ids) != 1:
        raise HTTPException(
            status_code=422, detail="Choose what to do about a similar paper one file at a time."
        )
    gate = NearCopyGate(
        teacher=True,
        choice=choice,
        replace=[str(h) for h in body.get("replace_text_sha256") or []],
    )
    near_copies: list[dict] = []
    known_kappas: dict[str, float] = {}
    replaced = Removed()
    provenance, downgraded = _authorize_provenance(request, student_id, "canvas")
    # Before Canvas is asked for anything. In a thread: the first call loads the model.
    await anyio.to_thread.run_sync(require_language_model)
    state = await anyio.to_thread.run_sync(_repo().get_or_create, student_id)
    existing_hashes = _hashes_from_samples(state.samples)
    imported = skipped = 0
    errors = []
    drift_holds = []
    # Read and measured, waiting for the one save after Canvas has answered for
    # every submission: (submission id, text hash, sample). The student's record
    # is never locked while a Canvas request is on its way.
    ready: list[tuple[str, str, BaselineSample]] = []
    async with canvas_live.make_client() as client:
        fetched = await canvas_live.fetch_submissions(
            client,
            canvas_url,
            access_token,
            course_id,
            user_id,
            submission_ids=submission_ids,
        )
        by_id = {str(row.get("id", "")): row for row in fetched}
        for submission_id in submission_ids:
            submission = by_id.get(submission_id)
            if submission is None:
                errors.append(f"Submission {submission_id}: not found in Canvas response.")
                skipped += 1
                continue
            try:
                text = await canvas_live.get_submission_text(submission, access_token, client)
                if not text or len(text.split()) < canvas_live.MIN_WORDS:
                    skipped += 1
                    continue
                digest = text_digest(text)
                if digest in existing_hashes:
                    skipped += 1
                    continue
                if gate.check(text, state):
                    known_kappas = await anyio.to_thread.run_sync(read_kappas, state)
                # Default measurement for the stored vector (original/measurement.py).
                vec = await anyio.to_thread.run_sync(_measure_default, text)
                extra_vectors = await anyio.to_thread.run_sync(
                    _measurement.extra_vectors_at_upload, text
                )
                extra_unmeasured = await anyio.to_thread.run_sync(
                    _measurement.unmeasured_at_upload, text, extra_vectors
                )
                sample = BaselineSample(
                    text=text,
                    vector=vec,
                    provenance=provenance,
                    auth_weight=AUTH_WEIGHTS[provenance],
                    assignment=canvas_live.assignment_name_of(
                        submission, fallback=f"Canvas Import: {submission_id}"
                    ),
                    submitted_at=submission.get("submitted_at") or "",
                    word_count=len(text.split()),
                    extra_vectors=extra_vectors,
                    extra_vector_rules=_measurement.rules_stamps(extra_vectors),
                    extra_unmeasured=extra_unmeasured,
                    vector_rules=measurement_stamp.current_stamp(),
                )
                existing_hashes.add(digest)
                ready.append((submission_id, digest, sample))
            except NearCopyRefused as exc:
                near_copies.append(exc.row(canvas_submission_id=submission_id))
            except Exception as exc:
                errors.append(f"Submission {submission_id}: {str(exc)[:100]}")

    def admit_all(current):
        nonlocal imported, skipped, replaced
        on_file = _hashes_from_samples(current.samples)
        for submission_id, digest, sample in ready:
            if digest in on_file:  # arrived while Canvas was being read
                skipped += 1
                continue
            try:
                to_replace = gate.check(sample.text, current)
            except NearCopyRefused as exc:
                near_copies.append(exc.row(canvas_submission_id=submission_id))
                continue
            drift = _check_drift(current, sample)
            if drift is not None and drift.recommendation != "accept":
                drift_holds.append(
                    {"canvas_submission_id": submission_id, "drift": drift.to_dict()}
                )
                continue
            if to_replace:  # one submission only, see above
                replaced = remove_in_place(current, to_replace, known_kappas)
            current.add_sample(sample)
            imported += 1
        return bool(imported or drift_holds)

    if ready:
        state = await anyio.to_thread.run_sync(_persist_or_503, student_id, admit_all)
        if replaced.count:
            await anyio.to_thread.run_sync(
                partial(
                    after_removal,
                    state,
                    replaced,
                    action="baseline_sample_remove",
                    **_replaced_by(request),
                )
            )
    return {
        "imported": imported,
        "skipped": skipped,
        "errors": errors,
        "drift_holds": drift_holds,
        "near_copies": near_copies,
        "provenance": provenance,
        "provenance_downgraded": downgraded,
    }


@router.post("/canvas/baseline/{student_id}/fetch-submission-text")
async def fetch_canvas_submission_text(
    student_id: str, req: dict | None = None, request: Request = None
):
    """Fetch one Canvas submission for analysis without storing it."""
    from ..canvas import live_import as canvas_live

    _require_non_demo_staff(request)
    body = req or {}
    canvas_url, access_token = canvas_live.resolve_canvas_config(
        body.get("canvas_url"), body.get("access_token")
    )
    course_id, user_id = _canvas_required_ids(body)
    submission_id = str(body.get("canvas_submission_id") or "").strip()
    if not submission_id:
        raise HTTPException(status_code=422, detail="canvas_submission_id is required")
    async with canvas_live.make_client() as client:
        fetched = await canvas_live.fetch_submissions(
            client,
            canvas_url,
            access_token,
            course_id,
            user_id,
            submission_ids=[submission_id],
        )
        submission = next((row for row in fetched if str(row.get("id", "")) == submission_id), None)
        if submission is None:
            raise HTTPException(
                status_code=404,
                detail=f"Submission {submission_id} not found in Canvas.",
            )
        text = await canvas_live.get_submission_text(submission, access_token, client)
    if not text or len(text.split()) < canvas_live.MIN_WORDS:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Submission {submission_id} has no usable text "
                f"(minimum {canvas_live.MIN_WORDS} words required)."
            ),
        )
    return {
        "text": text,
        "word_count": len(text.split()),
        "assignment_name": canvas_live.assignment_name_of(submission),
        "submitted_at": submission.get("submitted_at"),
    }
