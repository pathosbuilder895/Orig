"""FEATURE_SET=3, third round of stance rules (features/stance_v3.py).

Hedges and boosters are epistemic (Hyland, Metadiscourse, 2005): each
hand-worked sentence below is either a sense that is not epistemic, which fs3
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
    "text",
    [
        # permission (Coates 1983, root "may")
        "But if it will oblige you, he may come to and remain at Louisville upon taking the oath.",
        # concession (answer key)
        "Favorable as this view of the subject may be, some observations remain.",
        "Although each of the parties may feel disappointed, they will be convinced.",
        # frequency words dividing occasions (answer key)
        "Sometimes he is afraid he is not elect; another time he fears that he was not called.",
        "These affections are required sometimes as supplements, sometimes as correctives.",
        # wish and purpose clauses
        "We pray that the name of Christian and of saint may be synonymous.",
        # permission formulas and idioms
        "The need is, if I may use the expression, a better brand of us.",
        "This boom, if one might so describe it, was disturbing.",
        "We may as well assert that a child never needs meat.",
        "They might as well try to cut down the forest with penknives.",
        "We may confidently expect his presence.",
        "It was a matter which might safely be entrusted to the legislature.",
        # other senses of words on Hyland's list
        "It is possible to speak much and honestly of fellowship.",
        "Reconciliation and ruin are nearly related.",
        "It suggests at first a radiance of some kind.",
        "Many other things will suggest themselves in the same relations.",
        "You could only insult him if you suggested that he should not steal.",
        "Those who knew him will not suspect him of any such virtue.",
        "And he said, I believe in Thee at last.",
        "We think ninety-nine years a long time.",
        "I don't doubt but that theirs ran for nine hundred years.",
        "All multiplication of the Executive is rather dangerous than friendly to liberty.",
        "The revenues went to other purposes than fairly appeared.",
        "The situation began to seem to Archie a trifle difficult.",
        "Christ is our life, in a sense that many Christians have no conception of.",
        "I dread it, as it is more than probable that a revolt will follow.",
    ],
)
def test_fs3_round3_hedge_senses_not_counted(text):
    with ff.measuring("fs3"):
        assert _marked(tier3.hedge_spans, text) == []


@needs_spacy
@pytest.mark.parametrize(
    "text, word",
    [
        ("He may be useful in business.", "may"),
        ("I believe it may be regarded as a position warranted by history.", "may"),
        ("Hands which might be unequal or unfriendly to the task.", "might"),
        ("As far as an army may be considered as a dangerous weapon, it is so.", "may"),
        ("A man may get angry, and the next day he will get angry again.", "may"),
        ("Protestants have generally maintained both elements.", "generally"),
        ("This is slow and sometimes frustrating.", "sometimes"),
        ("The examples suggest that the relationship is more complex.", "suggest"),
        ("I think that no one will dispute that.", "think"),
        ("It is possible that the letter was lost.", "It is possible that"),
        ("The rich are in general slaves to fear.", "in general"),
        ("The crown was carried somewhat out of the line.", "somewhat"),
        ("The prayer was about thirty seconds long.", "about"),
        ("The great empires of the east are mostly inland.", "mostly"),
        ("Their attention will in general be directed to the best men.", "in general"),
    ],
)
def test_fs3_round3_hedges_still_counted(text, word):
    with ff.measuring("fs3"):
        assert word in _marked(tier3.hedge_spans, text)


# ── assertion_density and epistemic_certainty_ratio ──────────────────────────


@needs_spacy
@pytest.mark.parametrize(
    "text",
    [
        # manner adverbs after the verb (Quirk et al. 1985)
        "People struggling with guilt need to hear the word of pardon clearly.",
        "The same tradition that diagnoses sin clearly also proclaims grace abundantly.",
        "Let the States see definitely and certainly that we will never join them.",
        "In cities it is seen pretty clearly.",
        "He clearly comprehended the nature of the elements.",
        # "clear" meaning free of guilt
        "The person must go free; none can touch him; he is clear.",
        # "must" of requirement
        "He must be able to detect no inconsistencies in slavery.",
        "He hated to give pain, but he felt he must be honest.",
        "Officers there are to be, whose chief qualification must be temper and patience.",
        "Reflections which must ever precede the formation of a wise government.",
        "It was understood that there must be as little display about it as possible.",
    ],
)
def test_fs3_round3_booster_senses_not_counted(text):
    with ff.measuring("fs3"):
        assert _marked(tier3.assertion_spans, text) == []


@needs_spacy
@pytest.mark.parametrize(
    "text, word",
    [
        ("It is certainly one of the most valuable improvements.", "certainly"),
        ("They undoubtedly merit the attention of countries.", "undoubtedly"),
        ("Mrs. Auld evidently felt the force of his remarks.", "evidently"),
        ("These insinuations were so evidently directed against me.", "evidently"),
        ("Prayer, certainly, is omnipotent.", "certainly"),
        ("It is evident that this could not have been the intention.", "is evident"),
        ("Whatever its amount may be, one thing is clear: it is a debt.", "is clear"),
        ("He must have had a hard time of it.", "must"),
        ("Then, there must be sin somewhere causing it.", "must"),
        ("This is clearly wrong.", "clearly"),
    ],
)
def test_fs3_round3_boosters_still_counted(text, word):
    with ff.measuring("fs3"):
        assert word in _marked(tier3.assertion_spans, text)


@needs_spacy
def test_fs3_ratio_uses_the_same_spans():
    text = (
        "He is clear. It is certainly so. He may come to Louisville. "
        "Perhaps it is so. Hear the word clearly."
    )
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        hedges, asserts = tier3._epistemic_counts(doc)
        assert (hedges, asserts) == (len(tier3.hedge_spans(doc)), len(tier3.assertion_spans(doc)))
        assert (hedges, asserts) == (1, 1)
        assert tier3.epistemic_certainty_ratio(doc) == pytest.approx(0.5)


# ── v1 and fs2 unchanged ─────────────────────────────────────────────────────

_SAMPLE = (
    "He may come to Louisville. Favorable as this view may be, it stands. "
    "Sometimes he is afraid; another time he fears. Hear the word clearly. "
    "He is clear. He must be able to go. It is possible to speak. We think it so."
)


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_old_measurements_unchanged(measurement, monkeypatch):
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
    if measurement == "v1":
        doc = TextDoc(_SAMPLE)
        assert before[0] == tier3._per_100(
            tier3._count_phrases(doc.clean, tier3.HEDGE_WORDS), doc.word_count
        )
        assert before[1] == tier3._per_100(
            tier3._count_phrases(doc.clean, tier3.ASSERTION_WORDS), doc.word_count
        )


def test_no_spacy_rules_are_word_rules(monkeypatch):
    monkeypatch.setattr(TextDoc, "spacy_doc", property(lambda self: None))
    with ff.measuring("fs3"):
        assert _marked(tier3.hedge_spans, "We may as well assert it.") == []
        assert _marked(tier3.hedge_spans, "Things will suggest themselves.") == []
        assert _marked(tier3.hedge_spans, "Sometimes he rests; another time he fears.") == []
        assert _marked(tier3.assertion_spans, "He is clear.") == []
        assert _marked(tier3.assertion_spans, "It is clear.") == ["is clear"]
