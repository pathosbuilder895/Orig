"""The word a misspelled word stands for (FEATURE_SET=3).

A student who writes "oppertunity" or "goverment" used the word "opportunity"
or "government". The habits that count words by how they are built (abstract
nouns, words with a Latin ending) and by what form of a verb they are (the
passive) should read the word meant, so a paper's spelling does not change
them.

Only a word no list holds is looked up, and only words one slip away are
offered: one letter missing, extra or changed, or two neighbours swapped, with
the first letter right (most slips are one letter and the first is rarely
wrong: Damerau 1964; Pollock & Zamora 1984). The words offered are those the
pronunciation dictionary holds too, which leaves out the rare ones no student
meant ("oatenest", "ecclesiae"). A caller decides from *all* the words offered,
so a word that could be either of two is not guessed.
"""

from __future__ import annotations

from functools import lru_cache

from ..constants import FUNCTION_WORDS
from .word_forms import base_forms, word_tables

_LETTERS = "abcdefghijklmnopqrstuvwxyz"
#: Shorter words have too many neighbours; no word on the lists is longer.
_MIN_LETTERS, _MAX_LETTERS = 6, 20


def _held(word: str, words: dict[str, frozenset[str]]) -> bool:
    return any(word in listed for listed in words.values())


@lru_cache(maxsize=20000)
def is_known(word: str) -> bool:
    """``word`` (lower case) is on the word lists, itself or as a form of one
    that is. True without the lists: then nothing is a misspelling."""
    tables = word_tables()
    if tables is None:
        return True
    exceptions, words, _, _ = tables
    return (
        _held(word, words)
        or word in FUNCTION_WORDS
        or any(word in forms for forms in exceptions.values())
        or bool(base_forms(word))
        or (word.endswith("ly") and (word[:-2] in words["adj"] or word[:-1] + "e" in words["adj"]))
    )


@lru_cache(maxsize=20000)
def meant(word: str) -> frozenset[str]:
    """The known words one slip away from ``word`` (lower case), or none when it
    is a known word, holds anything but letters, or is too short to tell."""
    if not (_MIN_LETTERS <= len(word) <= _MAX_LETTERS and word.isascii() and word.isalpha()):
        return frozenset()
    if is_known(word):
        return frozenset()
    near = set()
    for i in range(1, len(word) + 1):
        head, tail = word[:i], word[i:]
        near.update(head + c + tail for c in _LETTERS)
        if tail:
            near.add(head + tail[1:])
            near.update(head + c + tail[1:] for c in _LETTERS)
        if len(tail) > 1:
            near.add(head + tail[1] + tail[0] + tail[2:])
    from .prosodic import pronunciations  # prosodic reads this module too

    return frozenset(w for w in near if is_known(w) and pronunciations(w))
