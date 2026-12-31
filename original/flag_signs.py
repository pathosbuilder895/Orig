"""Five signs that a "different" reading may be a false flag.

Report-only and staff-only: part of the ``class_reading`` evidence block, never
in a score, an action or a stored value.

Plain version, for a teacher: when a paper reads different from a student's past
papers, look at five things that are hard to change on purpose and easy to see.
Each is lit when this paper matches the student's own past papers clearly better
than it matches classmates'. Three or more lit is the pattern a false flag
usually shows (four when there are fewer than 12 classmates). None lit is what
another writer's paper usually shows. In between, the signs can't tell.

1. ``class``: the class reading itself, partway from "less like" to "like".
2. ``typing``: small either/or choices (a comma before "but", "though" or
   "although"), each weighed against how the class does it.
3. ``phrases``: runs of 2 to 4 everyday words this student has used before,
   rarer ones in the class counting more.
4. ``words``: the same for single words outside the everyday list.
5. ``habits``: the five plain habits that set the student apart from the class in
   their PAST papers, chosen without looking at this paper.

Signs 2 to 4 are read the same way for every classmate, so "clearly better" is a
distance in the class's own spread. Everyone is read on the same amount of
writing: the newest three papers, the first 500 words of each, as in the study.

The lines were set on 496 writers and checked once on 412 others
(``docs/research/2026-12-30-signs-of-a-false-flag.md``): of papers that read
"different", three or more signs were lit on 55% of the writers' own and 2.5% of
other people's. Adults writing online, not students.
"""

# ruff: noqa: E501  (the table of typing choices reads best one choice to a line)

from __future__ import annotations

import json
import math
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

PAPERS = 3
WORDS = 500
NEEDED = 3  # signs lit for the false-flag pattern
NEEDED_SMALL = 4  # in a class of fewer than SMALL_CLASS, where chance matches are commoner
SMALL_CLASS = 12
CLASS_SHARE = 0.28  # of the way from the "less like" line to the "like" line
LINES = {"typing": 1.0, "phrases": 0.7, "words": 0.8, "habits": 0.42}
SPREAD_FLOOR = 0.1
SHOWN = 3
RARE = 0.25  # an example is shown when at most this share of the class uses it

NAMES = {
    "typing": "Small typing choices",
    "phrases": "Everyday phrases they reuse",
    "habits": "Habits that set them apart",
    "words": "Less common words they reuse",
    "class": "Next to the class",
}
AFTER = {"false_flag": "", "cant_tell": " Not enough to tell.", "none": ""}

_OPENER = (
    r"(?:^|[.!?]\s+)(?:However|So|Also|Then|Now|Again|Finally|First|Unfortunately|Actually|Yes|No"
    r"|But|And|In (?:general|fact|short|addition|my \w+)|For example|Of course|Personally"
    r"|Basically|Generally)"
)
_STOP = r"[.](?=\s|$)"
_END = r"[.?](?=\s|$)"
_THINK = r"\b(?:think|know|believe|say|feel|guess|suggest|find|hope)"
_NOT_BRITISH = (
    "our hour four your hours yours otherwise likewise wise exercise raise raised promise precise "
    "noise surprise rise advise advised exercised surprised promised surprising raising rising "
    "praise compromise concise expertise comprise revise supervise enterprise"
).split()
_NOT_AMERICAN = "size sized".split()


def _unless(words: Sequence[str]) -> str:
    return "".join(f"(?<!{w})" for w in words)


# (one choice, the other, what to call a paper that leans to the first, to the second)
_CHOICES = [
    (r"\w+, \w+, (?:and|or) \w", r"\w+, \w+ (?:and|or) \w", "comma before “and” in lists", "no comma before “and” in lists"),
    (_OPENER + ",", _OPENER + r"\s", "comma after an opening word", "no comma after an opening word"),
    (r"(?:^|[.!?]\s+)(?:But|And|So|Or)\b", r"(?:^|[.!?]\s+)(?!(?:But|And|So|Or)\b)[A-Z]", "sentences that start with “But” or “And”", "rarely starts with “But” or “And”"),
    (r"\b\w+(?:n't|'re|'ve|'ll|'m|'d)\b|\b(?:it|that|there|he|she|what)'s\b", r"\b(?:do|does|did|is|are|was|were|has|have|had|would|could|should|will|can) ?not\b|\b(?:I|you|we|they) (?:am|are|have|will|would)\b|\b(?:it|that|there) is\b", "uses contractions", "writes words out, no contractions"),
    (r"\w, but\b", r"\w but\b", "comma before “but”", "no comma before “but”"),
    (r"\w, because\b", r"\w because\b", "comma before “because”", "no comma before “because”"),
    (r"\w, which\b", r"\w which\b", "comma before “which”", "no comma before “which”"),
    (r"\bIf [^.,;!?]{8,90}, ", r"\bIf [^.,;!?]{90,}", "comma after an “if” part", "no comma after an “if” part"),
    (r"\b[ie]\.?[eg]\.", r"\b(?:for example|for instance|that is|such as|like)\b", "“e.g.” or “i.e.”", "no “e.g.” or “i.e.”"),
    (r"\bfor (?:example|instance)\b", r"\bsuch as\b|\blike\b", "“for example”", "“like” or “such as”"),
    (r"!", _END, "exclamation marks", "no exclamation marks"),
    (r";", _STOP, "semicolons", "no semicolons"),
    (r":(?=\s)", _STOP, "colons", "few colons"),
    (r"\(", _STOP, "brackets", "few brackets"),
    (r"\s[-\u2013]{1,2}\s|\u2014", _STOP, "dashes", "no dashes"),
    (r"\.\.\.|\u2026", _STOP, "three dots", "no three dots"),
    (r"\?", _STOP, "questions", "few questions"),
    (r"(?<![\d.,$])\b[2-9]\b(?![\d.,%:])", r"\b(?:two|three|four|five|six|seven|eight|nine)\b", "small numbers as digits", "small numbers as words"),
    (r"%", r"\bper ?cent\b", "the % sign", "“percent” as a word"),
    (r"\b\w+(?:our|ours|oured|ouring|ise|ised|ising|isation|yse|ysed)\b" + _unless(_NOT_BRITISH) + r"|\bcentre|\bwhilst\b", r"\b\w+(?:ize|ized|izing|ization|yze|yzed)\b" + _unless(_NOT_AMERICAN) + r"|\b(?:color|behavior|favorite|flavor|center|labor|neighbor|honor)\w*", "British spelling", "American spelling"),
    (r"\bI\b", r"\b(?:you|we|one)\b", "writes as “I”", "rarely writes as “I”"),
    (r"\b[Yy]ou\b", r"\b(?:I|we|one|[Pp]eople|someone)\b", "speaks to “you”", "rarely says “you”"),
    (_THINK + r" that\b", _THINK + r" (?:I|you|it|the|this|we|they|he|she|there)\b", "“think that”", "“think” without “that”"),
    (r"\b[Tt]hough\b", r"\b[Aa]lthough\b", "“though”", "“although”"),
    (r"\b[Hh]owever\b", r"\b[Bb]ut\b", "“however”", "“but”, not “however”"),
    (r"\b(?!(?:USA|UK|US|OK|PDF|TV|PC|DVD|FAQ|CEO|USB)\b)[A-Z]{3,}\b", _STOP, "words in capitals", "no words in capitals"),
    (r" & |\band/or\b|\w/\w", r"\band\b", "slashes or “&”", "no slashes or “&”"),
    (r"\b(?:really|pretty|quite)\b", r"\bvery\b", "“really” or “quite”", "“very”"),
    (r"\b[Ww]hile\b", r"\b(?:[Ww]hereas|[Ww]hilst)\b", "“while”", "“whereas”"),
    (r"\bmay\b", r"\bmight\b", "“may”", "“might”"),
    (r"\b(?:have|has|need|needs) to\b", r"\b(?:must|should)\b", "“have to” or “need to”", "“must” or “should”"),
    (r'"\w', r"(?<!\w)'\w", "double quotation marks", "single quotation marks"),
]  # fmt: skip
CHOICES = [(re.compile(a), re.compile(b), one, other) for a, b, one, other in _CHOICES]

# Habits a teacher can see without help: (more of it, less of it), against the class.
PLAIN_HABITS = {
    "comma_rate": ("more commas", "fewer commas"),
    "dash_rate": ("more dashes", "fewer dashes"),
    "semicolon_colon_rate": ("more colons and semicolons", "fewer colons and semicolons"),
    "question_ratio": ("more questions", "fewer questions"),
    "parenthetical_rate": ("more brackets", "fewer brackets"),
    "contraction_rate": ("more contractions", "fewer contractions"),
    "mean_sentence_length": ("longer sentences", "shorter sentences"),
    "first_person_ratio": ("more “I” and “we”", "less “I” and “we”"),
    "hedging_density": ("more softening words", "fewer softening words"),
    "discourse_marker_density": ("more linking words", "fewer linking words"),
    "modal_verb_ratio": ("more “can” and “should”", "less “can” and “should”"),
    "sentence_initial_conjunction_rate": ("more “And” or “But” openings", "fewer “And” or “But” openings"),
    "passive_voice_ratio": ("more passive sentences", "fewer passive sentences"),
    "avg_paragraph_length": ("longer paragraphs", "shorter paragraphs"),
    "type_token_ratio": ("more varied words", "more repeated words"),
    "avg_word_length": ("longer words", "shorter words"),
    "latinate_ratio": ("more formal words", "fewer formal words"),
    "quote_rate": ("more quotations", "fewer quotations"),
}  # fmt: skip

_WORD = re.compile(r"[a-z]+(?:'[a-z]+)*")
_MARKS = str.maketrans({"\u2019": "'", "\u2018": "'", "\u201c": '"', "\u201d": '"'})
_BREAK = re.compile(r"[^\w\s']+")


@lru_cache(maxsize=1)
def everyday_words() -> frozenset[str]:
    path = Path(__file__).resolve().parent / "data" / "everyday_words_v1.json"
    return frozenset(json.loads(path.read_text(encoding="utf-8"))["words"])


@dataclass(frozen=True)
class Marks:
    """What the signs need from one paper."""

    phrases: frozenset[str]
    words: frozenset[str]
    typing: np.ndarray  # one row per choice: times each side turned up
    vector: np.ndarray


def _first_words(text: str) -> str:
    ends = [m.end() for m in re.finditer(r"\S+", text)]
    return text if len(ends) <= WORDS else text[: ends[WORDS - 1]]


def marks(text: str, vector: Any) -> Marks:
    from .quantum.length_match import _body

    t = _first_words(_body(text)).translate(_MARKS)
    low, every = t.lower(), everyday_words()
    phrases = set()
    for run in _BREAK.split(low):
        ws = _WORD.findall(run)
        for n in (2, 3, 4):
            for i in range(len(ws) - n + 1):
                if all(w in every for w in ws[i : i + n]):
                    phrases.add(" ".join(ws[i : i + n]))
    counts = [(len(a.findall(t)), len(b.findall(t))) for a, b, _, _ in CHOICES]
    return Marks(
        frozenset(phrases),
        frozenset(_WORD.findall(low)) - every,
        np.array(counts, dtype=float),
        np.asarray(vector, dtype=float),
    )


Writer = Sequence[Marks]


def _ahead(student: float, mates: np.ndarray) -> float:
    return float((student - mates.mean()) / (mates.std() + SPREAD_FLOOR))


def _reused(new: Marks, writers: list[Writer], field: str) -> tuple[float, list[str]]:
    """How far ahead of the class the student (writers[0]) is in what this paper reuses,
    and the reused items few classmates use, rarest and longest first."""
    has = [frozenset().union(*(getattr(p, field) for p in w)) for w in writers]
    used_by = Counter(x for h in has for x in h)
    weight = {x: math.log(len(writers) / n) for x, n in used_by.items()}
    here = getattr(new, field)
    scores = np.array(
        [
            math.fsum(weight[x] for x in h & here)
            / math.sqrt(max(math.fsum(weight[x] for x in h), 1e-9))
            for h in has
        ]
    )
    most = max(1, int(RARE * (len(writers) - 1)))
    rare = [x for x in has[0] & here if used_by[x] - 1 <= most and len(x) > 2]
    rare.sort(key=lambda x: (used_by[x], -len(x), x))
    shown: list[str] = []
    for x in rare:  # not "a bit" beside "a bit of"
        if not any(f" {x} " in f" {y} " or f" {y} " in f" {x} " for y in shown):
            shown.append(x)
    return _ahead(scores[0], scores[1:]), shown[:SHOWN]


def _typing(new: Marks, writers: list[Writer]) -> tuple[float, list[str]]:
    totals = np.array([sum(p.typing for p in w) for w in writers])
    shares = (totals[1:, :, 0] + 0.5) / (totals[1:].sum(-1) + 1)
    usual = np.clip(shares.mean(0), 0.02, 0.98)
    lean = (totals[..., 0] + 2 * usual) / (totals.sum(-1) + 2)
    x = new.typing
    size = np.sqrt(np.maximum(x.sum(-1), 1))
    fit = (x[:, 0] * np.log(lean) + x[:, 1] * np.log(1 - lean)) / size
    gain = fit[0] - fit[1:].mean(0)
    shown = []
    for j in np.argsort(-gain, kind="stable")[:SHOWN]:
        if gain[j] < 0.05:
            break
        shown.append(CHOICES[j][2 if lean[0, j] > usual[j] else 3])
    return _ahead(float(fit[0].sum()), fit[1:].sum(1)), shown


def _habits(new: Marks, writers: list[Writer]) -> tuple[float, list[str], list[str]]:
    from .constants import ALL_FEATURE_CODES

    codes = list(PLAIN_HABITS)
    cols = [ALL_FEATURE_CODES.index(c) for c in codes]
    v = [np.array([p.vector[cols] for p in w]) for w in writers]
    centre = np.array([m.mean(0) for m in v[1:]]).mean(0)
    spread = np.vstack(v[1:]).std(0) + 0.02
    z = (v[0] - centre) / spread
    side = np.sign(z.mean(0))
    steady = (np.sign(z) == side).all(0) & (spread > 0.021)
    strength = np.abs(z).min(0) * steady
    top = [int(i) for i in np.argsort(-strength, kind="stable")[:5] if strength[i] > 0]
    if not top:
        return 0.0, [], []
    now = (new.vector[cols] - centre) / spread * side
    names = {i: PLAIN_HABITS[codes[i]][0 if side[i] > 0 else 1] for i in top}
    stayed = [names[i] for i in top if now[i] > 0.25]
    gone = [names[i] for i in top if now[i] <= 0.25]
    return float(np.clip(now[top], -2, 2).mean()), stayed[:SHOWN], gone[:SHOWN]


def read(
    new: Marks,
    past: Writer,
    mates: Sequence[Writer],
    class_total: float,
    class_lines: tuple[float, float],
) -> dict[str, Any]:
    """The five signs. ``past`` and each of ``mates``: papers oldest first."""
    writers = [list(past)[-PAPERS:], *(list(m)[-PAPERS:] for m in mates)]
    typing, choices = _typing(new, writers)
    phrases, reused = _reused(new, writers, "phrases")
    words, less_common = _reused(new, writers, "words")
    habits, stayed, gone = _habits(new, writers)
    low, high = class_lines
    on = {
        "typing": typing >= LINES["typing"],
        "phrases": phrases >= LINES["phrases"],
        "habits": habits >= LINES["habits"],
        "words": words >= LINES["words"],
        "class": class_total >= low + CLASS_SHARE * (high - low),
    }
    examples = {"typing": choices, "phrases": reused, "habits": stayed, "words": less_common}
    signs = [
        {
            "key": k,
            "name": NAMES[k],
            "on": bool(on[k]),
            "examples": examples.get(k, []),
            "changed": gone if k == "habits" else [],
        }
        for k in NAMES
    ]
    lit = sum(on.values())
    needed = NEEDED if len(mates) >= SMALL_CLASS else NEEDED_SMALL
    pattern = "false_flag" if lit >= needed else "cant_tell" if lit else "none"
    return {
        "lit": lit,
        "of": len(signs),
        "needed": needed,
        "pattern": pattern,
        "summary": f"{lit} of {len(signs)} signs {'points' if lit == 1 else 'point'} to a false flag."
        + AFTER[pattern],
        "signs": signs,
    }
