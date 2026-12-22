"""Tell a near copy of one paper from a different paper by the same writer.

The measure is containment (Broder 1997): lower-case both papers, drop
punctuation, take every run of three words, and divide the runs they share by
the runs in the SHORTER paper. A half-finished draft against its final version
therefore reads as the same paper.

The two cut points were measured on 2026-12-22 on adult and published writing,
not students: different papers by one writer shared about 5% at the 99th
percentile, one shared 200-word quotation reached 35%, and copies with 10% of
their words changed were all above 50%. See docs/research (fix plan records
notes). School worksheets and templates were not tested, which is why the
middle band asks the teacher instead of deciding.
"""

from __future__ import annotations

import re

SAME_PAPER = 0.50
ASK_TEACHER = 0.30
_RUN = 3
_WORD = re.compile(r"[^\W_]+(?:['\u2019][^\W_]+)*")


def word_runs(text: str) -> frozenset[tuple[str, ...]]:
    """Every run of three words, or the whole text when it is shorter."""
    words = [w.replace("\u2019", "'") for w in _WORD.findall((text or "").lower())]
    if not words:
        return frozenset()
    if len(words) < _RUN:
        return frozenset({tuple(words)})
    return frozenset(tuple(words[i : i + _RUN]) for i in range(len(words) - _RUN + 1))


def shared_share(a: frozenset, b: frozenset) -> float:
    """Shared runs over the smaller set, 0.0 to 1.0. Empty text shares nothing."""
    smaller = min(len(a), len(b))
    return len(a & b) / smaller if smaller else 0.0


def containment(a: str, b: str) -> float:
    return shared_share(word_runs(a), word_runs(b))


def closest(text: str, others: list[str]) -> tuple[int, float] | None:
    """Index and share of the most similar text in ``others``, or None."""
    runs = word_runs(text)
    best: tuple[int, float] | None = None
    for i, other in enumerate(others):
        share = shared_share(runs, word_runs(other))
        if best is None or share > best[1]:
            best = (i, share)
    return best
