"""FEATURE_SET=3 linking-word habits and paragraph openings.

``features/lexicon_v2.py`` (``_link_v3``) counts a linking word only where it
links two clauses or sentences (Halliday & Hasan 1976); ``features/tier2.py``
leaves blocks that are not prose paragraphs out of ``paragraph_topic_position``.
Each case below is a place the answer key (validation/habit_accuracy) labelled
wrong under the old rules, or a real use that must still count. The old
measurements (FEATURE_SET unset, 1 or 2) must not move.
"""

from __future__ import annotations

import pytest

from original.features import feature_flags as ff
from original.features import lexicon_v2 as lx
from original.features import tier2
from original.features.tier1 import TextDoc

HAS_SPACY = TextDoc("You may go.").spacy_doc is not None
needs_spacy = pytest.mark.skipif(not HAS_SPACY, reason="en_core_web_sm not installed")


def _markers(text: str, category: str | None = None) -> list[str]:
    return [text[a:b] for a, b in lx.first_marker_spans(text, category)]


def _transitions(text: str) -> list[str]:
    doc = TextDoc(text)
    return [doc.clean[a:b] for a, b in lx.transition_spans(doc)]


@pytest.fixture
def fs3():
    with ff.measuring("fs3"):
        yield


@pytest.fixture
def no_spacy(monkeypatch):
    """The fallback rules, as on a machine without en_core_web_sm."""
    monkeypatch.setattr(TextDoc, "spacy_doc", property(lambda self: None))
    monkeypatch.setattr(lx, "_parse", lambda text: None)


# ── Marker habits: (sentence, category, places counted) ──────────────────────

MARKERS = [
    # additive
    ("He lived for something else besides himself.", "additive", []),
    ("Besides, it is well known that he lied.", "additive", ["Besides"]),
    ("We may as well assert that it is true.", "additive", []),
    ("He understood it about as well as he did himself.", "additive", []),
    ("The confessor acts as physician as well as judge.", "additive", ["as well as"]),
    ("The colonel also kept a splendid riding equipage.", "additive", ["also"]),
    # adversative
    ("They have not buried Daniel yet: his influence is great.", "adversative", []),
    ("We do not yet see how.", "adversative", []),
    ("He has no negative; yet his name is used.", "adversative", ["yet"]),
    ("The old man died while on a visit to his daughter.", "adversative", []),
    ("He stayed for a while and left.", "adversative", []),
    ("No power, however well disposed, can mediate.", "adversative", []),
    ("She sang as though her soul were sighing.", "adversative", []),
    ("The Speech, instead of terrifying, prepared a way.", "adversative", []),
    ("Apostolicity survives despite the break in succession.", "adversative", []),
    ("Despite this, the plan went ahead.", "adversative", ["Despite"]),
    ("However, I cannot imagine anyone quarrelling with you.", "adversative", ["However"]),
    # causal
    ("He said so.", "causal", []),
    ("This truth is so simple that we miss it.", "causal", []),
    ("Contemplation has mattered since the patristic period.", "causal", []),
    ("So I overcorrected.", "causal", ["So"]),
    ("Do you want your life multiplied so that all men are like you?", "causal", ["so"]),
    ("We pray because God commands it.", "causal", ["because"]),
    # temporal
    ("The Second Vatican Council met in 1964.", "temporal", []),
    ("He was halfway down the first block.", "temporal", []),
    ("We are ready to begin.", "temporal", []),
    ("Then, too, there was the degradation of the spectacle.", "temporal", []),
    ("Second, the positive element of concupiscence is added.", "temporal", ["Second"]),
    ("Then he rose.", "temporal", ["Then"]),
    ("And then he sat down.", "temporal", ["then"]),
    ("It suggests at first a radiance of some kind.", "temporal", ["at first"]),
]


@pytest.mark.usefixtures("fs3")
@needs_spacy
@pytest.mark.parametrize("text,category,expected", MARKERS)
def test_marker_places(text, category, expected):
    assert _markers(text, category) == expected


SPACY_MARKERS = [
    ("These rules are not regulations but descriptions of a posture.", "adversative", []),
    ("No trial can be traced to any hand but His.", "adversative", []),
    ("As you have but 2500 men, you must wait.", "adversative", []),
    ("The two overlap but are not identical.", "adversative", ["but"]),
    ("Life is short, but we are different men.", "adversative", ["but"]),
    ("I know that while He has put us in power, He never fails us.", "adversative", ["while"]),
    ("It was while he was conducting this operation that he looked up.", "adversative", []),
    ("As the hand moves the pen, so God moves the will.", "causal", []),
    ("And so all manner of sport was made of Noah.", "causal", ["so"]),
    ("Since it is free, we accept it.", "causal", ["Since"]),
    ("Seeing God's will thus in everything, he abides in it.", "causal", []),
    ("The doctrine thus demands careful exegesis.", "causal", ["thus"]),
    ("The union then forming between England and Scotland.", "temporal", []),
]


@pytest.mark.usefixtures("fs3")
@needs_spacy
@pytest.mark.parametrize("text,category,expected", SPACY_MARKERS)
def test_marker_places_with_parse(text, category, expected):
    assert _markers(text, category) == expected


@pytest.mark.usefixtures("fs3")
@needs_spacy
def test_inferential_then_is_causal_not_temporal():
    text = "Grace, then, is the divine gift."
    assert _markers(text, "temporal") == []
    assert _markers(text, "causal") == ["then"]
    assert ("then", "causal") in lx.discourse_markers(text)


@pytest.mark.usefixtures("fs3")
@needs_spacy
def test_first_use_of_each_skips_a_use_that_does_not_link():
    text = "I knew so little of it. So I went home."
    assert lx.first_marker_spans(text, "causal") == [(24, 26)]


@pytest.mark.usefixtures("fs3", "no_spacy")
@pytest.mark.parametrize(
    "text,category,expected",
    [
        ("No trial can be traced to any hand but His.", "adversative", []),
        ("These rules are not regulations but descriptions.", "adversative", []),
        ("Life is short; but we are different men.", "adversative", ["but"]),
        ("Contemplation has mattered since the patristic period.", "causal", []),
        ("Since we are free, we accept it.", "causal", ["Since"]),
        ("The old man died while on a visit.", "adversative", []),
        ("The Second Vatican Council met.", "temporal", []),
        ("First we must pray.", "temporal", ["First"]),
    ],
)
def test_fallback_without_spacy_is_conservative(text, category, expected):
    assert _markers(text, category) == expected


# ── Transition density ───────────────────────────────────────────────────────

TRANSITIONS = [
    ("It would be clearly desirable.", []),
    ("The war has significantly shaped policy.", []),
    ("Clearly, it failed.", ["Clearly"]),
    ("That is the only story.", []),
    ("Sin, that is, the absence of fear of God, remains.", ["that is"]),
    ("That is why he insisted on it.", ["That is why"]),
    ("They went on very smoothly indeed.", []),
    ("Indeed, he was right.", ["Indeed"]),
    ("We have no room for second class passengers.", []),
    ("Whence, then, these pressures?", ["then"]),
    ("For example, a school in Texas closed.", ["For example"]),
]


@pytest.mark.usefixtures("fs3")
@needs_spacy
@pytest.mark.parametrize("text,expected", TRANSITIONS)
def test_transition_places(text, expected):
    assert _transitions(text) == expected


@pytest.mark.usefixtures("fs3")
@needs_spacy
def test_transition_density_counts_its_spans():
    text = "Clearly, it failed. It would be clearly desirable. But we went on."
    doc = TextDoc(text)
    assert tier2.transition_density(doc) == pytest.approx(2 / doc.word_count * 100)


# ── Paragraph openings ───────────────────────────────────────────────────────

LETTER = (
    "To the People of the State of New York:\n\n"
    "The union is the best defence of the states. It keeps the peace. "
    "Its army is small.\n\n"
    "“There is always a way,” thought Archie. He went to bed.\n\n"
    "[2] Idem, page 181. Vide Protest.\n\n"
    "Most holy God! Hear us.\n\n"
    "BE YE HOLY, FOR I AM HOLY.\n\n"
    "PUBLIUS."
)


@pytest.mark.usefixtures("fs3")
def test_non_paragraphs_are_left_out_of_both_counts():
    doc = TextDoc(LETTER)
    flags = tier2.paragraph_topic_flags(doc)
    assert len(flags) == len(doc.paragraphs)
    kept = [para[0] for para, f in zip(doc.paragraphs, flags, strict=True) if f is not None]
    assert kept == ["The union is the best defence of the states."]
    n = sum(1 for f in flags if f)
    assert tier2.paragraph_topic_position(doc) == tier2.paragraph_topic_share(n, doc)
    assert tier2.paragraph_topic_share(n, doc) == n / 1


@pytest.mark.usefixtures("fs3")
def test_one_sentence_prose_paragraph_still_counts():
    text = (
        "My last paper assigned several reasons why the safety of the people "
        "would be best secured by union.\n\nII."
    )
    doc = TextDoc(text)
    assert tier2.paragraph_topic_flags(doc) == [True, None]
    assert tier2.paragraph_topic_position(doc) == 1.0


@pytest.mark.usefixtures("fs3")
def test_no_paragraph_left_is_half():
    doc = TextDoc("PUBLIUS.")
    assert tier2.paragraph_topic_position(doc) == 0.5


# ── Old measurements unchanged ───────────────────────────────────────────────


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_old_measurements_unchanged(measurement):
    text = (
        "He lived for something else besides himself. "
        "The confessor acts as physician as well as judge."
    )
    with ff.measuring(measurement):
        doc = TextDoc(text)
        found = [m for m, _ in tier2._find_discourse_markers(doc.clean)]
        assert "besides" in found and "as well" in found
        assert "as well as" not in found
        assert tier2.paragraph_topic_share(1, doc) == 1 / len(doc.paragraphs)


def test_v1_paragraph_rule_unchanged():
    with ff.measuring("v1"):
        doc = TextDoc(LETTER)
        expected = sum(1 for p in doc.paragraphs if tier2._paragraph_fronted(p)) / len(
            doc.paragraphs
        )
        assert tier2.paragraph_topic_position(doc) == expected


def test_fs2_linking_rules_unchanged():
    with ff.measuring("fs2"):
        assert _markers("They have not buried Daniel yet.", "adversative") == ["yet"]
        assert _transitions("It would be clearly desirable.") == ["clearly"]
