"""Bluebook magic-link launch + exam/session/submission/course CRUD.

Moved verbatim from original/api.py; the exam-session endpoint and the
idempotent-seal/late-tagging behaviour on ``bluebook_record_submission`` were
added here directly (exam-day robustness).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import sqlite3
import threading
import urllib.parse
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .. import bluebook_rules as rules
from .. import last_comment, next_time, student_auth
from .. import principal as principal_mod
from ..core.logging import get_logger
from ..schemas import (
    BluebookCreateCourseRequest,
    BluebookCreateExamRequest,
    BluebookRecordSubmissionRequest,
    BluebookSessionResponse,
    BluebookStartSessionRequest,
    BluebookUpdateCourseRequest,
    BluebookUpdateExamRequest,
    GoalAnswerRequest,
    SubmissionFeedbackRequest,
)
from . import phone_park
from ._shared import (
    _MAGIC_SESSION_TTL,
    _bluebook_tenant,
    _exam_submissions,
    _int_or,
    _launch_products,
    _render_launch_error,
    _render_launch_localstorage,
    _repo,
    _require_staff,
    _require_student_session,
)

router = APIRouter()
log = get_logger(__name__)


# ── Shared helpers (self-serve, 2026-09) ──────────────────────────────────────


def _list_scope(request: Request) -> str | None:
    """Tenant filter for staff list routes: own tenant, the demo tenant for
    the anonymous sandbox, or None (all tenants) for operators."""
    p = getattr(request.state, "principal", None)
    if p and not p.is_demo and p.role not in principal_mod.SUPER_ROLES:
        return p.tenant_id
    if p and p.is_demo:
        return principal_mod.DEMO_TENANT
    return None


def _can_touch(request: Request, owner: str | None) -> bool:
    p = getattr(request.state, "principal", None)
    if p is None:
        return False
    if p.is_demo:
        return owner in (None, principal_mod.DEMO_TENANT)
    return p.role in principal_mod.SUPER_ROLES or owner == p.tenant_id


def _owned_exam(exam_id: str, request: Request) -> dict:
    """The exam, if the staff caller may manage it; 404 otherwise (a
    cross-tenant id is indistinguishable from a missing one)."""
    rec = _repo().get_bluebook_exam(exam_id)
    if rec is None or not _can_touch(request, rec.get("tenant_id")):
        raise HTTPException(status_code=404, detail="exam not found")
    return rec


def _owned_course(course_id: str, request: Request) -> dict:
    rec = _repo().get_bluebook_course(course_id)
    if rec is None or not _can_touch(request, rec.get("tenant_id")):
        raise HTTPException(status_code=404, detail="course not found")
    return rec


def _self_serve(tenant: str) -> bool:
    return rules.is_self_serve(_repo().get_tenant(tenant))


def _options(conditions, min_words, max_words) -> tuple[dict, int, int]:
    """Collection options (timed, setting, size) checked, preset applied."""
    try:
        return rules.collection_options(conditions, min_words, max_words)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


def _window(opens_raw, closes_raw) -> tuple[str | None, str | None]:
    """Validate and normalise an exam window to UTC ISO strings."""
    try:
        opens = rules.parse_instant(opens_raw)
        closes = rules.parse_instant(closes_raw)
    except ValueError:
        raise HTTPException(
            status_code=422, detail="opens_at/closes_at must be ISO-8601 timestamps"
        ) from None
    if opens is not None and closes is not None and closes <= opens:
        raise HTTPException(status_code=422, detail="closes_at must be after opens_at")
    return (
        opens.isoformat() if opens is not None else None,
        closes.isoformat() if closes is not None else None,
    )


def _questions(raw) -> list[str]:
    try:
        return rules.clean_questions(raw)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from None


def _shape(rec: dict) -> dict:
    return rules.shape_for_products(rec, principal_mod.tenant_products(rec.get("tenant_id")))


def _with_names(recs: list[dict]) -> list[dict]:
    """Fill a row's display name and course on read (alpha bug 2026-10-20).

    An account student's seal carries no ``candidate`` and an exam linked to a
    course by id carries no ``course`` text, so rows showed "Candidate" and no
    course. Nothing is written: existing rows display correctly as they are.
    Each row also says whether its exam may be compared with past writing
    (``can_compare``, bluebook_rules.can_compare).
    """
    need_user = {
        r["student_id"] for r in recs if r.get("student_id") and not (r.get("candidate") or "")
    }
    users = (
        {u["user_id"]: u for u in _repo().list_users_by_ids(list(need_user))} if need_user else {}
    )
    exams: dict[str, dict | None] = {}
    courses: dict[str, dict | None] = {}
    for r in recs:
        u = users.get(r.get("student_id"))
        if u:
            r["student"] = u.get("name") or u.get("email") or r.get("student")
            r["candidate"] = r["student"]
        eid = r.get("exam_id")
        if eid and eid not in exams:
            exams[eid] = _repo().get_bluebook_exam(eid)
        exam = exams.get(eid)
        if exam and exam.get("tenant_id") != r.get("tenant_id"):
            exam = None
        r["can_compare"] = rules.can_compare(exam)
        if exam and not r.get("course"):
            course = exam.get("course") or ""
            cid = exam.get("course_id")
            if not course and cid:
                if cid not in courses:
                    courses[cid] = _repo().get_bluebook_course(cid)
                c = courses[cid] or {}
                course = c.get("code") or c.get("name") or ""
            r["course"] = course
            if not r.get("exam"):
                r["exam"] = exam.get("title") or ""
    return recs


# ── Bluebook magic-link launch (no-Canvas fallback) ───────────────────────────
# The offline roster_links.py builds one signed launch token per student. This
# endpoint redeems it: it authenticates the bound student (a short session) AND
# issues a proctor attestation, both server-side, so a magic-link sitting is
# authenticated on a real pilot — the same end state as an LTI/Canvas exam
# launch. Sealing records the submission; it joins the student's baseline only
# when a professor approves it (routers/bluebook_baselines.py). Mirrors /lti/launch: the credentials are minted here
# and handed to the browser via localStorage, never left in the distributed URL.
# The link carries only a signed, purpose-built launch token (no session token).


_LAUNCH_INVALID = (
    "This collection link has expired or is not valid. Please ask your teacher for a new one."
)
_LAUNCH_INCOMPLETE = "This collection link is incomplete. Please ask your teacher for a new one."


def _refuse_launch(request: Request, message: str):
    """A browser (which is what opens a launch link) gets a page it can show;
    an API caller gets the usual JSON error."""
    if "text/html" in request.headers.get("accept", ""):
        return _render_launch_error(message)
    raise HTTPException(status_code=400, detail=message)


@router.get("/bluebook/launch")
def bluebook_magic_launch(request: Request, t: str = ""):
    body = student_auth.verify_launch_token(t)
    if not body:
        return _refuse_launch(request, _LAUNCH_INVALID)
    sid = str(body.get("sid") or "")
    tenant = str(body.get("tid") or "")
    exam = str(body.get("exam") or "")
    exam_id = str(body.get("eid") or "")
    name = str(body.get("name") or "")
    if not sid:
        return _refuse_launch(request, _LAUNCH_INCOMPLETE)

    # Record the LMS-style display name only if the operator opted to include it
    # (roster_links --include-name); links are name-free by default (FERPA).
    if name:
        try:
            _repo().set_display_name(sid, name)
        except Exception:
            pass

    ls = {
        # Authenticates the bound student to the isolation middleware so the
        # proctored write to their own id is permitted on a pilot tenant.
        "original_session_token": student_auth.mint_session(
            sid, name, ttl_seconds=_MAGIC_SESSION_TTL
        ),
        "bluebook_student_id": sid,
        "original_tenant": tenant,
        # Authorizes the `proctored` provenance (see _authorize_provenance) —
        # without it the sitting would be downgraded to 'unverified'. Bound to
        # this link, so reopening it cannot buy a second proctored sample.
        "bluebook_proctor_token": student_auth.mint_proctor_attestation(
            sid, exam, sitting="launch:" + hashlib.sha256(t.encode()).hexdigest()
        ),
        "original_products": _launch_products(tenant),
    }
    # A link bound to a stored exam on a course enrols the student on that
    # course, so the student routes (/bluebook/me/exams/...) let them load it.
    # The token is signed by the operator for exactly this student and exam.
    if exam_id:
        stored = _repo().get_bluebook_exam(exam_id)
        if stored and stored.get("tenant_id") == tenant and stored.get("course_id"):
            _repo().put_enrollment(stored["course_id"], sid, tenant)
    _repo().log_audit(
        action="bluebook_magic_launch",
        student_id=sid,
        tenant_id=tenant,
        result="ok",
        details={"exam": exam, "exam_id": exam_id},
    )
    redirect = "/bluebook/"
    # exam_id lets the SPA load the teacher's actual exam (prompt, timing,
    # conditions) instead of the built-in sample; the title alone could not.
    params = {k: v for k, v in {"exam": exam, "exam_id": exam_id, "candidate": name}.items() if v}
    if params:
        redirect = redirect + "?" + urllib.parse.urlencode(params)
    return _render_launch_localstorage(ls, redirect)


# ── Bluebook examinations (secure-exam layer, tenant-scoped) ──────────────────
# Instructor-created exams persist here. Sealed submissions are recorded below;
# they reach /students/{id}/baseline only when a professor approves them
# (routers/bluebook_baselines.py). Scoping mirrors list_students:
# an authenticated non-super principal sees only its tenant; demo sees "demo".


@router.post("/bluebook/exams", status_code=201)
def bluebook_create_exam(body: BluebookCreateExamRequest, request: Request):
    _require_staff(request)
    title = body.title.strip()
    if not title:
        raise HTTPException(status_code=422, detail="title is required")
    tenant = _bluebook_tenant(request)
    if body.course_id:
        course = _repo().get_bluebook_course(body.course_id)
        if course is None or course.get("tenant_id") != tenant:
            raise HTTPException(status_code=422, detail="course_id is not one of your courses")
    opens_at, closes_at = _window(body.opens_at, body.closes_at)
    questions = _questions(body.questions)
    if _self_serve(tenant) and len(_repo().list_bluebook_exams(tenant)) >= rules.MAX_EXAMS:
        raise HTTPException(
            status_code=403,
            detail=f"Free workspaces can hold {rules.MAX_EXAMS} collections. Delete one to add another.",
        )
    conditions, min_words, max_words = _options(
        body.conditions, _int_or(body.minWords, 0), _int_or(body.maxWords, 0)
    )
    rec = {
        "minWords": min_words,
        "maxWords": max_words,
        "conditions": conditions,
        "id": uuid.uuid4().hex[:16],
        "tenant_id": tenant,
        "course_id": body.course_id or None,
        "opens_at": opens_at,
        "closes_at": closes_at,
        "title": title[:200],
        "course": body.course[:80],
        "duration": _int_or(body.duration, 90),
        "prompt": (rules.joined_prompt(questions) if questions else body.prompt)[:8000],
        "questions": questions,
        "status": (body.status or "DRAFT").upper()[:20],
    }
    _repo().put_bluebook_exam(rec)
    _repo().log_audit(action="bluebook_exam_create", tenant_id=tenant, details={"title": title})
    rec["submissions"] = 0
    return rec


@router.get("/bluebook/exams")
def bluebook_list_exams(request: Request):
    # Staff only: exam prompts must not reach students before they sit.
    # Students read their exams through /bluebook/me/exams.
    _require_staff(request)
    scope = _list_scope(request)  # None for operators: all tenants
    exams = _repo().list_bluebook_exams(scope)
    counts = _repo().bluebook_submission_counts_by_exam(scope)
    for e in exams:
        e["submissions"] = counts.get(e["id"], 0)
    return {"exams": exams}


@router.get("/bluebook/exams/{exam_id}")
def bluebook_get_exam(exam_id: str, request: Request):
    # Staff only: exam prompts must not reach students before they sit.
    # Students read their exams through /bluebook/me/exams.
    _require_staff(request)
    rec = _repo().get_bluebook_exam(exam_id)
    if not rec:
        raise HTTPException(status_code=404, detail="exam not found")
    p = getattr(request.state, "principal", None)
    owner = rec.get("tenant_id")
    if p and not p.is_demo and p.role not in principal_mod.SUPER_ROLES and owner != p.tenant_id:
        raise HTTPException(status_code=403, detail="cross-tenant access denied")
    if p and p.is_demo and owner not in (None, principal_mod.DEMO_TENANT):
        raise HTTPException(status_code=403, detail="cross-tenant access denied")
    return rec


def _student_key(body) -> str:
    """The (exam, student) session key: the resolved student id when we have
    one, else a ``cand:``-prefixed candidate label for demo sittings that
    never bound a real student. Truncated to the store's column width."""
    return (body.student_id or (body.candidate and f"cand:{body.candidate}") or "")[:128]


# One submission per student per stored exam. Within one tab a retried seal
# reuses its submission_uuid and gets the first row back (below); two tabs on
# the same exam each mint their own uuid, so without this rule both were
# recorded. The dashboard start route already refused a second sitting with
# the same words (routers/bluebook_accounts.py my_exam_start). Only a
# signed-in student and only a stored exam: staff recording a submission (a
# teacher previewing their own exam) and sample ids behave as before.
_ALREADY_SUBMITTED = "You have already submitted this collection."
# The check and the write happen together, or two seals arriving at the same
# moment could both pass the check. One lock is enough because the app runs
# as a single worker process (render.yaml, T-18).
_ONE_SITTING_LOCK = threading.Lock()


def _student_already_submitted(exam_id: str, student_id: str) -> bool:
    return any(
        s.get("exam_id") == exam_id
        for s in _repo().list_bluebook_submissions_for_student(student_id)
    )


_NOT_OPEN = {
    rules.UPCOMING: "This collection has not opened yet.",
    rules.CLOSED: "This collection is closed.",
}


def only_waiting(student_id: str, enrolled: set[str]) -> bool:
    """A student who joined by link and is still waiting for approval, and
    is on no roster: they are not in the workspace yet, so they see none of
    its collections, not even course-less ones (course_join.py)."""
    return not enrolled and bool(_repo().list_join_requests_for_student(student_id))


def _student_exam_state(exam: dict, sid: str) -> str:
    """The stored exam's state for a signed-in student, after the visibility
    rules /bluebook/me applies (routers/bluebook_accounts.py _visible_exam):
    a draft, an exam on a course the student is not enrolled in, or a
    course-less one while the student only waits for approval, is not
    found. The session and seal routes below used to check only the
    workspace, so a student could pin a sitting on an upcoming exam by hand
    (after which /bluebook/me/exams/{id} showed its prompt and the dashboard
    start skipped its open check), or seal a closed, draft or other-course
    exam."""
    state = rules.exam_state(exam, rules.now_utc())
    if state == rules.DRAFT:
        raise HTTPException(status_code=404, detail="exam not found")
    course_id = exam.get("course_id")
    enrolled = {e["course_id"] for e in _repo().list_enrollments_for_student(sid)}
    if course_id and course_id not in enrolled:
        raise HTTPException(status_code=404, detail="exam not found")
    if not course_id and only_waiting(sid, enrolled):
        raise HTTPException(status_code=404, detail="exam not found")
    return state


@router.post("/bluebook/exams/{exam_id}/session", response_model=BluebookSessionResponse)
def bluebook_start_session(exam_id: str, body: BluebookStartSessionRequest, request: Request):
    """Begin (or resume) a sitting: the first call pins the server deadline;
    every later call returns the same one, so reopening the tab never
    restarts or pauses the clock (exam-day robustness spec §1).

    Callers: either the signed-in student starting/resuming their own
    sitting (session student id must match ``body.student_id``, when
    given), or staff. Previously this route had no auth check at all: an
    anonymous caller could pin the server-side deadline for an arbitrary
    student_id on any exam under the demo tenant (T-65) — same class of
    hole as ``bluebook_record_submission`` below, same fix shape.
    """
    session = None
    try:
        _require_staff(request)
    except HTTPException:
        session = _require_student_session(request)
        if body.student_id and session.get("sid") != body.student_id:
            raise HTTPException(
                status_code=403,
                detail="Session does not match the requested student_id.",
            ) from None
    tenant = _bluebook_tenant(request)
    exam = _repo().get_bluebook_exam(exam_id)
    if exam is None or exam.get("tenant_id") not in (tenant, None):
        raise HTTPException(status_code=404, detail="exam not found")
    # A tab opened after this student sealed is told now, before they write.
    sid = (body.student_id or session.get("sid") or "") if session else ""
    if sid:
        # The sitting is always the signed-in student's own, never a typed name.
        body = body.model_copy(update={"student_id": sid})
    if sid and _student_already_submitted(exam_id, sid):
        raise HTTPException(status_code=409, detail=_ALREADY_SUBMITTED)
    # A student starts only an exam they could start from the dashboard: one
    # they can see, and open, unless their sitting is already under way.
    if sid:
        state = _student_exam_state(exam, sid)
        if state != rules.OPEN and _repo().get_bluebook_session(exam_id, sid) is None:
            raise HTTPException(status_code=409, detail=_NOT_OPEN[state])
    # Phone parking (only if the teacher switched it on): a student's NEW
    # sitting waits for their phone; staff previews and resumed sittings don't.
    if (
        sid
        and rules.phone_park_required(exam)
        and _repo().get_bluebook_session(exam_id, sid) is None
    ):
        phone_park.require_cleared(exam, exam_id, sid)
    if rules.is_timed(exam) and not sid:
        # Staff previews keep the full duration; a student's sitting is
        # clipped to the closing time, as the dashboard start does.
        duration_seconds = max(60, _int_or(exam.get("duration"), 90) * 60)
    else:
        duration_seconds = rules.session_seconds(exam, datetime.now(UTC))
    student_key = _student_key(body)
    if not student_key.strip():
        raise HTTPException(status_code=422, detail="student_id or candidate is required")
    if duration_seconds is None:
        # Untimed and never closes: no deadline to pin, so no session row
        # (a seal with no session is never judged late).
        s = {"started_at": datetime.now(UTC).isoformat(), "deadline_at": None}
    else:
        s = _repo().get_or_create_bluebook_session(exam_id, student_key, tenant, duration_seconds)
    return BluebookSessionResponse(
        exam_id=exam_id,
        started_at=s["started_at"],
        deadline_at=s["deadline_at"],
        server_now=datetime.now(UTC).isoformat(),
        duration_seconds=duration_seconds,
    )


class ExamDraftBody(BaseModel):
    """The student's unsealed writing for one exam, as the booklet holds it."""

    content: str = ""
    answers: list[str] = Field(default_factory=list)
    #: The browser's own save time (ms since the epoch), so a resuming page
    #: can keep whichever copy is newer: this one or the one on the device.
    client_saved_at: int = 0


def _draft_owner(request: Request, exam_id: str) -> tuple[str, str]:
    """(student id, tenant) for the signed-in student's own draft of a stored
    exam in their workspace. Staff are refused: a draft is the student's
    unsealed writing and is never shown to a teacher."""
    try:
        _require_staff(request)
    except HTTPException:
        pass
    else:
        raise HTTPException(status_code=403, detail="Drafts are visible only to the student.")
    session = _require_student_session(request)
    sid = str(session.get("sid") or "")[:128]
    if not sid:
        raise HTTPException(status_code=401, detail="Not signed in.")
    tenant = _bluebook_tenant(request)
    exam = _repo().get_bluebook_exam(exam_id)
    if exam is None or exam.get("tenant_id") not in (tenant, None):
        raise HTTPException(status_code=404, detail="exam not found")
    return sid, tenant


def _draft_out(d: dict | None) -> dict | None:
    if not d:
        return None
    try:
        answers = json.loads(d.get("answers") or "[]")
    except ValueError:
        answers = []
    return {
        "content": d.get("content") or "",
        "answers": [a for a in answers if isinstance(a, str)],
        "client_saved_at": int(d.get("client_saved_at") or 0),
        "updated_at": d.get("updated_at"),
    }


@router.get("/bluebook/exams/{exam_id}/draft")
def bluebook_get_draft(exam_id: str, request: Request):
    """The signed-in student's own unsealed draft of this exam, or null.

    Lets a sitting resume from another browser. Once the exam is sealed the
    draft is gone (and any left over is deleted here), so a sealed exam
    never reopens with text."""
    sid, _tenant = _draft_owner(request, exam_id)
    if _student_already_submitted(exam_id, sid):
        _repo().delete_exam_draft(exam_id, sid)
        return {"draft": None, "submitted": True}
    return {"draft": _draft_out(_repo().get_exam_draft(exam_id, sid)), "submitted": False}


@router.put("/bluebook/exams/{exam_id}/draft")
def bluebook_put_draft(exam_id: str, body: ExamDraftBody, request: Request):
    """Save the signed-in student's unsealed draft (about every 30 seconds and
    when the page is hidden or closed). Refused once the exam is sealed. The
    draft is never scored, never shown to staff and never becomes part of a
    baseline; the sealed submission is the only record that counts."""
    sid, tenant = _draft_owner(request, exam_id)
    if _student_already_submitted(exam_id, sid):
        _repo().delete_exam_draft(exam_id, sid)
        raise HTTPException(status_code=409, detail=_ALREADY_SUBMITTED)
    try:
        answers = rules.clean_answers(body.answers)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    if (
        len(body.content) > rules.MAX_TEXT_CHARS
        or sum(len(a) for a in answers) > rules.MAX_TEXT_CHARS
    ):
        raise HTTPException(status_code=413, detail="Draft is too long.")
    saved = _repo().put_exam_draft(
        exam_id, sid, tenant, body.content, json.dumps(answers), max(0, int(body.client_saved_at))
    )
    return {"saved": True, "updated_at": saved.get("updated_at")}


def _drop_draft_after_seal(exam_id: str | None, student_id: str | None) -> None:
    """A sealed exam keeps no draft. Best effort: a failure here never fails
    the seal, and the next draft read deletes what is left."""
    if not exam_id or not student_id:
        return
    try:
        _repo().delete_exam_draft(str(exam_id), str(student_id)[:128])
    except Exception:
        log.exception("could not delete the draft after sealing %s", exam_id)


@router.post("/bluebook/submissions", status_code=201)
def bluebook_record_submission(body: BluebookRecordSubmissionRequest, request: Request):
    """Record one sat examination.

    Callers: either the signed-in student sealing their own sitting (session
    student id must match ``body.student_id``), or staff. Previously this
    route had no auth check at all — any caller could write a submission
    naming an arbitrary student_id/candidate, including a classmate's.

    A submission stays inside one workspace: it cannot name another
    workspace's exam, and staff cannot name another workspace's student.
    Otherwise a row could be written under the caller's workspace that points
    into someone else's (its text would then be exported with the exam, and a
    professor's approval would write into the other workspace's profile).
    """
    student_caller = False
    try:
        staff = _require_staff(request)
    except HTTPException:
        session = _require_student_session(request)
        student_caller = True
        if body.student_id and session.get("sid") != body.student_id:
            raise HTTPException(
                status_code=403,
                detail="Session does not match the submission's student_id.",
            ) from None
        if session.get("sid"):
            # A student's seal is always recorded as their own. Omitting
            # student_id used to store the row under whatever candidate name
            # was typed, outside the one-sitting rule and late tagging.
            body = body.model_copy(update={"student_id": session["sid"]})
    else:
        if body.student_id:
            try:
                principal_mod.assert_student_access(staff, body.student_id)
            except principal_mod.TenantAccessError:
                raise HTTPException(status_code=403, detail="Cross-tenant access denied.") from None
    tenant = _bluebook_tenant(request)
    # An exam id that is not stored (a sample or launch-link id) is accepted as
    # before; one that is stored must belong to the workspace the row is
    # written to.
    stored_exam = _repo().get_bluebook_exam(str(body.exam_id)) if body.exam_id else None
    if stored_exam and stored_exam.get("tenant_id") not in (tenant, None):
        raise HTTPException(status_code=404, detail="exam not found")
    one_sitting = student_caller and stored_exam is not None and bool(body.student_id)

    # Idempotent sealing (robustness spec §2): a retried seal with the same
    # client submission_uuid returns the prior row instead of writing again.
    if body.submission_uuid:
        prior = _repo().get_bluebook_submission_by_uuid(body.submission_uuid[:64])
        if prior is not None:
            _drop_draft_after_seal(prior.get("exam_id"), prior.get("student_id"))
            return {
                "id": prior["id"],
                "status": prior["status"],
                "late": prior.get("late", 0),
                "duplicate": True,
            }

    # A student seals only an exam they could have sat (see _student_exam_state).
    # One sealed after closing with no sitting on record is kept, never
    # refused (the student's writing is not lost), and marked late.
    sealed_after_close = False
    if one_sitting and _repo().get_bluebook_session(stored_exam["id"], body.student_id) is None:
        state = _student_exam_state(stored_exam, body.student_id)
        if state == rules.UPCOMING:
            raise HTTPException(status_code=409, detail=_NOT_OPEN[state])
        sealed_after_close = state == rules.CLOSED

    def _clamp_pct(v):
        n = _int_or(v, None)
        return None if n is None else max(0, min(100, n))

    try:
        warnings = rules.clean_warnings(body.warnings)
        answers = rules.clean_answers(body.answers)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    text = body.text if body.text is not None else (rules.joined_answers(answers) or None)
    if text is not None and len(text) > rules.MAX_TEXT_CHARS:
        raise HTTPException(status_code=413, detail="Submission text is too long.")
    if sum(len(a) for a in answers) > rules.MAX_TEXT_CHARS:
        raise HTTPException(status_code=413, detail="Submission text is too long.")
    if (
        _self_serve(tenant)
        and _repo().count_bluebook_submissions_since(
            tenant, rules.month_start(rules.now_utc()).isoformat()
        )
        >= rules.MAX_SUBMISSIONS_PER_MONTH
    ):
        raise HTTPException(
            status_code=403,
            detail="This workspace has reached its monthly submission limit.",
        )
    # A tenant without Original never stores Original's readings, whatever a
    # client sends: self-serve workspaces stay out of stylometric profiling.
    # Nor does any student's own seal: the browser it runs in could send whatever
    # mark it liked, so a student's exam is stored as SUBMITTED with no reading.
    keep_reading = not student_caller and "original" in principal_mod.tenant_products(tenant)
    # A client that omits the exam's title or course (a launch link with only
    # an id, an older client) still gets a readable row: take them from the
    # stored exam when it belongs to this workspace.
    if stored_exam and stored_exam.get("tenant_id") != tenant:
        stored_exam = None

    rec = {
        "id": uuid.uuid4().hex[:16],
        "exam_id": (str(body.exam_id) if body.exam_id else None),
        "tenant_id": tenant,
        "text": text,
        "answers": answers,
        "warnings": warnings,
        "student_id": body.student_id[:128],
        "candidate": body.candidate[:120],
        "exam_title": (body.exam_title or (stored_exam or {}).get("title") or "")[:200],
        "course": (body.course or (stored_exam or {}).get("course") or "")[:80],
        "word_count": _int_or(body.word_count, 0),
        "time_min": _int_or(body.time_min, 0),
        "stylometric": _clamp_pct(body.stylometric) if keep_reading else None,
        "ai_score": _clamp_pct(body.ai_score) if keep_reading else None,
        "status": "SUBMITTED" if student_caller else (body.status or "SUBMITTED").upper()[:20],
    }
    rec["submission_uuid"] = body.submission_uuid[:64] if body.submission_uuid else None
    # Late tagging: against this sitting's server-pinned deadline. With no
    # session row (degrade-open client start) only a seal after the exam
    # closed is judged late (sealed_after_close, above).
    rec["late"] = 1 if sealed_after_close else 0
    if rec["exam_id"]:
        student_key = _student_key(body)
        sess = _repo().get_bluebook_session(rec["exam_id"], student_key) if student_key else None
        if sess:
            deadline = datetime.fromisoformat(sess["deadline_at"])
            if datetime.now(UTC) > deadline + timedelta(seconds=300):
                rec["late"] = 1
    with _ONE_SITTING_LOCK if one_sitting else contextlib.nullcontext():
        if one_sitting and _student_already_submitted(rec["exam_id"], rec["student_id"]):
            raise HTTPException(status_code=409, detail=_ALREADY_SUBMITTED)
        try:
            _repo().put_bluebook_submission(rec)
        except Exception as e:
            # A racing replay: two requests carrying the same client submission_uuid
            # can both pass the `prior is None` check above, then race to insert —
            # the loser hits the unique index/constraint on submission_uuid. SQLite
            # raises sqlite3.IntegrityError directly; Postgres (via SQLAlchemy) raises
            # sqlalchemy.exc.IntegrityError. sqlalchemy is imported lazily here
            # (not at module top) so a SQLite-only deployment never pays for
            # importing it just to check an exception type it will never see —
            # get_repository() applies the same lazy-import discipline for the
            # same reason.
            is_uuid_conflict = isinstance(e, sqlite3.IntegrityError)
            if not is_uuid_conflict:
                try:
                    from sqlalchemy.exc import IntegrityError as _SAIntegrityError
                except ImportError:
                    _SAIntegrityError = ()
                is_uuid_conflict = isinstance(e, _SAIntegrityError)
            if is_uuid_conflict and rec["submission_uuid"]:
                prior = _repo().get_bluebook_submission_by_uuid(rec["submission_uuid"])
                if prior is not None:
                    return {
                        "id": prior["id"],
                        "status": prior["status"],
                        "late": prior.get("late", 0),
                        "duplicate": True,
                    }
            raise
    _drop_draft_after_seal(rec["exam_id"], rec["student_id"])
    _repo().log_audit(
        action="bluebook_submission",
        tenant_id=tenant,
        student_id=rec["student_id"],
        details={
            "exam_id": rec["exam_id"],
            "late": rec["late"],
            "warnings": len(warnings),
        },
    )
    return {"id": rec["id"], "status": rec["status"], "late": rec["late"]}


@router.get("/bluebook/submissions")
def bluebook_list_submissions(request: Request):
    # Staff only: a signed-in student previously got the whole institution's
    # submissions and integrity scores from this list.
    _require_staff(request)
    subs = _repo().list_bluebook_submissions(_list_scope(request))
    return {"submissions": [_shape(s) for s in _with_names(subs)]}


@router.get("/bluebook/submissions/{submission_id}")
def bluebook_get_submission(submission_id: str, request: Request):
    """One submission with its sealed text and warnings (staff, own tenant)."""
    _require_staff(request)
    rec = _repo().get_bluebook_submission(submission_id)
    if rec is None or not _can_touch(request, rec.get("tenant_id")):
        raise HTTPException(status_code=404, detail="submission not found")
    exam = _repo().get_bluebook_exam(rec["exam_id"]) if rec.get("exam_id") else None
    rec["questions"] = (exam or {}).get("questions") or []
    return _shape(_with_names([rec])[0])


def began(rec: dict) -> datetime:
    """When this paper's student started it, or handed it in when no start is
    on record (an untimed collection keeps none)."""
    sid, exam_id = rec.get("student_id"), rec.get("exam_id")
    sitting = _repo().get_bluebook_session(exam_id, sid[:128]) if sid and exam_id else None
    return rules.parse_instant((sitting or {}).get("started_at") or rec["created_at"])


def goal_for(rec: dict, mine: list[dict]) -> dict | None:
    """The goal this paper was written with (original/next_time.py)."""
    return next_time.carried(rec, mine, _repo().get_bluebook_exam, began(rec))


def _goal_out(rec: dict, mine: list[dict]) -> dict | None:
    """The same, as the teacher sees it beside the paper."""
    goal = goal_for(rec, mine)
    if goal is None:
        return None
    source = next((s for s in mine if s["id"] == goal["from"]), {})
    tried = rec.get("goal_tried")
    return {
        **goal,
        "exam": source.get("exam") or "",
        "created_at": source.get("created_at"),
        "tried": {k: tried[k] for k in ("part", "start", "end")} if tried else None,
        "answer": (rec.get("goal_answer") or {}).get("answer"),
    }


@router.get("/bluebook/submissions/{submission_id}/earlier")
def bluebook_earlier_work(submission_id: str, request: Request):
    """The last comment this student was given before this paper, the goal
    they were asked to try in it, and their other papers from the same school year (staff, own tenant, read only)."""
    staff = _require_staff(request)
    rec = _repo().get_bluebook_submission(submission_id)
    if rec is None or not _can_touch(request, rec.get("tenant_id")):
        raise HTTPException(status_code=404, detail="submission not found")
    sid = rec.get("student_id")
    mine = _repo().list_bluebook_submissions_for_student(sid) if sid else []
    past = last_comment.earlier_papers(rec, mine)
    last = next((s for s in past if (s.get("feedback") or "").strip()), None)
    handed_in = rules.parse_instant(rec["created_at"])
    since = last_comment.school_year_start(handed_in)
    others = [s for s in past if s is not last and rules.parse_instant(s["created_at"]) >= since]
    _with_names(([last] if last else []) + others)
    out = {
        "last_comment": None,
        "goal": _goal_out(rec, mine),
        "papers": [last_comment.row(s, staff.user_id) for s in others],
    }
    if last:
        exam_id = rec.get("exam_id")
        sitting = _repo().get_bluebook_session(exam_id, sid[:128]) if exam_id else None
        started = rules.parse_instant((sitting or {}).get("started_at"))
        exam = _repo().get_bluebook_exam(last["exam_id"]) if last.get("exam_id") else None
        out["last_comment"] = {
            **last_comment.row(last, staff.user_id),
            "seen": last_comment.seen(last, exam, started, handed_in),
        }
    return out


@router.put("/bluebook/submissions/{submission_id}/goal-answer")
def bluebook_goal_answer(submission_id: str, body: GoalAnswerRequest, request: Request):
    """The teacher's yes, partly or not yet to the goal this paper was
    written with. The student sees it once results are released."""
    staff = _require_staff(request)
    rec = _repo().get_bluebook_submission(submission_id)
    if rec is None or not _can_touch(request, rec.get("tenant_id")):
        raise HTTPException(status_code=404, detail="submission not found")
    sid = rec.get("student_id")
    mine = _repo().list_bluebook_submissions_for_student(sid) if sid else []
    goal = goal_for(rec, mine)
    if goal is None:
        raise HTTPException(status_code=409, detail="This paper was not written with a goal.")
    value = (
        {**goal, "answer": body.answer, "by": staff.user_id, "at": rules.now_utc().isoformat()}
        if body.answer
        else None
    )
    _repo().set_bluebook_next_time(submission_id, "goal_answer", value)
    _repo().log_audit(
        action="bluebook_goal_answer",
        tenant_id=rec.get("tenant_id"),
        student_id=sid,
        actor=staff.user_id,
        details={"submission_id": submission_id, "answer": body.answer},
    )
    return {"goal": _goal_out({**rec, "goal_answer": value}, mine)}


@router.patch("/bluebook/submissions/{submission_id}/feedback")
def bluebook_submission_feedback(
    submission_id: str, body: SubmissionFeedbackRequest, request: Request
):
    """Record a teacher's mark and comment. Students see them only after
    the exam's results are released (POST /bluebook/exams/{id}/release)."""
    staff = _require_staff(request)
    rec = _repo().get_bluebook_submission(submission_id)
    if rec is None or not _can_touch(request, rec.get("tenant_id")):
        raise HTTPException(status_code=404, detail="submission not found")
    mark = (body.mark or "").strip()
    feedback = (body.feedback or "").strip()
    if len(mark) > rules.MAX_MARK_CHARS:
        raise HTTPException(
            status_code=422, detail=f"mark must be at most {rules.MAX_MARK_CHARS} characters"
        )
    if len(feedback) > rules.MAX_FEEDBACK_CHARS:
        raise HTTPException(status_code=422, detail="feedback is too long")
    goal = None if body.next_goal is None else body.next_goal.strip()
    if goal and len(goal) > next_time.MAX_GOAL_CHARS:
        raise HTTPException(
            status_code=422, detail=f"a goal must be at most {next_time.MAX_GOAL_CHARS} characters"
        )
    _repo().set_bluebook_submission_feedback(
        submission_id, mark or None, feedback or None, staff.user_id
    )
    # Only a change of words is a new goal: marking again keeps its date.
    if goal is not None and goal != (rec.get("next_goal") or {}).get("text", ""):
        _repo().set_bluebook_next_time(
            submission_id,
            "next_goal",
            {"text": goal, "at": rules.now_utc().isoformat()} if goal else None,
        )
    _repo().log_audit(
        action="bluebook_feedback",
        tenant_id=rec.get("tenant_id"),
        student_id=rec.get("student_id") or None,
        actor=staff.user_id,
        details={"submission_id": submission_id, "marked": bool(mark), "commented": bool(feedback)},
    )
    # Named like the list and detail routes: the reader merges this reply into
    # the submission it shows, so a bare row turned an account student's name
    # into "Candidate" on the reader and its print sheet after saving a mark.
    return _shape(_with_names([_repo().get_bluebook_submission(submission_id)])[0])


def _set_release(exam_id: str, request: Request, released: bool) -> dict:
    staff = _require_staff(request)
    rec = _owned_exam(exam_id, request)
    rec["results_released_at"] = rules.now_utc().isoformat() if released else None
    _repo().put_bluebook_exam(rec)
    _repo().log_audit(
        action="bluebook_results_release" if released else "bluebook_results_unrelease",
        tenant_id=rec.get("tenant_id"),
        actor=staff.user_id,
        details={"exam_id": exam_id},
    )
    return _repo().get_bluebook_exam(exam_id)


@router.post("/bluebook/exams/{exam_id}/release")
def bluebook_release_results(exam_id: str, request: Request):
    """Show students their marks and feedback for this exam."""
    return _set_release(exam_id, request, True)


@router.post("/bluebook/exams/{exam_id}/unrelease")
def bluebook_unrelease_results(exam_id: str, request: Request):
    """Hide marks and feedback from students again."""
    return _set_release(exam_id, request, False)


@router.get("/bluebook/exams/{exam_id}/export")
def bluebook_export_exam(exam_id: str, request: Request):
    """CSV of every submission for one exam, text included (staff)."""
    _require_staff(request)
    exam = _owned_exam(exam_id, request)
    subs = _exam_submissions(exam)
    ids = [s["student_id"] for s in subs if s.get("student_id")]
    people = {u["user_id"]: u for u in _repo().list_users_by_ids(ids)}
    body = rules.submissions_csv(subs, people)
    _repo().log_audit(
        action="bluebook_export",
        tenant_id=exam.get("tenant_id"),
        details={"exam_id": exam_id, "rows": len(subs)},
    )
    safe = "".join(c if c.isalnum() else "-" for c in (exam.get("title") or "exam"))[:60]
    return Response(
        content=body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{safe or "exam"}.csv"'},
    )


@router.patch("/bluebook/exams/{exam_id}")
def bluebook_update_exam(exam_id: str, body: BluebookUpdateExamRequest, request: Request):
    """Partial update. Only fields present in the body change; null clears
    course_id / opens_at / closes_at."""
    _require_staff(request)
    rec = _owned_exam(exam_id, request)
    sent = body.model_fields_set
    if "title" in sent:
        title = (body.title or "").strip()
        if not title:
            raise HTTPException(status_code=422, detail="title is required")
        rec["title"] = title[:200]
    if "course" in sent:
        rec["course"] = (body.course or "")[:80]
    if "duration" in sent:
        rec["duration"] = _int_or(body.duration, 90)
    if "minWords" in sent:
        rec["minWords"] = _int_or(body.minWords, 0)
    if "maxWords" in sent:
        rec["maxWords"] = _int_or(body.maxWords, 0)
    if "prompt" in sent:
        rec["prompt"] = (body.prompt or "")[:8000]
        rec["questions"] = []
    if "questions" in sent:
        rec["questions"] = _questions(body.questions)
        rec["prompt"] = rules.joined_prompt(rec["questions"])[:8000]
    if "conditions" in sent:
        rec["conditions"] = body.conditions if isinstance(body.conditions, dict) else {}
    if "status" in sent:
        rec["status"] = (body.status or "DRAFT").upper()[:20]
    if sent & {"conditions", "minWords", "maxWords"}:
        rec["conditions"], rec["minWords"], rec["maxWords"] = _options(
            rec.get("conditions"), rec.get("minWords"), rec.get("maxWords")
        )
    if "course_id" in sent:
        if body.course_id:
            course = _repo().get_bluebook_course(body.course_id)
            if course is None or course.get("tenant_id") != rec.get("tenant_id"):
                raise HTTPException(status_code=422, detail="course_id is not one of your courses")
        rec["course_id"] = body.course_id or None
    if "opens_at" in sent or "closes_at" in sent:
        rec["opens_at"], rec["closes_at"] = _window(
            body.opens_at if "opens_at" in sent else rec.get("opens_at"),
            body.closes_at if "closes_at" in sent else rec.get("closes_at"),
        )
    _repo().put_bluebook_exam(rec)
    _repo().log_audit(
        action="bluebook_exam_update",
        tenant_id=rec.get("tenant_id"),
        details={"exam_id": exam_id, "fields": sorted(sent)},
    )
    return _repo().get_bluebook_exam(exam_id)


@router.delete("/bluebook/exams/{exam_id}")
def bluebook_delete_exam(exam_id: str, request: Request):
    """Delete an exam nobody has sat yet. With submissions it is a 409:
    close or archive it instead, so no student's work is orphaned."""
    _require_staff(request)
    rec = _owned_exam(exam_id, request)
    if _repo().list_bluebook_submissions_for_exam(exam_id):
        raise HTTPException(
            status_code=409,
            detail="This collection has submissions. Set its status to Closed instead.",
        )
    _repo().delete_bluebook_exam(exam_id)
    _repo().log_audit(
        action="bluebook_exam_delete", tenant_id=rec.get("tenant_id"), details={"exam_id": exam_id}
    )
    return {"deleted": exam_id}


@router.post("/bluebook/courses", status_code=201)
def bluebook_create_course(body: BluebookCreateCourseRequest, request: Request):
    _require_staff(request)
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="course name is required")
    tenant = _bluebook_tenant(request)
    rec = {
        "id": uuid.uuid4().hex[:16],
        "tenant_id": tenant,
        "code": body.code[:40],
        "name": name[:160],
        "term": body.term[:60],
        "status": (body.status or "ACTIVE").upper()[:20],
    }
    _repo().put_bluebook_course(rec)
    _repo().log_audit(
        action="bluebook_course_create", tenant_id=tenant, details={"code": rec["code"]}
    )
    return {**rec, "active": rec["status"] == "ACTIVE", "students": 0, "exams": 0}


@router.get("/bluebook/courses")
def bluebook_list_courses(request: Request):
    _require_staff(request)
    scope = _list_scope(request)
    courses = _repo().list_bluebook_courses(scope)
    students = _repo().enrollment_counts_by_course(scope)
    exams: dict[str, int] = {}
    for e in _repo().list_bluebook_exams(scope):
        if e.get("course_id"):
            exams[e["course_id"]] = exams.get(e["course_id"], 0) + 1
    for c in courses:
        c["students"] = students.get(c["id"], 0)
        c["exams"] = exams.get(c["id"], 0)
    return {"courses": courses}


@router.patch("/bluebook/courses/{course_id}")
def bluebook_update_course(course_id: str, body: BluebookUpdateCourseRequest, request: Request):
    _require_staff(request)
    rec = _owned_course(course_id, request)
    sent = body.model_fields_set
    if "name" in sent:
        name = (body.name or "").strip()
        if not name:
            raise HTTPException(status_code=422, detail="course name is required")
        rec["name"] = name[:160]
    if "code" in sent:
        rec["code"] = (body.code or "")[:40]
    if "term" in sent:
        rec["term"] = (body.term or "")[:60]
    if "status" in sent:
        rec["status"] = (body.status or "ACTIVE").upper()[:20]
    _repo().put_bluebook_course(rec)
    _repo().log_audit(
        action="bluebook_course_update",
        tenant_id=rec.get("tenant_id"),
        details={"course_id": course_id, "fields": sorted(sent)},
    )
    return _repo().get_bluebook_course(course_id)


@router.delete("/bluebook/courses/{course_id}")
def bluebook_delete_course(course_id: str, request: Request):
    """Delete a course and its roster. Refused (409) while any exam still
    belongs to it; students' accounts and past submissions are kept."""
    _require_staff(request)
    rec = _owned_course(course_id, request)
    if any(
        e.get("course_id") == course_id for e in _repo().list_bluebook_exams(rec.get("tenant_id"))
    ):
        raise HTTPException(
            status_code=409,
            detail="Collections still belong to this course. Move or delete them first.",
        )
    _repo().delete_bluebook_course(course_id)
    _repo().log_audit(
        action="bluebook_course_delete",
        tenant_id=rec.get("tenant_id"),
        details={"course_id": course_id},
    )
    return {"deleted": course_id}
