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
    ("The confessor acts as physician as well as judge.", "additive", []),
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
    ("It suggests at first a radiance of some kind.", "temporal", []),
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
    # rules 5: says how sure the writer is, links nothing (Hyland 2005 booster)
    ("Clearly, it failed.", []),
    ("However, it failed.", ["However"]),
    ("That is the only story.", []),
    # "that is" set off by commas means "in other words" (decision of 2026-12-10)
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
    text = "However, it failed. It would be clearly desirable. But we went on."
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
def test_one_sentence_paragraph_left_out_round3():
    # Round 3: a one-sentence paragraph has no rest for a topic sentence to
    # govern, so it is left out however long it is (the multi-sentence case is
    # in test_round2_prose_paragraphs_still_counted).
    text = (
        "My last paper assigned several reasons why the safety of the people "
        "would be best secured by union.\n\nII."
    )
    doc = TextDoc(text)
    assert tier2.paragraph_topic_flags(doc) == [None, None]
    assert tier2.paragraph_topic_position(doc) == 0.5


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


# ── Round 2: places the fs3 answer key labelled wrong, and real uses kept ─────

ROUND2_MARKERS = [
    # additive: "as well as" joins words or phrases; "also" focusing one item
    ("Each blow brought screams as well as blood.", "additive", []),
    (
        "Youth is the seed time of good habits, as well in nations as in individuals.",
        "additive",
        [],
    ),
    ("As well try to feed upon a cookery book.", "additive", []),
    ("He would study the rules, and also the relations which bind men.", "additive", []),
    ("If you cannot feel it, watch for it also indirectly.", "additive", []),
    ('He had said, "I will do this thing also that thou hast spoken."', "additive", []),
    ("He knew the difference; the difference also it made to the animal.", "additive", []),
    ("Another word (also used in 2 Cor. vii.) is meant.", "additive", []),
    ("Sit with Me, even as I also overcame.", "additive", []),
    ("The organs also of the state, however shattered, existed.", "additive", []),
    ("He came home late, and he was tired as well.", "additive", ["as well"]),
    ("He also had the sense that the record matters.", "additive", ["also"]),
    ("The relationship is also systematically important.", "additive", ["also"]),
    # temporal: time adverbs inside one clause or before a participle
    (
        "Daniel did not have much influence in Babylon at first, but God gave him more.",
        "temporal",
        [],
    ),
    ("What at first was submitted to was afterwards claimed as a right.", "temporal", []),
    ("It was refined by Aquinas and subsequently refined through the Reformation.", "temporal", []),
    ("I mean continuing him in office for a time, and then excluding him from it.", "temporal", []),
    ("He heard nothing more of it until two or three weeks afterwards.", "temporal", []),
    ("After years of effort I finally succeeded in learning how to write.", "temporal", []),
    ("If now and then intervals of felicity open, we rejoice.", "temporal", []),
    ("He pulled out feathers, and then the sportsman turned around.", "temporal", ["then"]),
    ("He does not make him righteous first and then declare it.", "temporal", ["first", "then"]),
    ("They talked for months; and finally they presented a plan.", "temporal", ["finally"]),
    # causal: "if ..., then" is a condition; "so that" meaning "provided that"
    ("If the will is bound, then regeneration must precede faith.", "causal", []),
    (
        "It matters not how long it takes, so that the lands when sold be applied to it.",
        "causal",
        [],
    ),
    ("They held to that right; but, then, to all rules there are exceptions.", "causal", []),
    ("It is twenty years since he started the story.", "causal", []),
    ("He hid upon very iniquitous because very illogical principles.", "causal", []),
    ("I recognize the difference, so wide, that one rejects the other.", "causal", []),
    ("God changes the heart so that what was despised becomes desired.", "causal", ["so"]),
    # adversative
    ("I do not know but the basest man may believe it.", "adversative", []),
    ("It seldom happens in treaties but that secrecy is needed.", "adversative", []),
    ("The ice held it while it was fastened in the chains of winter.", "adversative", []),
    ("I know that while He has put us in power, He never fails us.", "adversative", ["while"]),
    ("Venial sin weakens but does not destroy the life of grace.", "adversative", ["but"]),
]


@pytest.mark.usefixtures("fs3")
@needs_spacy
@pytest.mark.parametrize("text,category,expected", ROUND2_MARKERS)
def test_round2_marker_places(text, category, expected):
    assert _markers(text, category) == expected


ROUND2_TRANSITIONS = [
    ("Justification and sanctification are distinguished but never separated.", []),
    ("This approach does not abandon the categories but situates them anew.", []),
    ("These had been brought home, and shown to neighbors, and then laid aside.", []),
    ("Those temptations, not reaching the States, and consequently having little influence.", []),
    ("This is not a claim about the act in general but about the act that merits.", []),
    ("The confessor acts as physician as well as judge.", []),
    ("The Carmelite tradition in particular has developed a phenomenology.", []),
    ("Life is short, but we are different men.", ["but"]),
    ("That is, the Lord himself will come.", ["That is"]),
]


@pytest.mark.usefixtures("fs3")
@needs_spacy
@pytest.mark.parametrize("text,expected", ROUND2_TRANSITIONS)
def test_round2_transition_places(text, expected):
    assert _transitions(text) == expected


@pytest.mark.usefixtures("fs3", "no_spacy")
@pytest.mark.parametrize(
    "text,category,expected",
    [
        ("He was there at first, and left.", "temporal", []),
        ("It was afterwards claimed as a right.", "temporal", []),
        ("Finally, we went home.", "temporal", ["Finally"]),
        ("Each blow brought screams as well as blood.", "additive", []),
    ],
)
def test_round2_fallback_without_spacy(text, category, expected):
    assert _markers(text, category) == expected


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_round2_old_measurements_unchanged(measurement):
    """The round-2 rules live in ``_link_v3`` only: v1 and fs2 still count the
    places the answer key now rejects."""
    with ff.measuring(measurement):
        assert _markers("If the will is bound, then regeneration must follow.", "temporal") == [
            "then"
        ]
        assert _markers("He came home afterwards.", "temporal") == []  # not on the old list
        assert _markers("Each blow brought screams as well as blood.", "additive") == ["as well"]


# ── Round 2: paragraph openings ─────────────────────────────────────────────


@pytest.mark.usefixtures("fs3")
@pytest.mark.parametrize(
    "block",
    [
        "He said he wouldn't like to do that.",
        "Humility in the Teaching of Jesus.",
        "To the growing interest and capital of the 1777 loan, five lacs.",
        "This website includes information about Project Gutenberg, including how to make "
        "donations to the Project Gutenberg Literary Archive Foundation and how to help.",
        "And hear my prayer, O my Father! Keep me in Thy love. Make me holy.",
    ],
)
def test_round2_non_paragraphs_left_out(block):
    doc = TextDoc(block)
    assert tier2.paragraph_topic_flags(doc) == [None]
    assert tier2.paragraph_topic_position(doc) == 0.5


@pytest.mark.usefixtures("fs3")
@needs_spacy
@pytest.mark.parametrize(
    "block",
    [
        "Archie found Lord Seacliff seated on his bed. An aroma of drinks pervaded the room.",
        "To his surprise, however, Bill did not embark upon his monologue. He hardly spoke.",
        "A young man enlisted, and was sent to his regiment. He wrote home every week.",
        "Archie’s voice had trailed off. He looked at the floor. The room was quiet.",
    ],
)
def test_round2_narrative_paragraphs_left_out(block):
    assert tier2.paragraph_topic_flags(TextDoc(block)) == [None]


@pytest.mark.usefixtures("fs3")
@needs_spacy
@pytest.mark.parametrize(
    "block",
    [
        "Divine grace is sovereign. It does not wait on the will. It goes before it.",
        "The year at Mr. Freeland’s passed off very smoothly. Not a blow was given me.",
        "My last paper assigned several reasons why the safety of the people would be best "
        "secured by union. Those reasons show that such causes would be more rarely given.",
    ],
)
def test_round2_prose_paragraphs_still_counted(block):
    assert tier2.paragraph_topic_flags(TextDoc(block))[0] is not None


# ── Round 2: OPPORTUNITY_MASK registry ──────────────────────────────────────


def test_paragraph_topic_position_registered_only_under_fs3():
    from original.features import opportunity as op

    for measurement in ("v1", "fs2"):
        with ff.measuring(measurement):
            assert "paragraph_topic_position" not in op.OPPORTUNITY_FEATURES
            assert len(op.OPPORTUNITY_FEATURES) == 14
            assert "paragraph_topic_position" not in op.opportunity_counts("PUBLIUS.")
    with ff.measuring("fs3"):
        assert "paragraph_topic_position" in op.OPPORTUNITY_FEATURES
        assert op.OPPORTUNITY_FEATURES["paragraph_topic_position"].placeholder == 0.5


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_old_measurements_mask_byte_identical(measurement):
    """Under v1 and fs2 the mask is computed over exactly the old registry."""
    import numpy as np

    from original.features import opportunity as op

    text = "PUBLIUS.\n\nII."
    with ff.measuring(measurement):
        counts = op.opportunity_counts(text)
        assert set(counts) == set(op._BASE_FEATURES)
        expected = np.zeros_like(op.mask_from_counts(counts))
        for code, spec in op._BASE_FEATURES.items():
            if counts[code] < spec.floor:
                expected[op._INDEX[code]] = True
        assert (op.mask_from_counts(counts) == expected).all()
        assert (op.mask_from_counts(counts, min_count=5) >= expected).all()
        assert not op.mask_from_counts(counts, min_count=5)[op._INDEX["paragraph_topic_position"]]


def test_fs3_nothing_to_measure_is_masked():
    from original.features import opportunity as op
    from original.features.pipeline import _normalise, extract_features

    idx = op._INDEX["paragraph_topic_position"]
    with ff.measuring("fs3"):
        empty = "PUBLIUS.\n\nII."
        counts = op.opportunity_counts(empty)
        assert counts["paragraph_topic_position"] == 0
        assert op.unmeasured_mask(empty)[idx]
        feats = extract_features(empty)
        assert feats["paragraph_topic_position"] == pytest.approx(
            _normalise(0.5, "paragraph_topic_position")
        )
        prose = (
            "The union is the best defence of the states. It keeps the peace. "
            "Its army is small and its people are free to trade with one another."
        )
        assert op.opportunity_counts(prose)["paragraph_topic_position"] == 1
        assert not op.unmeasured_mask(prose)[idx]


# ── Round 2: the parse cache is safe across threads ─────────────────────────


def test_parse_cache_is_thread_safe():
    """Scoring runs on several threads; the cache is read and evicted under a
    lock, so concurrent use never raises (KeyError / dict changed size)."""
    import threading

    errors: list[BaseException] = []
    start = threading.Barrier(8)

    def hammer(k: int) -> None:
        try:
            start.wait()
            for i in range(3000):
                text = f"t{k}-{i % 7}"
                lx.remember_parse(text, (k, i))
                got = lx._cached_parse(text)
                assert got is None or isinstance(got, tuple)
        except BaseException as exc:  # noqa: BLE001 - collected and re-raised below
            errors.append(exc)

    threads = [threading.Thread(target=hammer, args=(k,)) for k in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert len(lx._PARSES) <= lx._PARSE_KEEP


def test_parse_reads_the_cache_first(monkeypatch):
    sentinel = object()
    lx.remember_parse("cached text", sentinel)
    monkeypatch.setattr("original.features.tier5._get_nlp", lambda: pytest.fail("parsed again"))
    assert lx._parse("cached text") is sentinel
