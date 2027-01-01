"""One shared ``en_core_web_sm`` pipeline for every spaCy user in the engine.

Tier 5, Tier 11, the prosodic tier and the tension arc each used to call
``spacy.load("en_core_web_sm", ...)`` on their own, so one process held four
copies of the same model (about 40 MB each on top of spaCy itself). On the
512 MB pilot instance that duplication was the difference between headroom
and an out-of-memory restart (2026-11-17).

Now the model is loaded once, guarded by a lock, and each caller gets a
:class:`PipelineView` that runs it with the same components switched off as
its old reduced load (``nlp(text, disable=...)``). Switching a component off
per call skips exactly what a load-time ``disable=`` skipped: the remaining
components see the same tokens and predict the same tags, parses and
sentence boundaries, so the measurements are unchanged
(``tests/test_shared_spacy_model.py`` checks the whole feature vector).

Failures behave as before: :func:`load_view` raises the ``ImportError`` /
``OSError`` that ``spacy.load`` raised, and each caller keeps its own
"unavailable" handling.

:func:`language_model_ready` is what the routes ask before they measure
(``routers/language_guard.py``). It is cheap once the model is loaded. After a
failed load it answers False for ``RETRY_SECONDS`` without trying again, then
one caller tries while the others are still told False. When a later try works,
the "unavailable" marks the extractors kept from the failed one are dropped, so
nothing is measured with stand-in values after recovery.
"""

from __future__ import annotations

import logging
import sys
import threading
import time
from collections.abc import Iterable
from typing import Any

log = logging.getLogger(__name__)

MODEL_NAME = "en_core_web_sm"

#: How long a failed load is remembered before one request tries again.
RETRY_SECONDS = 60.0

_lock = threading.Lock()
# (spacy module, loaded pipeline). Keyed on the module object so a substitute
# ``spacy`` placed in ``sys.modules`` (the tests' "model missing" arm) is
# asked to load instead of the cached real pipeline being handed back.
_shared: tuple[Any, Any] | None = None

_try_lock = threading.Lock()  # one readiness try at a time
# (what failed to load, when): set by every failed load, cleared by the next
# readiness check that works. A failure counts only against the loader that
# failed, so a test's substitute loader leaves nothing behind.
_failure: tuple[tuple[Any, Any, Any], float] | None = None

# Marks an extractor keeps for the life of the process after a failed load:
# (module, attribute, the mark, the untested value to go back to).
_KEPT_MARKS = (
    ("original.features.tier5", "_nlp", "unavailable", None),
    ("original.features.tier11", "_nlp", "unavailable", None),
    ("original.features.tier16", "_NLP", "unavailable", None),
    ("original.features.tier2", "_lemmatizer", False, None),
    ("original.features.prosodic", "_spacy_ok", False, None),
    ("original.features.prosodic", "_word_lists", False, None),
    ("original.tension_arc", "_spacy_available", False, None),
)
# Per-text answers that may have been worked out without the model.
_KEPT_ANSWERS = (
    ("original.features.tier3", "_opening_verb"),
    ("original.features.tier3", "_fronted_command"),
    ("original.features.word_forms", "word_tables"),
    ("original.features.word_forms", "base_forms"),
    ("original.features.nothing_to_measure", "unmeasured_codes"),
    ("original.features.once", "prepared"),
    ("original.evidence", "engine_view"),
    ("original.habit_examples", "_paper"),
    ("original.evidence", "_paper_values"),
    ("original.evidence", "_light_raw"),
)


def shared_nlp():
    """The full pipeline, loaded once per process. Raises what ``spacy.load`` raises."""
    global _shared
    try:
        import spacy  # looked up each call: honours a substituted module
    except Exception:
        _note_failure()
        raise

    cached = _shared
    if cached is not None and cached[0] is spacy:
        return cached[1]
    with _lock:
        cached = _shared
        if cached is not None and cached[0] is spacy:
            return cached[1]
        try:
            nlp = spacy.load(MODEL_NAME)
        except Exception:
            _note_failure()
            raise
        _shared = (spacy, nlp)
        return nlp


class PipelineView:
    """The shared pipeline with some components switched off for every call."""

    __slots__ = ("_nlp", "_disable")

    def __init__(self, nlp: Any, disable: Iterable[str]) -> None:
        self._nlp = nlp
        self._disable = tuple(disable)

    @property
    def disabled(self) -> tuple[str, ...]:
        return self._disable

    def __call__(self, text, **kwargs):
        return self._nlp(text, disable=self._disable, **kwargs)

    def pipe(self, texts, **kwargs):
        return self._nlp.pipe(texts, disable=self._disable, **kwargs)

    def __getattr__(self, name: str) -> Any:  # vocab, pipe_names, meta, ...
        return getattr(self._nlp, name)


def load_view(disable: Iterable[str] = ()):
    """The shared pipeline as the caller's old ``spacy.load(..., disable=...)``.

    With nothing disabled this is the shared pipeline itself.
    """
    nlp = shared_nlp()
    disable = tuple(disable)
    return PipelineView(nlp, disable) if disable else nlp


def _loader() -> tuple[Any, Any, Any]:
    spacy = sys.modules.get("spacy")
    return spacy, getattr(spacy, "load", None), shared_nlp


def _note_failure() -> None:
    global _failure
    _failure = (_loader(), time.monotonic())


def language_model_failed() -> bool:
    """True when the last try to load the model failed. Never tries itself."""
    failure = _failure
    return failure is not None and failure[0] == _loader()


def _failed_just_now() -> bool:
    failure = _failure
    return (
        failure is not None
        and failure[0] == _loader()
        and time.monotonic() - failure[1] < RETRY_SECONDS
    )


def _forget_stand_ins() -> None:
    """Drop what the extractors kept from a failed load, so they ask again."""
    for module, name, mark, untested in _KEPT_MARKS:
        mod = sys.modules.get(module)
        if mod is not None and getattr(mod, name) == mark:
            setattr(mod, name, untested)
    for module, name in _KEPT_ANSWERS:
        mod = sys.modules.get(module)
        if mod is not None:
            getattr(mod, name).cache_clear()


def language_model_ready() -> bool:
    """True when the shared pipeline is loaded or loads now. Never raises.

    Measuring without it stores stand-in values, so any failure to load
    counts, not only a missing package."""
    global _failure
    if _failed_just_now():
        return False
    # First load: wait for it. After a failure: one caller tries, the rest are
    # told False at once instead of queueing behind a slow load.
    if not _try_lock.acquire(blocking=not language_model_failed()):
        return False
    try:
        if _failed_just_now():  # it failed while this caller waited
            return False
        try:
            shared_nlp()
        except Exception:
            _note_failure()
            log.error(
                "LANGUAGE MODEL %s DID NOT LOAD. Original is paused: it reads and stores "
                "no papers. Collections still works. Next try in %.0f seconds at the earliest.",
                MODEL_NAME,
                RETRY_SECONDS,
                exc_info=True,
            )
            return False
        if _failure is not None:
            _forget_stand_ins()
            _failure = None
        return True
    finally:
        _try_lock.release()


def reset_for_tests() -> None:
    global _shared, _failure
    with _lock:
        _shared = None
        _failure = None
