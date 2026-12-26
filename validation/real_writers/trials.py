"""Build own/other trials from writers' papers and turn flag records into two rates.

Pure code: no scoring and no corpus. Every choice is ordered by sha256 of the
seed and an id, so one seed always gives the same trials.
"""

from __future__ import annotations

import collections
import hashlib
from dataclasses import dataclass

import numpy as np

RESAMPLES, GOAL = 2000, 0.90


@dataclass
class Doc:
    writer: str
    group: str
    doc_id: str
    text: str


@dataclass
class Trial:
    claimed: str
    true_writer: str
    kind: str  # "own" or "other"
    past: tuple[str, ...]  # doc ids of the claimed writer
    new: str  # doc id of the true writer
    group: str
    mates: tuple[str, ...]  # writer ids


def _h(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def build_trials(
    docs: list[Doc], *, seed: str, past_min=3, past_max=5, classmates=24
) -> list[Trial]:
    """One own and one other trial per writer with at least ``past_min + 1`` docs.

    Writers with fewer docs take no part, not even as the other writer or a
    classmate. A writer with no other such writer in their group gets no trial,
    so the two kinds always balance.
    """
    by: dict[str, list[Doc]] = collections.defaultdict(list)
    for d in docs:
        by[d.writer].append(d)
    ordered = {
        w: sorted(ds, key=lambda d: _h(seed + d.doc_id))
        for w, ds in by.items()
        if len(ds) >= past_min + 1
    }
    group = {w: ds[0].group for w, ds in ordered.items()}

    trials = []
    for w in sorted(ordered):
        peers = [o for o in ordered if o != w and group[o] == group[w]]
        if not peers:
            continue
        other = min(peers, key=lambda o: _h(seed + w + o))
        past = tuple(d.doc_id for d in ordered[w][1 : 1 + past_max])
        ranked = sorted(peers, key=lambda o: _h(seed + "k" + w + o))
        for kind, true in (("own", w), ("other", other)):
            mates = tuple(o for o in ranked if o != true)[:classmates]
            trials.append(Trial(w, true, kind, past, ordered[true][0].doc_id, group[w], mates))
    return trials


def _interval(records: list[dict], passed) -> tuple[float, float]:
    """95% interval of the pass share, resampling writers with all their papers."""
    hits, seen = collections.Counter(), collections.Counter()
    for r in records:
        seen[r["claimed"]] += r["flagged"] is not None
        hits[r["claimed"]] += r["flagged"] is passed
    writers = sorted(seen)
    k = np.array([hits[w] for w in writers])
    n = np.array([seen[w] for w in writers])
    draws = np.random.default_rng(0).integers(len(writers), size=(RESAMPLES, len(writers)))
    top, bottom = k[draws].sum(axis=1), n[draws].sum(axis=1)
    # A resample made only of refused writers has no rate.
    low, high = np.percentile(top[bottom > 0] / bottom[bottom > 0], [2.5, 97.5])
    return float(low), float(high)


def metrics(records: list[dict]) -> dict:
    """The two rates, from records with ``claimed``, ``kind`` and ``flagged``.

    ``flagged`` is True, False or None (refused or machinery error). Per kind,
    ``n`` counts all records, ``n_refused`` the None ones, and ``rate`` is over
    the rest: own papers NOT flagged, other writers' papers flagged.
    """
    out: dict = {}
    for kind, passed in (("own", False), ("other", True)):
        mine = [r for r in records if r["kind"] == kind]
        flags = [r["flagged"] for r in mine if r["flagged"] is not None]
        out[kind] = {
            "n": len(mine),
            "n_refused": len(mine) - len(flags),
            "rate": sum(f is passed for f in flags) / len(flags) if flags else None,
            "interval": _interval(mine, passed) if flags else None,
        }
    out["meets_goal"] = all(
        out[k]["rate"] is not None and out[k]["rate"] >= GOAL for k in ("own", "other")
    )
    return out
