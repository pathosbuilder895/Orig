"""Work out a reading of a paper once, not once per caller.

Scoring one paper asks the same questions of it many times: the extractor, the
opportunity counts, the evidence page's plain values and its quotes each start
again from the stored text. This module lets them share one prepared paper and
one answer per question. It never changes an answer:

- ``prepared(text)`` keeps the last few papers' ``preprocess`` output and
  ``TextDoc``, keyed as ``feature_flags.text_cache`` keys everything (the text,
  the measurement switches and the teacher's choice of parts).
- ``once_per_paper`` keeps a function's answer on the ``TextDoc`` it was asked
  about, so it lives and dies with that paper. FEATURE_SET=3 only: its rules
  are the slow ones, and every one of them reads the paper's parse. Only for functions whose answer
  depends on the paper and the switches alone.

An answer worked out without the language model is a stand-in and is never
kept, so the readings recover as soon as the model loads.
"""

from __future__ import annotations

import functools
import threading
from collections import OrderedDict
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, TypeVar

from . import feature_flags as _ff
from . import part_overrides as _part_overrides

if TYPE_CHECKING:
    from .preprocess import CitationData
    from .tier1 import TextDoc

F = TypeVar("F", bound=Callable[..., Any])

#: Papers kept: one analysis reads the new paper and its past papers. The
#: character budget bounds memory (the pilot has 512 MB): a parsed paper takes
#: about 400 bytes per character. The newest paper is always kept.
KEEP_PAPERS = 16
KEEP_CHARACTERS = 120_000

_papers: OrderedDict[tuple, tuple[str, CitationData, TextDoc]] = OrderedDict()
_lock = threading.Lock()
_hits = _misses = 0


def trim_oldest(kept: OrderedDict, size: Callable[[Any], int], at_least: int = 1) -> None:
    """Drop the oldest entries past ``KEEP_PAPERS`` or ``KEEP_CHARACTERS``,
    never below ``at_least``. ``size`` reads an entry's length from its key."""
    total = sum(size(k) for k in kept)
    while len(kept) > at_least and (len(kept) > KEEP_PAPERS or total > KEEP_CHARACTERS):
        key, _ = kept.popitem(last=False)
        total -= size(key)


def prepared(text: str) -> tuple[str, CitationData, TextDoc]:
    """``(prose, citation data, TextDoc)`` of a stored paper, as measured now.
    Read only: every caller gets the same objects."""
    from .preprocess import preprocess
    from .tier1 import TextDoc

    global _hits, _misses
    key = (text, _ff.cache_key(), _part_overrides.for_text(text))
    with _lock:
        found = _papers.get(key)
        if found is not None:
            _papers.move_to_end(key)
            _hits += 1
            return found
        _misses += 1
    prose, citation_data = preprocess(text)
    made = (prose, citation_data, TextDoc.for_paper(prose, citation_data))
    with _lock:
        _papers[key] = made
        _papers.move_to_end(key)
        trim_oldest(_papers, lambda k: len(k[0]))
    return made


def _forget() -> None:
    global _hits, _misses
    with _lock:
        _papers.clear()
        _hits = _misses = 0


def _info() -> functools._CacheInfo:
    with _lock:
        return functools._CacheInfo(_hits, _misses, KEEP_PAPERS, len(_papers))


prepared.cache_clear = _forget  # type: ignore[attr-defined]
prepared.cache_info = _info  # type: ignore[attr-defined]


def _own_copy(answer: Any) -> Any:
    """Lists and dicts are copied, so a caller that edits its answer cannot
    change the next caller's."""
    if type(answer) is list:
        return list(answer)
    if type(answer) is tuple:
        return tuple(_own_copy(x) for x in answer)
    if type(answer) is dict:
        return dict(answer)
    return answer


def _once(doc: Any, question: Any, work_out: Callable[[], Any]) -> Any:
    kept = getattr(doc, "__dict__", {}).get("_answers")
    if kept is None or not _ff.text_v3():
        return work_out()  # a stand-in document, or rules that need no parse
    key = (question, _ff.cache_key())
    if key in kept:
        return _own_copy(kept[key])
    if doc.spacy_doc is None:  # parsed first, so the answer cannot be a stand-in
        return work_out()
    answer = work_out()
    kept[key] = answer
    return _own_copy(answer)


def once_with(doc: Any, citation_data: CitationData, work_out: Callable[[], Any]) -> Any:
    """``work_out()`` once for a paper and its own citation data together."""
    answers = getattr(doc, "__dict__", {}).get("_answers")
    if answers is not None:  # held, so its id cannot come to mean another object
        answers[("citations", id(citation_data))] = citation_data
    return _once(doc, ("with citations", id(citation_data)), work_out)


def once_per_paper(fn: F) -> F:
    """Keep ``fn(doc)``'s answer on ``doc`` (a ``TextDoc``), per switch state."""

    @functools.wraps(fn)
    def wrapper(doc: Any) -> Any:
        return _once(doc, fn, lambda: fn(doc))

    return wrapper  # type: ignore[return-value]
