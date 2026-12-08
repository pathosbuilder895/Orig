"""features/norm_v3.py: the 0-1 bounds for measurement version fs3.

Every habit's raw value is mapped onto 0-1 with per-habit bounds
(``constants.NORM_BOUNDS``, clipped at both ends). Under ``FEATURE_SET=3``
many habits count something different or on another scale, so their old
bounds clip most papers or squeeze them into a sliver of the range.

``NORM_BOUNDS_V3`` holds new bounds for those habits only, read from the
committed ``original/data/norm_bounds_fs3.json`` (written by
``scripts/calibrate_fs3_bounds.py``, with its corpus, date, method and git
commit under ``provenance``). ``bounds(code)`` is the one place that picks:
the fs3 entry while ``feature_flags.text_v3()`` is on and the habit has one,
otherwise ``NORM_BOUNDS`` itself. So with FEATURE_SET unset, 1 or 2 nothing
changes (``tests/test_norm_bounds_fs3.py``), and ``NORM_BOUNDS`` is never
edited.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from types import MappingProxyType
from typing import Any

from ..constants import BASE_FEATURE_CODES, NORM_BOUNDS, TIER17_CODES, TIER18_CODES
from . import feature_flags as _ff

DATA_PATH = Path(__file__).resolve().parent.parent / "data" / "norm_bounds_fs3.json"

#: Habits a fs3 table may hold: whole-paper habits measured from the text.
#: Keystroke habits (Tier 17) and the disabled uniformity tier (Tier 18) are
#: set to their bound midpoints when off, and comparison habits are computed
#: at scoring time, so none of them is calibrated here.
CALIBRATABLE = frozenset(BASE_FEATURE_CODES) - frozenset(TIER17_CODES) - frozenset(TIER18_CODES)


def load(path: Path = DATA_PATH) -> tuple[dict[str, tuple[float, float]], dict[str, Any]]:
    """(bounds, provenance) from a fs3 bounds file. Raises ValueError when the
    file names an unknown habit or a bound that is not a finite lo < hi."""
    doc = json.loads(path.read_text())
    if doc.get("schema") != 1 or doc.get("measurement") != "fs3":
        raise ValueError(f"{path.name}: not a schema-1 fs3 bounds file")
    out: dict[str, tuple[float, float]] = {}
    for code, entry in doc["bounds"].items():
        if code not in CALIBRATABLE:
            raise ValueError(f"{path.name}: {code!r} is not a calibratable habit")
        lo, hi = float(entry["lo"]), float(entry["hi"])
        if not (math.isfinite(lo) and math.isfinite(hi) and lo < hi):
            raise ValueError(f"{path.name}: {code} bounds ({lo}, {hi}) are not lo < hi")
        out[code] = (lo, hi)
    return out, doc.get("provenance", {})


# A missing file means "no fs3 bounds yet" (every habit keeps NORM_BOUNDS), so
# the calibration script can run before its first output exists. The file is
# committed, and tests/test_norm_bounds_fs3.py fails if it is not there.
_BOUNDS, PROVENANCE = load() if DATA_PATH.exists() else ({}, {})
NORM_BOUNDS_V3: MappingProxyType[str, tuple[float, float]] = MappingProxyType(_BOUNDS)


def bounds_digest() -> str:
    """SHA-256 (hex) of the fs3 bounds in force: every habit's (lo, hi) from
    ``NORM_BOUNDS_V3``, in a canonical order and spelling. A stored or cached
    fs3 vector holds values normalised through these bounds, so anything that
    keys or stamps one carries this digest (``rules_stamp.stamp``,
    ``validation/vector_cache.py``) and goes stale when a bound moves.

    Only lo and hi enter it: the file's provenance, percentiles and paper
    counts change no measurement, so re-running the calibration with the same
    result keeps every stored fs3 measurement current. ``NORM_BOUNDS`` itself
    is not in it because it never changes (constants.py)."""
    canon = json.dumps(
        {code: [float(lo), float(hi)] for code, (lo, hi) in sorted(NORM_BOUNDS_V3.items())},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def bounds_for(code: str, v3: bool) -> tuple[float, float] | None:
    """The bounds of ``code`` under fs3 (``v3``) or not; None when it has none."""
    if v3:
        found = NORM_BOUNDS_V3.get(code)
        if found is not None:
            return found
    return NORM_BOUNDS.get(code)


def bounds(code: str) -> tuple[float, float]:
    """The bounds of ``code`` for the measurement in force (KeyError if none)."""
    if _ff.text_v3():
        found = NORM_BOUNDS_V3.get(code)
        if found is not None:
            return found
    return NORM_BOUNDS[code]
