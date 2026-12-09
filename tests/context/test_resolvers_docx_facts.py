"""Readers that keep page markers read a .docx as if it had no fact lines.

A .docx read since fact lines were kept carries, before some paragraphs, a
line of U+001F and U+2007 recording its formatting, and ends with the .docx
tag (``features.docx_facts``). The measurement drops them with the page
markers. The context resolvers, the genre resolver and the tension arc take
the stored text with its page markers (dropping those would change their
output for every upload stored so far), so they drop only the facts and the
tag (``docx_facts.without_facts``). Each must then give exactly what it gives
for the same text without them; page markers are kept on both sides.
"""

from __future__ import annotations

import re

import pytest

from original import tension_arc as ta
from original.context import resolvers as r
from original.features.docx_facts import (
    DOCX_TAG,
    ParagraphFacts,
    encode,
    without_facts,
)
from original.features.matter import PAGE_BREAK
from tests.test_matter_parts_regression import _paper

FACTS = (
    encode(ParagraphFacts(True, 7, False, True, False, True, False)),
    encode(ParagraphFacts(False, 0, False, False, False, False, False)),
    encode(ParagraphFacts(False, 15, True, True, True, False, True)),
)


def _with_facts(text: str) -> str:
    """``text`` with a fact line before every paragraph, as the .docx reader
    writes them, and the .docx tag."""
    n = iter(range(10**6))
    out = re.sub(
        r"(\A|\n\n|\n\x1f\n)(?=\S)",
        lambda m: m.group(1) + FACTS[next(n) % len(FACTS)] + "\n",
        text,
    )
    return out + DOCX_TAG


FRENCH = (
    "La liberte de pensee et de discussion est le premier besoin de l'esprit humain, "
    "et nul gouvernement ne peut la restreindre sans se rendre coupable envers tous. "
    "Les opinions que l'on croit fausses doivent etre entendues, car elles contiennent "
    "souvent une part de la verite que l'opinion dominante a oubliee depuis longtemps."
)

# Rule 6 of genre v1 (quoted speech) reads the raw text: this quotation runs
# across a paragraph break and is within the rule's 80 characters only
# without the fact line between the paragraphs. Third person, no citations or
# signal verbs, sentences about 16 words long.
NARRATIVE = [
    "The old ferryman walked slowly down to the river before the morning fog had lifted "
    "from the water. He checked the ropes and the oars and the small lantern twice over "
    "in the cold. The town behind him was still asleep and the bells had not yet rung for "
    'the service. The boy on the steps looked up at him. "The tide is late again this '
    "week and the boats",
    'will wait for us at the dock," the boy whispered from the steps. The ferryman did '
    "not answer him at all that morning. He kept on coiling the heavy wet rope around the "
    "iron post by the old stone stairs. Across the water the lights of the far village "
    "were going out one by one in the dawn.",
    "By the time the first passengers arrived with their baskets the fog had thinned a "
    "great deal. The ferryman counted them as they came aboard and took their coins "
    "without a single word. The boy sat at the bow and watched the current move beneath "
    "the hull of the heavy boat. Behind them the town woke up slowly in the grey light "
    "of the cold autumn morning.",
]

# The composition resolver's punctuation-error ratio divides by the length of
# the raw text: with fact lines this text drops below the "tool-cleaned" bar.
_PLAIN = [
    "The cat sat on the mat by the door.",
    "A dog ran to the old red barn and hid in the hay all day long.",
    "It was cold.",
    "We went in and sat by the fire to get warm and dry again.",
]


def _composition_text() -> str:
    paras = [" ".join(_PLAIN * 2) + " The sun set." for _ in range(4)]
    paras[0] += " The sun set."
    return "\n\n".join(p + (" It was late ." if i < 3 else "") for i, p in enumerate(paras))


def _mill() -> list[str]:
    return [p for p in _paper("mill").split("\n\n") if len(p.split()) > 40]


def _texts() -> dict[str, str]:
    paras = _mill()
    return {
        "mill": "\n\n".join(paras[:3]) + PAGE_BREAK + "\n\n".join(paras[3:8]),
        "languages": "\n\n".join(x for p in paras[:3] for x in (p, FRENCH)),
        "narrative": "\n\n".join(NARRATIVE),
        "composition": _composition_text(),
        "short": paras[0] + PAGE_BREAK + FRENCH,
    }


@pytest.fixture(params=list(_texts()))
def pair(request):
    plain = _texts()[request.param]
    faced = _with_facts(plain)
    assert faced != plain and without_facts(faced) == plain
    return plain, faced


def test_the_language_resolver(pair):
    plain, faced = pair
    assert r.resolve_language(faced) == r.resolve_language(plain)


@pytest.mark.parametrize("mode", ["off", "shadow", "on"])
def test_the_genre_resolver(pair, mode, monkeypatch):
    plain, faced = pair
    monkeypatch.setenv("GENRE_RESOLVER_V2", mode)
    assert r.resolve_genre(faced) == r.resolve_genre(plain)


def test_the_topic_length_citation_and_composition_resolvers(pair):
    plain, faced = pair
    base = _texts()["mill"]
    assert r.resolve_topic(faced, [_with_facts(base)]) == r.resolve_topic(plain, [base])
    assert r.resolve_length(faced) == r.resolve_length(plain)
    assert r.resolve_citations(faced) == r.resolve_citations(plain)
    assert r.resolve_composition_mode(faced) == r.resolve_composition_mode(plain)


def test_all_resolvers_together(pair):
    plain, faced = pair
    base = _texts()["mill"]
    assert r.run_resolvers(faced, [_with_facts(base)]) == r.run_resolvers(plain, [base])


def _mid_paragraph_fact(text: str) -> str:
    """A fact line after a single line break inside a paragraph: never written
    by the reader, but the tension arc would read it as a paragraph break."""
    i = text.index("\n", text.index("\n\n") + 2)
    return text[: i + 1] + FACTS[0] + "\n" + text[i + 1 :]


def test_the_tension_arc(pair):
    plain, faced = pair
    want = ta.analyze_tension_arc(plain, baseline_kappa=0.4)
    assert ta.analyze_tension_arc(faced, baseline_kappa=0.4) == want


def test_the_tension_arc_with_a_fact_line_inside_a_paragraph():
    plain = _texts()["mill"]  # hard-wrapped lines
    odd = _mid_paragraph_fact(plain)
    assert ta.analyze_tension_arc(odd) == ta.analyze_tension_arc(plain)


def test_the_texts_are_witnesses(monkeypatch):
    """With the readers' ``without_facts`` made a no-op, these texts read
    differently with fact lines, so the tests above do not pass by luck."""
    monkeypatch.setattr(r, "without_facts", lambda text: text, raising=False)
    monkeypatch.setattr(ta, "without_facts", lambda text: text, raising=False)
    texts = _texts()
    for name, read in (
        ("languages", r.resolve_language),
        ("narrative", r.resolve_genre),
        ("composition", r.resolve_composition_mode),
    ):
        plain = texts[name]
        assert read(_with_facts(plain)) != read(plain), name
    mill = texts["mill"]
    assert ta.analyze_tension_arc(_mid_paragraph_fact(mill)) != ta.analyze_tension_arc(mill)


def test_page_markers_still_reach_the_readers():
    """Only fact lines and the tag are dropped: the readers' input for a
    text with page markers is what it was before fact lines existed."""
    text = "A paragraph.\n\x1f\nAnother one.\n\x1f\x1f\nA third." + "\n\x1f\x1f\x1f"
    assert without_facts(text) == text
    assert without_facts(_with_facts(text)) == text


def test_a_missing_past_paper_text_is_passed_through_as_before():
    """``without_facts`` passes a non-string through unchanged, so a past
    paper with no text still makes the topic resolver fall back (degraded)
    instead of being read as an empty paper next to the others."""
    text, base = _texts()["mill"], _texts()["narrative"]
    assert without_facts(None) is None and without_facts(7) == 7
    assert r.resolve_topic(text, [None, base])["degraded"] is True
    assert r.resolve_topic(text, [base])["degraded"] is False
    assert r.run_resolvers(text, [None, base])["topic"]["degraded"] is True
    for read in (r.resolve_language, r.resolve_length, r.resolve_citations):
        assert read(None) == read("")
