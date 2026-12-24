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
0 to 1 for a habit that is a share by definition (``SHARES_BY_DEFINITION``),
``SET_BY_HAND`` for the one the corpus cannot scale,
otherwise ``NORM_BOUNDS`` itself. So with FEATURE_SET unset, 1 or 2 nothing
changes (``tests/test_norm_bounds_fs3.py``), and ``NORM_BOUNDS`` is never
edited.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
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

#: Shares by definition: 0 and 1 are what the habit itself allows, whatever the
#: papers at hand show (every source named, never named). Most papers of the
#: calibration corpus cite nothing or end no paragraph open, so its percentiles
#: rest on a handful of papers and cut the range short, and ``NORM_BOUNDS`` was
#: set for what v1 counted under these names (a rate per 100 words, an entropy
#: in bits). When the fs3 table has no entry for one of them, 0 to 1 is used,
#: never ``NORM_BOUNDS``.
SHARES_BY_DEFINITION = frozenset(
    {
        "paraphrase_density",
        "ibid_usage_rate",
        "source_loyalty_index",
        "citation_style_consistency",
        "citation_position_pref",
        "signal_verb_assertiveness",
        "signal_verb_entropy",
        "catastrophe_index",
        "clausulae_consistency",
    }
)
SHARE_BOUNDS = (0.0, 1.0)

#: Set by hand because the calibration corpus (novels, sermons, study essays)
#: is the wrong kind of paper for the habit: 18% of its papers bring in a
#: source at all, so its percentiles gave 0 to 0.053, and every school paper
#: that cites read as the maximum. In the 48 marked school papers of
#: ``validation/source_sentences`` (dev_1, dev_2) the share runs from 0.06 to
#: 0.46 (P05 and P95 of the 45 that cite), so the top is 0.5: every second
#: sentence brings in a source. Never in the fs3 table.
SET_BY_HAND = {"source_integration_style": (0.0, 0.5)}


def _without_table(code: str) -> tuple[float, float] | None:
    """What fs3 reads a habit on when the table has no entry for it, if that
    is not ``NORM_BOUNDS``."""
    if code in SHARES_BY_DEFINITION:
        return SHARE_BOUNDS
    return SET_BY_HAND.get(code)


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


# The table is read on first fs3 use, not at import: pipeline imports this
# module for every measurement, so a broken file must not break v1 or fs2
# extraction. A missing file means "no fs3 bounds yet" (every habit keeps
# NORM_BOUNDS), so the calibration script can run before its first output
# exists. The file is committed, and tests/test_norm_bounds_fs3.py fails if it
# is not there. ``NORM_BOUNDS_V3`` and ``PROVENANCE`` stay module attributes
# (served by ``__getattr__`` below); a test may still monkeypatch
# ``NORM_BOUNDS_V3``, and the functions here read the patched value.
_CACHE: tuple[MappingProxyType[str, tuple[float, float]], dict[str, Any]] | None = None


def _loaded() -> tuple[MappingProxyType[str, tuple[float, float]], dict[str, Any]]:
    """(table, provenance), read from ``DATA_PATH`` once and cached. Raises
    ValueError naming the file when it is not a valid fs3 bounds file."""
    global _CACHE
    if _CACHE is None:
        path = DATA_PATH
        if path.exists():
            try:
                found, provenance = load(path)
            except (ValueError, KeyError, TypeError) as exc:
                raise ValueError(
                    f"fs3 bounds file {path} could not be read ({type(exc).__name__}: {exc}); "
                    "FEATURE_SET=3 cannot measure without it"
                ) from exc
        else:
            found, provenance = {}, {}
        _CACHE = (MappingProxyType(found), provenance)
    return _CACHE


def _table() -> Mapping[str, tuple[float, float]]:
    patched = globals().get("NORM_BOUNDS_V3")
    return patched if patched is not None else _loaded()[0]


def __getattr__(name: str) -> Any:
    if name == "NORM_BOUNDS_V3":
        return _loaded()[0]
    if name == "PROVENANCE":
        return _loaded()[1]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def bounds_digest() -> str:
    """SHA-256 (hex) of the fs3 bounds in force: every habit's (lo, hi) from
    ``NORM_BOUNDS_V3``, ``SHARES_BY_DEFINITION`` and ``SET_BY_HAND``, in a
    canonical order and spelling. A stored or cached fs3 vector holds values normalised through
    these bounds, so anything that keys or stamps one carries this digest (``rules_stamp.stamp``,
    ``validation/vector_cache.py``) and goes stale when a bound moves.

    Only lo and hi enter it: the file's provenance, percentiles and paper
    counts change no measurement, so re-running the calibration with the same
    result keeps every stored fs3 measurement current. ``NORM_BOUNDS`` itself
    is not in it because it never changes (constants.py); the 0 to 1 of a share
    the table leaves out is, because it replaces ``NORM_BOUNDS``."""
    in_force = {
        **dict.fromkeys(SHARES_BY_DEFINITION, SHARE_BOUNDS),
        **SET_BY_HAND,
        **_table(),
    }
    canon = json.dumps(
        {code: [float(lo), float(hi)] for code, (lo, hi) in sorted(in_force.items())},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def bounds_for(code: str, v3: bool) -> tuple[float, float] | None:
    """The bounds of ``code`` under fs3 (``v3``) or not; None when it has none."""
    if v3:
        found = _table().get(code)
        if found is not None:
            return found
        found = _without_table(code)
        if found is not None:
            return found
    return NORM_BOUNDS.get(code)


def bounds(code: str) -> tuple[float, float]:
    """The bounds of ``code`` for the measurement in force (KeyError if none)."""
    if _ff.text_v3():
        found = _table().get(code)
        if found is not None:
            return found
        found = _without_table(code)
        if found is not None:
            return found
    return NORM_BOUNDS[code]
