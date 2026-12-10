"""FEATURE_SET=3 counting fixes from the habit audit of 2026-12-10.

The audit (Andrew, 2026-12-10, pilot paper against three Mill samples) read
every marked example. Five counting faults are fixed here, under
FEATURE_SET=3 only:

1. "may" in the licence sense with a noun subject ("what a government may do
   to us") is not a hedge, as the pronoun rule already had it.
2. "must" of obligation ("must act", "must turn it down", "must be imposed by
   law") is not a confidence word; "must" of conclusion ("It must be true
   that", "must have known") is (decision 3 of 2026-12-08). The eighth-round
   whitelist already did this; the audit's sentences pin it.
3. A noun read as a modal ("their interest and will should be") is not a
   modal verb.
4. "that is" meaning "in other words", set off by commas, links (decision of
   2026-12-10); relative "all that is designated" does not.
5. The linking habits count every linking use, not the first use of each
   different word: density is uses per 100 words, a family's share is its
   uses over all uses.

FEATURE_SET unset, 1 and 2 must not move.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from original import evidence as ev
from original.features import feature_flags as ff
from original.features import lexicon_v2 as lx
from original.features import tier1, tier2, tier3
from original.features.tier1 import TextDoc

HAS_SPACY = TextDoc("You may go.").spacy_doc is not None
needs_spacy = pytest.mark.skipif(not HAS_SPACY, reason="en_core_web_sm not installed")

FIXTURES = Path(__file__).resolve().parents[2] / "demo/bluebook/e2e/fixtures/evidence"


def _mill(n: int) -> str:
    return (FIXTURES / f"mill-{n}.txt").read_text()


@pytest.fixture
def fs3():
    with ff.measuring("fs3"):
        yield


@pytest.fixture
def no_spacy(monkeypatch):
    """The fallback rules, as on a machine without en_core_web_sm."""
    monkeypatch.setattr(TextDoc, "spacy_doc", property(lambda self: None))
    monkeypatch.setattr(lx, "_parse", lambda text: None)


def _spans(fn, text: str) -> list[str]:
    doc = TextDoc(text)
    return [doc.clean[a:b] for a, b in fn(doc)]


# ── 1. Licence "may" ─────────────────────────────────────────────────────────


@needs_spacy
@pytest.mark.usefixtures("fs3")
@pytest.mark.parametrize(
    "text",
    [
        # the audit's phrase
        "A government may do to us what it likes.",
        "The question is what a government may do to us.",
        "The rulers may do whatever they please.",
        "They may do as they like.",
    ],
)
def test_licence_may_is_not_a_hedge(text):
    assert _spans(tier3.hedge_spans, text) == []


@needs_spacy
@pytest.mark.usefixtures("fs3")
@pytest.mark.parametrize(
    "text",
    [
        "This may be wrong.",  # epistemic "may be"
        "This may suggest a deeper problem.",  # not "do"
        "This may do more harm than good.",  # no agent to hold a licence
        "The drug may do harm.",  # "do harm": possibility
    ],
)
def test_epistemic_may_stays_a_hedge(text):
    assert _spans(tier3.hedge_spans, text) == ["may"]


@needs_spacy
def test_licence_may_is_fs3_only():
    with ff.measuring("fs2"):
        assert _spans(tier3.hedge_spans, "A government may do to us what it likes.") == ["may"]


# ── 2. "must": conclusion, not obligation ────────────────────────────────────


@needs_spacy
@pytest.mark.usefixtures("fs3")
@pytest.mark.parametrize(
    "text",
    [
        "The law says I must turn it down.",  # the audit's paper
        "Men, and governments, must act to the best of their ability.",  # Mill
        "Some rules of conduct, therefore, must be imposed, by law in the first place.",
    ],
)
def test_obligation_must_is_not_certainty(text):
    assert _spans(tier3.assertion_spans, text) == []
    doc = TextDoc(text)
    assert tier3.assertion_density(doc) == 0.0


@needs_spacy
@pytest.mark.usefixtures("fs3")
@pytest.mark.parametrize(
    "text",
    [
        "It must be true that the rulers knew.",
        "He must have known about the plan.",
        "The plan must have been abandoned.",
    ],
)
def test_conclusion_must_is_certainty(text):
    assert _spans(tier3.assertion_spans, text) == ["must"]
    assert tier3.epistemic_certainty_ratio(TextDoc(text)) == 1.0


# ── 3. Nouns read as modals ──────────────────────────────────────────────────


@needs_spacy
@pytest.mark.usefixtures("fs3")
@pytest.mark.parametrize(
    "text,expected",
    [
        # Mill, mill-1: "will" is a noun the tagger reads as a modal
        ("that their interest and will should be the interest and will of the nation.",
         ["should"]),
        ("The will of the people, moreover, practically means the will of the majority.", []),
        ("We will see. They can go.", ["will", "can"]),
        ("It will probably be conceded.", ["will"]),  # adverb skipped
        ("Do as much as they can.", ["can"]),  # an elided verb
        ("what nature can and will produce.", ["can", "will"]),  # coordinated
        ("Can the state do this?", ["Can"]),  # inverted subject
        ("They will quite probably very soon go.", ["will"]),  # four adverbs
    ],
)  # fmt: skip
def test_noun_modal_left_out(text, expected):
    assert _spans(lx.modal_spans, text) == expected


@pytest.mark.usefixtures("fs3", "no_spacy")
@pytest.mark.parametrize(
    "text,expected",
    [
        ("Their interest and will should be ours.", ["should"]),
        ("They will go.", ["will"]),
        ("Do as much as they can.", ["can"]),
    ],
)
def test_noun_modal_without_spacy(text, expected):
    assert _spans(lx.modal_spans, text) == expected


@needs_spacy
def test_noun_modal_rule_is_fs3_only():
    text = "that their interest and will should be the interest and will of the nation."
    with ff.measuring("fs2"):
        assert _spans(lx.modal_spans, text) == ["will", "should"]


@needs_spacy
def test_noun_modal_moves_modal_ratio_and_its_places(fs3):
    text = _mill(1)
    doc = TextDoc(text)
    places = [doc.clean[a:b].lower() for a, b in lx.modal_spans(doc)]
    assert places.count("will") == 0  # mill-1's only "will" tagged MD is the noun
    assert tier1.modal_verb_ratio(doc) == pytest.approx(len(places) / doc.word_count)
    reading = ev.read_paper(text, "modal_verb_ratio")
    assert reading.places is not None and len(reading.places) == len(places)


# ── 4. "that is" meaning "in other words" ────────────────────────────────────


@needs_spacy
@pytest.mark.usefixtures("fs3")
@pytest.mark.parametrize(
    "text,expected",
    [
        # Mill, mill-1
        ("The holders of power are accountable to the community, that is, to the "
         "strongest party therein.", ["that is"]),
        ("They wanted reform; that is, a change of rulers.", ["that is"]),
        # Mill, mill-3: a relative clause
        ("It is an element with all that is designated by the terms.", []),
        ("That is why he went.", ["That is why"]),
        # sentence-initial before a phrase: still a gloss, not a link
        ("That is, a gift.", []),
    ],
)  # fmt: skip
def test_that_is_in_other_words(text, expected):
    assert _spans(lx.transition_spans, text) == expected


def test_that_is_rule_is_fs3_only():
    text = "They are accountable to the community, that is, to the strongest party."
    with ff.measuring("fs2"):
        assert _spans(lx.transition_spans, text) == ["that is"]  # fs2's own rule
    with ff.measuring("v1"):
        doc = TextDoc(text)
        assert tier2.transition_density(doc) > 0


# ── 5. Every linking use ─────────────────────────────────────────────────────

REPEATED = "But we went. But they stayed. Therefore we left. However, it rained."


@needs_spacy
@pytest.mark.usefixtures("fs3")
def test_every_linking_use_counts():
    uses = lx.marker_uses_v3(REPEATED)
    assert [(m, c) for m, c, _ in uses] == [
        ("but", "adversative"),
        ("but", "adversative"),
        ("therefore", "causal"),
        ("however", "adversative"),
    ]
    assert lx.discourse_markers(REPEATED) == [(m, c) for m, c, _ in uses]
    assert lx.first_marker_spans(REPEATED, None) == [span for _, _, span in uses]
    assert lx.first_marker_spans(REPEATED, "causal") == [uses[2][2]]
    assert lx.marker_spans_v3(REPEATED, "adversative") == [uses[i][2] for i in (0, 1, 3)]
    assert lx.marker_spans_v3(REPEATED) == [span for _, _, span in uses]
    doc = TextDoc(REPEATED)
    assert tier2.discourse_marker_density(doc) == pytest.approx(4 / doc.word_count * 100)
    ratios = tier2._marker_category_ratios(doc)
    assert ratios["adversative"] == pytest.approx(3 / 4)
    assert ratios["causal"] == pytest.approx(1 / 4)


@needs_spacy
@pytest.mark.usefixtures("fs3")
def test_inferential_then_keeps_its_class():
    uses = lx.marker_uses_v3("Grace, then, is the divine gift.")
    assert [(m, c) for m, c, _ in uses] == [("then", "causal")]


@needs_spacy
@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_old_measurements_count_each_marker_once(measurement):
    with ff.measuring(measurement):
        found = tier2._find_discourse_markers(REPEATED)
        assert sorted(m for m, _ in found) == ["but", "however", "therefore"]


@needs_spacy
@pytest.mark.usefixtures("fs3")
@pytest.mark.parametrize("n", [1, 2, 3])
@pytest.mark.parametrize(
    "code",
    [
        "discourse_marker_density",
        "additive_ratio",
        "adversative_ratio",
        "causal_ratio",
        "temporal_ratio",
    ],
)
def test_mill_places_rebuild_every_use(n, code):
    """The page's places are every linking use, and their count rebuilds the
    number (``evidence.read_paper`` fails closed otherwise)."""
    text = _mill(n)
    reading = ev.read_paper(text, code)
    assert reading is not None and reading.places is not None
    view = ev.engine_view(text)
    category = None if code == "discourse_marker_density" else code.removesuffix("_ratio")
    uses = [u for u in lx.marker_uses_v3(view.doc.clean) if category in (None, u[1])]
    assert len(reading.places) == len(uses)
    if category is None:
        assert len(uses) > len({m for m, _, _ in uses})  # some marker used twice
