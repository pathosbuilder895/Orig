"""Past papers for tests, now that Original keeps one copy of each paper (R1).

``paper(n)`` gives prose that shares nothing with ``paper(m)``, all by one
writer. Use it where a test only needs "a few past papers".

``copies_allowed()`` is for the few tests whose subject needs stored papers
that overlap (a snapshot built from overlapping windows, one paragraph measured
two ways). It switches off the near-copy check and the count of copies, nothing
else. The rules themselves are tested in ``test_near_copy_routes.py``.
"""

from __future__ import annotations

import contextlib
import random
import re
from collections.abc import Iterator
from functools import cache
from pathlib import Path
from unittest import mock

_CORPUS = Path(__file__).resolve().parents[1] / "validation" / "corpus"
#: Hamilton's longest Federalist papers, back to back.
_FILES = ("fed_hamilton_83", "fed_hamilton_85", "fed_hamilton_84", "fed_hamilton_81")


@cache
def _words() -> list[str]:
    out: list[str] = []
    for name in _FILES:
        out += (_CORPUS / f"{name}.txt").read_text(encoding="utf-8").split()
    return out


def paper(n: int, words: int = 400) -> str:
    """The ``n``-th stretch of ``words`` words. No stretch overlaps another."""
    start = n * words
    out = _words()[start : start + words]
    assert len(out) == words, "not enough text for that many papers"
    return " ".join(out)


@cache
def _sentences() -> list[str]:
    parts = re.split(r"(?<=[a-z][.?]) (?=[A-Z])", " ".join(_words()))
    return [p for p in parts if 8 <= len(p.split()) <= 60]


def paper_about(topic: str, openers: list[str], words: int = 360) -> str:
    """A paper that is the same every time for one topic and shares next to
    nothing with a paper on another: sentences picked by the topic's name,
    each led by one of the writer's own ``openers``."""
    picks = random.Random(topic).sample(_sentences(), 60)
    out, n = [f"This paper is about {topic}."], 5
    for i, sentence in enumerate(picks):
        if n >= words:
            break
        out.append(f"{openers[i % len(openers)]} {sentence[0].lower()}{sentence[1:]}")
        n = len(" ".join(out).split())
    return " ".join(out)


@contextlib.contextmanager
def before_the_check() -> Iterator[None]:
    """Add papers as they could be added before near copies were refused, so a
    test can start from a record that holds copies. They are still counted once."""
    from original.routers import past_papers
    from original.routers.near_copy_gate import NearCopyGate

    with (
        mock.patch.object(NearCopyGate, "alike", lambda self, text, state: []),
        mock.patch.object(past_papers, "shared_share", lambda a, b: 0.0),
    ):
        yield


@contextlib.contextmanager
def copies_allowed() -> Iterator[None]:
    from original import approved_papers
    from original.routers.near_copy_gate import NearCopyGate

    with (
        mock.patch.object(NearCopyGate, "alike", lambda self, text, state: []),
        mock.patch.object(approved_papers, "near_copy_groups", lambda samples: []),
    ):
        yield
