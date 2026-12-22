"""The past papers a new paper may be compared with, near copies left out.

A paper that is already one of the student's past papers reads like their own
writing whoever wrote it, because it is compared with itself. The score and
blend routes compare it with the student's other papers only. The reduced
student made here is for one request: it is marked so that no store will save
it (``store._refuse_measurement_view``).

Two past papers that are nearly the same count as one towards the three
different papers Original needs. That only decides the reading's words.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from .near_copies import SAME_PAPER, shared_share, word_runs

ON_FILE_NOTE = (
    "This paper is already one of the student's past papers. Original left that copy "
    "out so the paper is not compared with itself."
)
_NUMBERS = ("No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine")


@dataclass(frozen=True)
class Others:
    """What a new paper is compared with: ``state`` and ``sources`` without
    the copies, and what was left out, for the teacher."""

    state: Any
    sources: list[str] | None
    copies: list[dict[str, Any]] = field(default_factory=list)


def leave_out_copies(state: Any, sources: list[str] | None, text: str) -> Others:
    """``state`` without the past papers that are ``text`` itself or a near
    copy of it, ``sources`` cut the same way (it lines up with the samples one
    to one). With no copy on file both come back untouched, the same objects."""
    runs = word_runs(text)
    shares = [shared_share(runs, word_runs(s.text or "")) for s in state.samples]
    keep = [i for i, share in enumerate(shares) if share < SAME_PAPER]
    if len(keep) == len(shares):
        return Others(state, sources)
    from .quantum.state import StudentState

    view = StudentState(
        student_id=state.student_id,
        samples=[state.samples[i] for i in keep],
        baseline_kappa=state.baseline_kappa,
        kappa_log=list(state.kappa_log),
    )
    view._consecutive_drift_count = state._consecutive_drift_count
    view._measurement_view = "without_copies"
    copies = [
        {
            "title": s.assignment or None,
            "submitted_at": s.submitted_at or None,
            "share": round(share, 2),
        }
        for s, share in zip(state.samples, shares, strict=True)
        if share >= SAME_PAPER
    ]
    return Others(view, [sources[i] for i in keep] if sources is not None else None, copies)


class KeepProfiles:
    """The repository, except that one student's stored Rule D rows are never
    deleted. Rule D drops the rows of papers missing from the student it is
    given; a copy left out for one request is still a past paper."""

    def __init__(self, repo: Any, student_id: str) -> None:
        self._repo = repo
        self._student_id = student_id

    def __getattr__(self, name: str) -> Any:
        return getattr(self._repo, name)

    def delete_rule_d_profiles(self, student_id: str, **kwargs: Any) -> int:
        if student_id == self._student_id:
            return 0
        return self._repo.delete_rule_d_profiles(student_id, **kwargs)


def too_few_others(have: int, need: int) -> str:
    """The refusal when leaving the copy out leaves too few papers."""
    left = "no other papers" if have <= 0 else f"only {have} other paper" + "s" * (have != 1)
    return f"{ON_FILE_NOTE} It can't compare: {left}. It needs at least {need}."


def copy_groups(samples: Sequence[Any]) -> list[list[int]]:
    """Positions of the past papers that are near copies of one another, one
    list per set of two or more. A copy of a copy joins the same set."""
    runs = [word_runs(s.text or "") for s in samples]
    group = list(range(len(runs)))
    for i in range(len(runs)):
        for j in range(i):
            if group[i] != group[j] and shared_share(runs[i], runs[j]) >= SAME_PAPER:
                group = [group[j] if g == group[i] else g for g in group]
    sets: dict[int, list[int]] = {}
    for i, g in enumerate(group):
        sets.setdefault(g, []).append(i)
    return [members for members in sets.values() if len(members) > 1]


def copies_sentence(groups: Sequence[Sequence[int]]) -> str:
    """Which past papers count as one, in the teacher's words."""
    if len(groups) == 1 and len(groups[0]) < len(_NUMBERS):
        return (
            f"{_NUMBERS[len(groups[0])]} of the past papers are almost the same, so they "
            "count as one."
        )
    return "Some of the past papers are almost the same, so each set of copies counts as one."
