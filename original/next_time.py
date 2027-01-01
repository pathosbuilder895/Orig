"""One goal, carried from a teacher's comment to the student's next paper.

The teacher leaves one short goal with a marked paper. The student meets it
before the next paper in that class, may choose the sentence where they tried
it, and the teacher answers yes, partly or not yet. No AI, no score, and no
writing is compared. Works with Original off.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from .bluebook_rules import parse_instant
from .last_comment import earlier_papers, school_year_start

MAX_GOAL_CHARS = 200
ANSWERS = ("yes", "partly", "not_yet")


def _released_by(source: dict, exam: dict | None, by: datetime) -> bool:
    """Could the student read this paper's goal at ``by``?"""
    released = parse_instant((exam or {}).get("results_released_at"))
    written = parse_instant(source["next_goal"]["at"])
    return released is not None and released <= by and written <= by


def carried(
    paper: dict, submissions: list[dict], exam_of: Callable[[str], dict | None], by: datetime
) -> dict | None:
    """The goal ``paper`` was written with: ``{"text", "from"}`` or None.

    ``by`` is when the student began. A goal is carried until one paper has
    been answered for it, a newer one replaces it, or the school year ends.
    Once the student or the teacher has responded, the words they responded
    to are kept with the paper, whatever the teacher later changes.
    """
    kept = paper.get("goal_tried") or paper.get("goal_answer")
    if kept:
        return {"text": kept["text"], "from": kept["from"]}
    course = (exam_of(paper["exam_id"]) or {}).get("course_id") if paper.get("exam_id") else None
    since = school_year_start(by)
    finished = set()
    for source in earlier_papers(paper, submissions):
        if parse_instant(source["created_at"]) < since:
            break
        if source.get("goal_answer"):
            finished.add(source["goal_answer"]["from"])
        if not source.get("next_goal"):
            continue
        exam = exam_of(source["exam_id"]) if source.get("exam_id") else None
        theirs = (exam or {}).get("course_id")
        if (course and theirs and course != theirs) or not _released_by(source, exam, by):
            continue
        if source["id"] in finished:
            return None
        return {"text": source["next_goal"]["text"], "from": source["id"]}
    return None


def chosen(paper: dict, part: int, start: int, end: int) -> bool:
    """Is this a real stretch of the sealed writing? Positions count UTF-16
    units, as the browser that made them does."""
    parts = paper.get("answers") or [paper.get("text") or ""]
    if not 0 <= part < len(parts):
        return False
    units = (parts[part] or "").encode("utf-16-le")
    if not 0 <= start < end <= len(units) // 2:
        return False
    return bool(units[start * 2 : end * 2].decode("utf-16-le", "replace").strip())


def year(submissions: list[dict], released: set, now: datetime) -> list[dict]:
    """The student's own list of goals this school year, newest first, with
    the teacher's answer once that paper's results are released."""
    since = school_year_start(now)
    answers = {}
    for s in submissions:
        if s.get("goal_answer") and s.get("exam_id") in released:
            answers.setdefault(s["goal_answer"]["from"], s["goal_answer"])
    return [
        {
            "text": (answers.get(s["id"]) or s["next_goal"])["text"],
            "exam": s.get("exam") or "",
            "created_at": s["created_at"],
            "answer": (answers.get(s["id"]) or {}).get("answer"),
        }
        for s in submissions
        if s.get("next_goal")
        and s.get("exam_id") in released
        and parse_instant(s["created_at"]) >= since
    ]
