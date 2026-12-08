"""FEATURE_SET=3, third round of source rules (features/sources_v3.py).

A source is a named or identifiable person or text the writer cites as
evidence (Swales 1990 on integral and non-integral citation; Hyland 1999 and
2002 on reporting verbs). An imagined speaker, a type of person, a verb inside
a quotation, "of which he writes" and a pointer to the same book cite no one;
"according to Christianity" and "as the Germans say" appeal to no named
source. Each sentence below is one such case, or a real source that fs3 still
counts. v1 and fs2 never reach the new rules.
"""

from __future__ import annotations

import pytest

from original import evidence as ev
from original.features import feature_flags as ff
from original.features import sources_v3, tier3
from original.features.tier1 import TextDoc

needs_spacy = pytest.mark.skipif(
    TextDoc("x").spacy_doc is None, reason="spaCy en_core_web_sm not installed"
)

FOLLOW = " The writer then explains carefully what this sentence really means for faith."


def _marked(text: str) -> list[str]:
    doc = TextDoc(text)
    return [doc.clean[a:b] for a, b in tier3.authority_spans(doc)]


def _citing(text: str) -> list[int]:
    return tier3._source_integration_parts(TextDoc(text))[0]


# ── appeal_to_authority_density: not counted ────────────────────────────────


@needs_spacy
@pytest.mark.parametrize(
    "text",
    [
        # imagined speakers: an "if" clause, "suppose", "it is possible that"
        'It is a mere assumption if the Antiquarian says, "Nothing has happened but '
        'is in the documents."',
        'If Cinderella says, "Why must I leave at twelve?" her godmother might answer.',
        "Suppose, further, that Reason maintains in reply that it sees the object.",
        # a type of person, not a person
        'The Evolutionist says, "Where do you draw the line?" the other answers.',
        # a verb inside a quotation the writer quotes
        'It is the voice of his Spirit in her: Rev. xxii. 17, "The Spirit and the bride '
        'say, Come."',
        # "of which he writes": a relative clause about a thing
        "The subject was ill at the time of which he writes, his case is simple.",
        # a pointer to another part of the same book
        "The sects are heterodox. See also below, ch. iii., p. 14.",
        # "he" standing for an indefinite person
        "At length a professor is found, more hardy than his brethren, who, as he "
        "himself maintains, has respect for good manners.",
    ],
)
def test_fs3_no_source_appeal_not_counted(text):
    with ff.measuring("fs3"):
        assert not any(
            w in {"says", "say", "maintains", "writes", "See also"} for w in _marked(text)
        )


@needs_spacy
@pytest.mark.parametrize(
    ("text", "phrase"),
    [
        ("As M. P. Sabatier says, one branch of religion keeps the divinity.", "says"),
        ('The Secretary, however, says, "I claim, as a citizen, a right to legislate."', "says"),
        ("A Western writer says, to account for his escape, that he was hidden.", "says"),
        ("The primeval world, as the Germans say, is in myself.", "say"),
        (
            "For, according to Christianity, we were indeed the survivors of a wreck.",
            "according to",
        ),
        (
            "Those Christians dwelt where wisdom was prized; as the apostle observes in the "
            'next verse, "The Greeks seek after wisdom."',
            "observes",
        ),
        ("The Vedantists say that one may stumble into superconsciousness.", "say"),
        (
            "Nietzsche wrote much about strength. He observes that the upper man is near.",
            "observes",
        ),
    ],
)
def test_fs3_real_appeals_still_counted(text, phrase):
    with ff.measuring("fs3"):
        assert phrase in _marked(text)


# ── source_integration_style: not a citing sentence ─────────────────────────


@needs_spacy
@pytest.mark.parametrize(
    "text",
    [
        'If Cinderella says, "How is it that I must leave the ball at twelve?" her '
        "godmother might answer.",
        'It is possible that God says every morning, "Do it again" to the sun.',
        "Suppose, further, that Reason maintains in reply that it does indeed see the object.",
        'The man of science says, "Cut the stalk, and the apple will fall"; but he says it calmly.',
        "The primeval world, the Fore-World, as the Germans say, I can dive to in myself.",
        "According to Christianity, in making it, He set it free.",
        "'Grant, however, there be one of so happy a character that God and man alike "
        "agree in their judgments about him.",
        "A physician may tell you to give up your work and rest. He distinctly says "
        '"if;" that is all with which he is concerned.',
        # the splitter's piece that starts at a verse number
        '17, "The Spirit and the bride say, Come."',
    ],
)
def test_fs3_sentence_bringing_in_no_named_source(text):
    with ff.measuring("fs3"):
        doc = TextDoc(text + FOLLOW)
        citing = tier3._source_integration_parts(doc)[0]
        assert all("explains carefully" not in doc.sentences[i] for i in citing)
        assert not any(text[:25] in doc.sentences[i] for i in citing)


@needs_spacy
@pytest.mark.parametrize(
    "text",
    [
        "As M. P. Sabatier says, one branch of religion keeps the divinity in view.",
        "This, according to Paley, would be inconvenient for the whole society.",
        'Spinoza says: "I will analyze the actions of men as if they were lines."',
        'Then Naomi says to them again, "Turn again, my daughters, go your way."',
        'The apostle wrote often to them. "Lord," says he, "why cannot I follow thee now?"',
    ],
)
def test_fs3_named_sources_still_cited(text):
    with ff.measuring("fs3"):
        doc = TextDoc(text + FOLLOW)
        citing = tier3._source_integration_parts(doc)[0]
        assert citing and "explains carefully" not in doc.sentences[citing[-1]]


# ── helpers ──────────────────────────────────────────────────────────────────


def test_inside_quotation():
    text = "He said, \"Come in and sit,\" then left. 'Grant there be one' and more."
    assert sources_v3.inside_quotation(text, 0, text.index("sit"))
    assert not sources_v3.inside_quotation(text, 0, text.index("then"))
    assert sources_v3.inside_quotation(text, 0, text.index("there"))
    assert not sources_v3.inside_quotation(text, 0, text.index("and more"))
    # an apostrophe between letters opens nothing
    text = "Crusoe's ship sank and the crew says so."
    assert not sources_v3.inside_quotation(text, 0, text.index("says"))


def test_broken_sentence():
    assert sources_v3.broken_sentence('17, "The Spirit and the bride say, Come."')
    assert sources_v3.broken_sentence('"It is not," Dr. Bucke says,')
    assert sources_v3.broken_sentence("Rodriguez writes:")
    assert not sources_v3.broken_sentence("Paley says that it is so.")
    assert not sources_v3.broken_sentence('He said, "Come."')


def test_internal_reference_and_doctrine_words():
    text = "See also below, ch. iii. See also Hodge, Theology."
    assert sources_v3.internal_reference(text, len("See also"))
    assert not sources_v3.internal_reference(text, text.rindex("See also") + len("See also"))
    assert sources_v3.doctrine_word("Christianity")
    assert sources_v3.doctrine_word("Calvinism")
    assert not sources_v3.doctrine_word("Paley")
    assert not sources_v3.doctrine_word("christianity")


def test_about_a_thing():
    text = "at the time of which he writes, the case is simple"
    assert sources_v3.about_a_thing(text, text.index("writes"))
    text = 'in the explanation of which he says: "the idea is plain"'
    assert not sources_v3.about_a_thing(text, text.index("says"))
    text = "in the explanation in which he says that it is plain"
    assert not sources_v3.about_a_thing(text, text.index("says"))


def test_hypothetical_without_a_parse():
    text = "It is a mere assumption if the Antiquarian says that it is so."
    a = text.index("says")
    assert sources_v3.hypothetical(None, text, 0, a)
    text = "Suppose that Reason maintains it."
    assert sources_v3.hypothetical(None, text, 0, text.index("maintains"))
    text = "Paley says that it is so."
    assert not sources_v3.hypothetical(None, text, 0, text.index("says"))


def test_sentence_start_without_a_parse_takes_the_opening_mark():
    text = "He left. 'Grant there be one who agrees."
    assert sources_v3.sentence_start(text, text.index("agrees")) == text.index("'")
    assert sources_v3.sentence_start(text, 3) == 0


# ── counted and quoted places stay the same; v1 and fs2 never reach it ───────


@needs_spacy
def test_fs3_evidence_quotes_exactly_the_counted_places():
    text = (
        'If Cinderella says, "Why must I go?" her godmother might answer. '
        "As M. P. Sabatier says, one branch of religion keeps the divinity in view. "
        "The writer then explains carefully what this sentence really means for faith. "
        "According to Christianity, in making it, He set it free. "
        "This, according to Paley, would be inconvenient for the whole society. "
        "The writer again explains carefully what that sentence really means for faith."
    )
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        appeals = ev.read_paper(text, "appeal_to_authority_density")
        assert len(appeals.places) == len(tier3.authority_spans(doc))
        sources = ev.read_paper(text, "source_integration_style")
        citing, commented = tier3._source_integration_parts(doc)
        assert len(sources.places) == len(commented) == 2
        assert len(citing) == 2


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_v1_and_fs2_never_reach_the_new_rules(monkeypatch, measurement):
    def boom(*a, **k):
        raise AssertionError("sources_v3 reached outside FEATURE_SET=3")

    for name in (
        "imagined_or_quoted", "type_of_person", "people_or_doctrine", "doctrine_word",
        "pronoun_unidentified", "internal_reference", "broken_sentence", "nearest_subject",
    ):  # fmt: skip
        monkeypatch.setattr(sources_v3, name, boom)
    text = (
        'If Cinderella says, "Why must I go?" her godmother might answer. '
        "According to Christianity, scholars argue that it is so. See also below."
    ) + FOLLOW
    with ff.measuring(measurement):
        doc = TextDoc(text)
        tier3.appeal_to_authority_density(doc)
        tier3.source_integration_style(doc)
