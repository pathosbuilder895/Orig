"""Misspelled linking and stance words, read as the word meant (``FEATURE_SET=3``).

"I stayed in becuase it rained" links two clauses as surely as "because" does. A
teacher reads it so, and so does a count of linking words. ``respell`` returns a
paper's text with those few words spelled out, and where each place in it stood
in the paper, so the rules of ``lexicon_v2``, ``tier3`` and ``stance_v3`` read
one spelling and every place they return is still an exact slice of the paper.
Nothing else reads the respelled text: no word, sentence or habit is changed.

A typed word is read as another only when that is sure:

* it is one slip (a letter missing, added, changed, or two swapped) away from a
  word of ``_SLIPS_OF``, all of six letters or more, and is not itself in the
  pronunciation dictionary ("dispite", never "despise" or "through"); or
* it is one of the listed forms, each a form student writers use often for that
  one word ("definetly", "aswell", "cuz"); or
* it is "cause", "tho" or "that why" in a place where only "because", "though"
  or "that is why" fits.

Anything else keeps its spelling and is not counted: a place missed is better
than a place that is not one.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from functools import lru_cache

#: Words one slip from these are read as them. None is a slip from another.
_SLIPS_OF = (
    "because although however instead therefore finally despite meanwhile furthermore moreover "
    "whereas nevertheless nonetheless consequently similarly likewise conversely additionally "
    "afterwards subsequently ultimately accordingly secondly thirdly lastly firstly second "
    "example instance addition conclusion opinion "
    "probably perhaps possibly definitely certainly obviously clearly undoubtedly "
    "believe disagree admittedly"
).split()
#: One slip from a word above, and short for something else.
_NOT_SLIPS = frozenset(
    {"wheres", "whereat", "fastly", "similarty", "certainy", "beliefe", "sconed", "secondo"}
)
#: More misspelled words than this in one paper are not read: no paper has them,
#: and each is read on its own.
_MOST = 200
_LISTED = {
    typed: meant
    for meant, forms in {
        "because": "cuz becuz becuse becus bcuz becos becuasue beacuase beaucse becues bacuse "
        "becacuse beacouse becuas becaus becasuse becauses beacause",
        "although": "altho alltho althoe altought alough allthough",
        "even though": "eventhough eventho eventhogh",
        "instead": "insted instede",
        "therefore": "therefor therfor therefour",
        "finally": "finnaly finaly finnally fianlly",
        "furthermore": "futhermore furthermor",
        "though": "thogh thoug thouge",
        "maybe": "mabey mabye mabe meybe maby myabe mayby",
        "probably": "probly prolly probabaly probabably probally problaly proly probley",
        "definitely": "definetly definatly defintly defiantely definatley defenitly defenetly "
        "deffinitely deffinately deffinetly definently definantly",
        "certainly": "certianly certenly certinly",
        "obviously": "obviosly obvisouly obviouly",
        "believe": "belive beleive beleave beileve bealive beleve",
        "first": "fisrt firts frist",
        "second": "secound seconed",
        "third": "thrid thired",
        "conclusion": "conclution conclustion conlcusion conclushion",
        "opinion": "opion oppinion opionion",
        "admittedly": "admittably admitably admitedly",
        "also": "aslo alos allso",
        "as well": "aswell",
        "in fact": "infact",
        "of course": "ofcourse ofcorse",
        "in addition": "inaddition",
        "in conclusion": "inconclusion inconclution",
        "for example": "forexample",
    }.items()
    for typed in forms.split()
}
_WORD = re.compile(r"[A-Za-z]+")
_CLAUSE_PRONOUN = r"(?:i|he|she|we|they|i[\u2019']?m|they[\u2019']?re|we[\u2019']?re)"
_FINITE = (
    r"(?:is|are|was|were|has|had|have|can|can[\u2019']?t|cannot|will|won[\u2019']?t|would|could|"
    r"should|might|may|must|do|does|did|don[\u2019']?t|doesn[\u2019']?t|didn[\u2019']?t|"
    r"isn[\u2019']?t|makes?|made|needs?|helps?|gets?|gives?|takes?|got)"
)
#: "I like it cause it is fun", "cause they help us": what follows is a clause of
#: its own; "will cause it to stall", "the cause we fight for" are the verb and
#: the noun, which the word before tells.
_CAUSE = re.compile(
    r"(?<![\w'\u2019-])(['\u2018\u2019]?cause)(?=\s+(?:"
    + _CLAUSE_PRONOUN
    + r"\s+(?!to\b)[a-z]|(?:it|you|there|this|that)\s+(?:(?:really|just|also|always)\s+)?"
    + _FINITE
    + r"\b|(?:it|there|that)['\u2019]s\b))",
    re.IGNORECASE,
)
_CAUSE_IS_NOT_A_LINK = frozenset(
    "the a an this that these those which who what my your his her its our their one no any some "
    "another main real root good great worthy common first to can could will would may might must "
    "shall should do does did not don't doesn't didn't won't can't cannot also often always even "
    "only probably and or likely just usually sometimes they we i you it he she".split()
)
_THO = re.compile(r"(?<![\w'\u2019-])(?:(?<=even )tho(?=\s)|tho(?=\s*[,.!?]))", re.IGNORECASE)
_THAT_WHY = re.compile(
    r"(?<![\w'\u2019])that\s+why(?=\s+(?:i|he|she|we|they|you|it|there|the|a|my|our|your|people|"
    r"some|many|most)\b)",
    re.IGNORECASE,
)
#: "one theme is that why ...", "I know that why ...": an ordinary "that".
_THAT_WHY_NOT_AFTER = re.compile(
    r"\b(?:is|was|are|were|be|know|knows|said|say|says|think|thinks|understand|see|reason|so)\s+$",
    re.IGNORECASE,
)


@lru_cache(maxsize=1)
def _slips() -> dict[str, str]:
    """Every string one slip away from a word of ``_SLIPS_OF``: about 25,000, made
    once, so reading a word costs one look-up."""
    letters = "abcdefghijklmnopqrstuvwxyz"
    found: dict[str, str] = {}
    for word in _SLIPS_OF:
        for i in range(len(word) + 1):
            head, tail = word[:i], word[i:]
            made = [head + c + tail for c in letters]
            if tail:
                made.append(head + tail[1:])
                made += [head + c + tail[1:] for c in letters]
            if len(tail) > 1:
                made.append(head + tail[1] + tail[0] + tail[2:])
            for typed in made:
                found.setdefault(typed, word)
    for word in _SLIPS_OF:
        found.pop(word, None)
    return found


@lru_cache(maxsize=4096)
def meant(typed: str) -> str | None:
    """The word or phrase ``typed`` (lower case) stands for, or None when it is a
    word of its own or no sure reading."""
    listed = _LISTED.get(typed)
    if listed is not None:
        return listed
    word = _slips().get(typed)
    if word is None or typed in _NOT_SLIPS or typed in (word + "s", word + "d"):
        return None
    from .prosodic import _listed, sounds_available

    if not sounds_available() or _listed(typed):
        return None  # a word of its own, or no way to tell
    return word


class Respelled:
    """``text`` with the misspelled words spelled out; ``typed`` is the paper's
    own text. Without a misspelled word both are the same string."""

    __slots__ = ("changed", "text", "typed", "_new", "_old")

    def __init__(self, typed: str, swaps: list[tuple[int, int, str]]):
        self.typed = typed
        self.changed: dict[int, tuple[int, str]] = {}
        # Matching offsets: the ends of every piece, in both texts.
        self._old, self._new = [0], [0]
        out, at, size = [], 0, 0
        for a, b, word in swaps:
            shown = word.capitalize() if typed[a : a + 1].isupper() else word
            out += [typed[at:a], shown]
            size += a - at
            self.changed[size] = (size + len(shown), word)
            self._old += [a, b]
            self._new += [size, size + len(shown)]
            size += len(shown)
            at = b
        self.text = "".join([*out, typed[at:]]) if swaps else typed

    @staticmethod
    def _across(here: list[int], there: list[int], i: int, end: bool) -> int:
        k = bisect_right(here, i) - 1
        if k % 2 == 0 or i == here[k]:  # in a piece both texts share
            return there[k] + i - here[k]
        return there[k + 1] if end else there[k]  # inside a respelled word: its edge

    def back(self, a: int, b: int) -> tuple[int, int]:
        """The place ``text[a:b]`` as a slice of the paper."""
        if not self.changed:
            return a, b
        return (
            self._across(self._new, self._old, a, False),
            self._across(self._new, self._old, b, True),
        )

    def tokens(self, toks: dict | None) -> dict | None:
        """``{offset in the paper: token}`` keyed by offsets in ``text``."""
        if toks is None or not self.changed:
            return toks
        return {self._across(self._old, self._new, i, False): t for i, t in toks.items()}


def _swaps(text: str) -> list[tuple[int, int, str]]:
    swaps = []
    for m in _WORD.finditer(text):
        a, b = m.span()
        if b - a > 14 or b - a < 3 or text[a - 1 : a] in ("'", "\u2019", "-"):
            continue
        typed = m.group(0)
        if typed.isupper() or text[b : b + 1] in ("'", "\u2019", "-"):
            typed = typed if len(typed) > 5 else ""  # initials, not a slip
        word = meant(typed.lower())
        if word and typed[0].isupper() and typed.lower() not in _LISTED and b - a < 10:
            before = text[max(0, a - 3) : a].rstrip()
            if before and before[-1] not in '.!?"\u201c' and "\n" not in text[max(0, a - 3) : a]:
                continue  # a name in a sentence ("Mrs Binstead"), not a slip
        if word:
            swaps.append((a, b, word))
    for m in _CAUSE.finditer(text):
        before = re.search(r"([A-Za-z'\u2019]+)\s+$", text[max(0, m.start() - 20) : m.start()])
        prev = before.group(1).lower().replace("\u2019", "'") if before else ""
        if m.group(1)[0] in "cC" and prev in _CAUSE_IS_NOT_A_LINK:
            continue
        swaps.append((*m.span(1), "because"))
    swaps += [(*m.span(), "though") for m in _THO.finditer(text)]
    swaps += [(*m.span(), "also") for m in re.finditer(r"\b[Aa]l [Ss]o\b", text)]
    for m in _THAT_WHY.finditer(text):
        if not _THAT_WHY_NOT_AFTER.search(text[max(0, m.start() - 14) : m.start()]):
            swaps.append((*m.span(), "that is why"))
    return sorted(swaps)


@lru_cache(maxsize=4)
def respell(text: str) -> Respelled:
    """``text`` with its misspelled linking and stance words spelled out."""
    return Respelled(text, _swaps(text))


def each_respelled(text: str, words: frozenset) -> list[tuple[Respelled, int, int, str]]:
    """One reading of ``text`` per misspelled word among ``words``, with only that
    word spelled out: (the reading, where the word stands in it, the word)."""
    out = []
    for swap in [s for s in _swaps(text) if s[2] in words][:_MOST]:
        spelled = Respelled(text, [swap])
        ((a, (b, word)),) = spelled.changed.items()
        out.append((spelled, a, b, word))
    return out
