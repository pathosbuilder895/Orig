"""Topic masking: hide content words before measuring (validation tool).

Stamatatos (2017, EACL, "Authorship attribution using text distortion")
replaced every word outside the most common English words with a mask of
the same length, keeping punctuation and the common words, so that what is
left describes how a writer writes rather than what they write about.

``mask_topic_words`` is that idea adapted so Original's own measurements can
still read the result: a masked word is still a word of the same length with
the same capitals (lowercase letters become ``x``, capitals ``X``), digits
become ``0``, and every space, line break, paragraph break and punctuation
mark is kept exactly. The words kept are rule D's function words
(``original/rule_d/textprofile.py`` ``FUNCTION_WORDS``, the list rule D's
masked profile uses) and contractions of them ("don't", "it's", "we'll").

Used by ``validation/topic_mask/`` only. No scoring path calls it; see
``docs/research/2026-12-12-topic-masking.md`` for what the study found.
"""

from __future__ import annotations

import re

from ..rule_d.textprofile import FUNCTION_WORDS

KEEP = frozenset(FUNCTION_WORDS)

# A word: letters (any script), optionally joined by apostrophes ("don't").
_WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*")
_DIGIT = re.compile(r"\d")
_CLITICS = frozenset({"s", "re", "ve", "ll", "d", "m"})
# n't forms whose base is not itself a kept word ("ca" in can't, "wo" in won't).
_NEGATIVES = frozenset({"can't", "won't", "shan't", "ain't", "don't"})


def is_kept(word: str) -> bool:
    """True when ``word`` survives masking: a function word or a contraction of one."""
    w = word.lower().replace("’", "'")
    if w in KEEP or w in _NEGATIVES:
        return True
    if w.endswith("n't"):
        return w[:-3] in KEEP
    if "'" in w:
        base, _, clitic = w.rpartition("'")
        return base in KEEP and clitic in _CLITICS
    return False


def _mask_word(m: re.Match) -> str:
    word = m.group(0)
    if is_kept(word):
        return word
    return "".join(
        ("X" if ch.isupper() else "x") if ch.isalpha() else ch for ch in word
    )


def mask_topic_words(text: str) -> str:
    """Return ``text`` with every content word masked letter by letter.

    Same length, same whitespace and punctuation, same capitals; digits
    become ``0``. Pure: no model, no state.
    """
    if not text:
        return text
    return _DIGIT.sub("0", _WORD.sub(_mask_word, text))
