"""FEATURE_SET=3, fifth round of stance rules (features/stance_v3.py).

These follow the label decisions of 2026-12-08
(validation/habit_accuracy/labelling_brief.md): approximators of quantity
soften (Hyland, Metadiscourse, 2005); frequency words soften only when they
limit a general claim; "must" of a requirement is not a booster (Coates
1983); a degree or manner adverb is not a booster (Quirk et al. 1985); a
concessive or wishing "may" is not a hedge. Each case has a sentence that is
no longer counted and one that still is. v1 and fs2 never reach the new rules.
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


# ── Decision 1: approximators ────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text, word",
    [
        ("He had been there some three months before the trial.", "some"),
        ("Some eighteen hundred years ago the city fell.", "Some"),
        ("A force of some 15,000 broke up in the night.", "some"),
        ("About fifty years since, the University was roused.", "About"),
        ("They almost all proved to belong to one subclass.", "almost"),
        ("Roughly a third of the class left early.", "Roughly"),
    ],
)
def test_fs3_approximators_counted(text, word):
    with ff.measuring("fs3"):
        assert word in _marked(tier3.hedge_spans, text)


@pytest.mark.parametrize(
    "text, word",
    [
        ("Some one knocked at the door.", "Some"),  # "some one" = someone
        ("Some people came to the meeting.", "Some"),
        ("I read some books about it.", "some"),
    ],
)
def test_fs3_some_without_a_number_not_counted(text, word):
    with ff.measuring("fs3"):
        assert word not in _marked(tier3.hedge_spans, text)


@needs_spacy
def test_fs3_almost_of_an_event_still_not_counted():
    with ff.measuring("fs3"):
        assert "almost" not in _marked(tier3.hedge_spans, "At that time I almost agreed with him.")


# ── Decision 2: frequency words ──────────────────────────────────────────────


@needs_spacy
@pytest.mark.parametrize(
    "text, word",
    [
        # a story in the past: the verb is joined to a past-tense verb
        ("He began to greet me, come sometimes into my room, and be gone.", "sometimes"),
        # the writer's own experience
        ("When I am not careful, I find myself often almost overcome by it.", "often"),
    ],
)
def test_fs3_frequency_report_not_counted(text, word):
    with ff.measuring("fs3"):
        assert word not in _marked(tier3.hedge_spans, text)


@needs_spacy
@pytest.mark.parametrize(
    "text, word",
    [
        ("Protestants have generally maintained that faith comes first.", "generally"),
        ("Students often confuse the two terms.", "often"),
    ],
)
def test_fs3_frequency_limiting_a_claim_counted(text, word):
    with ff.measuring("fs3"):
        assert word in _marked(tier3.hedge_spans, text)


# ── Decision 3: "must" of a requirement ──────────────────────────────────────


@needs_spacy
@pytest.mark.parametrize(
    "text",
    [
        "If the worshipper wishes to measure his progress, he must be loyal to the ideal.",
        (
            "Neither can anything please long without Thee but if it would be pleasant and "
            "of sweet savour, Thy grace must be there, and it is Thy wisdom which must give "
            "unto it a sweet savour."
        ),
        "As you would not have your counsels fail, there must be government as well.",
        (
            "If people must be allowed, in whatever concerns only themselves, to act as seems "
            "best to themselves at their own peril, they must equally be free to consult with "
            "one another about what is fit to be so done; to exchange opinions."
        ),
    ],
)
def test_fs3_must_of_requirement_not_counted(text):
    with ff.measuring("fs3"):
        assert "must" not in _marked(tier3.assertion_spans, text)


@needs_spacy
@pytest.mark.parametrize(
    "text",
    [
        "This must be the highest good of all.",
        "He must have known the answer already.",
    ],
)
def test_fs3_must_of_conclusion_counted(text):
    with ff.measuring("fs3"):
        assert "must" in _marked(tier3.assertion_spans, text)


# ── Decision 6: degree and manner adverbs ────────────────────────────────────


@needs_spacy
@pytest.mark.parametrize(
    "text, word",
    [
        ("Persons might most surely and clearly judge of themselves.", "clearly"),
        ("I find that I finally and inevitably settle southwest.", "inevitably"),
        ("The aims shall be certainly known; and there will be an end.", "certainly"),
        ("Nor are the people able certainly to know their minister.", "certainly"),
        (
            "Any one who sees a man evidently preparing to commit a crime is not bound to look on.",
            "evidently",
        ),
        ("They see a divine, and most evidently distinguishing glory in them.", "evidently"),
    ],
)
def test_fs3_manner_adverbs_not_counted(text, word):
    with ff.measuring("fs3"):
        assert word not in _marked(tier3.assertion_spans, text)


@needs_spacy
@pytest.mark.parametrize(
    "text, word",
    [
        ("This is certainly the best account we have.", "certainly"),
        # Eighth round: forms outside the booster whitelist were removed from this
        # list; they are pinned as not counted in test_habit_rules_fs3_stance7.py.
    ],
)
def test_fs3_stance_adverbs_counted(text, word):
    with ff.measuring("fs3"):
        assert word in _marked(tier3.assertion_spans, text)


# ── Decision 7: concessive and wishing "may" ─────────────────────────────────


@needs_spacy
@pytest.mark.parametrize(
    "text, word",
    [
        ("May God grant that you may have means which may have a new effect.", "may"),
        (
            "Grant, O Lord God my Saviour, that with coming often to Thy mysteries the zeal "
            "of my devotion may increase.",
            "may",
        ),
        (
            "A chemist may tell his secrets to a carpenter, and he shall be never the wiser.",
            "may",
        ),
    ],
)
def test_fs3_wishing_and_concessive_may_not_counted(text, word):
    with ff.measuring("fs3"):
        assert word not in _marked(tier3.hedge_spans, text)


@needs_spacy
def test_fs3_epistemic_may_counted():
    with ff.measuring("fs3"):
        assert "may" in _marked(tier3.hedge_spans, "The new rule may reduce the error rate.")


# ── Other recurring senses that do not soften ────────────────────────────────


@needs_spacy
@pytest.mark.parametrize(
    "text, word",
    [
        # "tend to" + noun = conduce to
        ("Such knowledge tended to a wise conduct in the affairs of life.", "tended"),
        # how it looks to someone else
        ("Not every desire is good, although it appear to a man right and good.", "appear"),
        # "appear" in a time clause = be published
        ("They are not the readers of the hour when it appears; a court decides.", "it appears"),
        # "might just as well" = equally well
        ("A personal God might just as well do things slowly.", "might"),
        # the writer's unrealised ability
        ("I might easily, if the time allowed, multiply my documents.", "might"),
        # a negated comparison is emphatic
        ("Nothing could be more truly thought out.", "could"),
        # archaic "somewhat" = something
        ("Every man has the power to do somewhat unique, and no other.", "somewhat"),
    ],
)
def test_fs3_other_senses_not_counted(text, word):
    with ff.measuring("fs3"):
        assert word not in _marked(tier3.hedge_spans, text)


@needs_spacy
@pytest.mark.parametrize(
    "text, word",
    [
        ("Students tend to agree with the first answer.", "tend"),
        ("The theory appears to be sound.", "appears"),
        ("It might easily happen that the second best is chosen.", "might"),
        ("This could be the reason for the change.", "could"),
        ("The results were somewhat better than expected.", "somewhat"),
        ("Once more the gospel appears to us as having dignity.", "appears"),
    ],
)
def test_fs3_epistemic_senses_still_counted(text, word):
    with ff.measuring("fs3"):
        assert word in _marked(tier3.hedge_spans, text)


# ── without spaCy: word rules only ───────────────────────────────────────────


def test_round5_no_spacy_word_rules(monkeypatch):
    monkeypatch.setattr(TextDoc, "spacy_doc", property(lambda self: None))
    with ff.measuring("fs3"):
        assert "some" in _marked(tier3.hedge_spans, "He stayed some three months.")
        assert "tended" not in _marked(tier3.hedge_spans, "It tended to a wise conduct.")
        assert "might" not in _marked(tier3.hedge_spans, "A God might just as well wait.")
        assert "appear" not in _marked(
            tier3.hedge_spans, "Although it appear to a man right, it is wrong."
        )


# ── v1 and fs2 unchanged ─────────────────────────────────────────────────────

_SAMPLE = (
    "He stayed some three months. It tended to a wise conduct. A God might just as "
    "well wait. Nothing could be more truly thought out. The aims shall be certainly "
    "known. If he wishes to win, he must be loyal. Students often confuse the terms."
)


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_round5_old_measurements_unchanged(measurement, monkeypatch):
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

    for name in ("approximator_spans", "hedge_rejected", "booster_spans"):
        monkeypatch.setattr(stance_v3, name, boom)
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
