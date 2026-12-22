"""Which counters measured a stored past paper (R10).

A paper's stored ``vector`` is the default measurement as it was on the day it
was added. When the counters or the language model change, older papers and new
ones are measured with different rulers and nothing said so. Every new
measurement now carries a stamp:

* ``counters``: :data:`COUNTERS_VERSION`, raised by hand whenever a default
  value changes. ``tests/test_measurement_stamp.py`` pins the values of fixed
  texts and fails when they move without a new number;
* ``model`` and ``spacy``: the installed language model and library versions.

A paper without a stamp reads as "unknown", never as current. The stamp is
information for staff: no score reads it. ``scripts/reextract_baselines.py``
measures papers again and stamps them.
"""

from __future__ import annotations

from functools import lru_cache
from importlib import metadata

from .features.spacy_model import MODEL_NAME

#: Raise by one in the same change that alters any default ("v1") value.
COUNTERS_VERSION = 1


@lru_cache(maxsize=8)
def _installed(package: str) -> str:
    try:
        return metadata.version(package)
    except metadata.PackageNotFoundError:
        return "missing"


def current_stamp() -> dict[str, int | str]:
    """The stamp for a paper measured now. Reads installed package versions
    only, so a page that shows it never loads the language model."""
    return {
        "counters": COUNTERS_VERSION,
        "model": f"{MODEL_NAME} {_installed(MODEL_NAME)}",
        "spacy": _installed("spacy"),
    }


def status(sample) -> str:
    """``current``, ``older`` (measured by another version) or ``unknown``."""
    stamp = getattr(sample, "vector_rules", None)
    if not isinstance(stamp, dict) or not stamp:
        return "unknown"
    return "current" if stamp == current_stamp() else "older"


def counts(samples) -> dict[str, int]:
    """How many of ``samples`` are current, older and unknown."""
    out = {"current": 0, "older": 0, "unknown": 0}
    for sample in samples:
        out[status(sample)] += 1
    return out
