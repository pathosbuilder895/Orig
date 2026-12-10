#!/usr/bin/env python3
"""export_teacher_verdicts.py: teachers' calls on analyses, as labelled rows.

Every time a teacher presses "Looks fine" or "Have a conversation" on Writing
State, and after a conversation says what they found, the server keeps one row
(``teacher_verdicts``, see ``original/routers/teacher_verdicts.py``). This
script writes those rows out as JSON Lines for calibration work: one line per
analysis, with the tool's reading and the teacher's call side by side.

Each line carries a ``label`` derived from the teacher's call:

  ``same_writer``       after a conversation, the teacher found it was the
                        student's own work
  ``different_writer``  after a conversation, the teacher found it was not
  ``teacher_accepted``  "Looks fine" with no conversation: a weak label (the
                        teacher saw no reason to talk), not a finding
  ``null``              a conversation planned, or one that left the teacher
                        unsure: no label

What is written: scoped student id, submission id, the call, the outcome, the
derived label, what the page showed, the tool's action and distance as logged
when the paper was scored, the number of past papers, the Collections exam id
if any, and the two times. What is not: the teacher's account id (left out
unless ``--with-teacher``), any paper text, any name. The output still names
students by id, so treat the file as student data: keep it off shared drives
and delete it when the calibration run is done.

Read-only. Works against both backends via ``get_repository()``.

Usage:
    .venv/bin/python scripts/export_teacher_verdicts.py --out verdicts.jsonl
    .venv/bin/python scripts/export_teacher_verdicts.py --tenant t-abc123
    REPO_BACKEND=postgres DATABASE_URL=postgresql://... \\
        .venv/bin/python scripts/export_teacher_verdicts.py --out verdicts.jsonl
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT))

from original.repository import get_repository  # noqa: E402

#: Columns written for every row (teacher_id only with --with-teacher).
EXPORT_FIELDS = (
    "student_id",
    "tenant_id",
    "submission_id",
    "choice",
    "outcome",
    "label",
    "shown_action",
    "tool_action",
    "tool_deviation",
    "baseline_papers",
    "collections_submission",
    "created_at",
    "updated_at",
)


def label_of(row: dict) -> str | None:
    """The calibration label a teacher's call supports, or None."""
    if row.get("choice") == "conversation":
        return {"own_work": "same_writer", "not_own_work": "different_writer"}.get(
            row.get("outcome") or ""
        )
    if row.get("choice") == "looks_fine":
        return "teacher_accepted"
    return None


def export_rows(rows: list[dict], with_teacher: bool = False) -> list[dict]:
    out = []
    for row in rows:
        line = {k: row.get(k) for k in EXPORT_FIELDS if k != "label"}
        line["label"] = label_of(row)
        if with_teacher:
            line["teacher_id"] = row.get("teacher_id")
        out.append({k: line.get(k) for k in (*EXPORT_FIELDS, "teacher_id") if k in line})
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--out", help="write here instead of standard output")
    ap.add_argument("--tenant", help="only this workspace's rows")
    ap.add_argument("--with-teacher", action="store_true", help="include the teacher's account id")
    args = ap.parse_args(argv)

    rows = export_rows(get_repository().list_teacher_verdicts(args.tenant), args.with_teacher)
    text = "".join(json.dumps(r, sort_keys=False) + "\n" for r in rows)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    counts: dict[str, int] = {}
    for r in rows:
        counts[str(r["label"])] = counts.get(str(r["label"]), 0) + 1
    print(f"{len(rows)} row(s); by label: {counts}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
