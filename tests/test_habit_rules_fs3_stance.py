"""FEATURE_SET=3 rules for the stance, source and argument habits (tier3).

Each fixed false positive from the 2026-12-07 habit-accuracy labels is not
counted under fs3, a real instance still is, and v1 / fs2 are unchanged.
"""

from __future__ import annotations

import pytest

from original.features import feature_flags as ff
from original.features import tier3
from original.features.tier1 import TextDoc


def _doc(text: str) -> TextDoc:
    return TextDoc(text)


def _marked(spans_fn, text: str) -> list[str]:
    doc = _doc(text)
    return [doc.clean[a:b] for a, b in spans_fn(doc)]


needs_spacy = pytest.mark.skipif(
    TextDoc("x").spacy_doc is None, reason="spaCy en_core_web_sm not installed"
)


# ── hedging_density ──────────────────────────────────────────────────────────


@needs_spacy
@pytest.mark.parametrize(
    "text",
    [
        "A man can be far more useful in a business sphere than he could in another.",
        "Scientists could not predict the exact day.",
        "And may He stir us all to cry day and night to Him.",
        "It trains the one who prays to reorient life around the divine priority.",
        "It is about the orientation of the heart.",
        "The church is the gathering of believers, rather than any institution.",
        "It surprises me very often when I hear it.",
        "He fed us with caution when we sometimes faltered.",
        "This does not mean that they are as wicked as they could possibly be.",
        "Mr. Jepson's slaves would boast his ability to whip Colonel Lloyd.",
        "It is quite futile to argue.",
        "All things are possible with him.",
        "However disgraceful it may be, nations make war.",
        "It is my prayer that God might use what is written.",
        "Various reasons have been suggested in these papers.",
    ],
)
def test_fs3_hedge_false_positives_not_counted(text):
    with ff.measuring("fs3"):
        assert _marked(tier3.hedge_spans, text) == []


@needs_spacy
@pytest.mark.parametrize(
    ("text", "word"),
    [
        ("Perhaps it might be shown that we strengthened it.", "might"),
        ("He may be useful in business.", "may"),
        ("Protestants have generally maintained both elements.", "generally"),
        ("This is slow and sometimes frustrating.", "sometimes"),
        ("These proceedings may at first appear strange and difficult.", "appear"),
        ("It could be argued that the claim fails.", "could"),
        ("I think the plan will work.", "think"),
    ],
)
def test_fs3_real_hedges_still_counted(text, word):
    with ff.measuring("fs3"):
        assert word in _marked(tier3.hedge_spans, text)


# ── assertion_density / epistemic_certainty_ratio ────────────────────────────


@needs_spacy
@pytest.mark.parametrize(
    "text",
    [
        "Fourth, we must pray with confident hope.",
        "Justification by faith must be understood in this framework.",
        "There must be no force between the slave and the slaveholder.",
        "Religion must be for all.",
        "He did not consider it absolutely false.",
        "The nature of this slow process Christ clearly defines when He says it.",
        "I set down my meaning so clearly as to exclude the rest.",
    ],
)
def test_fs3_booster_false_positives_not_counted(text):
    with ff.measuring("fs3"):
        assert _marked(tier3.assertion_spans, text) == []


@needs_spacy
@pytest.mark.parametrize(
    ("text", "word"),
    [
        ("Then, there must be sin somewhere causing it.", "must"),
        ("He must have had a hard time of it.", "must"),
        ("If the will is bound, then regeneration must precede faith.", "must"),
        ("It must point to a life in the power of the Spirit.", "must"),
        ("Prayer, certainly, is omnipotent.", "certainly"),
        ("Most evidently, he was a wretched man.", "evidently"),
    ],
)
def test_fs3_real_boosters_still_counted(text, word):
    with ff.measuring("fs3"):
        assert word in _marked(tier3.assertion_spans, text)


@needs_spacy
def test_fs3_epistemic_ratio_counts_the_same_spans():
    text = "We must pray. Perhaps it might rain. It must have rained."
    with ff.measuring("fs3"):
        doc = _doc(text)
        hedges, asserts = tier3._epistemic_counts(doc)
        assert (hedges, asserts) == (len(tier3.hedge_spans(doc)), len(tier3.assertion_spans(doc)))
        assert asserts == 1
        assert tier3.epistemic_certainty_ratio(doc) == asserts / (hedges + asserts)


# ── claim_density ────────────────────────────────────────────────────────────


@needs_spacy
@pytest.mark.parametrize(
    "text",
    [
        "Thus early, I got a foretaste of that uncertainty.",
        "Cut off, thus unexpectedly, he fell.",
        "I have not read it thus far.",
        "Let him rejoice even thus!",
        "Seeing and honouring God's will thus in everything, he learns to abide.",
        "By this means they have put the state on a par.",
        "Passing hence from infancy, I came to boyhood.",
        "I submit a statement of the proceedings.",
    ],
)
def test_fs3_claim_false_positives_not_counted(text):
    with ff.measuring("fs3"):
        assert _marked(tier3.claim_spans, text) == []


@needs_spacy
def test_fs3_real_claims_still_counted():
    text = (
        "Thus the courts will be incorporated. The doctrine is thus dependent on it. Hence it is."
    )
    with ff.measuring("fs3"):
        assert [w.lower() for w in _marked(tier3.claim_spans, text)] == ["thus", "thus", "hence"]


# ── appeal_to_authority_density ──────────────────────────────────────────────


@needs_spacy
@pytest.mark.parametrize(
    "text",
    [
        "It was one of the worst eruptions in United States history.",
        "The states of Europe lay happy under a great monarchy.",
        "Let all learn to trust in Jesus.",
        "If yet alive, they are still in bondage.",
        "The sacraments are administered according to the Gospel.",
        "Let man be made according to his kind.",
        "The prayer culminates in the words of institution.",
        "It suggests at first a radiance of some kind.",
        "The volcano demonstrates its power.",
        "God declares the sinner righteous.",
        "She has noted the error.",
    ],
)
def test_fs3_authority_false_positives_not_counted(text):
    with ff.measuring("fs3"):
        assert _marked(tier3.authority_spans, text) == []


@needs_spacy
@pytest.mark.parametrize(
    ("text", "phrase"),
    [
        ("If I recollect rightly, Aristotle observes, that a democracy is a tyranny.", "observes"),
        ("Rome claims that the fullness of the church subsists in Rome.", "claims"),
        ("According to the plan of the convention, judges hold office.", "According to"),
        ("Slavery, according to the scriptures, will end.", "according to"),
        ("Critics of the Reformed account argue that it is too cognitive.", "argue"),
        ("The study by Smith et al. found more.", "et al."),
    ],
)
def test_fs3_real_appeals_still_counted(text, phrase):
    with ff.measuring("fs3"):
        assert phrase in _marked(tier3.authority_spans, text)


# ── source_integration_style ─────────────────────────────────────────────────


@needs_spacy
def test_fs3_source_needs_a_quotation_or_citation():
    text = (
        "The Battle of Gettysburg in July 1863 was a turning point in the war. "
        "Many soldiers fought bravely across the fields that summer day. "
        "In 1980, Mount St. Helens erupted with enormous destructive force. "
        "Scientists studied the mountain carefully for many years afterward."
    )
    with ff.measuring("fs3"):
        assert tier3._source_integration_parts(_doc(text)) == ([], [])
    with ff.measuring("v1"):
        assert tier3._source_integration_parts(_doc(text))[0] != []


@needs_spacy
def test_fs3_quoted_and_cited_sources_counted():
    text = (
        'The Augsburg Confession states that persons "are freely justified for Christ\'s sake." '
        "Several important elements of this formulation deserve systematic attention here. "
        "Paul writes plainly in Romans 3:23 about the universal problem of human sin. "
        "This verse shows that every single person needs divine grace and forgiveness."
    )
    with ff.measuring("fs3"):
        citing, commented = tier3._source_integration_parts(_doc(text))
        assert citing == [0, 2]
        assert commented == [0, 2]


# ── counter_argument_ratio ───────────────────────────────────────────────────


@pytest.mark.parametrize(
    "sentence",
    [
        "But lastly, the first and second clauses obviate all doubt.",
        "It was while he was conducting this operation that he observed it.",
        "These rules are not regulations but descriptions of faith.",
        "Venial sin weakens but does not destroy the life of grace.",
        "They have not buried Daniel yet: his influence is great.",
        "And yet once more, alas, the cry comes.",
        "I was frequently asked while a slave if I had a kind master.",
        "Nothing remains but the landed interest.",
    ],
)
def test_fs3_contrast_false_positives_not_counted(sentence):
    with ff.measuring("fs3"):
        assert not tier3._opens_with_contrast(sentence)


@pytest.mark.parametrize(
    "sentence",
    [
        "But she understood justification better than most.",
        "It should be noted, however, that the tradition has tensions.",
        "Pennsylvania, nevertheless, has resolved to raise troops.",
        "Although such conduct would not be wise, it would be natural.",
        "While prayer, then, is sublime, it is not the only one.",
        "And yet, in addition to this, there arose this strife.",
        "There may be other sins, but here is certainly one.",
        "On the other hand, some people think dogs are too much work.",
        "Though it was raining, we played outside.",
    ],
)
def test_fs3_real_contrasts_still_counted(sentence):
    with ff.measuring("fs3"):
        assert tier3._opens_with_contrast(sentence)


# ── imperative_density ───────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "sentence",
    [
        "Love is patient.",
        "Rest is important.",
        "Love lifts us up thither.",
        "Love strikes much deeper.",
        "Love cannot behave itself unseemly.",
        "See Jowett, vol. iii., pp. 448, 449.",
    ],
)
def test_fs3_imperative_false_positives_not_counted(sentence):
    with ff.measuring("fs3"):
        assert not tier3._is_imperative(sentence)


@pytest.mark.parametrize(
    "sentence",
    [
        "Let us look the solemn fact in the face.",
        "Love your neighbour as yourself.",
        "Take any of the commandments.",
        "Be faithful, be vigilant.",
        "See what power an employer has.",
        "Rest assured that it is so.",
    ],
)
def test_fs3_real_imperatives_still_counted(sentence):
    with ff.measuring("fs3"):
        assert tier3._is_imperative(sentence)


# ── v1 and fs2 unchanged ─────────────────────────────────────────────────────

_SAMPLE = (
    "Love is patient. The states of Europe, according to the Gospel, were at peace. "
    "We must pray, and it would be absolutely clear. But lastly, thus far it is about "
    "grace, rather than law. In July 1863 the battle came. Smith argues this. "
    "These rules are not regulations but descriptions. Perhaps it could be so."
)


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_old_measurements_unchanged(measurement):
    with ff.measuring(measurement):
        doc = _doc(_SAMPLE)
        values = tier3.extract_tier3(doc)
        # the old rules, recomputed by hand from the old lists
        assert values["imperative_density"] > 0  # "Love is patient." counted
        assert tier3._opens_with_contrast("These rules are not regulations but descriptions.")
        assert tier3._source_integration_parts(doc)[0]  # "July 1863" still a citation
        assert values["appeal_to_authority_density"] == tier3._per_100(
            tier3._count_phrases(doc.clean, set(tier3.AUTHORITY_MARKERS)), doc.word_count
        )
        assert values["claim_density"] == tier3._per_100(
            tier3._count_phrases(doc.clean, tier3.CLAIM_MARKERS), doc.word_count
        )


def test_span_functions_follow_lexicon_v2_outside_fs3():
    from original.features import lexicon_v2

    with ff.measuring("fs2"):
        doc = _doc(_SAMPLE)
        assert tier3.hedge_spans(doc) == lexicon_v2.hedge_spans(doc)
        assert tier3.assertion_spans(doc) == lexicon_v2.assertion_spans(doc)


# ── no-spaCy fallback: narrower, never wider ─────────────────────────────────


def test_fallback_without_spacy_is_conservative(monkeypatch):
    monkeypatch.setattr(TextDoc, "spacy_doc", property(lambda self: None))
    with ff.measuring("fs3"):
        assert _marked(tier3.authority_spans, "In United States history it states facts.") == []
        assert _marked(tier3.authority_spans, "Scholars argue that it is so.") == ["argue"]
        musts = _marked(tier3.assertion_spans, "We must pray. He must have been deaf.")
        assert musts == ["must"]
        assert _marked(tier3.claim_spans, "Thus early I learned. Thus the war ended.") == ["Thus"]
        assert _marked(tier3.hedge_spans, "It may be altered by law. It may be said so.") == ["may"]


# ── the extractor counts exactly the spans the evidence page will quote ──────


@needs_spacy
def test_fs3_values_rebuild_from_span_functions():
    import glob
    from pathlib import Path

    from original import evidence as ev

    root = Path(__file__).resolve().parents[1]
    papers = sorted(glob.glob(str(root / "validation/corpus/seminary_0[12]_*.txt")))[:4]
    assert papers
    with ff.measuring("fs3"):
        for path in papers:
            view = ev.engine_view(Path(path).read_text())
            doc = view.doc
            for value, spans in (
                (tier3.hedging_density(doc), tier3.hedge_spans(doc)),
                (tier3.assertion_density(doc), tier3.assertion_spans(doc)),
                (tier3.claim_density(doc), tier3.claim_spans(doc)),
                (tier3.appeal_to_authority_density(doc), tier3.authority_spans(doc)),
            ):
                assert value == tier3._per_100(len(spans), doc.word_count)
                assert all(0 <= a < b <= len(doc.clean) for a, b in spans)
