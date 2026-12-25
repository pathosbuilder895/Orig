"""Which words a word is a form of ("speaks", "forgotten" -> "speak", "forget").

Read by ``tier7.perplexity_proxy`` under ``FEATURE_SET=3``: a list of common
words holds "speak" but not "speaks", and a reader does not call "speaks" an
uncommon word. A form here is an inflection only: plural nouns, the forms of a
verb, and -er / -est on an adjective. A word built from another ("accurately",
"happiness") is a word of its own.

The word is judged by its spelling alone, so it counts the same everywhere in a
paper. Irregular forms and the words of each class come from the tables of the
spaCy lemmatizer already in use (WordNet's exception and index lists). An ending
is taken off only where the usual spelling rules allow it: "singed" is "singe",
not "sing", and "caped" is not "cap".
"""

from __future__ import annotations

import re
from functools import lru_cache

#: Words that look like a form of a common word and are another word: "wrought"
#: is not read as "work", "spokes" are not "spoke", "canned" is not "can".
_WORDS_APART = frozenset(
    "wrought wound brethren broker spokes felled felling fells felted felting founds founding "
    "sawed sawing saws dogged harried storied fatted canned canning donned donning "
    "japanned japanning bobbed bobbing droves tonier toniest wester worsted commoner stoner "
    "wheeler fielder scaler fiver flier flyer solider minuter minutest westerner easterner "
    "stranger exacts exacted exacting reales reis senti bani soli camerae joes".split()
)
#: Two-letter words that have forms; the rest of the list's short entries are
#: letters and abbreviations ("co", "st", "la").
_SHORT_WORDS = frozenset({"go", "do", "ad", "tv", "id"})

_VOWEL_STEM = re.compile(r"[^aeiou][aeiou][^aeiouwxy]$")  # "hop": doubles, or it was "hope"
_HISSES = re.compile(r"(?:s|x|z|sh)$")
_TAKES_ES = re.compile(r"(?:s|x|z|ch|sh|o)$")


@lru_cache(maxsize=1)
def word_tables() -> tuple[dict, dict, frozenset[str], dict] | None:
    """(irregular forms by class, words by class, verbs with an irregular past,
    ending rules by class), or None when the lemmatizer is not installed."""
    try:
        from .spacy_model import shared_nlp

        lookups = shared_nlp().get_pipe("lemmatizer").lookups
        irregular = lookups.get_table("lemma_exc")
        index = lookups.get_table("lemma_index")
        rules = lookups.get_table("lemma_rules")
    except (ImportError, OSError, KeyError, ValueError):  # pragma: no cover - no model
        return None
    exceptions = {c: irregular[c] for c in ("noun", "verb", "adj", "adv")}
    words = {c: frozenset(index[c]) for c in ("noun", "verb", "adj", "adv")}
    strong = frozenset(
        base
        for form, bases in exceptions["verb"].items()
        if not form.endswith(("ed", "ing", "s"))
        for base in bases
    )
    return exceptions, words, strong, {c: rules[c] for c in words if c in rules}


def _without_s(stem: str, words: frozenset[str]) -> list[str]:
    """What a plural or a "she speaks" is a form of; ``stem`` has lost its -s."""
    if stem.endswith("ie") and stem[:-2] + "y" in words:
        return [stem[:-2] + "y"]
    found = []
    if stem in words and not _HISSES.search(stem) and not re.search(r"[^aeiou]y$", stem):
        found.append(stem)
    if stem.endswith("e") and _TAKES_ES.search(stem[:-1]) and stem[:-1] in words:
        found.append(stem[:-1])
    if stem.endswith("ve"):
        found += [f for f in (stem[:-2] + "f", stem[:-2] + "fe") if f in words]
    return found


def _without_ending(
    stem: str, ending: str, words: frozenset[str], strong: frozenset[str]
) -> str | None:
    """What a word in -ed, -ing, -er or -est is a form of."""
    if stem.endswith("i") and ending != "ing" and stem[:-1] + "y" in words:
        return stem[:-1] + "y"
    doubles = _VOWEL_STEM.search(stem) is not None
    if stem + "e" in words and (
        doubles or stem not in words or (ending == "ed" and stem in strong)
    ):
        return stem + "e"
    if stem not in words or (doubles and len(stem) <= 4):
        return None
    if re.search(r"[^aeiou]y$" if ending != "ing" else r"[^aeiouy]e$", stem):
        return stem if stem in {"age", "eye"} else None  # "tryed", "useing"
    return stem


@lru_cache(maxsize=20000)
def base_forms(word: str) -> frozenset[str]:
    """The words ``word`` (lower case) is an inflected form of; empty when it is
    none, or is on the list of words apart."""
    tables = word_tables()
    if tables is None or word in _WORDS_APART:
        return frozenset()
    exceptions, words, strong, _ = tables
    found: set[str] = set()
    for word_class, forms in exceptions.items():
        if word in forms:
            found.update(forms[word])
        elif word_class in ("noun", "verb") and word.endswith("s") and not word.endswith("ss"):
            found.update(_without_s(word[:-1], words[word_class]))
        for ending in {"verb": ("ed", "ing"), "adj": ("er", "est")}.get(word_class, ()):
            if word.endswith(ending) and word not in forms:
                base = _without_ending(word[: -len(ending)], ending, words[word_class], strong)
                if base:
                    found.add(base)
    return frozenset(b for b in found if b != word and (len(b) > 2 or b in _SHORT_WORDS))
