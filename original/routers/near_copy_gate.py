"""One paper, one place in the baseline: near copies at every way in (R1).

The same essay as a Word file, then a PDF, then with a typo fixed used to count
as three papers, and Original then "knew" the student from one. Every route
that adds a paper asks :class:`NearCopyGate` first, before measuring, and again
inside the record's lock, where the answer counts.

* 65% or more of the shorter paper's three-word runs shared: the same paper.
  Refused. A teacher may replace the one on file, naming it by its hash.
* 30% to 65%: a shared draft, a long shared quotation or one worksheet with other
  answers. The teacher decides.
* A student gets a plain sentence and no choice; a teacher decides for them.

``original/near_copies.py`` holds the measure and where its cut points come from.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import HTTPException
from fastapi.responses import JSONResponse

from ..near_copies import ASK_TEACHER, SAME_PAPER, shared_share, word_runs
from ..upload_utils import text_digest

Choice = Literal["add", "replace"]

FOR_STUDENT = (
    "This looks like a paper you or your teacher already gave, so it was not added. "
    "Please share a different paper."
)


class NearCopyRefused(HTTPException):
    """409: the paper was not added. ``detail`` is the sentence to show."""

    def __init__(self, message: str, near_copy: dict | None = None):
        super().__init__(status_code=409, detail=message)
        self.near_copy = near_copy

    def response(self) -> JSONResponse:
        body: dict = {"detail": self.detail}
        if self.near_copy is not None:
            body["near_copy"] = self.near_copy
        return JSONResponse(body, status_code=409)

    def row(self, **names) -> dict:
        """The same answer as one entry of a list (batch, Canvas)."""
        return {**names, "message": self.detail, **(self.near_copy or {})}


def _named(paper: dict) -> str:
    when = paper["date"]
    try:
        day = date.fromisoformat(when[:10])
        when = f"{day.day} {day:%B %Y}"
    except ValueError:
        when = ""
    return f"{paper['title']}, {when}" if when else paper["title"]


class NearCopyGate:
    """Compares new papers with one student's papers. Keeps the word runs of
    the papers it has read, so asking again under the lock is quick."""

    def __init__(
        self,
        *,
        teacher: bool,
        choice: Choice | None = None,
        replace: list[str] | None = None,
    ):
        self.teacher = teacher
        self.choice = choice if teacher else None
        self.replace = set(replace or [])
        self._runs: dict[str, frozenset] = {}

    def _runs_of(self, text: str) -> frozenset:
        digest = text_digest(text)
        if digest not in self._runs:
            self._runs[digest] = word_runs(text)
        return self._runs[digest]

    def alike(self, text: str, state) -> list[dict]:
        """Papers on file that share 30% or more with ``text``, closest first."""
        runs = self._runs_of(text)
        out = []
        for i, sample in enumerate(state.samples):
            share = shared_share(runs, self._runs_of(sample.text or ""))
            if share >= ASK_TEACHER:
                out.append(
                    {
                        "index": i,
                        "title": (sample.assignment or "").strip() or "Untitled paper",
                        "date": sample.submitted_at or "",
                        "share": round(share, 2),
                        "text_sha256": text_digest(sample.text or ""),
                        "supervised": sample.provenance == "proctored",
                        "same": share >= SAME_PAPER,
                    }
                )
        return sorted(out, key=lambda p: -p["share"])

    def check(self, text: str, state) -> list[int]:
        """Raise :class:`NearCopyRefused`, or return the positions the teacher
        chose to replace (usually none)."""
        found = self.alike(text, state)
        same = [p for p in found if p.pop("same")]
        if not found:
            return []
        if same:
            hashes = {p["text_sha256"] for p in same}
            # Exactly the papers the teacher was shown: another copy that
            # arrived since is asked about again, never removed unseen.
            if self.choice == "replace" and self.replace == hashes:
                return [p["index"] for p in same]
        elif self.choice == "add":
            return []
        if not self.teacher:
            raise NearCopyRefused(FOR_STUDENT)
        if same:
            message = (
                f"This looks like a paper already on file ({_named(same[0])}). It was not "
                "added. Original needs different papers to learn how this student writes."
            )
            if any(p["supervised"] for p in same):
                message += " The one on file was written under supervision, so keep it if unsure."
            raise NearCopyRefused(
                message, {"band": "same", "papers": same, "choices": ["keep", "replace"]}
            )
        message = (
            f"Part of this paper matches a paper already on file ({_named(found[0])}). It was "
            "not added. Add it only if it is a different paper, not another draft. "
            "Different answers on the same worksheet are different papers."
        )
        raise NearCopyRefused(message, {"band": "ask", "papers": found, "choices": ["keep", "add"]})
