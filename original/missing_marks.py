"""Is a paper missing so many capitals or end marks that it cannot be read?

Original finds sentences by their end marks and capitals. A hurried paper
("we went home. we ate. then we slept.") reads as one long sentence, and a
student's own work then reads far from their usual writing. These checks only
decide that Original should say "Can't tell"; they change no measurement.

The three cut points were chosen on 2026-12-22 on papers by adult writers with
marks removed by a script, not on real student slips. Re-run with this code on
one paper each by 65 writers: none of 827 untouched papers of 300 words or more
fired. With half of the sentence capitals gone all 65 fired, with a quarter 13.
With half of the end marks gone 36 fired, with three quarters 64, with a
quarter 6.
"""

from __future__ import annotations

import re

FEW_CAPITALS = "few_capitals"
FEW_END_MARKS = "few_end_marks"

#: Capitals: with at least this many sentence starts, fewer than this share capitalised.
MIN_STARTS = 5
MIN_CAPITAL_SHARE = 0.75
#: End marks: at least this many everyday words capitalised in mid sentence,
#: making up at least this share of all the places where a sentence ends.
MIN_RUN_ONS = 3
MIN_RUN_ON_SHARE = 0.12
#: End marks: more words than this for each end mark.
MAX_WORDS_PER_MARK = 60

# Short forms whose full stop ends no sentence, and single initials ("J. Smith").
_SHORT_FORMS = re.compile(
    r"\b(?:e\.\s?g|i\.\s?e|etc|et al|vs|viz|cf|ca|approx|mr|mrs|ms|dr|prof|rev|fr|sr|jr|st|mt|"
    r"no|nos|vol|vols|ed|eds|trans|ch|sec|fig|pp?|ff?|vv?|lit|ibid|a\.\s?m|p\.\s?m|"
    r"ph\.\s?d|b\.\s?c|a\.\s?d|u\.\s?s(?:\.\s?a)?|u\.\s?k|inc|ltd|co|dept|univ|"
    r"jan|feb|mar|apr|aug|sept?|oct|nov|dec|gen|matt|rom|cor|gal|eph|phil|col|heb|"
    r"[A-Za-z])\.",
    re.IGNORECASE,
)
_DOTS = re.compile(r"\.\s?\.(?:\s?\.)*|\u2026")
_END = r"[.!?]+[\"'\u201d\u2019)\]]*"
_START = re.compile(rf"({_END})\s+[\"'\u201c\u2018(\[]*([^\W\d_])")
_CLOSED_QUOTE = re.compile(r"[\"'\u201d\u2019]")
_MARK = re.compile(r"[.!?]+(?=[\"'\u201d\u2019)\]]*(?:\s|$))")
_WORD = re.compile(r"[^\W_]+(?:['\u2019][^\W_]+)*")
# Everyday words that carry a capital only where a sentence begins. "I" always
# has one, so it says nothing. A capital after them ("The Lord of ...") is a title.
_RUN_ON = re.compile(
    r"(?<=[a-z\d]) (?:The|Then|This|That|They|We|He|She|It|But|And|So|My|There|When) (?=[a-z\d])"
)


def missing_marks(text: str) -> list[str]:
    """``FEW_CAPITALS`` and/or ``FEW_END_MARKS`` when ``text`` is missing too
    many of them to be read, else an empty list."""
    prose = _SHORT_FORMS.sub(lambda m: m.group().replace(".", ""), text or "")
    prose = _DOTS.sub(" ", prose)
    starts = [
        letter
        for mark, letter in _START.findall(prose)
        # "Why?" he asked: a lower case letter after a closing quotation mark
        # carries the same sentence on.
        if not (letter.islower() and _CLOSED_QUOTE.search(mark))
    ]
    out = []
    capitals = sum(not letter.islower() for letter in starts)
    if len(starts) >= MIN_STARTS and capitals < MIN_CAPITAL_SHARE * len(starts):
        out.append(FEW_CAPITALS)
    marks = len(_MARK.findall(prose))
    run_ons = len(_RUN_ON.findall(prose))
    words = len(_WORD.findall(prose))
    if (
        run_ons >= MIN_RUN_ONS and run_ons >= MIN_RUN_ON_SHARE * (marks + run_ons)
    ) or words > MAX_WORDS_PER_MARK * max(marks, 1):
        out.append(FEW_END_MARKS)
    return out
