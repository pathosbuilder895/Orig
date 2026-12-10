"""FEATURE_SET=3 linking words, round 4 (fresh-writer answer key).

Round 4 follows the kinds of place the two labellers still rejected on ten
fresh writers (validation/habit_accuracy, items_fs3_fresh): a linking word
counts only where it links two clauses or sentences in its own class
(Halliday & Hasan 1976, ch. 5; Quirk et al. 1985 on conjuncts versus other
adverbials). Every sentence below is worked by hand: what counts, what does
not. The old measurements (FEATURE_SET unset, 1 or 2) must not move.
"""

from __future__ import annotations

import pytest

from original import evidence as ev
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
    # additive: "as well" after "be" (advisable) or in "such as well <verb>"
    ("All the same, it will be as well if Jones does not worship the sun.", "additive", []),
    (
        "Excellent is thine exhortation, and such as well beseemeth thy high authority.",
        "additive",
        [],
    ),
    ("He came home late, and he was tired as well.", "additive", ["as well"]),
    # additive: "moreover" closing one noun phrase of a list
    (
        "Yea, whatever we do not see, as the firmament of heaven, all angels moreover, "
        "and all the spiritual inhabitants thereof.",
        "additive",
        [],
    ),
    ("The higher the structure, moreover, the slower the progress.", "additive", ["moreover"]),
    # additive: "likewise" closing its clause is manner ("in the same way")
    ("Seeing He hath made me likewise.", "additive", []),
    (
        "If the first king was by election, that likewise establishes a precedent.",
        "additive",
        ["likewise"],
    ),
    # additive: "not only ... but also" adding a phrase, not a clause
    (
        "Heaven is the house not only where God hath his throne, but also where he doth "
        "keep his table.",
        "additive",
        [],
    ),
    ("He not only wrote the law, but also enforced it.", "additive", []),
    # adversative: "as ..., even so ..." is a comparison
    ("O Lord, as Thou hast said and promised, even so let it be unto me.", "adversative", []),
    ("The plan was sound. Even so, the council refused it.", "adversative", ["Even so"]),
    # adversative: "while" with "be" and a place, or "yet": time
    (
        "That was enough which long ago, while we were yet at Carthage, Nebridius used to "
        "propound.",
        "adversative",
        [],
    ),
    (
        "He may come with His gifts, while His sanctifying power is but little manifest.",
        "adversative",
        ["while"],
    ),
    # adversative: "else but" means "except"
    ("It is as if nothing else but God's mere will had any hand in it.", "adversative", []),
    # adversative: "though" before a verbless noun phrase inside one clause
    (
        "What is it but a tradition, though a recent one, endeavoring to transmit itself?",
        "adversative",
        [],
    ),
    (
        "I want to tell you about a man named Marcus, though that is not his real name.",
        "adversative",
        ["though"],
    ),
    # temporal: "first" ranking noun phrases inside one clause
    ("Amusements must go first, then conventional society, then business.", "temporal", []),
    ("He does not make him righteous first and then declare it.", "temporal", ["first", "then"]),
    # temporal: "first of all" closing its clause is priority, not sequence
    (
        "Therefore refer everything to Me first of all, for it is I who gave thee all.",
        "temporal",
        [],
    ),
    (
        "Keep always thine eye upon thyself first of all, and give advice to thyself.",
        "temporal",
        [],
    ),
    ("First of all, I will state the relation of master and slave.", "temporal", ["First of all"]),
    ("He learns first of all to see God in everything.", "temporal", ["first of all"]),
    # temporal: "Then" after a condition or a requirement, or inverted: "in that case"
    (
        "If this be the fact, I will confess it. Then is He but coincident with the laws.",
        "temporal",
        [],
    ),
    (
        "All public facts are to be individualized. Then at once History becomes fluid.",
        "temporal",
        [],
    ),
    (
        "He begins by predicting its rise. Then he explains most lucidly its objects.",
        "temporal",
        ["Then"],
    ),
    # a future after "than if" (a comparison): "at that time", still a step in time
    (
        "It was better than if it had been nourished in delights. Then the humble garment "
        "shall put on beauty.",
        "temporal",
        ["Then"],
    ),
    # temporal: "And then" + I / we / you in the present: "besides"
    ("It is not worth the trouble. And then I may be reminded that they agree.", "temporal", []),
    ("I told him so. And then I tried to explain what I meant.", "temporal", ["then"]),
]


@pytest.mark.usefixtures("fs3")
@needs_spacy
@pytest.mark.parametrize("text,category,expected", MARKERS)
def test_round4_marker_places(text, category, expected):
    assert _markers(text, category) == expected


@pytest.mark.usefixtures("fs3")
@needs_spacy
@pytest.mark.parametrize(
    "text",
    [
        "If this be the fact, I will confess it. Then is He but coincident with the laws.",
        "All public facts are to be individualized. Then at once History becomes fluid.",
        "For if the first be the day; then do we find a day in it.",
    ],
)
def test_round4_then_in_that_case_is_causal(text):
    assert _markers(text, "causal") == ["Then" if "; then" not in text else "then"]
    assert _markers(text, "temporal") == []


@pytest.mark.usefixtures("fs3")
@needs_spacy
@pytest.mark.parametrize(
    "text,expected",
    [
        ("It is as if nothing else but God's mere will had any hand in it.", []),
        ("Refer everything to Me first of all, for I gave thee all.", []),
        # "besides" and "in that case" are still transitions, in no time class
        ("It is not worth the trouble. And then I may be reminded that they agree.", ["then"]),
        ("If this be so, I confess it. Then is He but a name.", ["Then"]),
    ],
)
def test_round4_transition_places(text, expected):
    assert _transitions(text) == expected


@pytest.mark.usefixtures("fs3", "no_spacy")
@pytest.mark.parametrize(
    "text,category,expected",
    [
        ("All the same, it will be as well if Jones does not worship the sun.", "additive", []),
        ("It is as if nothing else but God's mere will had any hand in it.", "adversative", []),
        ("O Lord, as Thou hast said, even so let it be unto me.", "adversative", []),
        ("Refer everything to Me first of all, for I gave thee all.", "temporal", []),
        ("First of all, I will state the relation.", "temporal", ["First of all"]),
        ("It is not worth the trouble. And then I may be reminded of it.", "temporal", []),
        ("I told him so. And then I tried to explain.", "temporal", ["then"]),
        ("If this be so, I confess it. Then is He but a name.", "causal", ["Then"]),
    ],
)
def test_round4_fallback_without_spacy(text, category, expected):
    assert _markers(text, category) == expected


@pytest.mark.usefixtures("fs3")
@needs_spacy
def test_round4_quoted_places_match_the_counts():
    """The evidence page quotes from the same span functions the counts use."""
    text = (
        "All the same, it will be as well if Jones does not worship the sun. Besides, it "
        "rains. As Thou hast said, even so let it be unto me. Nothing else but God's will "
        "had a hand in it, though it was late. Refer everything to Me first of all, for I "
        "gave thee all. Afterwards, he slept."
    )
    for code, category in (
        ("additive_ratio", "additive"),
        ("adversative_ratio", "adversative"),
        ("temporal_ratio", "temporal"),
    ):
        reading = ev.read_paper(text, code)
        assert reading is not None and reading.places is not None
        quoted = sorted(text[p.start : p.end] for p in reading.places)
        assert quoted == sorted(_markers(text, category))
    assert _markers(text, "additive") == ["Besides"]
    assert _markers(text, "adversative") == ["though"]
    assert _markers(text, "temporal") == ["Afterwards"]


# ── Old measurements unchanged ───────────────────────────────────────────────

OLD_TEXT = (
    "All the same, it will be as well if Jones does not worship the sun. "
    "As Thou hast said, even so let it be unto me. "
    "Nothing else but God's will had a hand in it. "
    "Refer everything to Me first of all, for I gave thee all. "
    "If this be so, I confess it. Then is He but a name. "
    "And then I may be reminded that the professors agree."
)


@pytest.mark.parametrize(
    "measurement,expected",
    [
        (
            "v1",
            {
                "additive_ratio": 1 / 6,
                "adversative_ratio": 1 / 6,
                "temporal_ratio": 0.5,
                "causal_ratio": 1 / 6,
                "transition_density": 12.857142857142856,
            },
        ),
        (
            "fs2",
            {
                "additive_ratio": 0.25,
                "adversative_ratio": 0.25,
                "temporal_ratio": 0.5,
                "causal_ratio": 0.0,
                "transition_density": 7.142857142857142,
            },
        ),
    ],
)
def test_round4_old_values_pinned(measurement, expected):
    """The values the code before round 4 gives for ``OLD_TEXT`` (computed from
    the committed tree), so a round-4 rule leaking into v1 or fs2 shows."""
    with ff.measuring(measurement):
        values = tier2.extract_tier2(TextDoc(OLD_TEXT))
    for key, value in expected.items():
        assert values[key] == pytest.approx(value, abs=1e-12), key


@pytest.mark.usefixtures("fs3")
@needs_spacy
def test_round4_fs3_drops_every_rejected_place():
    """Under FEATURE_SET=3 none of the places ``OLD_TEXT`` was built from
    counts in a time, contrast or adding-on class; "Then is He" is causal."""
    values = tier2.extract_tier2(TextDoc(OLD_TEXT))
    assert values["additive_ratio"] == 0.0
    assert values["adversative_ratio"] == 0.0
    assert values["temporal_ratio"] == 0.0
    assert values["causal_ratio"] == 1.0
