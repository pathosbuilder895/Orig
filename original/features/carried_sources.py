"""FEATURE_SET=3: sentences that carry a source on without naming it again.

"The chorus states that ...", "as she mentions, ...", "The article says that
...": the sentence gives a source's words or view, and the source is the text
under discussion or a person the paper has already named as one. Such a
sentence is no citation of its own (``tier16.citations_v3`` keeps it out of
the citing habits), but it does bring in a source, so ``source_integration_style``
counts it (``CitationsV3.source_starts``).

Two kinds of subject:

* a part or kind of text ("the second verse", "the narrator", "the article"),
  told apart from the writer's own paper ("this chapter argues");
* a pronoun that stands for a person the paper has presented as a source: one
  it cites, or the maker of a work it names ("Kingston's essay", "a poem by
  Lee"). Whom the pronoun means is ``tier16._Antecedents``' to say.

What the subject does must be saying: a claim, a quotation, or "as she
mentions". "The passage shows that he is tired" is the writer reading the
text (Hyland 1999), and "she decides", "he believed the letter" tell what
someone in it does, so neither counts.
"""

from __future__ import annotations

import re

from . import sources_v3 as _src3
from .text_rules import LETTER, UPPER

#: Verbs of saying (dictionary forms from ``tier16.REPORTING_VERB_SCALE`` that
#: give someone's words or claim, and four more a text or an author takes).
_SAYING = frozenset(
    "say state write argue claim maintain contend explain observe report conclude insist assert "
    "emphasize emphasise stress note remark comment mention declare affirm add warn recount "
    "acknowledge admit concede tell suggest propose believe think describe point".split()
)
#: What a text says outright; "the scene suggests that" is the writer's reading.
_TEXT_SAYS = _SAYING - {"suggest", "propose", "believe", "think", "admit", "concede"}
#: Parts and kinds of text no one could take for a person or a thing.
_TEXT_PARTS = frozenset(
    "chorus refrain stanza stanzas verse verses lyric lyrics song poem sonnet ballad passage "
    "chapter paragraph article excerpt epigraph prologue epilogue caption headline psalm "
    "couplet scripture".split()
)
#: Others that are texts only with a claim in the present or a quotation: "the
#: text said he was late", "the story said to me".
_LOOSE_PARTS = frozenset("text line lines section scene story novel play essay book".split())
#: Voices of a work, and its maker.
_VOICES = frozenset({"narrator"})
_MAKERS = frozenset({"author", "authors", "poet", "novelist", "playwright", "essayist"})
#: "The speaker" is a poem's only in a paper on a poem.
_POEM_TALK = re.compile(r"\b(?:poems?|stanzas?|sonnets?|poetry)\b", re.IGNORECASE)
#: The writer's own paper: "this chapter argues", "my article says".
_OWN_PARTS = frozenset({"chapter", "section", "article", "essay", "paragraph", "book", "text"})
_POINTERS = frozenset({"the", "this", "that", "these", "one", "each"})
_THAT = re.compile(r"\s*,?\s*(?:out\s+)?(?:\w+ly\s+)?(?:that|how|why|what|whether)\b", re.I)
_HOW = re.compile(r"\s+(?:that|how|why)\b", re.I)
_QUOTE_NEXT = re.compile(r"[^.!?;\"\u201c\u201d]{0,40}?[\"\u201c]")
_PRONOUNS = frozenset({"he", "she", "they"})
_PLURAL = frozenset({"they", "authors"})
_HOLDS = frozenset({"believe", "think"})
_WITH_THINGS = frozenset({"describe", "add", "recount"})
_TELLS_SOMEONE = re.compile(r"\s+(?:me|us|him|her|them|\w+sel(?:f|ves))\b")

_NAME = "[" + UPPER + "][" + LETTER + r"'\u2019\-]+"
_WORK = (
    r"(?:(?:short|graphic|famous|classic|recent|first|second|final|online)\s+){0,4}"
    r"(?:essays?|novels?|poems?|books?|works?|writings?|articles?|memoir|autobiography|"
    r"interview|lecture|speech|sermon|treatise|stud(?:y|ies)|theor(?:y|ies)|texts?|"
    r"chapters?|poetry|philosophy)"
)
#: "Kingston's essay", "Derrida's \u201cChoreographies\u201d", "a poem by Ann Lee",
#: "the philosopher Hume": who made what the paper discusses.
_MAKER_OF = re.compile(
    r"\b(?P<own>" + _NAME + r")(?:['\u2019]s?)\s+(?:" + _WORK + r"\b|[\"\u201c][" + UPPER + r"])"
    r"|\b" + _WORK + r"\s+(?:(?:is|was)\s+)?(?:written\s+)?by\s+(?:" + _NAME + r"\s+){0,2}(?P<by>"
    + _NAME + r")"
    r"|\b(?:author|poet|novelist|playwright|essayist|philosopher|theologian|historian|"
    r"sociologist|psychologist|anthropologist|economist|critic|scholar|journalist),?\s+(?:"
    + _NAME + r"\s+){0,2}(?P<who>" + _NAME + r")"
)  # fmt: skip
#: "Alexander elaborates on trauma in his article": the last name before it.
_IN_HIS_WORK = re.compile(r"\bin\s+(?:his|her)\s+(?:[\w\-]+\s+){0,2}?" + _WORK + r"\b")
#: "Derrida's view of gender": a thinker, but in a paper on a novel a character
#: has views too.
_THINKER = re.compile(
    r"\b(" + _NAME + r")['\u2019]s?\s+(?:\w+\s+)?(?:views?|arguments?|claims?|concepts?|notions?|"
    r"definitions?|account|analysis|critique|findings|research|thesis|concern\s+in)\b"
)
_POSSESSIVE = re.compile(r"['\u2019]s?$")
_ANY_NAME = re.compile(r"\b" + _NAME)


def _known_as(name: str) -> str:
    return _POSSESSIVE.sub("", name).lower()


def makers(text: str, on_fiction: bool) -> frozenset[str]:
    """Surnames the paper gives as the maker of a work, lower-cased, and, when
    it is not on a novel or a play, those whose views it discusses."""
    out = {_known_as(next(g for g in m.groups() if g)) for m in _MAKER_OF.finditer(text)}
    for m in _IN_HIS_WORK.finditer(text):
        before = re.split(
            r"[.!?]\s+(?=[" + UPPER + r"]\w)", text[max(0, m.start() - 160) : m.start()]
        )
        names = _ANY_NAME.findall(before[-1])
        if names and not _POSSESSIVE.search(names[-1]):
            out.add(_known_as(names[-1]))
    if not on_fiction:
        out |= {_known_as(m.group(1)) for m in _THINKER.finditer(text)}
    return frozenset(out)


def _says(verb, sentence: str, quoted: list[tuple[int, int]]) -> bool:
    """The verb gives words or a claim: a that-clause, a quotation, a colon,
    or "as she mentions"."""
    end = verb.idx + len(verb.text)
    after = sentence[end:]
    if any(c.dep_ == "mark" and c.lower_ == "as" for c in verb.children):
        return True
    return bool(
        _THAT.match(after)
        or any(c.dep_ == "ccomp" and c.i > verb.i for c in verb.children)
        or after.lstrip(" ,").startswith(":")
        or _quotes_next(sentence, end, quoted)
    )


def _quotes_next(sentence: str, end: int, quoted: list[tuple[int, int]]) -> bool:
    return bool(_QUOTE_NEXT.match(sentence, end)) and any(
        a >= end and len(sentence[a:b].split()) >= 2 for a, b in quoted
    )


def _imagined(verb) -> bool:
    """ "If the poem says", "would argue", "does she say"."""
    return any(
        (c.dep_ == "mark" and c.lower_ in {"if", "unless", "whether"})
        or (c.dep_ == "aux" and c.tag_ == "MD")
        or (c.dep_ == "aux" and c.lower_ in {"do", "does", "did"})
        for c in verb.children
    )


def _a_text_speaks(subj, verb, lemma: str, quotes: bool, poem: bool, cited: bool) -> bool:
    low = subj.lower_
    before = {c.lower_ for c in subj.children if c.i < subj.i}
    owned = any(c.dep_ == "poss" and c.pos_ == "PROPN" for c in subj.children)
    if before & {"my", "our"} or not (before & _POINTERS or owned):
        return False
    if "this" in before and low in _OWN_PARTS and not (cited or quotes):
        return False  # "this chapter argues that": the writer's own
    now = verb.tag_ in {"VBZ", "VBP"}
    if low in _VOICES or (low == "speaker" and poem):
        return now and lemma in _SAYING
    if low in _MAKERS:
        return "this" not in before and lemma in _SAYING
    if low in _TEXT_PARTS:
        return lemma in _TEXT_SAYS
    return low in _LOOSE_PARTS and lemma in _TEXT_SAYS and (now or quotes)


def carries_a_source(
    parsed, sentence: str, lemmas: dict[str, str], stands_for, poem: bool, cited: bool
) -> bool:
    """The parsed ``sentence`` gives the words or a claim of a source it does
    not name. ``lemmas``: written form -> dictionary form of the reporting
    verbs. ``stands_for(pronoun)``: does it mean a source named before?
    ``poem``: the paper talks of a poem. ``cited``: it has cited something."""
    quoted = _src3.quoted_ranges(sentence)
    for verb in parsed:
        lemma = lemmas.get(verb.lower_)
        if verb.pos_ != "VERB" or lemma not in _SAYING or verb.tag_ == "VBG":
            continue
        if any(a <= verb.idx < b for a, b in quoted) or _imagined(verb):
            continue
        teller = verb
        if verb.tag_ == "VB":  # "He goes on to say that ..."
            teller = verb.head
            if verb.dep_ not in {"xcomp", "advcl"} or teller.lemma_ not in {"go", "continue"}:
                continue
        subj = _src3.nearest_subject(teller)
        if subj is None or subj.i > verb.i and not quoted:
            continue
        if lemma == "point" and not any(c.lower_ == "out" for c in verb.children):
            continue
        if not _says(verb, sentence, quoted) or _src3.reports_the_writer(verb):
            continue
        after = sentence[verb.idx + len(verb.text) :]
        if lemma == "tell" and subj.lower_ in _PRONOUNS and _TELLS_SOMEONE.match(after):
            continue  # "she told me that": someone in the writer's life
        if lemma in _HOLDS and (subj.lower_ in _PLURAL or verb.dep_ != "ROOT"):
            continue  # "Suicide bombers ... They believe", "whom the author believes"
        if lemma in _HOLDS and verb.tag_ == "VBD" and not re.match(r"\s+that\b", after):
            continue  # "he thought they paid court to him": a story
        quotes = _quotes_next(sentence, verb.idx + len(verb.text), quoted)
        if subj.lower_ in _PRONOUNS:
            if lemma in _WITH_THINGS and not quotes and not _THAT.match(after):
                continue  # "he describes the farm", "his story adds to"
            if not quotes and _src3.speaks_of_self(verb, subj):
                continue  # "She states that she does not visit": of herself
            if stands_for(subj):
                return True
        elif lemma == "describe" and not quotes and not _HOW.match(after):
            continue  # "the novel describes what Douglas calls an impasse"
        elif _a_text_speaks(subj, verb, lemma, quotes, poem, cited):
            return True
    return False


def talks_of_a_poem(text: str) -> bool:
    return bool(_POEM_TALK.search(text))
