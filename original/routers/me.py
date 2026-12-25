"""The ADR-005 student read-model (/me/*), moved verbatim from original/api.py.

/me/work calls the /students/{id}/score handler in-process, so this module
imports it from its router exactly as api.py used to call it as a local
function. /me/work never writes a baseline (NORTH_STAR rule 8: only teacher-approved
writing becomes baseline); the piece is compared and not stored.
"""

from __future__ import annotations

import os
import uuid

from fastapi import APIRouter, HTTPException, Request

from .. import voice as voice_mod
from ..approved_papers import approved_paper_count
from ..schemas import (
    ScoreSubmissionRequest,
    VoiceSubmitRequest,
    VoiceSubmitResult,
    VoiceView,
)
from ._shared import _repo, _require_student_session
from .language_guard import require_language_model
from .students_scoring import _throttle_score, score_submission

router = APIRouter()


# ── ADR-005: the student read-model (redacting, token-resolved, no id in path) ─
# The student dashboard talks ONLY to these /me/* endpoints. They resolve the
# student from the session token (never an id in the path, so id-tampering and
# cross-student reads are structurally impossible) and return display-ready,
# supportive-register documents with every forbidden internal projected away in
# original/voice.py. The rich /students/{id}, /score, and /admin/* surfaces are
# unchanged — they remain the STAFF surface, just unreachable by this client.


def _student_voice_pages_on() -> bool:
    """Whether students may open their own Original pages (the voice portrait).

    Off unless ``STUDENT_ORIGINAL_PAGES=1``: the pilot hides My voice / My work
    from students (``SHOW_STUDENT_ORIGINAL_PAGES = false`` in Account.jsx), so
    the server refuses the read-model too. Read per request for tests."""
    return os.environ.get("STUDENT_ORIGINAL_PAGES", "0").strip() == "1"


@router.get("/me/voice", response_model=VoiceView)
def my_voice(request: Request):
    """
    The complete, redacted VoiceView for the signed-in student.

    Resolves the student from the session token, gathers their internal state
    (baseline vector, scoring manifests, tutor corrections, formation pathway)
    and projects it through original.voice into a display-ready document. No
    feature codes, raw divergence/deviation, purity, sample counts, action
    enums, or thresholds ever cross the wire.
    """
    session = _require_student_session(request)
    if not _student_voice_pages_on():
        raise HTTPException(
            status_code=403,
            detail="The voice portrait isn't available to students during the pilot.",
        )
    sid = str(session["sid"])
    name = str(session.get("name", "") or "")

    state = _repo().get(sid)
    if state is not None:
        from ..constants import ALL_FEATURE_CODES

        baseline_vector = {
            code: float(state.baseline_mean[i]) for i, code in enumerate(ALL_FEATURE_CODES)
        }
        sample_count = state.sample_count
        # Voice Affirmed means a piece a teacher approved is on file: an approved
        # past paper under the one definition the score route's floor uses
        # (rule B, approved_papers.py), not authenticated_count, which also
        # counts a student's own upload at half weight. Only the count is used.
        approved_count = approved_paper_count(sid, state.samples)
    else:
        baseline_vector = {}
        sample_count = 0
        approved_count = 0

    manifests = _repo().list_manifests(student_id=sid, limit=50).get("items", [])
    corrections = _repo().list_corrections(student_id=sid, limit=20).get("items", [])
    pathway = _repo().get_formation_pathway(sid)

    view = voice_mod.project_voice_view(
        name=name,
        baseline_vector=baseline_vector,
        sample_count=sample_count,
        approved_count=approved_count,
        manifests=manifests,
        corrections=corrections,
        pathway=pathway,
    )
    return VoiceView(**voice_mod.drop_staff_only(view))


@router.post("/me/work", response_model=VoiceSubmitResult)
def my_work(request: Request, body: VoiceSubmitRequest):
    """
    Compare a piece of writing with the writing on file in the signed-in
    student's profile (their baseline).

    Scores the text server-side against that baseline, then returns ONLY the
    redacted result (headline + supportive summary + steady-dimension
    affirmations + whether a review opportunity opened). This route never adds
    the piece to the student's baseline, so the student's sample count is the
    same before and after, and the piece itself is not stored. The raw Layer-7
    payload never leaves the server. Below the score route's floor (3 approved
    papers by default, rule B in approved_papers.py; a student's own upload
    does not count) the score route refuses and the answer is "no approved
    writing on file yet" (``voice.project_no_baseline_result``). When the
    writing on file is still too thin to read (fewer than five approved
    papers, or less than three effective), the answer is "not enough writing
    on file to compare yet", with no reading of the piece
    (``voice.project_inconclusive_result``).
    """
    session = _require_student_session(request)
    sid = str(session["sid"])
    name = str(session.get("name", "") or "")
    # Same scoring budget as /students/{id}/score (T-19). Checked here, outside
    # the try below, because that block reports every HTTPException as "no
    # writing on file", which would hide a 429.
    # The language guard too: a paused Original is not "no writing on file".
    require_language_model(student=True)
    _throttle_score(request)

    try:
        layer7 = score_submission(
            sid,
            ScoreSubmissionRequest(
                text=body.text,
                assignment=body.title,
                # Scoring names its audit rows after the sample count when no id
                # is given. Nothing is added to the baseline here, so that count
                # never moves: without a fresh id every comparison would
                # overwrite the last one (and could collide with a teacher's).
                submission_id=f"{sid}_work_{uuid.uuid4().hex[:12]}",
            ),
        )
    except HTTPException as exc:
        if exc.status_code >= 500:
            raise  # paused, not "no writing on file"
        code = exc.detail.get("code") if isinstance(exc.detail, dict) else None
        if code == "insufficient_prose":
            return VoiceSubmitResult(**voice_mod.project_no_sentences_result())
        if code == "already_on_file":
            # The piece is on file itself, and too little other writing is.
            return VoiceSubmitResult(**voice_mod.project_inconclusive_result())
        # No student record, or no writing on file yet: nothing to compare with.
        return VoiceSubmitResult(**voice_mod.project_no_baseline_result())

    result = voice_mod.project_submission_result(layer7, name)
    return VoiceSubmitResult(**voice_mod.drop_staff_only(result))


@router.post("/me/formation/advance", response_model=VoiceView)
def my_formation_advance(request: Request):
    """
    Advance the signed-in student's formation pathway by one session, then
    return the refreshed VoiceView. Token-resolved; no id in the path. Opens a
    pathway first if none is active (mirrors the dashboard's idempotent flow).
    """
    session = _require_student_session(request)
    sid = str(session["sid"])

    repo = _repo()
    if not repo.get_formation_pathway(sid):
        repo.open_formation_pathway(sid, submission_id=None, reason=None)
    repo.advance_formation_pathway(sid)
    # Hand back the fresh, redacted view so the client re-renders from one source.
    return my_voice(request)
