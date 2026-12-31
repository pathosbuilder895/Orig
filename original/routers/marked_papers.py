"""Mark a collection by hand on a tablet, and bring the marked pages back.

- ``GET  /bluebook/exams/{id}/marking-pdf``: every sealed paper as one PDF.
- ``POST /bluebook/exams/{id}/marked-papers/check``: whose page is whose in a
  marked PDF. Saves nothing.
- ``POST /bluebook/exams/{id}/marked-papers``: the same PDF again, with the
  pages the teacher confirmed for each paper. Each paper keeps only its own.
- ``GET / DELETE /bluebook/submissions/{id}/marked-paper``: staff.
- ``GET  /bluebook/me/submissions/{id}/marked-paper``: the student's own, once
  results are released.

The uploaded PDF itself is never stored, handwriting is never read, and no
score or writing profile sees any of it. See ``original/marking_pdf.py``.
"""

from __future__ import annotations

import json
import threading

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response

from .. import marking_pdf
from ._shared import _exam_submissions, _repo, _require_staff
from .bluebook import _can_touch, _owned_exam, _with_names
from .bluebook_accounts import _require_student

router = APIRouter()

MAX_PAPER_BYTES = 4 * 1024 * 1024
# Marked pages live in the database and in every backup of it.
MAX_WORKSPACE_BYTES = 60 * 1024 * 1024

# Taking a PDF apart is the most memory one request here uses, and the pilot
# has one small server: these wait for each other.
_ONE_AT_A_TIME = threading.Lock()


def _pdf(content: bytes, filename: str) -> Response:
    return Response(
        content=content,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}.pdf"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


def _safe(title: str | None) -> str:
    kept = "".join(c if c.isascii() and c.isalnum() else "-" for c in title or "")[:60].strip("-")
    return kept or "collection"


def _read(file: UploadFile | None) -> bytes:
    if file is None:
        raise HTTPException(status_code=422, detail="Choose the marked PDF.")
    return file.file.read()


def _papers(exam_id: str, request: Request) -> tuple[dict, list[dict], list[str]]:
    exam = _owned_exam(exam_id, request)
    subs = _exam_submissions(exam)
    if not subs:
        raise HTTPException(status_code=409, detail="Nobody has submitted to this collection yet.")
    return exam, subs, exam.get("questions") or []


@router.get("/bluebook/exams/{exam_id}/marking-pdf")
def marking_pdf_download(exam_id: str, request: Request, names: bool = False):
    """The whole class as one PDF, with page codes and a wide margin."""
    staff = _require_staff(request)
    exam, subs, questions = _papers(exam_id, request)
    if names:
        subs = _with_names(subs)
    title = exam.get("title") or "Collection"
    with _ONE_AT_A_TIME:
        content = marking_pdf.build(title, subs, questions, names)
    _repo().log_audit(
        action="bluebook_marking_pdf",
        tenant_id=exam.get("tenant_id"),
        actor=staff.user_id,
        details={"exam_id": exam_id, "papers": len(subs), "names": names},
    )
    return _pdf(content, f"{_safe(title)}-to-mark")


@router.post("/bluebook/exams/{exam_id}/marked-papers/check")
def check_marked_papers(exam_id: str, request: Request, file: UploadFile | None = File(None)):
    """Whose page is whose. Nothing is saved."""
    _require_staff(request)
    _, subs, questions = _papers(exam_id, request)
    raw = _read(file)
    try:
        with _ONE_AT_A_TIME:
            found = marking_pdf.read_pages(raw, subs, questions)
    except marking_pdf.MarkingPdfError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    have = _repo().marked_page_counts([s["id"] for s in subs])
    papers = [
        {
            "id": s["id"],
            "number": i,
            "student": s.get("student"),
            "mark": s.get("mark"),
            "feedback": s.get("feedback"),
            "marked_pages": have.get(s["id"], 0),
        }
        for i, s in enumerate(_with_names(subs), 1)
    ]
    return {**found, "papers": papers}


def _assignment(raw: str, known: set[str]) -> dict[str, list[int]]:
    """{submission id: pages}, or 422. A page may go to one paper only."""
    bad = HTTPException(status_code=422, detail="Choose a student for each page you want to keep.")
    try:
        data = json.loads(raw)
    except ValueError:
        raise bad from None
    if not isinstance(data, dict) or not data:
        raise bad
    seen: set[int] = set()
    for sid, pages in data.items():
        if sid not in known or not isinstance(pages, list) or not pages:
            raise bad
        for n in pages:
            if type(n) is not int or not 1 <= n <= marking_pdf.MAX_PAGES or n in seen:
                raise bad
            seen.add(n)
    return data


@router.post("/bluebook/exams/{exam_id}/marked-papers")
def save_marked_papers(
    exam_id: str, request: Request, file: UploadFile | None = File(None), pages: str = Form("")
):
    """Keep each confirmed paper's pages, replacing any it already had."""
    staff = _require_staff(request)
    exam, subs, _ = _papers(exam_id, request)
    by_id = {s["id"]: s for s in subs}
    wanted = _assignment(pages, set(by_id))
    tenant = exam.get("tenant_id")
    raw = _read(file)
    with _ONE_AT_A_TIME:
        try:
            parts = marking_pdf.split(raw, wanted)
        except marking_pdf.MarkingPdfError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        for sid, part in parts.items():
            if len(part) > MAX_PAPER_BYTES:
                number = subs.index(by_id[sid]) + 1
                raise HTTPException(
                    status_code=413,
                    detail=f"The marked pages of paper {number} are too large to keep "
                    f"(over {MAX_PAPER_BYTES // 1024 // 1024} MB). Nothing was saved.",
                )
        size = sum(len(p) for p in parts.values())
        if _repo().marked_papers_bytes(tenant) + size > MAX_WORKSPACE_BYTES:
            raise HTTPException(
                status_code=413,
                detail="Your workspace has no room for more marked pages. Nothing was saved. "
                "Remove marked pages from older papers and try again.",
            )
        _repo().put_marked_papers(
            [
                {
                    "submission_id": sid,
                    "exam_id": exam_id,
                    "tenant_id": tenant,
                    "student_id": by_id[sid].get("student_id"),
                    "page_count": len(wanted[sid]),
                    "pdf": part,
                    "uploaded_by": staff.user_id,
                }
                for sid, part in parts.items()
            ]
        )
    _repo().log_audit(
        action="bluebook_marked_papers",
        tenant_id=tenant,
        actor=staff.user_id,
        details={"exam_id": exam_id, "papers": len(parts)},
    )
    return {"saved": len(parts), "released": bool(exam.get("results_released_at"))}


def _staff_submission(submission_id: str, request: Request) -> dict:
    _require_staff(request)
    rec = _repo().get_bluebook_submission(submission_id)
    if rec is None or not _can_touch(request, rec.get("tenant_id")):
        raise HTTPException(status_code=404, detail="submission not found")
    return rec


def _marked(submission_id: str) -> Response:
    content = _repo().get_marked_paper(submission_id)
    if content is None:
        raise HTTPException(status_code=404, detail="This paper has no marked pages.")
    return _pdf(content, "marked-pages")


@router.get("/bluebook/submissions/{submission_id}/marked-paper")
def get_marked_paper(submission_id: str, request: Request):
    _staff_submission(submission_id, request)
    return _marked(submission_id)


@router.delete("/bluebook/submissions/{submission_id}/marked-paper")
def delete_marked_paper(submission_id: str, request: Request):
    rec = _staff_submission(submission_id, request)
    if not _repo().delete_marked_paper(submission_id):
        raise HTTPException(status_code=404, detail="This paper has no marked pages.")
    _repo().log_audit(
        action="bluebook_marked_paper_delete",
        tenant_id=rec.get("tenant_id"),
        student_id=rec.get("student_id") or None,
        actor=request.state.principal.user_id,
        details={"submission_id": submission_id},
    )
    return {"deleted": submission_id}


@router.get("/bluebook/me/submissions/{submission_id}/marked-paper")
def my_marked_paper(submission_id: str, request: Request):
    """The student's own marked pages. Before release this answers exactly as
    if there were none."""
    p = _require_student(request)
    rec = _repo().get_bluebook_submission(submission_id)
    if rec is None or rec.get("student_id") != p.user_id:
        raise HTTPException(status_code=404, detail="submission not found")
    exam = _repo().get_bluebook_exam(rec["exam_id"]) if rec.get("exam_id") else None
    if not (exam or {}).get("results_released_at"):
        raise HTTPException(status_code=404, detail="This paper has no marked pages.")
    return _marked(submission_id)
