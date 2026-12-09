"""FEATURE_SET=3, eighth round: comma_splice_rate and appeal_to_authority_density.

Each case is the shape of a place the Victorian essay and early modern
fiction answer key (validation/habit_accuracy/, items_fs3_fresh8) marked
wrong, reworded into a short sentence, or a real instance the rules must
still count.

Comma splices: both sides must be independent main clauses joined by the
comma alone. Not a splice: a verb of knowing or saying with no object before
the comma ("Mary knew very well, she was ..."), a reporting aside closing the
clause ("..., Anna said."), a relative adverb after the comma ("whereon"), a
bracketed note number read as a subject, "both X and Y" read as a clause, a
preposition left without its object on either side, an archaic "-soever"
subordinator, and "speaking" in a fixed disjunct after "and".

Appeals to authority: a character of a story the paper tells is not an
outside source. Inside a double-quoted turn of speech in a paper with
dialogue, a name that speaks in that dialogue, and a name joined by "and" to
the writer ("between Violet and I") are left out.

Under FEATURE_SET unset / 1 / 2 none of these rules is read.
"""

from __future__ import annotations

import pytest

from original.features import feature_flags as ff
from original.features import prosodic, sources_v3, tier3
from original.features.tier1 import TextDoc

HAS_SPACY = TextDoc("You may go.").spacy_doc is not None
pytestmark = pytest.mark.skipif(not HAS_SPACY, reason="en_core_web_sm not installed")


def _found(fn, text: str, measurement: str = "fs3") -> list[str]:
    with ff.measuring(measurement):
        doc = TextDoc(text)
        return [doc.clean[a:b] for a, b in fn(doc)]


# ── Comma splices ────────────────────────────────────────────────────────────

NOT_SPLICES = [
    # a thinking verb closing the clause before it: a reporting aside
    "It was true, he decided; though the books had told him otherwise.",
    # a verb of knowing with no object: the clause after the comma is its object
    "Mary knew very well, she was not an ordinary girl.",
    # a relative adverb opens a relative clause
    "The bay was a sheet of grey metal, whereon small boats lay idle.",
    # a speaker's name and a saying verb close the clause: a reporting aside
    "He went to live with an old woman in the slums, a very bad old woman Anna said.",
    # a bracketed note number is not a subject
    (
        "The book is useful because, in the passage in which Mr. Harrison [47] asks "
        "that question, it reminds us that culture matters."
    ),
    # "both X and Y" is not a clause
    (
        "The language is not only pleasing to the scholar, but the knowledge serves "
        "to recommend him to his audience, both lay and learned."
    ),
    # a stranded preposition: the phrase before the comma is its object
    "The new rule recently adopted, I do not object to on account of the cost.",
    "Fools have laughed at, wise men scarcely understand them.",
    # an archaic subordinator opens the clause before the comma
    (
        "For howsoever I may have contrived for my peace, my life cannot go on "
        "without strife and trouble."
    ),
    # "and reasonably-speaking," : "and" joins the clauses
    (
        "There are many variables at play and reasonably-speaking, there's no real "
        "way to know the hours."
    ),
]


@pytest.mark.parametrize("text", NOT_SPLICES)
def test_not_a_comma_splice(text):
    assert _found(prosodic.comma_splice_spans, text) == []


SPLICES = [
    "The rain fell all night, the river rose over the banks.",
    "The men worked in silence, the boss watched them closely.",
    "Mary sold the house, Anna bought a farm.",
    "I swam slowly, it seemed like a long swim with the high tide.",
    "Two men came early, three stayed late.",
    # "It is true," at the start of a sentence stays the left clause
    "It is true, I went off secretly; but that was more your fault than mine.",
    "One ball had torn through her right lung, another had shattered the artery.",
]


@pytest.mark.parametrize("text", SPLICES)
def test_comma_splice_counted(text):
    assert len(_found(prosodic.comma_splice_spans, text)) == 1


# ── Appeals to authority ─────────────────────────────────────────────────────

_STORY = (
    '"Where are we going?" Susan asked. "Up the stairs," Edmund said. '
    '"Don"t feel guilty," Susan said. "How did you know?" Edmund began. '
    '"It"s written all over your face, in the words of Aslan "what"s done is done" '
    'besides it will get us out faster," Susan said. "I know," Edmund said. '
    '"I spoke with my brother, Tommen, before the trial. He maintains that Joffrey '
    'could not say who killed him. But Tommen maintains that it was the cup," '
    "said Myrcella. Tywin raised an eyebrow."
)


def test_speech_inside_a_story_turn_is_not_an_appeal():
    assert _found(tier3.authority_spans, _STORY) == []


def test_story_has_dialogue():
    n, names = sources_v3.dialogue_speakers(_STORY)
    assert n >= 5
    assert {"Susan", "Edmund", "Myrcella"} <= names
    assert sources_v3.tells_a_story_with_dialogue(_STORY)


def test_turn_of_speech_skips_apostrophes_typed_as_quotes():
    text = '"I spoke with him. He wasn"t sure. He maintains that it was the cup." Tywin rose.'
    assert sources_v3.in_a_turn_of_speech(text, text.index("maintains"))
    assert not sources_v3.in_a_turn_of_speech(text, text.index("Tywin"))


def test_name_joined_to_the_writer_is_not_a_source():
    text = (
        "Friend Al: my arm feels good again. Violet writes that she can't wait to see "
        "me. It is all off between Violet and I. She wasn't the sort of girl I "
        "suspected. I bet Violet wishes she had not called me a busher."
    )
    assert _found(tier3.authority_spans, text) == []


ESSAY_APPEALS = [
    "Johnson says that this money ought to have gone to the Congreve family.",
    "Aristotle says that the young are drawn to the pursuit of ideas.",
    "The principle cannot be better put than in the words of Emerson: respect the child.",
    "Lord Sunderland, according to Macaulay, once defended himself against a charge.",
    "'General Gordon,' he writes, 'called upon me in his angriest mood.'",
]


@pytest.mark.parametrize("text", ESSAY_APPEALS)
def test_essay_appeal_still_counted(text):
    assert len(_found(tier3.authority_spans, text)) == 1


def test_essay_with_quotations_is_not_a_story():
    text = (
        'Aristotle says, "the young are drawn to ideas." Pope says that "criticism is '
        'rare." Hegel says, "art smiled through its tears." Johnson says that it '
        "ought to have gone to the family."
    )
    assert not sources_v3.tells_a_story_with_dialogue(text)
    assert len(_found(tier3.authority_spans, text)) == 4


# ── v1 / fs2 untouched ───────────────────────────────────────────────────────


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_round8_rules_not_read_outside_fs3(monkeypatch, measurement):
    """v1 and fs2 measure splices and appeals without any of these rules: every
    round-8 helper raises if called, and the whole prosodic and tier 3
    measurements still run."""

    def boom(*_a, **_k):
        raise AssertionError("fs3-only rule read")

    for name in ("_round8_not_two_clauses", "_has_stranded_preposition", "_is_speaking_disjunct"):
        monkeypatch.setattr(prosodic, name, boom)
    for name in ("dialogue_speakers", "tells_a_story_with_dialogue", "in_a_turn_of_speech"):
        monkeypatch.setattr(sources_v3, name, boom)
    for name in ("_first_person", "_across_a_stop"):
        monkeypatch.setattr(tier3, name, boom)
    with ff.measuring(measurement):
        for text in [*NOT_SPLICES, _STORY]:
            doc = TextDoc(text)
            prosodic.extract_prosodic(doc)
            tier3.extract_tier3(doc)
