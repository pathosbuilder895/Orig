#!/usr/bin/env python3
"""
reextract_baselines.py: measure every stored past paper's ``vector`` again with
the current default counters ("v1").

Run this after a change to the default counters, so stored papers and new ones
are measured the same way. It works on whichever database the app uses
(``REPO_BACKEND`` / ``DATABASE_URL``, through ``original.repository``); before
2026-12-22 it always opened the SQLite file, so on the pilot it reported success
having read nothing.

Safety
------
* A dry run by default: it says how many papers and habits would move and
  writes nothing. Writing needs ``--apply --confirm v1``. TAKE A BACKUP FIRST:
  the old values are not kept, and readings change with the measurements.
* Only ``vector`` and its version stamp (``original/measurement_stamp.py``) are
  written, one student at a time under the record's lock. A paper whose text or
  stored values changed meanwhile, or whose student was erased, is reported and
  left alone.
* The six typing habits are copied across, never measured: raw keystrokes are
  not kept, so measuring them again would replace them with a neutral value.
* The language model must load; without it the counters give stand-in values.
* No paper's text is printed.

To store a *second* measurement beside each paper (FEATURE_SET, the splitter),
use scripts/backfill_measurements.py; it never touches ``vector``.

Usage:
    python scripts/reextract_baselines.py                        # dry run
    python scripts/reextract_baselines.py --student T:ID
    python scripts/reextract_baselines.py --apply --confirm v1

Exits 0 when done, 1 when a paper failed or changed meanwhile, 2 when there
was nothing to read or the language model did not load.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402

from original import measurement_stamp  # noqa: E402
from original.constants import ALL_FEATURE_CODES, FEATURE_DIM, TIER17_CODES  # noqa: E402
from original.features.feature_flags import measuring  # noqa: E402
from original.store import StudentRemovedError  # noqa: E402

CONFIRM = "v1"
_TYPING = [ALL_FEATURE_CODES.index(c) for c in TIER17_CODES]


@dataclass
class Report:
    students: int = 0
    papers: int = 0
    no_text: int = 0
    moved: int = 0  # papers with at least one habit that moves
    stamped: int = 0  # papers whose values stand and only the stamp is new
    written: int = 0
    habits: dict[str, int] = field(default_factory=dict)  # code -> papers it moves in
    failed: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)

    def lines(self) -> list[str]:
        out = [
            f"students read: {self.students}",
            f"papers read: {self.papers} ({self.no_text} with no stored text, left alone)",
            f"papers with at least one habit that moves: {self.moved}",
            f"papers that only need the version stamp: {self.stamped}",
            f"papers written: {self.written}",
        ]
        if self.habits:
            out.append("habits that move (papers):")
            ranked = sorted(self.habits.items(), key=lambda kv: (-kv[1], kv[0]))
            out += [f"  {code}: {n}" for code, n in ranked]
        if self.failed:
            out.append("could not be measured: " + ", ".join(self.failed))
        if self.changed:
            out.append("changed during the run, left alone: " + ", ".join(self.changed))
        return out


def _measure(sample, extract: Callable) -> np.ndarray:
    with measuring(CONFIRM):
        vector = np.asarray(extract(sample.text), dtype=np.float64)
    if vector.shape != (FEATURE_DIM,):
        raise ValueError(f"measured {vector.shape} values, expected {FEATURE_DIM}")
    if not np.isfinite(vector).all():
        raise ValueError("a measured value is not a number")
    vector[_TYPING] = sample.vector[_TYPING]
    return vector


def reextract(repo, *, apply: bool, student: str | None = None, extract: Callable) -> Report:
    report = Report()
    stamp = measurement_stamp.current_stamp()
    for student_id in [student] if student else sorted(repo.list_ids()):
        read = repo.get(student_id)
        if read is None:
            continue
        report.students += 1
        new: dict[int, np.ndarray] = {}
        for i, sample in enumerate(read.samples):
            report.papers += 1
            if not sample.text:
                report.no_text += 1
                continue
            try:
                vector = _measure(sample, extract)
            except Exception as exc:  # one bad paper must not stop the run
                report.failed.append(f"{student_id}#{i} ({type(exc).__name__})")
                continue
            moved = ~np.isclose(sample.vector, vector, rtol=1e-9)
            if moved.any():
                report.moved += 1
                for k in np.flatnonzero(moved):
                    code = ALL_FEATURE_CODES[k]
                    report.habits[code] = report.habits.get(code, 0) + 1
            elif sample.vector_rules == stamp:
                continue
            else:
                vector = sample.vector
                report.stamped += 1
            new[i] = vector
        if not apply or not new:
            continue

        def write(fresh, read=read, new=new, student_id=student_id) -> bool:
            done = 0
            for i, vector in new.items():
                here = fresh.samples[i] if i < len(fresh.samples) else None
                before = read.samples[i]
                if (
                    here is None
                    or here.text != before.text
                    or not np.array_equal(here.vector, before.vector)
                ):
                    report.changed.append(f"{student_id}#{i}")
                    continue
                here.vector = vector
                here.vector_rules = dict(stamp)
                done += 1
            report.written += done
            return bool(done)

        try:
            repo.update_state(student_id, write)
        except StudentRemovedError:
            report.changed.append(student_id)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--apply", action="store_true", help="write (needs --confirm v1)")
    parser.add_argument("--confirm", default=None, help="type v1 to write")
    parser.add_argument("--dry-run", action="store_true", help="the default; kept for old notes")
    parser.add_argument("--student", default=None, help="one student id only")
    args = parser.parse_args(argv)
    if args.apply and args.dry_run:
        parser.error("choose --dry-run or --apply, not both")
    if args.apply and args.confirm != CONFIRM:
        parser.error(f"--apply needs --confirm {CONFIRM} (nothing was written)")

    from original.features.pipeline import feature_vector
    from original.features.spacy_model import language_model_ready
    from original.repository import backend_name, get_repository

    print(f"backend: {backend_name()}")
    if not language_model_ready():
        print("The language model did not load, so papers cannot be measured. Nothing was done.")
        return 2
    print("measuring and writing" if args.apply else "dry run: nothing is written")
    report = reextract(
        get_repository(), apply=args.apply, student=args.student, extract=feature_vector
    )
    print("\n".join(report.lines()))
    if not report.students:
        print("No students were found in this database. Check REPO_BACKEND and DATABASE_URL.")
        return 2
    return 1 if report.failed or report.changed else 0


if __name__ == "__main__":
    sys.exit(main())
