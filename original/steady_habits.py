"""Which habits hold up on a short paper or a paper in a new genre.

Plain version, for a teacher: a paper much shorter than the student's past
papers, or in a different kind of writing (a story after essays), moves
some habits whoever wrote it. The habits listed here as *steadiest* moved
least for the same writer when the genre changed and on a 250-word opening,
while still telling writers apart. The *not safe* habits moved a lot for
the same writer, so a difference on them says little on such a paper.

Technical version: read from ``original/data/steady_habits_v1.json``, built
by ``validation/steady_habits/study.py`` (see its README). The study's
pre-registered rule found no habit steady enough on its own at 250 words;
``steadiest`` is its post hoc list (steadiness in the top quarter on both
halves of the writers, not on the not-safe list, genre shift tested).
Measured on published and crowd-sourced writing in the default measurement
(``v1``), not on student writing.

Report-only. Nothing here changes a score; this module only exposes the
lists so a reading or a page can use them. A missing or malformed file
fails closed: empty sets and no factor.
"""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

import numpy as np

from .constants import ALL_FEATURE_CODES, FEATURE_DIM

DATA_PATH = Path(__file__).resolve().parent / "data" / "steady_habits_v1.json"
MEASUREMENT = "v1"


def _valid(d: object) -> bool:
    if not isinstance(d, dict) or d.get("codes") != list(ALL_FEATURE_CODES):
        return False
    known = set(ALL_FEATURE_CODES)
    for key in ("steady", "steadiest"):
        v = d.get(key)
        if not isinstance(v, list) or not all(isinstance(c, str) and c in known for c in v):
            return False
    ns = d.get("not_safe")
    if not isinstance(ns, dict) or not all(
        k in known and isinstance(v, str) for k, v in ns.items()
    ):
        return False
    f = d.get("factor")
    if not isinstance(f, list) or len(f) != FEATURE_DIM:
        return False
    if not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in f):
        return False
    a = np.asarray(f, dtype=np.float64)
    return bool(np.all(np.isfinite(a)) and np.all(a > 0))


@lru_cache(maxsize=4)
def _load(path: str) -> dict | None:
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if _valid(d) else None


def load() -> dict | None:
    """The committed data, or None when missing or malformed.
    ``STEADY_HABITS_PATH`` overrides the path (tests and studies)."""
    return _load(os.environ.get("STEADY_HABITS_PATH", "") or str(DATA_PATH))


def steady_habits(measurement: str = MEASUREMENT) -> frozenset[str]:
    """The steadiest habits (codes), for leaning on with a short paper or a
    paper in a new genre. Empty when the data is missing or the paper was
    measured with another measurement than the one the list was built on."""
    d = load()
    if d is None or measurement != MEASUREMENT:
        return frozenset()
    return frozenset(d["steadiest"])


def preregistered_steady() -> frozenset[str]:
    """The habits that passed the study's pre-registered rule (none did)."""
    d = load()
    return frozenset(d["steady"]) if d is not None else frozenset()


def not_safe_habits(measurement: str = MEASUREMENT) -> dict[str, str]:
    """Habit code -> plain reason ("moves with genre", "pushed one way on
    short papers", "too noisy on short papers")."""
    d = load()
    if d is None or measurement != MEASUREMENT:
        return {}
    return dict(d["not_safe"])


def steadiness_factor(measurement: str = MEASUREMENT) -> np.ndarray | None:
    """Per-habit weight ``sqrt(r_steady / (1 + r_steady))``, median 1 over
    the compared habits, clipped to [0.25, 2]; 1.0 for habits that are never
    compared. None when the data is missing or the measurement differs."""
    d = load()
    if d is None or measurement != MEASUREMENT:
        return None
    return np.asarray(d["factor"], dtype=np.float64)
