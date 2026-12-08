"""FEATURE_SET=3, fourth round of stance rules (features/stance_v3.py).

Hedges and boosters are epistemic (Hyland, Metadiscourse, 2005): a hedge
withholds the writer's commitment to a claim, a booster asserts it. Each
hand-worked sentence below is either a sense that is not epistemic (root
"must" and "may", Coates 1983; a negated, purposive or manner booster; a
frequency word in a question or an instruction, Quirk et al. 1985), which fs3
no longer counts, or a real hedge or booster, which fs3 still counts. v1 and
fs2 never reach the new rules.
"""

from __future__ import annotations

import pytest

from original.features import feature_flags as ff
from original.features import lexicon_v2, stance_v3, tier3
from original.features.tier1 import TextDoc


def _marked(spans_fn, text: str) -> list[str]:
    doc = TextDoc(text)
    return [doc.clean[a:b] for a, b in spans_fn(doc)]


needs_spacy = pytest.mark.skipif(
    TextDoc("x").spacy_doc is None, reason="spaCy en_core_web_sm not installed"
)


# ── hedging_density: not counted ─────────────────────────────────────────────


@needs_spacy
@pytest.mark.parametrize(
    "text, word",
    [
        # frequency in a question or an instruction
        ("And why is it that often even in sleep we resist the thought?", "often"),
        ("They ask themselves, what is usually done by persons of my rank?", "usually"),
        ("In the midst of trouble often seek counsel from a friend.", "often"),
        # a perfect-tense report about the reader's own life
        ("You and they have been often together and intimately acquainted.", "often"),
        # "rather" = instead (Quirk et al. 1985, antithetic)
        ("Advocates pity the victim, whereas pity is rather due to the criminal.", "rather"),
        ("He did not mourn, but rather scorned the warning.", "rather"),
        # archaic "somewhat" = something
        ("There is no age to which there is not somewhat corresponding in his life.", "somewhat"),
        ("Every body in society reminds us of somewhat else.", "somewhat"),
        # dynamic "could" after a superlative (Coates 1983)
        ("Take the words to mean the very least that they could mean.", "could"),
        # a concession the rest of the sentence overrides
        ("The soul might seek the most remote lands and still find common sense.", "might"),
        # inversion after a fronted adverbial: ability or wish
        ("By this then may the soul that is able understand how far Thou art.", "may"),
        # a modal coordinated with a concessive or purposive one
        (
            "However you may have reformed your life, and may have had religious "
            "affections, and may keep up a form of religion, you are in danger.",
            "may",
        ),
        ("This I pray, that I may be wholly united unto Thee, and may withdraw my heart.", "may"),
        # a phrase named, not used
        ("The reproach of vagueness and “on the whole”-ness is fair.", "on the whole"),
    ],
)
def test_fs3_round4_hedge_senses_not_counted(text, word):
    with ff.measuring("fs3"):
        assert word not in _marked(tier3.hedge_spans, text)


@needs_spacy
@pytest.mark.parametrize(
    "text, word",
    [
        ("They often make a man lay to heart that he is a stranger.", "often"),
        ("Honest people often have that sense.", "often"),
        ("Protestants have generally maintained both elements.", "generally"),
        ("Absolute princes usually feel this complete confidence in their opinions.", "usually"),
        (
            "It is sometimes asked, with an air of triumph, what inducements could be offered?",
            "sometimes",
        ),
        ("The pages were somewhat yellow.", "somewhat"),
        ("The examination was rather difficult.", "rather"),
        ("His reasons may be good, and no one may have been able to refute them.", "may"),
        ("The world might conceivably be working towards one consummation.", "might"),
        ("I may take my citations from autobiographies, and so may you.", "may"),
        ("In certain cases imagery may fall away entirely.", "may"),
        ("It may, and probably very commonly does, affect the imagination.", "may"),
        ("If the poor are demoralized, it may or may not be practical to raise them.", "may"),
    ],
)
def test_fs3_round4_hedges_still_counted(text, word):
    with ff.measuring("fs3"):
        assert word in _marked(tier3.hedge_spans, text)


# ── assertion_density and epistemic_certainty_ratio: not counted ─────────────


@needs_spacy
@pytest.mark.parametrize(
    "text, word",
    [
        # root "must": goal, precondition, purpose, fate, what is in store
        ("For in order to die you must first have lived.", "must"),
        (
            "If the teachers are to be cognisant of all they ought to know, everything "
            "must be free to be written and published.",
            "must",
        ),
        ("For there must also be heresies, that the approved may be made manifest.", "must"),
        ("This it must be; and there is no escaping from sorrow.", "must"),
        ("He knows that which was always and always must be, because it is now.", "must"),
        ("I will show him, saith the Lord, what great things he must suffer.", "must"),
        # "necessarily" = unavoidably, or necessity as the topic
        ("A man situated as I am necessarily meets it once a year.", "necessarily"),
        ("These generations are necessarily occasioned by the depth of the flesh.", "necessarily"),
        (
            "Foreknowledge is not the necessity of the event, yet it is a sign that it "
            "will necessarily happen.",
            "necessarily",
        ),
        # negated boosters (Hyland's "not necessarily")
        ("It is not certainly un-Christian to rebel against the rich.", "certainly"),
        ("Neither was that notion necessarily disturbed by such aberrations.", "necessarily"),
        # a purpose clause and a manner adverb
        (
            "He deals with them so that they may truly acknowledge and clearly make proof of it.",
            "clearly",
        ),
        # "for aught we can certainly know": as far as we know
        ("That opinion may, for aught we can certainly know, be true.", "certainly"),
        # "no question ... about": not at issue
        ("There is no question here about restricting individuality.", "There is no question"),
    ],
)
def test_fs3_round4_booster_senses_not_counted(text, word):
    with ff.measuring("fs3"):
        assert word not in _marked(tier3.assertion_spans, text)


@needs_spacy
@pytest.mark.parametrize(
    "text, word",
    [
        ("It must be a real divergence which could produce such extravagances.", "must"),
        ("Every one must have observed faces which make a like impression.", "must"),
        ("A mystery is concealed, and a metaphysical solution must exist.", "must"),
        ("For momentous it must be, if there be a God.", "must"),
        (
            "If wickedness makes men wretched, he is necessarily more wretched who sins longer.",
            "necessarily",
        ),
        ("When we have fulfilled the condition, the faith necessarily follows.", "necessarily"),
        (
            "Such a body must necessarily be inadequate to the attainment of those objects.",
            "necessarily",
        ),
        ("Not certainly to the force of the human understanding.", "certainly"),
        ("It not only certainly taught me yesterday, but will teach me tomorrow.", "certainly"),
        ("No; certainly not.", "certainly"),
        ("It is certainly healthier to have the one religion than the other.", "certainly"),
        ("There is no question that the plan will fail.", "There is no question"),
    ],
)
def test_fs3_round4_boosters_still_counted(text, word):
    with ff.measuring("fs3"):
        assert word in _marked(tier3.assertion_spans, text)


@needs_spacy
def test_fs3_round4_ratio_uses_the_same_spans():
    text = (
        "For in order to die you must first have lived. It is not certainly so. "
        "Perhaps it is so. It is certainly so. What is usually done?"
    )
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        hedges, asserts = tier3._epistemic_counts(doc)
        assert (hedges, asserts) == (len(tier3.hedge_spans(doc)), len(tier3.assertion_spans(doc)))
        assert (hedges, asserts) == (1, 1)
        assert tier3.epistemic_certainty_ratio(doc) == pytest.approx(0.5)


# ── without spaCy: word rules only ───────────────────────────────────────────


def test_round4_no_spacy_word_rules(monkeypatch):
    monkeypatch.setattr(TextDoc, "spacy_doc", property(lambda self: None))
    with ff.measuring("fs3"):
        assert "must" not in _marked(
            tier3.assertion_spans, "In order to die you must first have lived."
        )
        assert _marked(tier3.assertion_spans, "It is not certainly so.") == []
        assert "rather" not in _marked(tier3.hedge_spans, "Whereas pity is rather due to him.")
        assert "often" not in _marked(tier3.hedge_spans, "Why is it that we often resist?")
        assert "on the whole" not in _marked(tier3.hedge_spans, "The “on the whole” view.")


# ── v1 and fs2 unchanged ─────────────────────────────────────────────────────

_SAMPLE = (
    "For in order to die you must first have lived. It is not certainly so. "
    "Whereas pity is rather due to him. Why is it that we often resist? "
    "There is not somewhat corresponding. It must necessarily happen."
)


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_round4_old_measurements_unchanged(measurement, monkeypatch):
    with ff.measuring(measurement):
        doc = TextDoc(_SAMPLE)
        before = (
            tier3.hedging_density(doc),
            tier3.assertion_density(doc),
            tier3.epistemic_certainty_ratio(doc),
            tier3.hedge_spans(doc),
            tier3.assertion_spans(doc),
        )

    def boom(*_a, **_k):
        raise AssertionError("stance_v3 reached outside FEATURE_SET=3")

    monkeypatch.setattr(stance_v3, "hedge_rejected", boom)
    monkeypatch.setattr(stance_v3, "booster_rejected", boom)
    with ff.measuring(measurement):
        doc = TextDoc(_SAMPLE)
        after = (
            tier3.hedging_density(doc),
            tier3.assertion_density(doc),
            tier3.epistemic_certainty_ratio(doc),
            tier3.hedge_spans(doc),
            tier3.assertion_spans(doc),
        )
        assert after == before
        assert tier3.hedge_spans(doc) == lexicon_v2.hedge_spans(doc)
        assert tier3.assertion_spans(doc) == lexicon_v2.assertion_spans(doc)
