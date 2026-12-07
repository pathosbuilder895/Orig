"""FEATURE_SET=3 rules for five grammar habits in features/prosodic.py.

comma_splice_rate, polysyndeton_ratio, nominalization_density, latinate_ratio
and pronoun_ambiguity_rate. Each case is a place the 2026-12-07 answer key
(validation/habit_accuracy/) marked wrong under v1, or a real instance the new
rule must still count. Under FEATURE_SET unset / 1 / 2 every value is the old
one; the ``*_spans`` functions are what the extractor counts from under fs3,
so the staff evidence page can quote exactly those places.
"""

from __future__ import annotations

import pytest

from original.features import feature_flags as ff
from original.features import prosodic
from original.features.tier1 import TextDoc

HAS_SPACY = TextDoc("You may go.").spacy_doc is not None
needs_spacy = pytest.mark.skipif(not HAS_SPACY, reason="en_core_web_sm not installed")


def _found(fn, text: str) -> list[str]:
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        return [doc.clean[a:b] for a, b in fn(doc)]


@pytest.fixture
def no_spacy(monkeypatch):
    monkeypatch.setattr(TextDoc, "spacy_doc", property(lambda self: None))


# ── Comma splices ────────────────────────────────────────────────────────────

SPLICES = [
    "It was cold outside, I wore my coat.",
    "My dog is very friendly, he likes to play fetch.",
    "The horse is true to his nature, the cow is true to hers.",
    "They were not told to do it, it came to them to do it.",
    "The Lord Jesus Himself is to appear, the power of sin and the world is to be destroyed.",
]

NOT_SPLICES = [
    # An opening subordinate clause.
    "Although it was raining, we went to the park.",
    "If you have been in ministry for any length of time, you have probably sat with "
    "someone who is grieving, and you have had to find something true to say.",
    "As the former periods will probably bear a small proportion to the latter, the State "
    "governments will here enjoy another advantage over the federal government.",
    # An aside set off by commas.
    "The theology of prayer within the Lutheran tradition has been, it must be "
    "acknowledged, less systematically developed than other loci of Lutheran dogmatics.",
    "You have bowed yourself, it may be, in dust and ashes.",
    # Reported speech, a relative clause, an inversion.
    "He told me, if I would be happy, I must lay out no plans for the future.",
    "I am free to say, I greatly prefer it to that which I occupied in Maryland.",
    "Of stone must that heart be made, that could look upon Henrietta and Mary, without "
    "being moved.",
    "Should you succeed in reconciling the Nabob to this measure, we think it but just.",
    # Clauses joined by a conjunction or a semicolon.
    "We are very wise men, and if there was a storm coming, we should read it in the sky.",
    "This he had some thoughts of publishing early in the last spring; but the matter was dropped.",
    # Dialogue.
    "“Well, I guess he’s got a girl,” she said.",
]


@needs_spacy
@pytest.mark.parametrize("text", SPLICES)
def test_comma_splice_is_counted(text):
    assert _found(prosodic.comma_splice_spans, text) == [text]


@needs_spacy
@pytest.mark.parametrize("text", NOT_SPLICES)
def test_not_a_comma_splice(text):
    assert _found(prosodic.comma_splice_spans, text) == []


@needs_spacy
def test_comma_splice_value_is_counted_from_the_spans():
    text = " ".join(SPLICES[:2] + NOT_SPLICES[:3])
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        n = len(prosodic.comma_splice_spans(doc))
        assert n == 2
        assert prosodic._comma_splice_rate(doc) == min(n / doc.sentence_count * 100 / 30, 1.0)


def test_comma_splice_without_spacy_counts_nothing(no_spacy):
    assert _found(prosodic.comma_splice_spans, SPLICES[0]) == []


# ── Polysyndeton ─────────────────────────────────────────────────────────────

POLY = [
    (
        "All their fear and confusion and gratitude and longing.",
        "fear and confusion and gratitude and longing",
    ),
    ("In Him we live and move and have our being.", "in Him we live and move and have our being"),
    ("They served chops and steaks and pork and beans.", "chops and steaks and pork and beans"),
    (
        "We have neither troops, nor treasury, nor government.",
        "neither troops, nor treasury, nor government",
    ),
]

NOT_POLY = [
    "I like apples, oranges, and bananas.",  # an ordinary list
    "It ran for nine hundred and ninety years.",  # one number
    "Some are for gradual, but not for immediate, and those who are for immediate, but "
    "not for gradual.",  # "but" spans unrelated parts
    "I really wanted to play with my brother and sisters, but they were strangers to me, "
    "and I was full of fear.",
    "A legislator ought to love and respect his kind, and to fear himself.",  # a pair in a pair
]


@needs_spacy
@pytest.mark.parametrize("text,series", POLY)
def test_polysyndeton_is_counted(text, series):
    found = _found(prosodic.polysyndeton_spans, text)
    assert len(found) == 1 and series.lower() in found[0].lower(), found


@needs_spacy
@pytest.mark.parametrize("text", NOT_POLY)
def test_not_polysyndeton(text):
    assert _found(prosodic.polysyndeton_spans, text) == []


@needs_spacy
def test_bare_comma_list_is_the_other_side_of_the_ratio():
    text = "Sickness, pain, sorrow come not there. We ate fear and joy and peace."
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        assert prosodic._polysyndeton_counts(doc) == (1, 1)
        assert prosodic._polysyndeton_ratio(doc) == 0.5


def test_polysyndeton_without_spacy_counts_nothing(no_spacy):
    with ff.measuring("fs3"):
        doc = TextDoc(POLY[0][0])
        assert prosodic._polysyndeton_counts(doc) == (0, 0)


# ── Nominalizations ──────────────────────────────────────────────────────────

needs_word_lists = pytest.mark.skipif(
    prosodic._base_words() is None, reason="spaCy word lists not available"
)


@needs_word_lists
@pytest.mark.parametrize(
    "word",
    [
        "decision",
        "kindness",
        "obedience",
        "humility",
        "revolution",
        "submission",
        "preferences",
        "attention",
        "foundation",
        "consciousness",
        "eternity",
        "silence",
    ],
)
def test_nominalization_is_counted(word):
    assert _found(prosodic.nominalization_spans, f"We spoke of the {word} of men.") == [word]


@needs_word_lists
@pytest.mark.parametrize(
    "word",
    [
        "nation",
        "question",
        "business",
        "tradition",
        "condition",
        "element",
        "city",
        "superstition",
        "instrument",
        "countenance",
        "sacrament",
        "dimensions",
    ],
)
def test_no_verb_or_adjective_inside(word):
    assert _found(prosodic.nominalization_spans, f"We spoke of the {word} of men.") == []


@needs_word_lists
def test_heading_and_verb_use_are_not_counted():
    text = "SITUATION AND DIVISION\n\nThey question the plan. Its division was a decision."
    assert _found(prosodic.nominalization_spans, text) == ["division", "decision"]


@needs_word_lists
def test_nominalization_value_is_counted_from_the_spans():
    text = "The nation made a decision out of kindness and obedience."
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        n = len(prosodic.nominalization_spans(doc))
        assert n == 3
        assert prosodic._nominalization_density(doc) == min(n / doc.word_count * 100 / 15, 1.0)


def test_nominalization_without_word_lists_counts_nothing(monkeypatch):
    monkeypatch.setattr(prosodic, "_base_words", lambda: None)
    assert _found(prosodic.nominalization_spans, "A decision of kindness.") == []


# ── Latinate words ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "word",
    [
        "government",
        "direction",
        "courteous",
        "dignity",
        "related",
        "codified",
        "celebrated",
        "realities",
        "personalist",
        "homiletical",
        "victory",
        "nation",
        "deliberate",
    ],
)
def test_latinate_word_is_counted(word):
    assert prosodic._is_latinate_v3(word.lower())


@pytest.mark.parametrize(
    "word",
    [
        "give",
        "lives",
        "christ",
        "resist",
        "insists",
        "coexist",
        "stated",
        "city",
        "state",
        "list",
        "story",
        "receive",
        "five",
        "mary",
    ],
)
def test_not_a_latinate_suffix(word):
    assert not prosodic._is_latinate_v3(word)


def test_latinate_value_is_counted_from_the_spans():
    text = "Christ will give the government a direction; they resist and live."
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        assert [doc.clean[a:b] for a, b in prosodic.latinate_spans(doc)] == [
            "government",
            "direction",
        ]
        content = [w for w in doc.lower_words if w not in prosodic_function_words() and len(w) >= 3]
        assert prosodic._latinate_ratio(doc) == 2 / len(content)


def prosodic_function_words():
    from original.constants import FUNCTION_WORDS

    return FUNCTION_WORDS


# ── Unclear pronouns: not measured under fs3 ─────────────────────────────────


def test_pronoun_ambiguity_is_not_measured_under_fs3():
    text = (
        "The minister met the king and the bishop. The bishop spoke to the king. "
        "Then he left the hall."
    )
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        assert prosodic._pronoun_ambiguity_flags(doc) == []
        assert prosodic._pronoun_ambiguity_counts(doc) == (0, 0)
        assert prosodic._pronoun_ambiguity_rate(doc) == 0.5
        assert prosodic.pronoun_ambiguity_spans(doc) == []


# ── v1 and fs2 unchanged ─────────────────────────────────────────────────────

V1_TEXT = (
    "Although it was raining, we went to the park. It was cold outside, I wore my coat. "
    "The nation asked a question about business and kindness. Christ will give lives. "
    "Some are for gradual, but not for immediate, and those who are for immediate, "
    "but not for gradual. I like apples, oranges, and bananas. "
    "The minister met the king and the bishop. The bishop spoke to the King. "
    "Then he left the Hall of Mirrors."
)


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_old_rules_unchanged_outside_fs3(measurement):
    with ff.measuring(measurement):
        doc = TextDoc(V1_TEXT)
        splices = sum(1 for s in doc.sentences if prosodic._is_comma_splice(s))
        assert splices >= 1  # the old rule's false hit on "Although ..." is kept
        assert prosodic._comma_splice_rate(doc) == min(
            splices / doc.sentence_count * 100 / 30.0, 1.0
        )
        poly = len(prosodic._POLY_RE.findall(doc.clean))
        asyn = len(prosodic._ASYN_RE.findall(doc.clean))
        assert prosodic._polysyndeton_counts(doc) == (poly, asyn)
        noms = len(prosodic._NOMINALIZATION_RE.findall(doc.clean))
        assert noms >= 4  # nation, question, business, kindness: the old suffix match
        assert prosodic._nominalization_density(doc) == min(noms / doc.word_count * 100 / 15, 1.0)
        content = [w for w in doc.lower_words if w not in prosodic_function_words() and len(w) >= 3]
        lat = sum(1 for w in content if prosodic._LATINATE_SUFFIXES.search(w))
        assert prosodic._latinate_ratio(doc) == lat / len(content)
        flags = prosodic._pronoun_ambiguity_flags(doc)
        assert flags  # the old sentence-window rule still runs
