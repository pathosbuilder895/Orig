"""Past papers a student shares from their Collections account (2026-10 alpha).

A student who has old papers of their own can share them here instead of
emailing them to the teacher. Nothing a student shares is scored, read for
features, or added to their writing baseline on upload: it waits as
``pending`` until a teacher approves or declines it. Approval goes through
the existing baseline-write handler (validation, replay guard, drift gate and
audit unchanged), at the self-upload provenance ``unverified`` -- a shared
paper is not supervised writing, so it never carries supervised trust. Only
approved papers enter the baseline, so only they count toward the
minimum-baseline gate (``min_baseline_samples``).

The student side returns titles and review status only -- never a score,
feature, drift reading or baseline count (#288/#290). A paper the drift gate
kept out after approval is ``held`` for the teacher and shows the student
"pending", since the reason is a score-derived reading.

An approval can be undone (2026-11 alpha, four-paper design): the sample the
approval added comes back out of the baseline and the paper is pending again,
so the teacher can approve it later or keep it aside as a held-out paper.
Nothing else in the baseline, and no exam or submission, is touched.

``baseline_source`` records whether the paper is a whole paper
(``independent``) or a section of a longer one (``split``, with
``parent_title``), so calibration can keep split-derived baselines apart
(scripts/alpha/batch_score_alpha.py reads it from the staff list).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from pydantic import ValidationError

from .. import principal as principal_mod
from ..features.matter import without_page_breaks
from ..near_copies import SAME_PAPER, shared_share, word_runs
from ..schemas import AddSampleRequest
from ..upload_utils import read_upload, strip_upload, text_digest
from ._shared import _bluebook_tenant, _repo, _require_staff
from .baseline_records import Removed, take_out
from .bluebook import _can_touch, only_waiting
from .bluebook_accounts import _require_student
from .language_guard import require_language_model
from .near_copy_gate import Choice, NearCopyRefused
from .students_baseline import _hashes_from_samples
from .students_baseline import add_paper as add_baseline

router = APIRouter()

RECEIVED = "Received — your teacher will review it."
ALMOST_THE_SAME = (
    "This looks like a paper you or your teacher already gave. Please share a different paper."
)
NOT_AVAILABLE = "Sharing past papers isn't available in this workspace."
MAX_TEXT_CHARS = 200_000  # AddSampleRequest.text's own cap
MIN_WORDS = 20
MAX_TITLE = 200
MAX_PER_DAY = 20
SOURCES = ("independent", "split")
# What the student is shown for each stored status. "held" (the drift gate
# kept an approved paper out) is a score-derived outcome: the student sees
# it as still waiting for the teacher.
_STUDENT_STATUS = {
    "pending": "pending",
    "held": "pending",
    "approved": "approved",
    "declined": "declined",
}


def _has_original(tenant_id: str | None) -> bool:
    return "original" in principal_mod.tenant_products(tenant_id)


def _sha(text: str) -> str:
    """Duplicate-check hash: page markers dropped (``upload_utils``)."""
    return text_digest(text)


def _student_view(rec: dict) -> dict:
    return {
        "paper_id": rec["paper_id"],
        "title": rec["title"],
        "status": _STUDENT_STATUS.get(rec["status"], "pending"),
        "shared_at": rec.get("created_at"),
        "is_section": rec.get("baseline_source") == "split",
        "section_of": rec.get("parent_title") or None,
    }


def _own_papers(p) -> list[dict]:
    return [_student_view(r) for r in _repo().list_past_papers(p.tenant_id, p.user_id)]


def _truthy(value: str | None) -> bool:
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


# ── Student ───────────────────────────────────────────────────────────────────


@router.get("/bluebook/me/papers")
def my_past_papers(request: Request):
    """The signed-in student's own shared papers: title and review status only."""
    p = _require_student(request)
    return {"enabled": _has_original(p.tenant_id), "papers": _own_papers(p)}


@router.post("/bluebook/me/papers", status_code=201)
def share_past_paper(
    request: Request,
    file: UploadFile | None = File(None),
    text: str = Form(""),
    title: str = Form(""),
    is_section: str = Form(""),
    parent_title: str = Form(""),
):
    """Share one past paper (a PDF, DOCX or TXT file, or pasted text) for the
    teacher to review. Stored as pending; never scored."""
    p = _require_student(request)
    if not _has_original(p.tenant_id):
        raise HTTPException(status_code=403, detail=NOT_AVAILABLE)
    enrolled = {e["course_id"] for e in _repo().list_enrollments_for_student(p.user_id)}
    if only_waiting(p.user_id, enrolled):
        raise HTTPException(
            status_code=403,
            detail="You can share papers once your teacher has approved you for the course.",
        )

    pasted = (text or "").strip()
    filename = report = None
    if file is not None and file.filename:
        if pasted:
            raise HTTPException(
                status_code=422, detail="Choose a file or paste the text, not both."
            )
        filename = file.filename[:200]
        raw = file.file.read()
        try:
            body, report = read_upload(raw, filename)
        except ValueError:
            raise HTTPException(
                status_code=422,
                detail="We could not read that file. Use a PDF, DOCX or TXT file, or paste the text.",
            ) from None
        body = strip_upload(body)  # keeps a PDF's or a .docx's tag, and a first fact line
    else:
        body = pasted
    if not body:
        raise HTTPException(status_code=422, detail="Add a file or paste the text of your paper.")
    if len(without_page_breaks(body)) > MAX_TEXT_CHARS:  # page markers do not count
        raise HTTPException(status_code=413, detail="This paper is too long to share here.")
    words = len(body.split())
    if words < MIN_WORDS:
        raise HTTPException(
            status_code=422, detail=f"This paper is too short. Share at least {MIN_WORDS} words."
        )

    section = _truthy(is_section)
    parent = (parent_title or "").strip()[:MAX_TITLE]
    if section and not parent:
        raise HTTPException(
            status_code=422, detail="Name the longer paper this section comes from."
        )
    label = (title or "").strip()[:MAX_TITLE]
    if not label:
        label = (filename.rsplit(".", 1)[0] if filename else "") or "Untitled paper"

    since = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    if _repo().count_past_papers_since(p.user_id, since) >= MAX_PER_DAY:
        raise HTTPException(
            status_code=429,
            detail="You have shared a lot of papers today. Please try again tomorrow.",
        )
    digest = _sha(body)
    own = _repo().list_past_papers(p.tenant_id, p.user_id)
    if any(_sha(r["text"]) == digest for r in own):
        raise HTTPException(status_code=409, detail="You have already shared this paper.")
    # Almost a paper they shared before (a declined one may be sent again,
    # corrected) or one already on file. 30% to 65% alike is for the teacher.
    runs = word_runs(body)
    on_file = _repo().get(p.user_id)
    earlier = [r["text"] for r in own if r["status"] != "declined"]
    earlier += [s.text or "" for s in on_file.samples] if on_file is not None else []
    if any(shared_share(runs, word_runs(t)) >= SAME_PAPER for t in earlier):
        raise HTTPException(status_code=409, detail=ALMOST_THE_SAME)

    rec = {
        "paper_id": uuid.uuid4().hex[:16],
        "tenant_id": p.tenant_id,
        "student_id": p.user_id,
        "title": label,
        "text": body,
        "word_count": words,
        "filename": filename,
        "baseline_source": "split" if section else "independent",
        "parent_title": parent if section else None,
        "status": "pending",
    }
    _repo().put_past_paper(rec)
    _repo().log_audit(
        action="past_paper_shared",
        student_id=p.user_id,
        tenant_id=p.tenant_id,
        actor=p.user_id,
        details={"paper_id": rec["paper_id"], "baseline_source": rec["baseline_source"]},
    )
    out = {"message": RECEIVED, "papers": _own_papers(p)}
    if report is not None:  # what was read of the file, and what was not
        out["read_report"] = report.as_dict()
    return out


# ── Teacher ───────────────────────────────────────────────────────────────────


def _staff_view(rec: dict, names: dict[str, dict]) -> dict:
    who = names.get(rec["student_id"]) or {}
    return {
        "paper_id": rec["paper_id"],
        "student_id": rec["student_id"],
        "student": who.get("name") or who.get("email") or "",
        "title": rec["title"],
        "word_count": rec["word_count"],
        "filename": rec.get("filename"),
        "baseline_source": rec.get("baseline_source") or "independent",
        "parent_title": rec.get("parent_title"),
        "status": rec["status"],
        "shared_at": rec.get("created_at"),
        "reviewed_at": rec.get("reviewed_at"),
        "text_sha256": _sha(rec["text"]),
    }


def _names(rows: list[dict]) -> dict[str, dict]:
    ids = sorted({r["student_id"] for r in rows})
    return {u["user_id"]: u for u in _repo().list_users_by_ids(ids)} if ids else {}


def _owned_paper(paper_id: str, request: Request) -> dict:
    _require_staff(request)
    rec = _repo().get_past_paper(paper_id)
    if rec is None or not _can_touch(request, rec.get("tenant_id")):
        raise HTTPException(status_code=404, detail="paper not found")
    # The student must belong to the paper's own workspace (a scoped id),
    # and be one the caller may act on.
    if principal_mod.tenant_of(rec["student_id"]) != rec["tenant_id"]:
        raise HTTPException(status_code=404, detail="paper not found")
    try:
        principal_mod.assert_student_access(request.state.principal, rec["student_id"])
    except principal_mod.TenantAccessError:
        raise HTTPException(status_code=404, detail="paper not found") from None
    if not _has_original(rec["tenant_id"]):
        raise HTTPException(status_code=403, detail=NOT_AVAILABLE)
    return rec


def _actor(request: Request) -> str:
    return getattr(request.state.principal, "user_id", "") or ""


@router.get("/bluebook/past-papers")
def list_shared_papers(request: Request, status: str = "", student_id: str = ""):
    """Every paper students in this workspace have shared, newest first."""
    _require_staff(request)
    tenant = _bluebook_tenant(request)
    rows = _repo().list_past_papers(tenant, student_id or None)
    if status:
        rows = [r for r in rows if r["status"] == status]
    names = _names(rows)
    return {"papers": [_staff_view(r, names) for r in rows]}


@router.get("/bluebook/past-papers/{paper_id}")
def read_shared_paper(paper_id: str, request: Request):
    """One shared paper with its text, for the teacher to read before deciding."""
    rec = _owned_paper(paper_id, request)
    return {**_staff_view(rec, _names([rec])), "text": rec["text"]}


@router.post("/bluebook/past-papers/{paper_id}/approve")
def approve_shared_paper(
    paper_id: str,
    request: Request,
    near_copy: Choice | None = None,
    replace_text_sha256: Annotated[list[str] | None, Query()] = None,
):
    """Add the paper to the student's baseline (as a self-upload). A near copy
    of a paper on file is a 409 with ``near_copy`` and the paper keeps waiting
    (``near_copy_gate``)."""
    rec = _owned_paper(paper_id, request)
    if rec["status"] == "approved":
        return {"paper_id": paper_id, "status": "approved"}
    if rec["status"] == "declined":
        raise HTTPException(status_code=409, detail="This paper was declined.")
    require_language_model()  # the paper keeps waiting
    created = str(rec.get("created_at") or "")[:10]
    try:
        req = AddSampleRequest(
            text=rec["text"],
            provenance="unverified",
            assignment=rec["title"],
            submitted_at=created,
            submission_uuid=f"past_paper_{rec['paper_id']}",
            near_copy=near_copy,
            replace_text_sha256=replace_text_sha256 or [],
        )
    except ValidationError:
        raise HTTPException(status_code=422, detail="This paper is too long to add.") from None
    status = "approved"
    added = False
    drift = None
    try:
        out = add_baseline(rec["student_id"], req, request)
        # Skipped when the text is already in the baseline (the replay guard):
        # this approval wrote nothing, so it stands behind no sample
        # (approved_papers.py counts only approvals that wrote one).
        added = not (isinstance(out, dict) and out.get("skipped"))
        drift = out.get("drift") if isinstance(out, dict) else None
    except NearCopyRefused as exc:
        return exc.response()
    except HTTPException as exc:
        if exc.status_code not in (202, 409):  # drift gate: hold for review
            raise
        status = "held"
    _repo().set_past_paper_status(paper_id, status, _actor(request))
    _repo().log_audit(
        action="past_paper_approve",
        student_id=rec["student_id"],
        tenant_id=rec["tenant_id"],
        actor=_actor(request),
        result=status,
        details={
            "paper_id": paper_id,
            "baseline_source": rec.get("baseline_source"),
            "added": added,
        },
    )
    body = {"paper_id": paper_id, "status": status}
    # DRIFT_GATE=advisory: added, but the check found it unlike the others.
    if (drift or {}).get("recommendation", "accept") != "accept":
        body["drift"] = drift
    return body


@router.post("/bluebook/past-papers/{paper_id}/decline")
def decline_shared_paper(paper_id: str, request: Request):
    """Leave the paper out of the baseline."""
    rec = _owned_paper(paper_id, request)
    if rec["status"] == "approved":
        raise HTTPException(
            status_code=409,
            detail="This paper is already in the baseline. Remove it from the student's reference papers instead.",
        )
    _repo().set_past_paper_status(paper_id, "declined", _actor(request))
    _repo().log_audit(
        action="past_paper_decline",
        student_id=rec["student_id"],
        tenant_id=rec["tenant_id"],
        actor=_actor(request),
        details={"paper_id": paper_id},
    )
    return {"paper_id": paper_id, "status": "declined"}


def _approval_indices(state, rec: dict) -> list[int]:
    """Indices of the baseline samples this paper's approval added, highest
    first so they can be popped in order. A sample matches only when it has
    the paper's exact text, the self-upload provenance and the paper's title
    as its assignment -- the three things the approval wrote -- so a sealed
    exam or a teacher-added paper that happens to share the text is never
    taken out with it."""
    digest = _sha(rec["text"])
    return [
        i
        for i in range(len(state.samples) - 1, -1, -1)
        if state.samples[i].provenance == "unverified"
        and (state.samples[i].assignment or "") == rec["title"]
        and digest in _hashes_from_samples([state.samples[i]])
    ]


@router.post("/bluebook/past-papers/{paper_id}/unapprove")
def unapprove_shared_paper(paper_id: str, request: Request):
    """Undo an approval: take the paper back out of the student's baseline
    and leave it waiting for approval again. Safe to repeat: a paper that is
    already pending stays pending and nothing is removed."""
    rec = _owned_paper(paper_id, request)
    if rec["status"] == "pending":
        return {"paper_id": paper_id, "status": "pending", "removed": 0}
    if rec["status"] != "approved":
        raise HTTPException(
            status_code=409,
            detail="This paper is not in the baseline, so there is nothing to undo.",
        )
    state = _repo().get(rec["student_id"])
    indices = _approval_indices(state, rec) if state is not None else []
    audit = {
        "action": "past_paper_unapprove",
        "tenant_id": rec["tenant_id"],
        "actor": _actor(request),
        "result": "pending",
    }
    removed = Removed()
    if indices:
        # _approval_indices matches by text, title and provenance, all of which
        # another approval's sample can share (a take-home whose exam title
        # equals this paper's title, another shared paper with the same title
        # and text), so approved_papers undoes any approval whose sample went
        # with it, as for DELETE .../baseline.
        _, removed = take_out(
            rec["student_id"],
            lambda current: _approval_indices(current, rec),
            details={"paper_id": paper_id},
            **audit,
        )
    if not removed.count:
        _repo().log_audit(
            student_id=rec["student_id"],
            details={"paper_id": paper_id, "samples_removed": 0, "text_hashes": []},
            **audit,
        )
    _repo().set_past_paper_status(paper_id, "pending", _actor(request))
    return {"paper_id": paper_id, "status": "pending", "removed": removed.count}
