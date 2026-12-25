"""How students type: contractions without their apostrophe and the wrong
marks a keyboard or an old file puts in (used only under ``FEATURE_SET=3``).

Two helpers, shared by every habit that needs them:

* ``straighten(text)`` puts one character for one (offsets never move): the
  Windows control characters that stand for quotation marks, apostrophes and
  dashes; an accent typed as an apostrophe ("don´t", "don;t"); two single marks
  typed for a double one (''so'').
* ``bare_contractions(text)`` finds the contractions the apostrophe rule in
  ``tier6`` cannot see: "dont", "wasent", "would'nt", "im", "thats", and "its",
  "id", "ill", "lets", "were" only where the words around them leave no other
  reading. Each says which pronoun or modal verb it holds.

No parser is used, only word lists, so it costs one pass over the text. A word
that is also something else ("cant", "wont", "well", "hell", "wed") counts only
in the places named here; when unsure it is left out.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from . import feature_flags as _ff

# ── One character for one ────────────────────────────────────────────────────

_MARKS = str.maketrans(
    {
        "\x85": "\u2026",
        "\x91": "\u2018",
        "\x92": "\u2019",
        "\x93": "\u201c",
        "\x94": "\u201d",
        "\x96": "\u2013",
        "\x97": "\u2014",
        "\u00a8": '"',  # a double mark typed on a keyboard with accents
    }
)
_ODD_MARK = re.compile("[\x85\x91-\x94\x96\x97\u00a8]")
_ACCENT = re.compile(r"(?<=[^\W\d_])[\u00b4`](?=[^\W\d_])")
#: "don;t", "can,t", 'won"t': only after a verb that takes "n't".
_NEGATIVE_MARK = re.compile(
    r"\b(?:do|does|did|is|are|was|were|has|have|had|would|could|should|ca|wo)n([;:,\"])(?=t\b)",
    re.I,
)
_TWO_SINGLES = re.compile(r"(?<!')''(?!')")


def straighten(text: str) -> str:
    """``text`` with the marks the student meant, the same length."""
    if _ODD_MARK.search(text):
        text = text.translate(_MARKS)
    text = _ACCENT.sub("'", text)
    text = _NEGATIVE_MARK.sub(lambda m: m.group(0)[:-1] + "'", text)
    if "''" in text:
        text = _TWO_SINGLES.sub(_one_mark, text)
    return text


def _one_mark(m: re.Match) -> str:
    """``''`` as one double mark, closing after a word or a stop, else opening.
    The spare character is a space on the outer side, so no offset moves."""
    before, after = m.string[m.start() - 1 : m.start()], m.string[m.end() : m.end() + 1]
    closes = before.strip() and (not after.isalnum() or before in ".!?,")
    return '" ' if closes else ' "'


# ── Contractions without their apostrophe ────────────────────────────────────


@dataclass(frozen=True)
class Bare:
    """One contraction typed without its apostrophe, or with it misplaced."""

    start: int
    end: int
    #: The personal pronoun inside it ("im": "i", "lets": "us"), or None.
    pronoun: str | None = None
    #: It holds can, will, would, could, should or must.
    modal: bool = False


def _set(words: str) -> frozenset[str]:
    return frozenset(words.split())


# "dont", "doesnt", "wasent", "wouldent", "arnt", "didint"; "would'nt", "did't".
_NEGATIVE = (
    r"(?:do|does|dose|dos|did|is|are|ar|was|were|wer|have|hav|has|had|would|woud|could|coud"
    r"|should|shoud|must|need)"
)
_CANDIDATE = re.compile(
    r"(?<![\w'\u2019/@.-])(?:"
    r"(?P<neg>" + _NEGATIVE + r"(?:[ei]?nt|[ei]?n?['\u2019]nt|['\u2019]t)|dint|aint|cant|wont"
    r"|(?:ca|wo)n?['\u2019]nt)"
    r"|(?P<pron>im|ive|youre|youve|youll|youd|theyre|theyve|theyll|theyd|weve|shes|hes|itll|itd)"
    r"|(?P<s>thats|theres|heres|whats|wheres|hows|thatll)"
    r"|(?P<ve>(?:would|could|should|might|must)ve)"
    r"|(?P<look>its|whos|lets|id|ill|were)"
    r")(?![\w'\u2019/@-]|\.\w)",
    re.I,
)
_MODAL_HEAD = re.compile(r"(?:ca|wo|would|woud|could|coud|should|shoud|must)", re.I)
_FRENCH = _set("la le les il elle on nous vous ils elles je tu")

#: What a new clause can follow.
_JOINS = _set(
    "and but so or because cause if when then that think thought know well now ok okay yes no "
    "maybe first since while although though however also"
)
_AFTER_WOULD = _set(
    "be have like love rather say prefer want hate never probably also go do give tell think "
    "recommend suggest take choose"
)
_AFTER_WILL = _set(
    "be have go do tell give take never always also explain find show get say make try talk let "
    "start use put see"
)
#: "it lets you", "lets people": the verb, not "let us".
_LET_WHOM = _set(
    "you me him her it them the a an my your our their his its people peoples everyone everybody "
    "someone somebody anyone others students teachers drivers kids children citizens voters us "
    "states no none nothing"
)
_NOT_ING = _set(
    "nothing something anything everything during king spring string sting wing evening morning"
)
#: "as he was wont", "his wont", "beyond her wont": the old noun and adjective.
_OLD_WONT = _set(
    "was is were are art am be been my his her their its your our thy than beyond ever as "
    "to of the a an"
)
#: "to cant this timber", "natural cant": not "can't".
_OTHER_CANT = _set("the a an this that of to their his her natural pious religious political")
_SUBJECTS = _set("i you we they he she it")

# "its" is "it is" when what follows cannot stand after a possessive.
_POSSESSED_BY = _set(
    "of in on with by from to at for into onto through over under about around during without "
    "within near between behind across against among upon after before beyond toward towards "
    "as than despite like is was are were has have had all both whatever whichever make makes "
    "made making find finds finding found lose loses lost losing take takes took taking doubt "
    "oppose torn quit"
)
#: "to take over its going to signal": the little word belongs to the verb before.
_PARTICLES = _set("over around through behind about")
_NEVER_OWNED = _set("going gonna been not a an the supposed")
_CLAUSE_WORDS = _set(
    "a an the not your my our their his her this that these those there to because cuz on in at "
    "by for about with from if when how what where why who been going gonna supposed suppose like "
    "too ok okay alright also probably actually basically honestly never "
    "obviously definitely maybe literally you we they i he she it"
)
_WEAK_WORDS = _set("just worth already being")
#: "its no good", "its something new", "its alot of work", "its kind of like a
#: game": nothing owned opens with these.
_NOT_OWNED = _set("no something nothing somewhere someone alot anything everything")
#: "its so hard", "its all worth it"; "its so-called friends", "its all-time high".
_FILLS_ONLY = _set("so all")
#: "its no big deal", "its no longer", but "its no phones rule".
_NO_WHAT = _set(
    "big longer good fun different doubt wonder secret surprise problem use way one more better "
    "worse joke point need reason question such matter easy hard mistake accident coincidence "
    "harm trouble place time game excuse help real small simple other"
)
#: "its no fun allowed policy", "its all you can eat buffet": the words between
#: "its" and one of these describe what is owned.
_OWNED_RULE = re.compile(
    r"(?:[ \t]+[\w'\u2019-]+){1,4}?[ \t]+(?:rules?|polic(?:y|ies)|bans?|laws?|zones?|buffets?"
    r"|programs?|campaigns?|deals)\b",
    re.I,
)
#: "its so far unspent money", "its so often ignored bridge".
_SO_ADVERBS = _set("far long often much well recently newly little")
_AFTER_SO_FAR = _set("away from to that and but in out up behind ahead apart")
_NAMED_SO = _set("called time star important powerful")
_DEGREE = _set(
    "so very really more less most pretty quite almost even only still always often extremely "
    "much alot kinda super too now all clearly usually sometimes totally completely "
    "absolutely fairly rather somewhat simply truly slightly"
)
_PARTICIPLES = _set(
    "called made meant considered based known used designed needed said filled covered built "
    "located broken programmed programed allowed proven stated recommended"
)
_AFTER_PARTICIPLE = _set("a an the to by of for in on as that with out up from like")
_ADJECTIVES = _set(
    "good bad great nice cool fun funny hard easy simple difficult tough important necessary "
    "possible impossible likely unlikely safe unsafe dangerous risky scary true false wrong right "
    "fair unfair clear unclear obvious okay ok alright fine better worse easier harder safer "
    "closer cheaper faster slower bigger smaller healthier happier smarter quicker simpler "
    "stronger expensive cheap free useful useless helpful harmful healthy unhealthy boring "
    "exciting interesting intresting amazing awesome awsome crazy weird strange sad stupid dumb "
    "ridiculous illegal legal normal common rare real fake official outdated old new hot cold "
    "warm big small long short late early different diffrent similar perfect beautiful valuable "
    "worthless pointless unnecessary essential ready able unable available popular famous "
    "confusing complicated understandable unbelievable incredible wonderful terrible horrible "
    "awful beneficial positive negative reasonable logical practical convenient surprising "
    "annoying frustrating disappointing challenging rewarding sure certain okey broken gone over "
    "done raining responsible liable acceptable hostile inhospitable deadly educational"
)
_AFTER_ADJECTIVE = _set(
    "to that for when if because cause but how in not since than about with too enough now "
    "either anyway until unless while so you we they he she i it there at like as on"
)
_AFTER_ING = _set(
    "a an the me you us them him it my your our their his this that these to more better worse "
    "very so too up out on in not harder easier"
)
_GOES_ON = _set("a the it its i you we they he she not that is can will has there")
_APOS = ("'", "\u2019")
_SENTENCE_ENDS = ("", ".", "!", "?")
_WORD = re.compile(r"[ \t]*+\n?[ \t]*+([^\W\d_]+(?:['\u2019][^\W\d_]+)?)")
_LAST = re.compile(r"([^\W\d_]+(?:['\u2019][^\W\d_]+)?)[ \t\n]*$")


def _next(text: str, pos: int) -> tuple[str, int]:
    """The next word (lower case) with only space before it, and its end."""
    m = _WORD.match(text, pos)
    return (m.group(1).lower().replace("\u2019", "'"), m.end()) if m else ("", pos)


def _before(text: str, pos: int) -> str:
    """The word before, or "" when a mark or the start of the text stands there."""
    m = _LAST.search(text[max(0, pos - 40) : pos])
    return m.group(1).lower() if m else ""


def _opens_clause(prev: str) -> bool:
    return prev == "" or prev in _JOINS


@lru_cache(maxsize=8192)
def _only_describes(word: str) -> bool:
    """An adjective that is nothing else on the word lists ("crucial")."""
    from .word_forms import word_tables

    tables = word_tables()
    if tables is None or len(word) < 5:
        return False
    listed = tables[1]
    return word in listed["adj"] and not any(word in listed[k] for k in ("noun", "verb", "adv"))


@lru_cache(maxsize=8192)
def _describes(word: str) -> bool:
    """``word`` can stand between "its" and a noun: "mighty", "trusted"."""
    from .word_forms import word_tables

    if word in _CLAUSE_WORDS or word in _GOES_ON:
        return False
    tables = word_tables()
    return word.endswith(("ed", "en", "ing")) or (tables is not None and word in tables[1]["adj"])


def _after_all(text: str, end: int, after: str, third: str, opens: bool) -> int:
    """ "its all good", "its all about the team", "its all gone", but "its all
    volunteer force", "its all new design", "its all in one tool"."""
    if after == "in" and third == "one":
        return 0
    if after in _WEAK_WORDS or after in _NOT_OWNED or after in _CLAUSE_WORDS or after == "one":
        return 2
    if after in {"online", "set"} or (after == "up" and third == "to"):
        return 2
    if after.endswith("ing") and third in _AFTER_ING | {""}:
        return 2
    if third == "" and (after in _ADJECTIVES or _describes(after)):
        return 2  # "its all good."
    return _predicate(text, end, opens, 1)


def _predicate(text: str, pos: int, opens: bool, degrees: int = 2, alone: bool = False) -> int:
    """Do the words at ``pos`` complete "it is ..." and not "its ..."? 2 when
    nothing else fits, 1 when an old-fashioned "its" could ("its just claims",
    "its worth, its value", "every evil its good."), 0 when it does not."""
    word, end = _next(text, pos)
    after, after_end = _next(text, end)
    if not word or (word == "like" and after in {"", "and", "on"}):
        return 0
    if word in _NOT_OWNED:
        if word != "no":
            return 2
        return 2 * (after in _NO_WHAT and not _OWNED_RULE.match(text, end))
    if word in _FILLS_ONLY and after:
        if after in _NAMED_SO or _OWNED_RULE.match(text, end):
            return 0
        third = _next(text, after_end)[0]
        if word == "all":
            return _after_all(text, end, after, third, opens)
        if after == "far":
            return 2 * (third == "" or third in _AFTER_SO_FAR)
        described = after in _SO_ADVERBS or after.endswith("ly")
        return 2 * (not (described and third.endswith(("ed", "en"))))
    if word == "one" and after == "of":  # "its one of the best"
        return 2
    if word == "called":  # "its called a slate"
        return 2 * (after != "")
    if word == "either":
        return 2 * (after in _CLAUSE_WORDS or after in _ADJECTIVES or _only_describes(after))
    if word == "kind":  # "its kind of like a game", not "its kind of people"
        third = _next(text, after_end)[0]
        return 2 * (after == "of" and (third in _ADJECTIVES or third in _CLAUSE_WORDS))
    if word in _WEAK_WORDS:
        return max(1, _predicate(text, end, opens, 0) if word == "just" else 1)
    if word in _CLAUSE_WORDS:
        return 2
    if word == "way":  # "its way too hot", never "found its way to"
        return 2 * (after == "too" or after in _DEGREE or after in _ADJECTIVES)
    if word == "time":
        return 2 * (after in {"to", "for", "that", "we", "you", "they", "i"})
    if word in _ADJECTIVES or _only_describes(word):
        if after == "":
            if alone and re.match(r"\s*(?:[.!?:]|$)", text[end : end + 20]):
                return 2  # "Its official: we won.": a whole sentence
            if word not in _ADJECTIVES and re.match(r"\s*,", text[end : end + 20]):
                return 0  # "its dusty, narrow streets"
            return int(re.match(r"\s*(?:[.!?,;:)\"\u201d]|$)", text[end : end + 20]) is not None)
        if after in {"and", "or", "but"}:
            third = _next(text, after_end)[0]
            if third in _ADJECTIVES or _only_describes(third):
                return _predicate(text, after_end, opens, 0)
            if after == "but":  # "its hard but I like it", not "its small but mighty army"
                if third in _DEGREE:
                    return _predicate(text, after_end, opens, 1)
                return 2 * (not _describes(third))
            return 2 * (third in _GOES_ON)
        return 2 * (after in _AFTER_ADJECTIVE)
    if word in _DEGREE:
        return _predicate(text, end, opens, degrees - 1) if degrees > 0 else 0
    if word in _PARTICIPLES:
        return 2 * (after in _AFTER_PARTICIPLE)
    ing = word.endswith("ing") and len(word) > 4 and word not in _NOT_ING
    return int(opens and ing and after in _AFTER_ING)


#: Verbs a clause can follow ("I realized its hard"), and what makes a past form
#: a state ("when you get tired its easy to stop").
_SAID = _set(
    "said told thought knew felt believed realized realised noticed learned learnt heard saw "
    "showed proved decided guessed hoped agreed argued claimed explained stated found understood "
    "figured mentioned admitted assumed wished supposed happened ended started stopped worked"
)
_STATE_HELPERS = _set(
    "am is are was were be been being get gets got getting feel feels felt im its youre theyre i'm "
    "it's you're they're he's she's we're not so too very really"
)


def _takes_an_object(text: str, pos: int, prev: str) -> bool:
    """ "The company improved its easy to use app": a past form straight before
    "its" owns what follows."""
    if prev in _SAID or not (prev.endswith("ed") and len(prev) > 4):
        return False
    before = text[max(0, pos - 80) : pos].rstrip()[: -len(prev)]
    return _before(before, len(before)) not in _STATE_HELPERS


def _look(text: str, m: re.Match, prev: str, following: str) -> tuple[Bare | None, bool]:
    """The words that are contractions in some places only, and whether this
    place needs another one in the paper to be sure (``_predicate`` 1)."""
    a, b = m.span()
    word = m.group().lower()
    if m.group().isupper() and not text[max(0, a - 12) : b + 12].isupper():
        return None, False  # "ID", "WERE" in capitals for stress
    if word == "its":
        starts = prev == "" and text[:a].rstrip(" \t\n\"'\u201c\u2018")[-1:] in _SENTENCE_ENDS
        sure = _predicate(text, b, _opens_clause(prev), alone=starts)
        if prev in _POSSESSED_BY and not (prev in _PARTICLES and following in _NEVER_OWNED):
            sure = 0
        elif following == "all" and prev[:3] in {"gav", "giv"}:
            sure = 0  # "the team gave its all for the win"
        elif sure and following in _ADJECTIVES and _takes_an_object(text, a, prev):
            sure = 0
        return (Bare(a, b, "it") if sure else None), sure == 1
    if word == "whos":
        return (Bare(a, b) if _predicate(text, b, True) else None), False
    if word == "lets":
        if following and following not in _LET_WHOM and _opens_clause(prev):
            return Bare(a, b, "us"), False
        return None, False
    if word == "were":  # "if were going to have a club"
        ing = following.endswith("ing") and len(following) > 4 and following not in _NOT_ING
        found = ing and prev in {"if", "because", "since", "when"}
        return (Bare(a, b, "we") if found else None), False
    allowed = _AFTER_WOULD if word == "id" else _AFTER_WILL
    if following in allowed and prev != "or" and _opens_clause(prev):
        return Bare(a, b, "i", True), False
    return None, False


def _not_a_negative(word: str, prev: str, following: str) -> bool:
    """Other words spelled like one: "as was his wont", "you wont to go" (want),
    "to cant", "by dint of", "doint" (doing), French "dont", old "is't" (is it)."""
    if word == "wont":
        return (
            prev in _OLD_WONT
            or following in {"to", "a", "an", "the", "some"}
            or (not following and prev not in _SUBJECTS)
        )
    if word == "cant":
        return (
            prev in _OTHER_CANT
            or following == "to"
            or (following in {"", "and", "or"} and prev not in _SUBJECTS)
        )
    if word == "dont":
        return following in _FRENCH or following.startswith(("l'", "d'", "s'", "n'"))
    if word == "dint":
        return following == "of"
    if word.replace("\u2019", "'") in {"is't", "was't", "were't"}:
        return prev == "" or following == "not"
    return word == "doint"


@_ff.text_cache(maxsize=16)
def bare_contractions(text: str) -> tuple[Bare, ...]:
    """Every contraction in ``text`` typed without its apostrophe or with it in
    the wrong place, in order. "your" for "you're" is not one: no contraction
    was typed."""
    out: list[Bare] = []
    unsure: set[int] = set()
    for m in _CANDIDATE.finditer(text):
        a, b = m.span()
        word = m.group().lower()
        prev = _before(text, a)
        following = _next(text, b)[0]
        if m.group("neg"):
            if _not_a_negative(word, prev, following):
                continue
            out.append(Bare(a, b, None, _MODAL_HEAD.match(word) is not None))
        elif m.group("pron"):
            if word == "im":
                if m.group() == "IM" and not text[max(0, a - 12) : b + 12].isupper():
                    continue
                upper = text[b:].lstrip()[:1].isupper()
                if upper and (prev not in _JOINS if prev else text[:a].rstrip()[-1:] in _APOS):
                    continue  # German: "Glaube im Neuen Testament"
            host = re.match(r"i(?=m|ve)|you|they|we|she|he|it", word).group()
            would = word.endswith("d") and following in _AFTER_WOULD
            out.append(Bare(a, b, host, word.endswith("ll") or would))
        elif m.group("s"):
            out.append(Bare(a, b, None, word.endswith("ll")))
        elif m.group("ve"):
            out.append(Bare(a, b, None, True))
        else:
            found, weak = _look(text, m, prev, following)
            if found is not None:
                out.append(found)
                if weak:
                    unsure.add(a)
    # A writer who leaves apostrophes out does it more than once.
    if len(out) == len(unsure):
        return ()
    return tuple(out)
