"""The teacher's last comment, shown beside the student's next paper.

Reads marks and comments Collections already stores; writes nothing, compares
no writing, and gives no growth score. Works with Original off.
"""

from __future__ import annotations

from datetime import datetime

from .bluebook_rules import parse_instant

SCHOOL_YEAR_STARTS = 8  # August

# What the record can honestly say about whether the student could have read it.
# An exam keeps only its latest release time and a comment only its latest save.
IN_TIME = "in_time"  # released, as it now reads, before this paper was started
BEFORE_HAND_IN = "before_hand_in"  # the same, but only the hand-in time is known
AFTER = "after"  # released after this paper was started
SAVED_SINCE = "saved_since"  # released in time, but last saved after the start
HIDDEN = "hidden"  # not released at the moment


def school_year_start(at: datetime) -> datetime:
    year = at.year if at.month >= SCHOOL_YEAR_STARTS else at.year - 1
    return at.replace(
        year=year, month=SCHOOL_YEAR_STARTS, day=1, hour=0, minute=0, second=0, microsecond=0
    )


def seen(comment: dict, exam: dict | None, started: datetime | None, handed_in: datetime) -> str:
    released = parse_instant((exam or {}).get("results_released_at"))
    if released is None:
        return HIDDEN
    by = started or handed_in
    if released > by:
        return AFTER
    saved = parse_instant(comment.get("graded_at"))
    if saved and saved > by:
        return SAVED_SINCE
    return IN_TIME if started else BEFORE_HAND_IN


def earlier_papers(current: dict, submissions: list[dict]) -> list[dict]:
    """This student's papers handed in before ``current``, newest first. The
    workspace is checked again here: an id without a workspace prefix can occur
    in two of them."""
    at = parse_instant(current.get("created_at"))
    if not current.get("student_id") or at is None:
        return []
    dated = [
        (when, s)
        for s in submissions
        if s["id"] != current["id"]
        and s.get("tenant_id") == current.get("tenant_id")
        and s.get("student_id") == current["student_id"]
        and (when := parse_instant(s.get("created_at"))) is not None
        and when < at
    ]
    return [s for _, s in sorted(dated, key=lambda d: d[0], reverse=True)]


def row(sub: dict, staff_id: str) -> dict:
    """What the reader shows of an earlier paper: never a score."""
    return {
        "id": sub["id"],
        "exam": sub.get("exam") or "",
        "created_at": sub["created_at"],
        "mark": sub.get("mark"),
        "feedback": sub.get("feedback"),
        "yours": bool(sub.get("graded_by")) and sub["graded_by"] == staff_id,
    }
