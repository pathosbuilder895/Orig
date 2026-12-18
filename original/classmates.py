"""Compared with classmates on the same assignment (``CLASSMATE_COMPARISON``).

Report-only and staff-only. Never changes ``deviation_score``, the recommended
action or any vector; it reads stored vectors only (no feature extraction).

Why: an assignment can change how everyone writes (a new genre, topic or
length), so many honest differences from a student's past papers come from
the assignment, not the student. Judging a paper against other writers on the
same task (Koppel & Winter's impostors; rule D, ``original/rule_d/``) answers a
question an absolute line cannot: did the whole class move here?

What it answers, from each writer's own papers only (no paper is ever
compared with another student's writing):

(A) For each habit where this paper moved away from the student's own past
    papers, how many classmates' papers on the same assignment moved the same
    way from *their* own past papers. When more than half did, the habit is
    marked ``whole_class``: likely the assignment. The others are the ones
    worth a look.
(B) A class-relative position: where this paper's distance from its writer's
    past papers ranks among the classmates' distances from theirs ("3rd
    closest of 6"). A rank, never a percentage (NORTH_STAR rule 2).

Grouping key: the assignment name, compared after trimming, collapsing spaces
and ignoring case (:func:`assignment_key`). The score request carries it
(``ScoreSubmissionRequest.assignment``); a classmate's paper on the assignment
is an approved past paper whose stored ``assignment`` has the same key. A
Collections exam approved as reference writing is stored under the exam's
title (``routers/bluebook_baselines.py``), so a class's sealed exam groups by
its title. Only the same workspace's students count (the caller passes the
tenant-scoped states; :func:`compare_for` checks the tenant again, as rule D
does).

Floors (``MIN_CLASSMATES``, ``MIN_PAST_PAPERS``): at least 3 classmates, each
with an approved paper on this assignment and 3 other approved past papers;
the student needs 3 approved past papers besides any on this assignment.
Below either it says it cannot tell yet (NORTH_STAR rule 3).

"Moved": the paper sits more than ``MOVE_STEPS`` of the writer's own spread
from the writer's own past-paper mean, with the spread and the habits compared
taken exactly as the score takes them (``StudentState.baseline_std``, with its
``0.15/sqrt(n)`` floor, and ``active_feature_mask``).
"""

from __future__ import annotations

import hashlib
import math
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

FLAG = "CLASSMATE_COMPARISON"
EVIDENCE_KEY = "same_assignment_classmates"
MIN_CLASSMATES = 3
MIN_PAST_PAPERS = 3
MOVE_STEPS = 1.0
# A habit counts as a whole-class shift when more than this share of the
# classmates it could be compared for moved the same way.
WHOLE_CLASS_SHARE = 0.5
# Each habit's distance is capped before the root mean square, so one habit far
# off the scale cannot decide a writer's place alone.
STEP_CAP = 4.0

_ON_VALUES = frozenset({"1", "on", "true", "yes"})

TESTING_NOTE = (
    "Testing phase: not validated on student writing. Each paper is compared only with its "
    "own writer’s past papers; classmates are counted, never named, and no paper is "
    "compared with another student’s writing."
)


def enabled() -> bool:
    """``CLASSMATE_COMPARISON``: off unless set to 1/on/true/yes."""
    return os.environ.get(FLAG, "off").strip().lower() in _ON_VALUES


def assignment_key(title: Any) -> str:
    """The grouping key: the name trimmed, inner spaces collapsed, case ignored."""
    if not isinstance(title, str):
        return ""
    return " ".join(title.split()).casefold()


def _sha(text: Any) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest() if isinstance(text, str) else ""


def ordinal(n: int) -> str:
    if 10 <= n % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


# ── the pure core ────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Reading:
    """One writer's paper on the assignment against their own past papers."""

    steps: np.ndarray  # signed distance per habit, in the writer's own spread
    compared: np.ndarray  # bool per habit: compared for this writer

    @property
    def moved(self) -> np.ndarray:
        return self.compared & (np.abs(self.steps) > MOVE_STEPS)

    @property
    def distance(self) -> float:
        """Root mean square of the capped steps over the habits compared."""
        if not self.compared.any():
            return float("nan")
        s = np.clip(np.abs(self.steps[self.compared]), 0.0, STEP_CAP)
        return float(math.sqrt(float(np.mean(s**2))))


def read(paper_vector: Any, past_samples: Sequence[Any]) -> Reading:
    """``paper_vector`` against ``past_samples`` (BaselineSample-like: ``vector``,
    ``auth_weight``), with the score's own mean, spread and compared habits."""
    from .quantum.state import StudentState

    state = StudentState(student_id="", samples=list(past_samples))
    mean = state.baseline_mean
    spread = state.baseline_std
    mask = np.asarray(state.active_feature_mask, dtype=bool)
    x = np.asarray(paper_vector, dtype=float)
    steps = (x - mean) / spread
    ok = mask & np.isfinite(steps)
    return Reading(steps=np.where(ok, steps, 0.0), compared=ok)


def compare(student: Reading, classmates: Sequence[Reading]) -> dict[str, Any]:
    """(A) and (B) for one student against classmates already read the same way.

    The caller has checked the floors. Habits are listed by how far this paper
    moved, furthest first; ``whole_class`` when more than half of the classmates
    the habit was compared for moved the same way, and at least
    ``MIN_CLASSMATES`` of them were."""
    from .constants import ALL_FEATURE_CODES

    habits = []
    for i in np.flatnonzero(student.moved):
        sign = 1.0 if student.steps[i] > 0 else -1.0
        compared = [c for c in classmates if c.compared[i]]
        same = sum(1 for c in compared if c.moved[i] and np.sign(c.steps[i]) == sign)
        whole = len(compared) >= MIN_CLASSMATES and same > WHOLE_CLASS_SHARE * len(compared)
        habits.append(
            (
                abs(float(student.steps[i])),
                {
                    "code": ALL_FEATURE_CODES[i],
                    "direction": "higher" if sign > 0 else "lower",
                    "same_way": int(same),
                    "compared": len(compared),
                    "whole_class": bool(whole),
                },
            )
        )
    habits.sort(key=lambda h: -h[0])
    rows = [h for _, h in habits]
    shifted = sum(1 for h in rows if h["whole_class"])
    return {
        "habits": rows,
        "habits_moved": len(rows),
        "whole_class_count": shifted,
        "only_this_student_count": len(rows) - shifted,
        "position": position(student, classmates),
    }


def position(student: Reading, classmates: Sequence[Reading]) -> dict[str, Any] | None:
    """(B): this paper's place among the class by distance from each writer's own
    past papers, 1 = closest. Ties share the better place. None when it cannot be
    computed."""
    mine = student.distance
    theirs = [c.distance for c in classmates if math.isfinite(c.distance)]
    if not math.isfinite(mine) or len(theirs) < MIN_CLASSMATES:
        return None
    place = 1 + sum(1 for d in theirs if d < mine)
    of = len(theirs) + 1
    if place == 1:
        words = f"the closest of {of}"
    elif place == of:
        words = f"the furthest of {of}"
    else:
        words = f"{ordinal(place)} closest of {of}"
    return {"place": place, "of": of, "words": words}


# ── the live-stack glue ──────────────────────────────────────────────────────


def _approved_flags(samples: Sequence[Any], sources: Sequence[str] | None) -> list[bool]:
    """Which samples are approved past papers, exactly as ``count_approved`` counts
    (rule B): without ``sources`` no ``unverified`` sample counts."""
    from .baseline_integrity import APPROVED_SOURCES

    out = []
    for i, s in enumerate(samples):
        weighted = (getattr(s, "auth_weight", 0) or 0) > 0
        if sources is None:
            out.append(weighted and getattr(s, "provenance", None) != "unverified")
        else:
            out.append(weighted and sources[i] in APPROVED_SOURCES)
    return out


def _split(samples, approved, key: str, skip_sha: str):
    """(the latest approved paper on ``key`` or None, the other approved papers).
    A paper whose text is the one being analysed is left out of both."""
    paper, past = None, []
    for s, ok in zip(samples, approved, strict=True):
        if not ok or getattr(s, "vector", None) is None:
            continue
        if skip_sha and _sha(getattr(s, "text", None)) == skip_sha:
            continue
        if key and assignment_key(getattr(s, "assignment", "")) == key:
            paper = s  # samples are oldest first: the last one wins
        else:
            past.append(s)
    return paper, past


def inconclusive(assignment: str, reason: str, found: int = 0, usable: int = 0) -> dict[str, Any]:
    return {
        "status": "inconclusive",
        "assignment": assignment,
        "reason": reason,
        "classmates_found": found,
        "classmates": usable,
        "min_classmates": MIN_CLASSMATES,
        "min_past_papers": MIN_PAST_PAPERS,
        "note": TESTING_NOTE,
    }


def compare_for(
    *,
    student_id: str,
    samples: Sequence[Any],
    sources: Sequence[str] | None,
    text: str,
    vector: Any,
    assignment: str,
    peer_states: Sequence[Any],
    sources_of: Callable[[str, Sequence[Any]], Sequence[str] | None],
) -> dict[str, Any]:
    """The block attached to the staff evidence. ``peer_states`` should already be
    the same workspace's students (the score route's tenant-scoped, measurement-
    aligned ``_all_states()``); the tenant is checked again here and the student
    is excluded. ``sources_of`` is ``approved_papers.gate_sources``."""
    from .principal import tenant_of

    title = " ".join(assignment.split()) if isinstance(assignment, str) else ""
    key = assignment_key(title)
    if not key:
        return inconclusive(
            "",
            "This analysis has no assignment name, so classmates who wrote the same "
            "assignment cannot be found. Type the assignment's name when you analyse the paper.",
        )
    skip = _sha(text)
    _, own_past = _split(samples, _approved_flags(samples, sources), key, skip)
    if len(own_past) < MIN_PAST_PAPERS:
        return inconclusive(
            title,
            f"This student needs at least {MIN_PAST_PAPERS} approved past papers besides any on "
            f"this assignment (they have {len(own_past)}).",
        )
    tenant = tenant_of(student_id)
    found = 0
    readings: list[Reading] = []
    for peer in peer_states:
        pid = getattr(peer, "student_id", "")
        if pid == student_id or tenant_of(pid) != tenant:
            continue
        peer_samples = list(getattr(peer, "samples", []) or [])
        if not any(assignment_key(getattr(s, "assignment", "")) == key for s in peer_samples):
            continue  # cheap filter before the approval lookup
        paper, past = _split(
            peer_samples, _approved_flags(peer_samples, sources_of(pid, peer_samples)), key, skip
        )
        if paper is None:
            continue
        found += 1
        if len(past) < MIN_PAST_PAPERS:
            continue
        readings.append(read(paper.vector, past))
    if len(readings) < MIN_CLASSMATES:
        return inconclusive(
            title,
            f"Not enough classmates yet. This needs at least {MIN_CLASSMATES} classmates with an "
            f"approved paper named “{title}” and {MIN_PAST_PAPERS} other approved past "
            f"papers each (found {len(readings)}).",
            found,
            len(readings),
        )
    out = compare(read(vector, own_past), readings)
    return {
        "status": "ready",
        "assignment": title,
        "classmates_found": found,
        "classmates": len(readings),
        "min_classmates": MIN_CLASSMATES,
        "min_past_papers": MIN_PAST_PAPERS,
        **out,
        "note": TESTING_NOTE,
    }
