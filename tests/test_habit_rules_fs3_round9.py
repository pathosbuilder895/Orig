"""FEATURE_SET=3, ninth round: comma_splice_rate and appeal_to_authority_density.

Rule-by-rule repairs fitted each answer key and missed on the next unread
one (fresh9: splices 25 of 33 right; appeals right in every essay, wrong in
every novel). Both habits now take a general approach instead.

Comma splices: a whitelist of unmistakable splices. A place counts only when
the left clause starts the sentence (or follows a semicolon) after at most an
adverb or "and"/"but"/"yet", each clause opens on a plain subject (a personal
pronoun, a pronoun standing for a noun phrase, "there", or a noun phrase with
no finite verb in it) followed at once by a finite verb or a modal, the left
clause is not a comment clause ("It is true, ..."), the right clause is not a
tag ("..., he decided", "..., Mame was"), no dash, semicolon or ellipsis stands
between the two, and no ", and" goes on to a further item of the same series.

Appeals to authority: a paper that reads as a story (dialogue, or bare
"X says" narration, with few nominalisations, over at least 1,000 words) is
not measured for the habit at all: no places, and the habit is reported
unmeasured (features/opportunity.py).

Under FEATURE_SET unset / 1 / 2 none of these rules is read.
"""

from __future__ import annotations

import pytest

from original.features import feature_flags as ff
from original.features import opportunity, prosodic, sources_v3, tier3
from original.features.norm_v3 import bounds
from original.features.pipeline import extract_raw_and_unmeasured
from original.features.tier1 import TextDoc

HAS_SPACY = TextDoc("You may go.").spacy_doc is not None
needs_spacy = pytest.mark.skipif(not HAS_SPACY, reason="en_core_web_sm not installed")


def _found(fn, text: str) -> list[str]:
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        return [doc.clean[a:b] for a, b in fn(doc)]


# ── Comma splices: what the whitelist still counts ───────────────────────────

SPLICES = [
    "The dog barked, the cat ran.",
    "One ball had torn through her right lung, another had shattered the artery.",
    "Some call it a crime, others call it human.",
    "The first entry is a misdemeanor, the second is a felony.",
    # up to two adverbs between a subject and its verb
    "Her brown hair now almost touched her shoulders, the sides were tied in twists.",
    # "that" opening the sentence is a demonstrative subject
    "That was the worst of it, he could not go back.",
    # a verb of feeling or saying with an object of its own takes no clause
    "He felt numb inside, a cruel kind of coldness was spreading through him.",
    "I repeat the challenge, not a single advantage is derived.",
    # an existential "there" is a subject
    "The children looked around, there was no place to hide.",
    # the left clause may follow a semicolon and "but"
    "Wisdom was admired by the Greeks; but Christ is the true light, it is through him "
    "that wisdom comes.",
    # a short phrase of place opens the left clause, which stays independent.
    # Round 9 left these out for safety; both labellers read the originals as
    # splices (items_fs3 fresh samples, three places), so they count since the
    # 2026-12-23 answer-key repair.
    "In the House of Commons the old groups are strongest, the change is slowest.",
    # "but" closes a series, so a later ", and" adds no item to it
    "Things are more or less divine, states of mind are more or less religious, reactions "
    "are more or less total, but the boundaries are always misty, and it is everywhere a "
    "question of amount and degree.",
]


@needs_spacy
@pytest.mark.parametrize("text", SPLICES)
def test_unmistakable_splice_counted(text):
    assert len(_found(prosodic.comma_splice_spans, text)) == 1


# ── Comma splices: what the whitelist leaves out ─────────────────────────────

NOT_SPLICES = [
    # a comment clause whose "that" was left out (Quirk et al. 1985 §15.54);
    # these were counted before round 9
    "It is true, I went off secretly; but that was more your fault than mine.",
    "It is evident, it could not be done without waging war against the State.",
    # a noun with an article right before a pronoun ("a prince they have ...")
    # could carry the clause as its own: not unmistakable
    "Under a cruel prince they have compassion, they have the plaudits of the people.",
    # a third item closed by ", and", even without its verb: a series (counted
    # before round 9)
    "A thousand motives will excite them thereto, the strength of one man is so unequal to "
    "his wants, and his mind so unfitted for perpetual solitude, that he is soon obliged to "
    "seek assistance.",
    "The mother had a green stem, the first cross had a purple stem, and the second cross "
    "a white one.",
    # the parse puts a finite verb inside the right subject: not unmistakable
    # (counted before round 9)
    "The country was split into two sides, the north controlled one half and the south "
    "controlled the other.",
    # a capitalised common noun after the comma: a full stop was lost
    "McBane wanted a place in the club, Whites of lower standing had to devise many ways.",
    # a verb of knowing with no object before the comma
    "I knew, he was lying to me.",
    # a tag after the comma
    "The rain had stopped by noon, he thought.",
    "She was a good woman, Mame was.",
    # a fronted object: the left clause does not open on its subject
    "Every moment they spend here, they lose a little more.",
    # an inverted left clause
    "No only is he without support, he is close to the enemy.",
]


@needs_spacy
@pytest.mark.parametrize("text", NOT_SPLICES)
def test_not_an_unmistakable_splice(text):
    assert _found(prosodic.comma_splice_spans, text) == []


@needs_spacy
def test_splice_rate_counts_only_whitelisted_places():
    text = " ".join(SPLICES + NOT_SPLICES)
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        n = len(prosodic.comma_splice_spans(doc))
        assert n == len(SPLICES)
        assert prosodic._comma_splice_rate(doc) == pytest.approx(
            min(n / doc.sentence_count * 100 / 30.0, 1.0)
        )


# ── Appeals to authority: a paper that reads as a story ──────────────────────

_DIALOGUE_BLOCK = (
    '"Where are we going?" Susan asked. "Up the stairs," Edmund said. '
    "She ran to the door and looked out at the rain. "
    '"Hatch says that the play was good," she said. "Then we go," he said. '
    "They waited by the window until the car came round the corner. "
    '"I never saw a night like it," Edmund said. "Nor I," said Susan. '
)
_SAYS_BLOCK = (
    "Well Al the old man come up to me and says Jack you are going to the big league. "
    "He says We are not getting what you are worth but go up there and show them. "
    "So I says I would do the best I could. Then Hatch says that the play was good "
    "and the Missus says we will go Tuesday. So I says all right and we went home. "
)
_ESSAY_DIALOGUE_BLOCK = (
    '"What is the true foundation of happiness?" she asked. "The contemplation of '
    'the highest good," I answered, "and the recognition of its perfection." '
    '"Then the distribution of fortune is no impediment," she said. "The acquisition of '
    'possessions brings anxiety and the expectation of loss." Hatch says that the '
    "consideration of providence requires an examination of the relation between "
    "necessity and the freedom of the intelligence. "
)


def _repeat(block: str, words: int) -> str:
    n = words // len(block.split()) + 1
    return " ".join([block] * n)


STORY_DIALOGUE = _repeat(_DIALOGUE_BLOCK, 1100)
STORY_SAYS = _repeat(_SAYS_BLOCK, 1100)
ESSAY_WITH_DIALOGUE = _repeat(_ESSAY_DIALOGUE_BLOCK, 1100)
SHORT_STORY = _repeat(_DIALOGUE_BLOCK, 600)


@pytest.mark.parametrize("text", [STORY_DIALOGUE, STORY_SAYS])
def test_story_is_recognised(text):
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        assert doc.word_count >= sources_v3.STORY_MIN_WORDS
        assert sources_v3.reads_as_a_story(doc)


def test_essay_with_dialogue_is_not_a_story():
    """Dialogue in a paper of argument (Boethius, Plato) comes with many
    nominalisations, the sign of expository prose."""
    with ff.measuring("fs3"):
        doc = TextDoc(ESSAY_WITH_DIALOGUE)
        e = sources_v3.story_evidence(doc)
        assert e["dialogue_share"] >= sources_v3.STORY_MIN_DIALOGUE_SHARE
        assert e["nominals_per_1000"] > sources_v3.STORY_MAX_NOMINALS_DIALOGUE
        assert not sources_v3.reads_as_a_story(doc)


def test_short_paper_is_not_judged():
    with ff.measuring("fs3"):
        doc = TextDoc(SHORT_STORY)
        assert doc.word_count < sources_v3.STORY_MIN_WORDS
        assert not sources_v3.reads_as_a_story(doc)


@pytest.mark.parametrize("text", [STORY_DIALOGUE, STORY_SAYS])
def test_story_has_no_authority_places(text):
    assert _found(tier3.authority_spans, text) == []


@needs_spacy
def test_essay_appeal_still_counted_beside_a_story_test():
    text = "Johnson says that this money ought to have gone to the Congreve family. " + _repeat(
        "The distribution of property and the regulation of commerce require the "
        "consideration of the institution of government and its organisation. ",
        1100,
    )
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        assert not sources_v3.reads_as_a_story(doc)
        assert tier3.authority_opportunities(doc) == doc.word_count
    assert len(_found(tier3.authority_spans, text)) == 1


@pytest.mark.parametrize("text", [STORY_DIALOGUE, STORY_SAYS])
def test_story_reports_the_habit_unmeasured(text):
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        assert tier3.authority_opportunities(doc) == 0
        assert "appeal_to_authority_density" in opportunity.OPPORTUNITY_FEATURES
        assert "appeal_to_authority_density" in opportunity.below_floor(
            opportunity.opportunity_counts(text)
        )
        raw, unmeasured = extract_raw_and_unmeasured(text)
        lo, hi = bounds("appeal_to_authority_density")
    assert "appeal_to_authority_density" in unmeasured
    assert raw["appeal_to_authority_density"] == pytest.approx((lo + hi) / 2)


def test_essay_reports_the_habit_measured():
    text = ESSAY_WITH_DIALOGUE
    with ff.measuring("fs3"):
        _, unmeasured = extract_raw_and_unmeasured(text)
    assert "appeal_to_authority_density" not in unmeasured


# ── v1 / fs2 untouched ───────────────────────────────────────────────────────


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_round9_rules_not_read_outside_fs3(monkeypatch, measurement):
    """v1 and fs2 measure splices and appeals without any round-9 rule: every
    round-9 helper raises if called, the whole prosodic and tier 3
    measurements still run, the habit is not in the opportunity registry and
    nothing is reported unmeasured."""

    def boom(*_a, **_k):
        raise AssertionError("fs3-only rule read")

    for name in ("_unmistakable_splice", "_plain_subject", "_series_goes_on"):
        monkeypatch.setattr(prosodic, name, boom)
    for name in ("reads_as_a_story", "story_evidence"):
        monkeypatch.setattr(sources_v3, name, boom)
    monkeypatch.setattr(tier3, "authority_opportunities", boom)
    with ff.measuring(measurement):
        assert "appeal_to_authority_density" not in opportunity.OPPORTUNITY_FEATURES
        for text in [*NOT_SPLICES, STORY_DIALOGUE, STORY_SAYS]:
            doc = TextDoc(text)
            prosodic.extract_prosodic(doc)
            tier3.extract_tier3(doc)
            opportunity.opportunity_counts(text)
        _, unmeasured = extract_raw_and_unmeasured(STORY_SAYS)
    assert unmeasured == frozenset()
