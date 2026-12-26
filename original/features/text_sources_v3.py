"""FEATURE_SET=3: how school writing names the text it is written about.

An essay on an article or a story the class has read seldom cites the way a
research paper does. It says "the author claims that", "In paragraph 5 it
says", "according to the passage", "NASA said it's just a landform", or gives a
quotation and "(Source 1)" or "(paragraph 3)", often misspelled or with the
comma left out. In such an essay the author, the article, the passage, the
text and a numbered paragraph or source are the source (Swales 1990, ch. 7:
whoever is presented as the origin of the words or the claim) when they are
said to say, state, show or explain something, or when their words are quoted.

What is no source, here as in ``sources_v3``: the author merely mentioned
("the author uses details"), what is asked, denied or supposed ("the author
never says", "if the article said"), the student's own text ("my paragraph
says", "as I said in paragraph 2") and a character of a story the student
tells. "Studies show" and "scientists say" lean on an authority but name none.

``phrases`` gives the words that lean on the source
(``appeal_to_authority_density``) and ``sentences`` the sentences that bring
one in (``source_integration_style``). ``tier3`` reads both; ``tier4`` asks
``text_reference`` whether a bracket is a reference. Every pattern is anchored
at one word and bounded, so the reading stays linear in the paper's length.
"""

from __future__ import annotations

import re
from bisect import bisect_left, bisect_right, insort
from functools import lru_cache

from .sources_v3 import (
    about_a_thing,
    doctrine_word,
    hypothetical,
    imagined_or_quoted,
    nearest_subject,
    quoted_ranges,
    sentence_start,
)
from .text_rules import GAP
from .tier16 import _PERSON_NOUN

# ── Words, as students spell them ───────────────────────────────────────────

#: Words for the text discussed or its maker, and how many slips (a letter
#: left out, added, changed, or two swapped) still read as the word.
_TEXT_NOUNS = {"author": 1, "article": 2, "passage": 2, "paragraph": 3, "source": 1, "excerpt": 1}
#: Texts whose names are too short or too like other words to forgive a slip.
_EXACT_NOUNS = frozenset(
    {"text", "story", "selection", "website", "speaker", "video", "book", "caption"}
)
#: Real words within reach of a slip.
_OTHER_WORDS = frozenset(
    "artifice artist artists artistic arctic passe passes passed passing passion passive package "
    "packages massage actor actors authored sauce score scarce exert except exempt expert "
    "polygraph paraguay pictograph".split()
)
_WORD = re.compile(r"[A-Za-z]+")


def _slips(a: str, b: str, limit: int) -> int:
    """Edits (with swaps of neighbours) from ``a`` to ``b``, or limit + 1."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    before: list[int] = []
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        new = [i]
        for j, y in enumerate(b, 1):
            cost = min(row[j] + 1, new[-1] + 1, row[j - 1] + (x != y))
            if i > 1 and j > 1 and x == b[j - 2] and a[i - 2] == y:
                cost = min(cost, before[j - 2] + 1)
            new.append(cost)
        if min(new) > limit:
            return limit + 1
        before, row = row, new
    return row[-1]


@lru_cache(maxsize=4096)
def text_noun(word: str) -> str | None:
    """ "author" for "auther", "paragraph" for "paragraghs"; None for a word
    that names no text."""
    low = word.lower()
    if low in _EXACT_NOUNS:
        return low
    if low[:1] not in {"a", "p", "s", "e"} or not 5 <= len(low) <= 13 or low in _OTHER_WORDS:
        return None
    if low.startswith("pho") or (low[0] == "p" and low.endswith(("er", "ers"))):
        return None  # "photograph", "passanger"
    for noun, limit in _TEXT_NOUNS.items():
        if low[0] == noun[0] and min(_slips(low, noun, limit), _slips(low, noun + "s", limit)) <= (
            limit
        ):
            return noun
    return None


def _forms(*verbs: str) -> dict[str, str]:
    """{written form: "base", "s", "ed" or "ing"} for regular verbs."""
    out = {}
    for v in verbs:
        stem = v[:-1] if v.endswith("e") else v
        out |= {v: "base", v + "s": "s", stem + "ed": "ed", stem + "ing": "ing"}
    return out


#: Verbs by which a text or its author gives words, a claim or a view.
_VERBS = {
    **_forms(
        "state", "claim", "mention", "explain", "argue", "suggest", "report", "add", "describe",
        "discuss", "inform", "conclude", "declare", "note", "emphasize", "stress", "acknowledge",
        "propose", "warn", "indicate", "reveal", "believe", "point", "talk", "remark", "assert",
        "insist", "observe", "comment", "reply", "exclaim", "reason",
    ),
    "say": "base", "says": "s", "said": "ed", "saying": "ing", "sais": "s", "sayed": "ed",
    "tell": "base", "tells": "s", "told": "ed", "telling": "ing", "read": "base", "reads": "s",
    "write": "base", "writes": "s", "wrote": "ed", "written": "ed", "writing": "ing",
    "show": "base", "shows": "s", "showed": "ed", "shown": "ed", "showing": "ing",
    "think": "base", "thinks": "s", "thought": "ed", "thinking": "ing", "feels": "s",
    "admit": "base", "admits": "s", "admitted": "ed", "replies": "s", "replied": "ed",
    "belives": "s", "beleives": "s", "belive": "base", "staes": "s", "sates": "s", "stats": "s",
}  # fmt: skip
_LONG_VERBS = tuple(v for v in _VERBS if len(v) >= 7)
#: What a verb must be followed by before it gives a claim: "talks about",
#: "points out", "reads, "...", "thinks that".
_NEEDS = {
    "talk": re.compile(r"\s+(?:more\s+|a\s?lot\s+)?(?:about|of|on|bout)\b", re.I),
    "point": re.compile(r"\s+out\b", re.I),
    "read": re.compile(r"\s*[,:]?\s*(?:that\b|as\s+follows|[\"\u201c" + GAP + "])", re.I),
    "report": re.compile(r"(?!\s+cards?\b)", re.I),
    "add": re.compile(r"\s+(?:that|in\s+that|how)\b|\s*[,:]?\s*[\"\u201c]", re.I),
    "believe": re.compile(r"(?!\s+in\b)", re.I),
    "feel": re.compile(r"\s+(?:that|like|as)\b", re.I),
    "write": re.compile(
        r"\s+(?:that|about|how|why|in\s+(?:the|paragraph))\b|\s*[,:]?\s*[\"\u201c]", re.I
    ),
    "told": re.compile(r"\s+(?:us|you|me|the\s+readers?|how|about|that|why|people)\b", re.I),
}
_NEEDS_OF = {
    **{v: "talk" for v in ("talk", "talks", "talked", "talking")},
    **{v: "point" for v in ("point", "points", "pointed", "pointing")},
    **{v: "read" for v in ("read", "reads")},
    **{v: "report" for v in ("report",)},
    **{v: "add" for v in ("add", "adds", "added", "adding")},
    **{v: "believe" for v in ("believe", "believes", "believed", "belives", "beleives")},
    "feels": "feel",
    **{v: "write" for v in ("write", "writes", "wrote", "written", "writing")},
    **{v: "told" for v in ("tell", "tells", "told", "telling")},
}


@lru_cache(maxsize=4096)
def _verb(word: str) -> tuple[str, str] | None:
    """(verb as known, form) for a verb of saying, one slip forgiven in a
    long one ("expalins", "metions")."""
    low = word.lower()
    if low in _VERBS:
        return low, _VERBS[low]
    if len(low) >= 6:
        for v in _LONG_VERBS:
            if v[0] == low[0] and _slips(low, v, 1) <= 1 and low + "s" != v:
                return v, _VERBS[v]
    return None


# ── The words around the noun ───────────────────────────────────────────────

_MARK = '["\u201c\u201d]'
_CAP = r"[A-Z][\w'\u2019.-]*"
#: Just before the noun: "the", "this", "in", "source 1's", "The Venus".
_POINTED_AT = re.compile(
    r"(?:\b(?:the|this|that|both|these|those|th|teh|each|all|our|1st|2nd|3rd|\d{1,2}th|first|second"
    r"|third|fourth|fifth|sixth|last|final|next)\s+(?:[A-Za-z'\u2019-]{2,14}\s+){0,2}"
    # "In paragraph 5", "article states" opening a sentence
    r"|\b(?:in|from|to|by|on|of|and|as)\s+|(?:^|[.!?,;:(\"\u201c]\s*))$",
    re.IGNORECASE,
)
#: The student's own text, or one among many ("an author", "my paragraph").
_NOT_THE_TEXT = re.compile(
    r"\b(?:my|your|his|her|their|an?|any|some|every|no|own|other|another|news|co|life|sob"
    r"|love|true|good|same|whole|cover|success|main|energy|power|food|light|heat|water)\s+"
    r"(?:[A-Za-z'\u2019-]{2,14}\s+)?$",
    re.IGNORECASE,
)
#: Asked, denied, supposed, or a reading of how the text is written: "what the
#: author says", "how the author describes", "does the author state".
_NOT_SAID = re.compile(
    r"\b(?:if|unless|whether|what|whatever|how|why|did|does|do|should|would|could|everything"
    r"|anything|something|nothing|things?|way|like\s+how|once|until|let|makes?|making"
    r"|having|had|because\s+of|reasons?|evidence|details?|facts?|claims?|points?)\s+(?:is\s+)?"
    r"(?:that\s+|which\s+)?(?:in\s+)?(?:(?:the|this|that)\s+)?(?:[A-Za-z'\u2019-]{2,14}\s+)?$",
    re.IGNORECASE,
)
_HELPERS = (
    r"(?:(?:also|even|then|clearly|just|really|again|later|first|always|once|simply|only|actually"
    r"|did|does|do|has|have|had|is|was|are|were|been|further|now|still|specifically|directly"
    r"|repeatedly|briefly|strongly|basically|goes\s+on\s+to|went\s+on\s+to|goes\s+on\s+and"
    r"|continues\s+(?:on\s+)?to|starts?\s+(?:off\s+)?(?:by|to)|begins\s+(?:by|to)"
    r"|started\s+(?:off\s+)?by|ends\s+by|try(?:ing)?\s+to|tries\s+to|tried\s+to|trying\s+to"
    r"|kept|keeps|[a-z]{3,12}ly)\s+){0,4}"
)
_NUMBERS = (
    r"\s*#?\s*(?:\d{1,3}|one|two|three|four|five|six|seven|eight|nine|ten|I{1,3}|A|B)\b"
    r"(?:\s*(?:,|and|&|-|\u2013|to)\s*\d{1,3}\b)*"
)
_TITLE = (
    # "The Challenge ...", with or without marks
    r"(?:\s*,?\s*(?:called\s+|titled\s+|entitled\s+|named\s+)?(?:"
    + _MARK
    + r"[^\"\u201c\u201d\n]{2,90}"
    + _MARK
    + r"|["
    + "'\u2018"
    + r"][A-Z][^'\u2019\"\n]{2,80}['\u2019]"
    + r"|"
    + r"(?!I\b)"
    + _CAP
    + r"(?:\s+(?:"
    + _CAP
    + r"|of|the|in|on|a|an|for|to|is|and)){0,9}))"
)
#: Between the noun and its verb: a number, a title, "of this article", a name
#: set off by commas.
_BETWEEN = (
    r"(?:"
    + _NUMBERS
    + r")?"
    + _TITLE
    + r"?(?:\s+(?:of|in|from|by|on|for|about|to)\s+[^,.;:!?\"\u201c\u201d\n]{2,60}?"
    + _TITLE
    + r"?)?(?:\s*,[^,.;:!?\"\u201c\u201d\n]{2,40},)?"
)
_THEN_VERB = re.compile(
    _BETWEEN
    + r"\s*(?P<comma>,)?\s*(?P<who>\b(?:it|he|she|they|the\s+[a-z]{5,8})\s+)?"
    + r"(?P<helpers>"
    + _HELPERS
    + r")(?P<verb>[A-Za-z]{3,12})\b"
)
#: "The author supports this idea by stating that", ", saying \"...".
_BY_SAYING = re.compile(
    r"[^.;:!?\"\u201c\u201d\n]{0,90}?(?:\bby\s+(?:also\s+)?|,\s*|\band\s+|\s(?=(?:stat|say)ing\b))"
    r"(?P<verb>[A-Za-z]{5,12})\b(?=\s+(?:that|how|the|it|us|in)\b|\s*[,:]?\s*[\"\u201c])"
)
#: "It says in the article", "as stated in paragraph 5", "according to".
_SAID_IN = re.compile(
    r"(?:\b(?P<it>it)\s+(?:also\s+|even\s+|clearly\s+|just\s+)?(?P<verb>[A-Za-z]{3,12})\s+"
    r"(?:right\s+|here\s+|clearly\s+|that\s+|this\s+){0,2}"
    r"|\b(?P<as>stated|said|mentioned|explained|described|shown|written|quoted|noted|discussed"
    r"|expressed|told|seen)\s+(?:right\s+|also\s+)?)"
    r"(?:in|by|on|from|throughout)\s+(?:(?:the|this|that|our)\s+)?"
    r"(?:(?!my\b|own\b)[A-Za-z0-9'\u2019-]{2,14}\s+){0,2}$",
    re.IGNORECASE,
)
_OWN_WORDS = re.compile(
    r"\b(?:I|we|you)(?:['\u2019]ve)?\s+(?:have\s+|had\s+|just\s+|already\s+)?$", re.IGNORECASE
)
_OBJECT = re.compile(
    r"(?:(?:the|this|that|both|our|these)\s+)?(?:[A-Za-z0-9'\u2019-]{2,14}\s+){0,2}?"
    r"(?P<noun>[A-Za-z]{4,13})\b(?P<number>" + _NUMBERS + r")?",
)
#: "scientists say", "studies have shown", "research shows": an authority, but
#: no one in particular.
_AUTHORITIES = re.compile(
    r"\b(?:(?:many|some|most|several|other|recent|new|the|other)\s+)?"
    r"(?:[A-Za-z]{4,14}\s+)?(?P<noun>scientists?|researchers?|experts?|stud(?:y|ies)|research|"
    r"doctors|psychologists?|historians?|statistics|astronomers|surveys?)\s+"
    r"(?:(?:also|even|all|often|now|once|has|have|had|clearly|actually)\s+){0,2}"
    r"(?P<verb>says?|said|shows?|showed|shown|states?|stated|proves?|proven|proved|finds?|found|"
    r"suggests?|suggested|believes?|believed|claims?|claimed|agree|explained|explains?|tells?|"
    r"reported|thinks?|think|concluded|discovered|indicates?)\b",
    re.IGNORECASE,
)
#: What follows such a verb when it reports: "that", "how", a clause.
_REPORTS = re.compile(
    r"\s*[,:]?\s*(?:(?:us\s+)?(?:that|how|why)\b|[\"\u201c" + GAP + r"]|"
    r"(?:it|its|it's|it\u2019s|there|theres|they|we|this|the|when|if|students|people|kids|teens"
    r"|children|teenagers|having|being|you|venus|a|an|no|most|many|some)\b)",
    re.IGNORECASE,
)
_ORGANISATION = re.compile(r"[A-Z]{3,6}")
_NOT_ORGANISATIONS = frozenset(
    "USA THE AND BUT NOT ALL ARE YOU FOR HAS WAS CAN DMV SUV UNRRA ITS HOW WHY WHO SAYS SAID "
    "YES THAT THIS THEY WHAT WHEN SHE HIS HER".split()
)

_REFERENCE_WORD = re.compile(
    r"(?:source|paragraph|passage|article|para|pars?|parag|prg?|pgph|pp?|pgs?|page|lines?|sentences?"
    r"|doc|document|text|excerpt|section|stanza|act|s)\.?",
    re.IGNORECASE,
)
_SMALL = frozenset("and the of in from to a also by see on or at is what".split())
_BRACKET = re.compile(r"[(\[{](?P<in>[^()\[\]{}\n]{1,120})[)\]}]")
_PIECE = re.compile(r"[A-Za-z][A-Za-z'\u2019-]*\.?|\d+|\u00b6|[^\sA-Za-z0-9]")


def text_reference(inner: str) -> bool:
    """The inside of a bracket points at a source or a place in it and says
    nothing else: "Source 1", "paragraph 3", "Rosenthal, Source 1, Par. 2",
    "in the 5th paragraph". "(as paragraph 3 says, it is hot)" is a remark."""
    names = place = number = 0
    for m in _PIECE.finditer(inner):
        w = m.group(0)
        if w.isdigit() or w == "\u00b6":
            number += 1
            place += w == "\u00b6"
        elif not w[0].isalpha():
            continue
        elif _REFERENCE_WORD.fullmatch(w) or text_noun(w.rstrip(".")):
            place += 1
        elif w[0].isupper():
            names += 1
        elif w.lower() not in _SMALL | {"st", "nd", "rd", "th"}:
            return False
    return bool(place and number and names <= 12)


# ── Phrases ─────────────────────────────────────────────────────────────────


def _said(verb: str, helpers: str, text: str, end: int) -> bool:
    """The verb with its helpers reports: "says", "has said", "is saying";
    not "is said", "the author state" after "does"."""
    known = _verb(verb)
    if known is None or known[0] == "thought":
        return False  # "The authors thought it would engage the public": what they did
    word, form = known
    low = helpers.lower().split()
    if any(h in {"is", "was", "are", "were", "been"} for h in low) and form != "ing":
        return False
    if form == "ing" and not any(
        h in {"is", "was", "are", "were", "by", "been", "kept", "keeps"} for h in low
    ):
        return False
    need = _NEEDS_OF.get(word)
    return need is None or bool(_NEEDS[need].match(text, end))


def _place(text: str, a: int, back: int = 60) -> str:
    return text[max(0, a - back) : a]


def _parse_denies(toks, start: int) -> bool:
    """The parse reads the word as no verb, or as one in a clause on a thing
    ("the reasons the author states")."""
    tok = toks.get(start) if toks is not None else None
    return tok is not None and tok.dep_ == "relcl" and tok.head.pos_ == "NOUN"


def _names_an_article(text: str) -> int:
    return sum(
        text_noun(m["noun"]) in {"article", "passage", "author", "excerpt"}
        for m in _THE_TEXT.finditer(text)
    )


def _noun_phrases(text: str, toks) -> list[tuple[int, int, str]]:
    """(start, end, noun) of every phrase that hangs on a text noun."""
    out = []
    an_article = _names_an_article(text) > 0
    last_end = 0
    for m in _WORD.finditer(text):
        noun = text_noun(m.group(0))
        if noun is None or m.start() < last_end:
            continue
        a, b = m.span()
        if text[b : b + 1] in "'\u2019" and text[b : b + 1]:
            continue  # "the author's claim"
        before = _place(text, a)
        said_in = _SAID_IN.search(before)
        if said_in and not _NOT_THE_TEXT.search(before):
            at = a - len(before) + said_in.start()
            verb = said_in.group("verb")
            fine = (
                _verb(verb) is not None and _verb(verb)[1] in {"s", "ed", "base"}
                if verb
                else not _OWN_WORDS.search(_place(text, at))
            )
            if re.search(r"\b(?:previous|above|earlier|preceding|body|other)\s+$", before, re.I):
                fine = False  # "as stated in the previous paragraph": the student's own
            if fine and not (noun == "source" and verb is None and "by" in said_in.group(0)):
                number = re.compile(_NUMBERS).match(text, b)
                out.append((at, number.end() if number else b, noun))
                last_end = out[-1][1]
                continue
        pointed = _POINTED_AT.search(before)
        if not pointed or _NOT_THE_TEXT.search(before):
            continue
        numbered = re.compile(_NUMBERS).match(text, b)
        if noun in {"paragraph", "source"} and not (
            numbered
            or re.search(r"\b(?:the|this|that|both|all)\b|\d|(?:st|nd|rd|th)\b", before[-30:], re.I)
        ):
            continue
        if noun in {"book", "video", "speaker", "website"} and not re.search(
            r"\b(?:the|this|that)\s+(?:\w+\s+)?$", before, re.I
        ):
            continue
        v = _THEN_VERB.match(text, b)
        # the verb may stand further on than the first match: "the author of
        # the article states"
        while v is not None and not _said(v["verb"], v["helpers"], text, v.end()):
            v = None
        start = a - len(before) + pointed.start()
        start += len(text[start:a]) - len(text[start:a].lstrip(' .!?,;:("\u201c\n'))
        leads = re.search(r"\bin\s+$", text[max(0, start - 6) : start], re.IGNORECASE)
        start -= len(leads.group(0)) if leads else 0
        if v is not None and not _NOT_SAID.search(before):
            who = (v["who"] or "").strip().lower()
            if (
                not (who.startswith("the ") and text_noun(who[4:]) is None)
                and not _parse_denies(toks, v.start("verb"))
                and not (who in {"he", "she", "they"} and noun == "story")
                # "The text said that he would be late": a message on a phone
                and (
                    noun not in _EXACT_NOUNS
                    or an_article
                    or _VERBS.get(v["verb"].lower()) != "ed"
                    or _QUOTE_AT.match(text, v.end()) is not None
                )
            ):
                out.append((start, v.end(), noun))
                last_end = v.end()
                continue
        if noun == "author":
            by = _BY_SAYING.match(text, b)
            known = _verb(by["verb"]) if by else None
            if known and known[1] == "ing" and _said(by["verb"], "by", text, by.end()):
                out.append((by.start("verb"), by.end(), noun))
                last_end = by.end()
    return out


_TO = re.compile(r"\s+(?:too?|with)\s+", re.IGNORECASE)
#: No parse is asked here, so the name must be plain: a title in quotation
#: marks, a body in capitals, "Dr. Huang", a first name and surname. One
#: capitalised word ("Rosenthal", but also "Christianity", "the Spirit") is
#: left to a paper on a text.
_NAMED_NEXT = re.compile(
    r"(?:(?:the\s+)?(?:" + _MARK + r"\s?[A-Z]|[A-Z]{3,6}\b)|Dr\.?\s+[A-Z]"
    r"|[A-Z][a-z]+\s+(?:[A-Z]\.\s+)?[A-Z][a-z])"
)
_ONE_NAME_NEXT = re.compile(r"[A-Z][a-z'\u2019]+\b")


def _according(text: str) -> list[tuple[int, int, str]]:
    """ "according to the passage", "acording to source 2", "According to NASA"."""
    out = []
    for m in _WORD.finditer(text):
        word = m.group(0).lower().removesuffix("ly")
        if word[:1] != "a" or not 7 <= len(word) <= 11 or _slips(word, "according", 2) > 2:
            continue
        to = _TO.match(text, m.end())
        if to is None:
            continue
        o = _OBJECT.match(text, to.end())
        for _ in range(3):  # "according to the short NASA article"
            if o is None or text_noun(o["noun"]):
                break
            o = _NEXT_NOUN.match(text, o.end())
        noun = text_noun(o["noun"]) if o else None
        if of_my_class(text, to.end()):
            continue
        if (
            noun
            and (
                not _NOT_THE_TEXT.search(text[to.end() : o.start("noun")])
                # "According to some authors": the makers of what was read
                or (
                    noun in {"author", "article"} and _SOME_OF_THEM.search(text[to.end() : o.end()])
                )
            )
        ):
            out.append((m.start(), to.end() - 1, noun))
        elif _NAMED_NEXT.match(text, to.end()):
            out.append((m.start(), to.end() - 1, "name"))
        elif (one := _ONE_NAME_NEXT.match(text, to.end())) and not doctrine_word(one.group(0)):
            out.append((m.start(), to.end() - 1, "one name"))
    return out


_IN_MY_CLASS = re.compile(
    r"\s*(?:\w{1,20}\s+){1,4}?(?:in|at|from)\s+(?:my|our)\s+(?:\w{1,20}\s+)?"
    r"(?:class|classroom|school|grade|group|family|team|club|town|neighbou?rhood)\b"
    r"(?!['\u2019]|\s+(?:news\w*|paper|site|website|book\w*|library|handbook|rules?|magazine)\b)",
    re.IGNORECASE,
)


def of_my_class(text: str, at: int) -> bool:
    """ "other authors in my class", after "according to": the writer's own
    classmates."""
    return _IN_MY_CLASS.match(text, at) is not None


_SOME_OF_THEM = re.compile(r"^(?:some|many|most|several|few|other)\s+\w+s$", re.IGNORECASE)
_NEXT_NOUN = re.compile(r"\s+(?P<noun>[A-Za-z]{2,13})\b")


def _authorities(text: str) -> list[tuple[int, int]]:
    out = []
    for m in _AUTHORITIES.finditer(text):
        if not _REPORTS.match(text, m.end()):
            continue
        before = _place(text, m.start(), 40)
        if not re.search(
            r"\b(?:if|what|when|did|do|does|way|where|how|no|not|any|few)\s+$", before, re.I
        ):
            out.append(m.span())
    return out


# ── Speakers by name ────────────────────────────────────────────────────────

_NAME_VERBS = frozenset(
    "say says said state states stated claim claims claimed explain explains explained argue "
    "argues argued mention mentions mentioned write writes wrote believes believed suggests "
    "suggested noted notes observes observed reported reports stating".split()
)
_QUOTE_AT = re.compile(
    r"\s*[,:;-]?\s*(?:that\s+|in\s+[^\"\u201c.!?]{2,40}[,:]\s*)?[\"\u201c" + GAP + "]"
)
_QUOTE_ENDS = re.compile(r"[\"\u201d" + GAP + r"]\s*[,.]?\s*(?:as\s+)?$")
_THAT_AT = re.compile(r"\s+(?:that|how|why)\b", re.IGNORECASE)


def _is_name(tok) -> bool:
    return tok.pos_ == "PROPN" and tok.text[:1].isupper() and tok.text[1:2].isalpha()


def _organisation(tok) -> bool:
    return bool(_ORGANISATION.fullmatch(tok.text)) and tok.text not in _NOT_ORGANISATIONS


def _name_span(subj):
    """The words of the name around ``subj``."""
    lo = hi = subj.i
    doc = subj.doc
    while lo > 0 and _is_name(doc[lo - 1]) and doc[lo - 1].i >= subj.sent.start:
        lo -= 1
    while hi + 1 < len(doc) and _is_name(doc[hi + 1]):
        hi += 1
    return lo, hi


#: People of the writer's own life, by what they are to the writer. A teacher or a
#: coach is left out: "My teacher Mrs. Alvarez says that ..." leans on somebody who
#: knows, and the answer key counts it (validation/answer_key/unread/set1).
_KIN = (
    r"(?i:(?:(?:best|close|good|old|new|little|big|older|younger|grand|step|god|great)[ -]?){0,2}"
    r"(?:friend|buddy|bff|pal|classmate|roommate|teammate|boyfriend|girlfriend|neighbou?r|brother"
    r"|sister|cousin|uncle|aunt|auntie|mom|mum|mother|dad|father|parent|son|daughter|nephew|niece"
    r"|grandma|grandpa|husband|wife|boss|dog|cat)s?)"
)
_SOMEONE_NEAR = (
    r"(?:(?i:\b(?:my|our)\s+(?:\w{1,12}\s+){0,2})"
    + _KIN
    # "a friend named Jake", "a girl in my class named Emma"
    + r"|(?i:\b(?:a|one)\s+(?:\w{1,12}\s+)?(?:friend|classmate)(?:\s+of\s+mine)?)"
    r"|(?i:\b(?:boy|girl|kid|guy|student|person|friend|someone)\s+(?:in|at|from|on)\s+(?:my|our)"
    r"\s+(?:\w{1,12}\s+)?(?:class|school|grade|team|street|family|group)))"
)
_PLAIN_NAME = r"(?:(?:Dr|Mrs?|Ms|Miss)\.?\s+)?[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?"
#: "my friend Jake", "My brother is called Marcus", "my friend's name is Emma".
_INTRODUCED = re.compile(
    _SOMEONE_NEAR
    + r"(?:['\u2019]s)?(?:\s*,)?(?:\s+(?i:who|whose|is|was|are|were|name|names|named|called)){0,4}"
    + r"\s+(?P<name>"
    + _PLAIN_NAME
    + r"(?:\s+and\s+[A-Z][a-z]+)?)"
)
#: "Jake is my friend", "Marcus, my brother,", "Emma, a girl in my class".
_INTRODUCED_AFTER = re.compile(
    r"\b(?P<name>"
    + _PLAIN_NAME
    + r")(?:\s*,|\s+(?:is|was))\s+(?:(?:also|one\s+of|a|the)\s+){0,2}"
    + _SOMEONE_NEAR
)


def own_circle(text: str) -> frozenset[str]:
    """The names the paper gives to friends, relatives and classmates of the
    writer, wherever it introduces them. Their words cite nobody."""
    return frozenset(
        w
        for rx in (_INTRODUCED, _INTRODUCED_AFTER)
        for m in rx.finditer(text)
        for w in _WORD.findall(m["name"])
        if w[0].isupper() and w.lower() not in {"dr", "mr", "mrs", "ms", "miss"}
    )


#: "Nobody but Olsen claims", "I doubt that Olsen states", "a lie if Olsen said".
_DOUBTED = re.compile(
    r"(?:\b(?:nobody|no\s?one|none)\s+(?:but|except|besides|other\s+than)"
    r"|\bdoubt(?:s|ed|ful)?(?:\s+(?:that|if|whether))?"
    r"|\b(?:lie|false|untrue|not\s+true|n['\u2019]t\s+true)\s+(?:if|that|to\s+say(?:\s+that)?)"
    r"|(?:n['\u2019]t|\bnot|\bnever)\s+(?:think|believe|say|mean)(?:\s+that)?)\s+$",
    re.IGNORECASE,
)


def _doubted(text: str, name_at: int) -> bool:
    """The writer denies or doubts that the name said it."""
    return _DOUBTED.search(_place(text, name_at)) is not None


def speakers(doc, toks, about_a_text: bool, a_story: bool, in_the_work) -> list[tuple[int, int]]:
    """ "NASA said it is a landform", "Dr. Huang explained that ...", "\"...\" Luke
    said": a body or a person by name with what they say. A person needs a
    paper on a text or a quotation right beside the verb, and must not be
    somebody in a story (``in_the_work``)."""
    if toks is None:
        return []
    text = doc.clean
    circle = own_circle(text)
    out = []
    for tok in toks.values():
        said = _verb(tok.lower_) if tok.tag_ in {"VBZ", "VBD", "VBP"} else None
        if tok.lower_ not in _NAME_VERBS and (said is None or said[0] not in _NAME_VERBS):
            continue
        if tok.pos_ not in {"VERB", "AUX"}:
            continue
        subj = nearest_subject(tok)
        if subj is None or tok.dep_ == "relcl":
            continue
        if any(
            c.dep_ == "neg" or (c.dep_ == "aux" and c.lower_ not in {"has", "have", "had"})
            or c.dep_ == "auxpass"
            for c in tok.children
        ):  # fmt: skip
            continue
        kind = [subj, *(c for c in subj.children if c.dep_ in {"compound", "nmod"})]
        a_body = any(_organisation(t) for t in kind)
        if not a_body and not _is_name(subj):
            continue
        lo, hi = _name_span(subj) if _is_name(subj) else (subj.i, subj.i)
        first, last = subj.doc[lo], subj.doc[hi]
        end = tok.idx + len(tok.text)
        beside = bool(_QUOTE_AT.match(text, end)) or bool(
            _QUOTE_ENDS.search(text[max(0, min(first.idx, tok.idx) - 12) : min(first.idx, tok.idx)])
        )
        reports = (
            beside
            or bool(_THAT_AT.match(text, end))
            or any(c.dep_ == "ccomp" for c in tok.children)
            or (a_body and re.match(r"\s+(?:it|so|this)\b", text[end : end + 8]) is not None)
        )
        if not reports or _doubted(text, first.idx) or imagined_or_quoted(text, tok.idx, tok):
            continue
        if not a_body:
            if any(subj.doc[i].text in circle for i in range(lo, hi + 1)):
                continue
            if (
                a_story
                or in_the_work(subj)
                or any(c.dep_ == "poss" or c.lower_ in {"my", "a"} for c in subj.children)
            ):
                continue
            if not about_a_text and not (beside and hi > lo):
                continue
        a = min(first.idx, tok.idx)
        b = max(last.idx + len(last.text), end)
        out.append((a, b) if b - a <= 60 else (tok.idx, end))
    return out


#: Verbs of writing about what one has read: nobody's friend "states". Not
#: "wrote": 'Emma wrote "I love you" on the wall'.
_WRITING_VERBS = frozenset(
    "states stated claims claimed argues argued explains explained mentions mentioned writes "
    "suggests suggested notes noted concludes concluded".split()
)
_NAME_WORDS = r"(?P<name>(?:(?:Dr|Mrs?|Ms|Prof)\.?\s+)?[A-Z][a-z]+(?:[ -][A-Z][a-z]+){0,3})"
_SAYS = (
    r"(?P<verb>says?|said|states?|stated|claims?|claimed|argues?|argued|explains?|explained"
    r"|mentions?|mentioned|writes?|wrote|suggests?|suggested|notes?|noted|concludes?|concluded)"
)
#: "Heidrun Walter": the paper gives this surname with a first name somewhere.
_SURNAME = re.compile(
    r"\b(?!(?:The|In|And|But|When|As|If|So|To|By)\b)[A-Z][a-z]+ "
    r"(?=([A-Z][a-z]+)\b)"
)
_NAME_THEN_VERB = re.compile(
    r"\b" + _NAME_WORDS + r"\s+(?:also\s+|even\s+|then\s+|once\s+)?" + _SAYS + r"\b"
)
#: 'Walter states "When I ...', 'Rosenthal states"Car-free" ...'.
_NAME_THEN_QUOTE = re.compile(
    r"\b"
    + _NAME_WORDS
    + r"\s+(?:also\s+|even\s+|then\s+|once\s+)?"
    + _SAYS
    + r"(?=(?:\s+(?:in|from)\s+[^\"\u201c.!?\n]{2,30}?)?\s*[,:;]?\s*"
    + r"(?:that\s*[,:]?\s*)?(?:[\"\u201c]\s*[\w.\u2026'-]|"
    + GAP
    + r"))"
)
#: '..." says Garvin', '..." David Olsen said'.
_QUOTE_THEN_NAME = re.compile(
    r"(?<=[\"\u201d"
    + GAP
    + r"])\s{0,2}[,.]?\s{0,2}(?P<all>"
    + _SAYS
    + r"\s+"
    + _NAME_WORDS
    + r"|"
    + _NAME_WORDS.replace("<name>", "<name2>")
    + r"\s+"
    + _SAYS.replace("<verb>", "<verb2>")
    + r")\b"
)
#: Capitalised words that are no surname, and people of the writer's own life.
_NO_SURNAME = frozenset(
    "mom mum mommy mother dad daddy father grandma grandpa granny grandmother grandfather papa "
    "mama nana aunt auntie uncle cousin brother sister coach teacher friend principal god jesus "
    "christ lord satan "
    "someone somebody everyone everybody anyone nobody people students teachers kids parents "
    "scientists experts researchers doctors others some many most also he she it they we you this "
    "that these those who which what then and but so".split()
)


#: Speakers looked at in one paper; no school paper quotes so many.
_MOST_NAMES = 200


def _no_common_word(tok) -> bool:
    """ "Olsen states", where the tagger took the name for a noun."""
    from .tier7 import _common_words

    low = tok.lower_
    return (
        tok.pos_ in {"NOUN", "ADJ", "X"}
        and len(low) >= 4
        and not low.endswith("s")
        and low not in _common_words()
    )


#: '"I love her" to the friar', '"I love you" on the wall': spoken to somebody
#: or written on something, not told to the reader.
_TO_SOMEBODY = re.compile(
    r"\s+(?:(?:to|at)\s+(?!(?:the|his|her|their|all)\s+(?:\w+\s+)?(?:readers?|audience|public"
    r"|crowds?|nation|country|world|press|people)\b|Congress\b|America)"
    r"(?:(?:the|his|her|my|our|a|their)\s+[a-z]+|me|him|us|them|[A-Z][a-z]+)\b"
    r"|(?:on|in|across)\s+(?:the|his|her|my|our|a|their)\s+(?:\w+\s+)?"
    r"(?:walls?|boards?|whiteboard|chalkboard|desks?|doors?|cards?|notes?|notebook|diary|sand"
    r"|mirror|windows?|trees?|arm|hand|cast|locker|yearbook|sidewalk)\b)"
)
_QUOTATION = re.compile(r"[^\"\u201c\n]{0,40}[\"\u201c][^\"\u201c\u201d\n]{1,400}[\"\u201d][,.]?")


def _named_quoting(text: str, frames: tuple[int, ...] = ()):
    """(name's start, name, verb's start, verb, span, whether the quotation
    came first) for every name with its verb right beside a quotation."""
    # 'Walter states.' where a long quotation was taken out after the verb
    cut = (
        m
        for f in frames
        if (m := _NAME_THEN_VERB.search(text, max(0, f - 60), f + 12)) and m.start("verb") == f
    )
    for m in (*_NAME_THEN_QUOTE.finditer(text), *_QUOTE_THEN_NAME.finditer(text), *cut):
        after = m.re is _QUOTE_THEN_NAME
        n, v = ("name2", "verb2") if after and m["name2"] else ("name", "verb")
        span = m.span("all") if after else m.span()
        yield m.start(n), m[n], m.start(v), m[v].lower(), span, after


def _cites_nobody(
    text: str, at: int, name: str, verb_at: int, span, after: bool, toks, circle
) -> bool:
    """A name beside a quotation that is no source: one of the writer's own
    people, words denied or imagined, or words said to somebody."""
    if any(w in circle for w in _WORD.findall(name)):
        return True
    quote = _QUOTATION.match(text, span[1])
    # "Dr. Olsen said \"...\" to her students": a title or a full name is cited
    one_name = len(_WORD.findall(name)) == 1
    if one_name and _TO_SOMEBODY.match(text, quote.end() if quote else span[1]):
        return True
    # as ``imagined_or_quoted``, less its reading of the marks: the sentence is
    # split inside such quotations, so ``phrases`` pairs them over the paper
    tok = toks.get(verb_at)
    return (
        _doubted(text, at)
        # '"... if you look," says Garvin': the "if" is the speaker's own
        or not after
        and hypothetical(tok, text, sentence_start(text, verb_at, tok), verb_at)
        or about_a_thing(text, verb_at)
    )


def uncited(doc, toks) -> list[tuple[int, int]]:
    """Every name with its verb that ``_cites_nobody`` refuses, for the rules
    in ``tier3`` that read names their own way, so both habits agree."""
    if toks is None:
        return []
    text = doc.clean
    circle = own_circle(text)
    out = [
        span
        for at, name, verb_at, _, span, after in _named_quoting(text, doc.quoted_frames)
        if _cites_nobody(text, at, name, verb_at, span, after, toks, circle)
    ]
    if circle:
        out += [
            m.span()
            for m in _NAME_THEN_VERB.finditer(text)
            if any(w in circle for w in _WORD.findall(m["name"]))
        ]
    return out


def _named_beside_a_quotation(
    text: str, toks, about_a_text: bool, in_the_work, frames: tuple[int, ...] = ()
):
    """(start, end) of a surname with its verb right beside a quotation, read
    off the words, since the parse stumbles over 'states"Car-free'. In a paper
    that names no text a lone surname needs a verb of writing ("states") or
    the full name somewhere else in the paper; "Jake said" does not do."""
    out = []
    surnames = {m[1] for m in _SURNAME.finditer(text)}
    circle = own_circle(text)
    known: dict[str, bool] = {}
    for at, name, verb_at, verb, span, after in _named_quoting(text, frames):
        words = [w for w in re.split(r"[\s-]+", name) if w]
        if doctrine_word(words[-1]) or any(w.lower().rstrip(".") in _NO_SURNAME for w in words):
            continue
        parts = [toks.get(at + w.start()) for w in re.finditer(r"[A-Za-z.]+", name)]
        last = parts[-1]
        if any(
            t is None
            or t.tag_ == "NNPS"
            or not (t.pos_ == "PROPN" or (verb in _WRITING_VERBS and _no_common_word(t)))
            for t in parts
        ):
            continue  # "When Garvin", "Skeptics"
        if any(
            c.dep_ == "poss" or c.lower_ in {"my", "a", "our"} for t in parts for c in t.children
        ):
            continue
        if (
            not after
            and len(words) == 1
            and re.search(r"\b(?:of|in|from|at|near|to)\s$", text[max(0, at - 6) : at])
        ):
            continue  # "Some people in Bogota state", and "the words of Olsen said"
        if after and re.match(r"\s*(?:to|that|if|whether)\b", text[span[1] : span[1] + 10]):
            continue
        if _cites_nobody(text, at, name, verb_at, span, after, toks, circle):
            continue
        if last.text not in known:  # asked once a name: it reads the whole paper
            if len(known) >= _MOST_NAMES:
                break
            known[last.text] = in_the_work(last)
        if known[last.text]:
            continue
        in_full = len(words) > 1 or name in surnames
        # '..." says Garvin': how an article gives a speaker, not how a friend's
        # words are told
        if not (
            about_a_text
            or in_full
            or verb in _WRITING_VERBS
            or (after and verb == "says" and verb_at < at)
        ):
            continue
        out.append(span)
    return out


# ── "It also says": the text named just before ──────────────────────────────

_CARRIED = re.compile(
    r"\b(?P<who>[Ii]t|[Hh]e|[Ss]he|[Tt]hey)\s+(?P<helpers>" + _HELPERS + r")(?P<verb>[a-z]{3,12})\b"
)


#: What a text does when "it" is the text: not "it shows", "it tells".
_IT_SAYS = frozenset("says said say states stated state mentions mentioned sais".split())


def _mentions(text: str) -> list[tuple[int, str]]:
    """Where a text is pointed at, said to say something or not: "The article
    is about bees", "At the same source", "In soure two"."""
    out = []
    for m in _WORD.finditer(text):
        noun = text_noun(m.group(0))
        if noun is None or noun not in _TEXT_NOUNS:
            continue
        before = _place(text, m.start())
        if _POINTED_AT.search(before) and not _NOT_THE_TEXT.search(before):
            out.append((m.start(), noun))
    return out


#: Things that bear words of their own: "I saw a sign on the door. It says".
_BEARS_WORDS = frozenset(
    "sign shirt tshirt note letter label poster board screen phone message card sticker tattoo "
    "face billboard banner mug hat receipt email envelope box package".split()
)
#: "In the beginning of the sentence it says": a place in the text.
_IN_THE_TEXT = re.compile(
    r"\b(?:in|at|on)\s+the\s+(?:\w{1,15}\s+){0,4}?"
    r"(?:sentence|line|page|title|section|introduction|caption|text|story|book)\b"
    # 'In "Cities Without Cars," it says'
    r"|\bin\s+[\"\u201c](?=[A-Z][^\"\u201c\u201d\n]{2,90}[\"\u201d])",
    re.IGNORECASE,
)
#: "it says it in the text": the text follows.
_THEN_IN = re.compile(r"\s+(?:it\s+|right\s+)?in\s+(?:the\s+)?(?P<noun>[A-Za-z]{4,13})\b")
#: "it says a lot about you": no claim.
_A_LOT = re.compile(
    r"\s+(?:a\s?lot|so\s+much|too\s+much|much|a\s+(?:great|good)\s+deal|nothing|everything"
    r"|something)\b",
    re.IGNORECASE,
)


class _Nouns:
    """What "it", "he" and "they" may stand for besides the text: the subjects
    before them, and things that bear words."""

    def __init__(self, toks):
        self.at: list[int] = []
        self.kind: list[str] = []
        for t in sorted(toks.values(), key=lambda t: t.i) if toks else ():
            subject = t.dep_ in {"nsubj", "nsubjpass"}
            a_message = t.lower_ == "text" and any(c.lower_ in {"a", "my"} for c in t.children)
            if t.tag_ not in {"NN", "NNS"} or (text_noun(t.text) and not a_message) or not (
                subject or a_message or t.lower_ in _BEARS_WORDS
            ):  # fmt: skip
                continue
            person = _PERSON_NOUN.fullmatch(t.lower_) is not None
            if person:
                self.kind.append("they" if t.tag_ == "NNS" else "he")
            elif t.tag_ == "NN":
                bears = a_message or t.lower_ in _BEARS_WORDS
                self.kind.append("sign" if bears else "it")
            else:
                continue
            self.at.append(t.idx)

    def between(self, who: str, a: int, b: int, quotes: bool) -> bool:
        """A noun that ``who`` fits stands in text[a:b]. In a paper on a text
        only a thing that bears words is quoted ('My shirt is old. It says "..."')."""
        fits = {"it": {"sign"} if quotes else {"sign", "it"}, "they": {"they"}}.get(who, {"he"})
        i, j = bisect_left(self.at, a), bisect_left(self.at, b)
        return not fits.isdisjoint(self.kind[max(i, j - 20) : j])


def _carried_on(
    text: str,
    sentences,
    found: list[tuple[int, int, str]],
    about_a_text: bool,
    frames: tuple[int, ...] = (),
    toks=None,
):
    """ "It also states that ..." within two sentences of the text or author it
    means, with a that-clause or a quotation after it. "It says" and the words
    themselves need no text named so near in a paper on one. ``frames``: verbs
    whose long quotation was taken out of the prose (``TextDoc.quoted_frames``).
    A noun the pronoun fits better, named since the text was, takes it ("The
    sign is old. It says ...", "My brother is wrong. He says ...")."""
    starts = [a for a, _ in sentences]
    cut = frozenset(frames)
    named = {}
    for a, _, noun in found:
        named.setdefault(bisect_right(starts, a) - 1, noun)
    near: dict[int, set[str]] = {}
    pointed = _mentions(text)
    texts = sorted(
        [at for at, _ in pointed]
        + [b for _, b, _ in found]
        + [m.start() for m in _IN_THE_TEXT.finditer(text)]
    )
    nouns = _Nouns(toks)
    for at, noun in pointed if about_a_text else ():
        near.setdefault(bisect_right(starts, at) - 1, set()).add(noun)
    out = []
    for k, (a, b) in enumerate(sentences):
        for m in _CARRIED.finditer(text, a, b):
            quotes = m.start("verb") in cut or _QUOTE_AT.match(text, m.end()) is not None
            noun = next((named[j] for j in (k, k - 1, k - 2) if j in named), None)
            if noun is None and about_a_text and m["who"].lower() == "it":
                noun = "text" if quotes else None
            if noun is None and about_a_text:
                # the text or its author pointed at, not yet said to say anything
                close = set().union(*(near.get(j, ()) for j in (k, k - 1, k - 2)))
                if m["who"].lower() == "it":
                    if m["verb"] in _IT_SAYS and (
                        _THAT_AT.match(text, m.end()) or (close and _REPORTS.match(text, m.end()))
                    ):
                        noun = "text"
                elif "author" in close and m["who"].lower() in {"he", "she"}:
                    noun = "author"
            if noun is None or not _said(m["verb"], m["helpers"], text, m.end()):
                continue
            if m["verb"].startswith("show"):
                continue  # "the 2001 picture ... it shows that"
            plainly = m["who"].lower() == "it" and m["verb"] in _IT_SAYS
            if not (
                quotes
                or _THAT_AT.match(text, m.end())
                or (plainly and _REPORTS.match(text, m.end()))
            ):
                continue
            if _NOT_SAID.search(_place(text, m.start())) or _A_LOT.match(text, m.end()):
                continue
            who = m["who"].lower()
            since = sentences[max(0, k - (1 if who == "it" else 2))][0]
            i = bisect_left(texts, m.start())
            if i:  # what stands in one sentence with the text gives way to it
                j = bisect_right(starts, texts[i - 1])
                since = max(since, starts[j] if j < len(starts) else m.start())
            place = _THEN_IN.match(text, m.end())
            if place and text_noun(place["noun"]):
                since = m.start()
            if nouns.between(who, since, m.start(), quotes):
                continue
            named.setdefault(k, noun)
            insort(texts, m.end())
            out.append(m.span())
    return out


# ── A paper on a text, and the sentences that quote it ──────────────────────


def _ranges(doc) -> list[tuple[int, int]]:
    out, at = [], 0
    for s in doc.sentences:
        i = doc.clean.find(s, at)
        if i >= 0:
            out.append((i, i + len(s)))
            at = i + len(s)
    return out


def _between_quotations(text: str, a: int, b: int) -> bool:
    """A stray mark turned the pairing over: '" paragraph ten says so.  "Under
    the ..."' runs from one quotation's end to the next one's start."""
    return text[a + 1].isspace() and text[b - 2].isspace() and text[b : b + 1].isalnum()


def phrases(doc, toks, a_story: bool, in_the_work) -> list[tuple[int, int, bool]]:
    """(start, end, named) of every phrase that leans on the text discussed,
    on a named speaker, or (named False) on "scientists" and "studies"."""
    text = doc.clean
    about = on_a_text(doc, toks, None if a_story else in_the_work)
    found = [f for f in _according(text) if about or f[2] != "one name"]
    ends = {b + 1 for _, b, _ in found}
    # "According to the article it says": one phrase
    found += [f for f in _noun_phrases(text, toks) if f[0] not in ends]
    out = [(a, b, True) for a, b, _ in found]
    out += [
        (a, b, True)
        for a, b in _carried_on(text, _ranges(doc), found, about, doc.quoted_frames, toks)
    ]
    out += [(a, b, True) for a, b in speakers(doc, toks, about, a_story, in_the_work)]
    if toks is not None and not a_story:
        beside = _named_beside_a_quotation(text, toks, about, in_the_work, doc.quoted_frames)
        out += [(a, b, True) for a, b in beside if not any(x < b and a < y for x, y, _ in out)]
    out += [(a, b, False) for a, b in _authorities(text)]
    # 'She yelled "studies show that ..."': someone else leans on it
    quoted = [q for q in quoted_ranges(text) if not _between_quotations(text, *q)]
    return sorted(p for p in out if not any(x < p[0] and p[1] < y for x, y in quoted))


def _references(text: str) -> list[tuple[int, int]]:
    return [m.span() for m in _BRACKET.finditer(text) if text_reference(m["in"])]


#: Words someone in the writer's life, or anyone, is made to say or think.
_SOMEONE_SAYS = re.compile(
    r"\b(?:I|you|we|someone|somebody|people|kids?|students?|friends?|mom|dad|mother|father|they"
    r"|one|everyone|some|sayings?|quote|called|named|titled|entitled|word|words|phrase|like"
    r"|as|or|thinking|asked?|asking|wonder(?:ing)?|question)\b[^.!?\"\u201c]{0,40}$",
    re.IGNORECASE,
)


def _a_title(words: list[str]) -> bool:
    big = [w for w in words if len(w) > 3]
    return bool(big) and sum(w[:1].isupper() for w in big) >= 0.7 * len(big)


def sentences(doc, ranges, about_a_text: bool) -> set[int]:
    """Indices of the sentences that give the text's words without a phrase
    for it: with "(Source 1)" or "(paragraph 3)" after them, or quoted in a
    paper on a text. ``ranges``: where each of ``doc.sentences`` stands."""
    text = doc.clean
    known = [(w[0], k) for k, w in enumerate(ranges) if w]
    starts = [a for a, _ in known]
    out = set()

    def holding(at: int) -> int | None:
        q = bisect_right(starts, at) - 1
        return q if q >= 0 else None

    # "..." (Source 2), when the bracket was taken out with the citations
    cuts = [len(text[:c].rstrip(" " + GAP)) for c in doc.citation_cuts]
    after_quote = [c - 1 for c in cuts if c and text[c - 1] in '"\u201d']
    for a in [a for a, _ in _references(text)] + after_quote:
        q = holding(a)
        if q is None:
            continue
        # "... by popular vote." (Source 1) In other words: it belongs to the
        # words before it, wherever the sentence was split
        if q and not re.search(r"\w", text[starts[q] : a]):
            q -= 1
        out.add(known[q][1])
    if about_a_text:
        for a, b in quoted_ranges(text):
            words = text[a + 1 : b - 1].split()
            q = holding(a)
            if len(words) < 6 or _a_title(words) or q is None:
                continue
            if q < 2 and words[-1].endswith("?"):
                continue  # the question set, copied out at the top
            after = _WORD.match(text, b + (text[b : b + 1] == " "))
            if (
                after
                and text_noun(after[0])
                and re.search(r"\b(?:the|this)\s?$", text[max(0, a - 6) : a], re.I)
            ):
                continue  # 'the "What is wrong with ..." article': its title
            if re.match(r"[\s,]*(?:I|we|my)\b", text[b : b + 8], re.I):
                continue  # "..." I said
            if not _SOMEONE_SAYS.search(text[max(starts[q], a - 80) : a]):
                out.add(known[q][1])
    return out


#: A paper about a text names it at least this often; one "this passage" in a
#: long book chapter does not make the chapter an essay on an article.
WORDS_PER_MENTION = 600
#: "the article", "this passage" anywhere: the paper is about it.
_THE_TEXT = re.compile(r"\b(?:the|this)\s+(?P<noun>[A-Za-z]{5,9})\b", re.IGNORECASE)


def text_reference_marks(body: str) -> list[int]:
    """The last word before each "(Source 1)" or "(paragraph 3)" in a paper's
    body, read before citations are taken out of the prose. A quotation just
    before the bracket is left to ``sentences``, which sees whether it stayed."""
    out = []
    for a, _ in _references(body):
        before = body[max(0, a - 40) : a].rstrip(" .,;:!?\n")
        if before and before[-1].isalnum():
            out.append(max(0, a - 40) + len(before) - 1)
    return out


def on_a_text(doc, toks, in_the_work=None) -> bool:
    """The paper is written about a text: it names the article, the passage or
    its author, points at a numbered source, or gives the words of a body
    ("NASA said"), and does so more than in passing. ``in_the_work``, given
    for a paper that is no story, also lets 'Walter states "..."' count."""
    text = doc.clean
    n = (
        _names_an_article(text)
        + len(_references(text))
        + len(_noun_phrases(text, toks))
        + sum(noun in _TEXT_NOUNS or noun in _EXACT_NOUNS for *_, noun in _according(text))
        + len(speakers(doc, toks, False, True, None))
    )
    if in_the_work is not None and toks is not None:
        n += len(_named_beside_a_quotation(text, toks, False, in_the_work, doc.quoted_frames))
    return n > 0 and n * WORDS_PER_MENTION >= doc.word_count
