"""Measurement-version switches for the writing-habit features.

Four switches, all OFF by default. With all off every measurement, vector and
score is byte-for-byte what it was before they existed
(``tests/config/test_flag_byte_identity.py``).

``FEATURE_SET`` (default ``1``)
    ``2`` turns on the reworked word-list habits (``features/lexicon_v2.py``):
    hedging (Hyland 2005 list, word-class aware), modal verbs (tagged modals
    only, so "May 2026" is not a modal), confident-statement words (whole-word
    phrases, no double counts) and linking words (position rules for "so",
    "then", "first", "that is"). ``3`` is everything ``2`` does plus the
    corrected text handling of ``features/text_rules.py`` (scripture
    references and large numbers kept whole, one word per contraction
    whichever apostrophe is typed, sentence breaks after a closing quote or
    bracket, headings and common abbreviations kept out of sentences); its
    rules are versioned (``text_rules.RULES_VERSION``). Any other value means
    ``1``.

``MATTER_SPLITTER_ENABLED`` (default off)
    On: ``features/matter.py`` sets aside the title page, the heading block,
    an abstract, section headings, running heads and page numbers, verified
    notes and footnotes and a verified list of sources (up to an appendix)
    before anything is measured, in place of the older back-matter rule; a
    PDF upload's measured body is also reflowed into paragraphs
    (``features/pdf_reflow.py``; stored text never changes). Cover letters and
    notes without years outside a verified notes block are not detected.

``PARAGRAPH_BREAKS_ENABLED`` (default off)
    On: a measured body with no blank line at all whose lines are paragraph
    length (``features/paragraphs.py``: most of its words on lines of at least
    25 words that end a sentence, as a Word paste gives) has each single line
    break read as a paragraph break, so it is measured exactly as the same
    text pasted with blank lines between paragraphs. Any other text is
    measured unchanged. Combines with the others: ``para``, ``matter+para``,
    ``fs2+para``, ``fs2+matter+para``.

``QUOTE_STRIP_ENABLED`` (default off)
    On: double-quoted quotations of 8 words or more (``features/quotes.py``)
    are left out of the measured prose too, not only those over 40 words.
    FS3 also removes attributed and set-off quotations regardless of length.
    Combines with the others: ``quote``, ``fs2+quote``, ``matter+quote``,
    ``para+quote``, ``fs3+matter+para+quote`` and so on.

``UPLOAD_ALSO_MEASURE`` (default empty)
    A measurement id (e.g. ``fs2+matter``): each newly added past paper also
    stores that measurement beside its default one. Off: nothing extra runs.

Past papers' ``vector`` is always the default ``v1`` measurement; other
measurements are stored beside it and filled in by
``scripts/backfill_measurements.py``. A score uses the requested measurement
only when every past paper has it, otherwise the default, and says which it
used (``original/measurement.py``, ADR-014). Do not switch any on for live
scoring before the backfill and a recalibration.
"""

from __future__ import annotations

import functools
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import TypeVar

from . import part_overrides as _part_overrides

T = TypeVar("T")

_ON_VALUES = frozenset({"1", "on", "true", "yes"})


#: Named measurements: (feature set, splitter on, paragraph breaks on, quotes
#: left out). "v1" is the default and the measurement every stored
#: ``BaselineSample.vector`` was made with.
_BASE: dict[str, tuple[int, bool, bool]] = {
    "v1": (1, False, False),
    "fs2": (2, False, False),
    "matter": (1, True, False),
    "fs2+matter": (2, True, False),
    "para": (1, False, True),
    "fs2+para": (2, False, True),
    "matter+para": (1, True, True),
    "fs2+matter+para": (2, True, True),
    # FEATURE_SET=3: fs2 plus the corrected text handling (features/text_rules.py).
    "fs3": (3, False, False),
    "fs3+matter": (3, True, False),
    "fs3+para": (3, False, True),
    "fs3+matter+para": (3, True, True),
}
MEASUREMENTS: dict[str, tuple[int, bool, bool, bool]] = {
    **{mid: (*key, False) for mid, key in _BASE.items()},
    # QUOTE_STRIP_ENABLED (features/quotes.py): "+quote" on every id above.
    **{("quote" if mid == "v1" else mid + "+quote"): (*key, True) for mid, key in _BASE.items()},
}
_ID_OF = {key: mid for mid, key in MEASUREMENTS.items()}

#: Set by ``measuring()``: the measurement in force for this context,
#: overriding the environment. A ContextVar, so one request's choice never
#: leaks into another thread's.
_OVERRIDE: ContextVar[tuple[int, bool, bool, bool] | None] = ContextVar(
    "measurement_override", default=None
)


_FEATURE_SETS = {"2": 2, "3": 3}


def _env_feature_set() -> int:
    return _FEATURE_SETS.get(os.environ.get("FEATURE_SET", "1").strip(), 1)


def _env_matter() -> bool:
    return os.environ.get("MATTER_SPLITTER_ENABLED", "0").strip().lower() in _ON_VALUES


def _env_para() -> bool:
    return os.environ.get("PARAGRAPH_BREAKS_ENABLED", "0").strip().lower() in _ON_VALUES


def _env_quote() -> bool:
    return os.environ.get("QUOTE_STRIP_ENABLED", "0").strip().lower() in _ON_VALUES


def feature_set() -> int:
    """2 or 3 only when FEATURE_SET is exactly "2" or "3" (spaces ignored);
    otherwise 1.
    Inside ``measuring()``, the measurement named there."""
    override = _OVERRIDE.get()
    return override[0] if override is not None else _env_feature_set()


def lexicon_v2() -> bool:
    return feature_set() >= 2


def text_v3() -> bool:
    """The corrected text handling (features/text_rules.py): FEATURE_SET=3."""
    return feature_set() >= 3


def matter_splitter_enabled() -> bool:
    override = _OVERRIDE.get()
    return override[1] if override is not None else _env_matter()


def paragraph_breaks_enabled() -> bool:
    override = _OVERRIDE.get()
    return override[2] if override is not None else _env_para()


def quote_strip_enabled() -> bool:
    override = _OVERRIDE.get()
    return override[3] if override is not None else _env_quote()


def _state() -> tuple[int, bool, bool, bool]:
    return (
        feature_set(),
        matter_splitter_enabled(),
        paragraph_breaks_enabled(),
        quote_strip_enabled(),
    )


def cache_key() -> tuple:
    """The switch state, for any cache keyed on a paper's text. With the
    paragraph and quote switches off it is the two-part key it always was
    (so caches keyed on it, ``validation/vector_cache.py`` among them, are
    unchanged), and with only the quote switch off the three-part one."""
    fs, matter, para, quote = _state()
    if quote:
        return (fs, matter, para, True)
    return (fs, matter, True) if para else (fs, matter)


def requested_measurement() -> str:
    """The measurement the environment asks for ("v1" with every switch off)."""
    return _ID_OF[(_env_feature_set(), _env_matter(), _env_para(), _env_quote())]


def current_measurement() -> str:
    """The measurement in force right now (``measuring()`` or the environment)."""
    return _ID_OF[_state()]


@contextmanager
def measuring(measurement: str) -> Iterator[None]:
    """Measure as ``measurement`` inside this block, whatever the environment says."""
    token = _OVERRIDE.set(MEASUREMENTS[measurement])
    try:
        yield
    finally:
        _OVERRIDE.reset(token)


@contextmanager
def without_text_v3() -> Iterator[None]:
    """Use the old text handling inside this block, every other switch as it
    is. For readings fitted on the old rules that are not a measurement (the
    genre label: its rules and model were built on the old word and sentence
    split, and the label is stored with the paper). Outside FEATURE_SET=3 it
    changes nothing."""
    fs, matter, para, quote = _state()
    if fs < 3:
        yield
        return
    token = _OVERRIDE.set((2, matter, para, quote))
    try:
        yield
    finally:
        _OVERRIDE.reset(token)


def set_measurement(measurement: str) -> None:
    """Measure as ``measurement`` for the rest of the current context. For a
    caller that already runs in its own copied context (the score routes run
    in ``contextvars.copy_context().run``); elsewhere use ``measuring()``."""
    _OVERRIDE.set(MEASUREMENTS[measurement])


def is_text_v3(measurement: str) -> bool:
    """Is ``measurement`` a FEATURE_SET=3 id ("fs3", "fs3+matter", ...)?"""
    return MEASUREMENTS.get(measurement, (1, False, False))[0] >= 3


def upload_also_measure() -> str | None:
    """UPLOAD_ALSO_MEASURE: a measurement to store next to the default one on
    every new past paper (e.g. "fs2+matter"). Unset, empty, "v1" or unknown:
    None (off), so a new upload costs exactly one extraction."""
    value = os.environ.get("UPLOAD_ALSO_MEASURE", "").strip()
    return value if value in MEASUREMENTS and value != "v1" else None


def text_cache(maxsize: int) -> Callable[[Callable[[str], T]], Callable[[str], T]]:
    """``functools.lru_cache`` for a function of one paper's text, keyed on the
    text *and* the switch state (and the teacher's choice of parts that text
    carries, when it applies), so a value computed under one setting is never
    served under another. Keeps ``cache_clear``/``cache_info``/``__wrapped__``.
    With every switch off it caches exactly as ``lru_cache(maxsize)`` did."""

    def deco(fn: Callable[[str], T]) -> Callable[[str], T]:
        @functools.lru_cache(maxsize=maxsize)
        def keyed(text: str, _key: tuple, _choice: object) -> T:
            return fn(text)

        @functools.wraps(fn)
        def wrapper(text: str) -> T:
            # The teacher's choice this paper's text carries, when it applies
            # (features.part_overrides), is part of the key; None otherwise.
            return keyed(text, cache_key(), _part_overrides.for_text(text))

        wrapper.cache_clear = keyed.cache_clear  # type: ignore[attr-defined]
        wrapper.cache_info = keyed.cache_info  # type: ignore[attr-defined]
        return wrapper

    return deco
