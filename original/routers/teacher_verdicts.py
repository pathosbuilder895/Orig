"""A teacher's own call on one analysis, kept on the server (staff only).

Writing State offers two buttons under every reading: "Looks fine" and "Have a
conversation". Until 2026-12 the choice stayed in the teacher's browser. Here it
is kept with the school's account, so it follows the teacher to another computer
and so, over time, the readings teachers agreed or disagreed with can be counted
when the tool is calibrated.

``PUT /students/{id}/verdicts/{submission_id}`` stores the choice, and after a
conversation what the teacher found (their own work, not their own work, still
unsure). ``GET`` reads it back. One record per analysis; pressing the other
button replaces it.

What is stored: the choice, the outcome, what the page showed, the tool's
reading for that analysis as the server logged it when it scored the paper
(action, distance, number of past papers), the sealed exam's id if the paper
came from Collections, the teacher's account id and two times. What is not:
the paper, any note in the teacher's own words, the student's name.

Who can see it: staff of the student's own workspace (the tenant check runs in
api.py's middleware for every /students/{id} path). Never students: nothing
under /me reads this table, and a student session gets 403 here. Nothing in
scoring reads it either, so a verdict never changes a score, a band or the
conformal calibration set (that is what the separate corrections endpoint
does). It is deleted with the student's data.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from ..schemas import TeacherVerdictRequest, TeacherVerdictResponse
from ._shared import _repo, _require_staff

router = APIRouter()

#: Longest submission id accepted. Writing State's own ids are about 30 chars.
MAX_SUBMISSION_ID = 200


def _check_submission_id(submission_id: str) -> None:
    if not submission_id or len(submission_id) > MAX_SUBMISSION_ID:
        raise HTTPException(status_code=422, detail="Bad submission id.")


def _scored_reading(student_id: str, submission_id: str) -> dict | None:
    """The score audit row the server wrote for this analysis of this student.

    A verdict is only kept for an analysis the server really scored for that
    student, so the stored reading is the server's, not the browser's.
    """
    rows = _repo().list_audit_actions_for_student(student_id, ["score"])
    for row in reversed(rows):
        details = row.get("details") or {}
        if details.get("submission_id") == submission_id:
            return details
    return None


def _response(row: dict) -> TeacherVerdictResponse:
    return TeacherVerdictResponse(
        **{k: row.get(k) for k in TeacherVerdictResponse.model_fields if k in row}
    )


@router.get(
    "/students/{student_id}/verdicts/{submission_id}",
    response_model=TeacherVerdictResponse,
)
def get_teacher_verdict(student_id: str, submission_id: str, request: Request):
    """The teacher's call on one analysis, or 404 when none was made."""
    _require_staff(request)
    _check_submission_id(submission_id)
    row = _repo().get_teacher_verdict(student_id, submission_id)
    if row is None:
        raise HTTPException(status_code=404, detail="No choice recorded for this analysis.")
    return _response(row)


@router.put(
    "/students/{student_id}/verdicts/{submission_id}",
    response_model=TeacherVerdictResponse,
)
def put_teacher_verdict(
    student_id: str, submission_id: str, req: TeacherVerdictRequest, request: Request
):
    """Keep the teacher's call on one analysis (replaces an earlier one)."""
    principal = _require_staff(request)
    _check_submission_id(submission_id)
    reading = _scored_reading(student_id, submission_id)
    if reading is None:
        raise HTTPException(
            status_code=404,
            detail="This analysis is not on file for this student, so the choice was not kept.",
        )

    def _num(v, kind):
        try:
            return kind(v) if v is not None else None
        except (TypeError, ValueError):
            return None

    row = _repo().put_teacher_verdict(
        student_id,
        submission_id,
        {
            "choice": req.choice,
            "outcome": req.outcome,
            "shown_action": req.shown_action,
            "tool_action": reading.get("recommendation"),
            "tool_deviation": _num(reading.get("deviation_score"), float),
            "baseline_papers": _num(reading.get("sample_count"), int),
            "collections_submission": req.collections_submission,
            "teacher_id": principal.user_id,
        },
    )
    _repo().log_audit(
        action="teacher_verdict",
        student_id=student_id,
        actor=principal.user_id,
        result="ok",
        details={"submission_id": submission_id, "choice": req.choice, "outcome": req.outcome},
    )
    return _response(row)
