"""FEATURE_SET=3 linking words and paragraph openings, round 3.

Round 3 follows the kinds of place the answer key (validation/habit_accuracy)
still labelled wrong after round 2: a linking word counts only where it links
two clauses or sentences (Halliday & Hasan 1976, ch. 5), and a paragraph
opening counts only for a prose paragraph of two or more sentences that opens
with a clause (Braddock 1974 on topic sentences; Labov & Waletzky 1967 on
narrative clauses). Every sentence below is worked by hand: what counts, what
does not. The old measurements (FEATURE_SET unset, 1 or 2) must not move.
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
    # additive: "also" / "as well" focusing a noun at the end of its clause
    ("It furnishes others an argument to have postponement also.", "additive", []),
    ("He was our doctor of medicine, and doctor of divinity as well.", "additive", []),
    ("He came home late, and he was tired as well.", "additive", ["as well"]),
    ("See also the last Appendix to the Report.", "additive", []),
    ("He rented the place, as also the hands that tilled it.", "additive", []),
    ("The colonel also kept a splendid riding equipage.", "additive", ["also"]),
    # additive: comparison inside one clause
    ("Christ received His equipment in the same way that we receive ours.", "additive", []),
    ("They were treated in the same way.", "additive", []),
    ("In the same way, the Senate may refuse.", "additive", ["In the same way"]),
    # additive: "besides" after a verb means "other things"
    ("All who are not saved, whatever they may know besides, know nothing.", "additive", []),
    ("I was too young; besides, I wished to learn to write.", "additive", ["besides"]),
    # additive: "in addition to" inside a phrase
    ("Check the laws of your country in addition to the terms.", "additive", []),
    ("And, in addition to his coarseness, he was cruel.", "additive", ["in addition"]),
    # adversative: "not X but Y" with no clause of its own after "but"
    (
        "It was not the April shower that did it, or the May sunshine, but the rough "
        "wind shaking the tree.",
        "adversative",
        [],
    ),
    (
        "A Christian life is not one governed by rules without us, but led by a Person within us.",
        "adversative",
        [],
    ),
    ("I did not go, but he did.", "adversative", ["but"]),
    (
        "He does not regard it so, but neither does it regard any polity as fixed.",
        "adversative",
        ["but"],
    ),
    (
        "This does not entail that the saints pray not, but that the believer has no warrant.",
        "adversative",
        ["but"],
    ),
    # adversative: "while" opening a progressive clause gives a time
    ("And while she was sitting there, what happened?", "adversative", []),
    ("He starved us, while she was cramming her own.", "adversative", ["while"]),
    # adversative: "but" meaning only / except / were it not for
    ("Yet, let but his own temper be stirred, and he will go far.", "adversative", ["Yet"]),
    ("She could do very little but bear heavy burdens.", "adversative", []),
    (
        "I wished myself dead; and but for the hope of being free, I should have died.",
        "adversative",
        [],
    ),
    # adversative: "though" between two adjectives
    ("Things which had the desired though unexpected effect.", "adversative", []),
    ("The old man, though lame, was no sluggard.", "adversative", ["though"]),
    # temporal: "Then" meaning "in that case"
    ("Then let the country give us a hundred thousand new troops.", "temporal", []),
    ('"Then you do not expect that there will be any good result."', "temporal", []),
    ("Then would my task be light.", "temporal", []),
    ("Then, again, if the purposes are to govern, the meaning follows.", "temporal", []),
    ("Then he rose.", "temporal", ["Then"]),
    ("Then he says to his master that he is sorry.", "temporal", ["Then"]),
    # temporal: "then" inside one to-infinitive phrase
    (
        "It is not for us to pick out some field and then ask the Spirit to qualify us.",
        "temporal",
        [],
    ),
    ("Shall we not take it, and keep it, and then pass it on?", "temporal", ["then"]),
    # temporal: "at first" before a noun; "afterwards" before an appositive
    ("At first view, it might seem not to square with the theory.", "temporal", []),
    ("At first the plan worked well.", "temporal", ["At first"]),
    ("It came from the princess, afterwards Queen Anne, by settlement.", "temporal", []),
    ("To sum up, the debt is paid.", "temporal", ["To sum up"]),
    ("From hence it is easy to sum up the value of the navy.", "temporal", []),
]


@pytest.mark.usefixtures("fs3")
@needs_spacy
@pytest.mark.parametrize("text,category,expected", MARKERS)
def test_round3_marker_places(text, category, expected):
    assert _markers(text, category) == expected


@pytest.mark.usefixtures("fs3")
@needs_spacy
@pytest.mark.parametrize(
    "text",
    [
        "Then let the country give us a hundred thousand new troops.",
        "Then would my task be light.",
    ],
)
def test_round3_then_in_that_case_is_causal(text):
    assert _markers(text, "causal") == ["Then"]
    assert _transitions(text) == ["Then"]


TRANSITIONS = [
    ("Only for this reason, that he is joined to the Lord.", []),
    ("For this reason, the Senate was given the power.", ["For this reason"]),
    ("They are judicial acts, not indeed concerning single persons, but large bodies.", []),
    ("The thought of owning trowsers was great, indeed.", []),
    ("A pretty business indeed for a man to be paid so much.", []),
    ("Many, indeed, were deceived.", ["indeed"]),
    ("It has indeed happened that such governments failed.", ["indeed"]),
    ("Even a matter of course needs a rule.", []),
    ("What need is there of proof to illustrate a position?", []),
    ("To illustrate, consider the case of Holland.", ["To illustrate"]),
    ("It is not for us to pick out some field and then ask the Spirit to qualify us.", []),
    ("Then you do not expect, of course, that he will come.", ["Then", "of course"]),
]


@pytest.mark.usefixtures("fs3")
@needs_spacy
@pytest.mark.parametrize("text,expected", TRANSITIONS)
def test_round3_transition_places(text, expected):
    assert _transitions(text) == expected


@pytest.mark.usefixtures("fs3", "no_spacy")
@pytest.mark.parametrize(
    "text,category,expected",
    [
        ("All who are not saved, whatever they may know besides, know nothing.", "additive", []),
        ("Besides, it is well known.", "additive", ["Besides"]),
        ("Check the laws of your country in addition to the terms.", "additive", []),
        ("It furnishes others an argument to have postponement also.", "additive", []),
        ("Then let the country give us troops.", "temporal", []),
        ("Then we must go.", "temporal", []),
        ("Then he rose.", "temporal", ["Then"]),
        ("While she was sitting there, the house fell.", "adversative", []),
        ("From hence it is easy to sum up the value.", "temporal", []),
    ],
)
def test_round3_fallback_without_spacy(text, category, expected):
    assert _markers(text, category) == expected


# ── Paragraph openings ───────────────────────────────────────────────────────


@pytest.mark.usefixtures("fs3")
@pytest.mark.parametrize(
    "block",
    [
        # one sentence, however long and well formed: no rest to develop
        "The more attentively I consider the reasons which appear to have given birth to "
        "this opinion, the more I become convinced that they are cogent and conclusive.",
        # an enumerator split off as a sentence
        "First. As to the mode of appointing the judges, this is the same as before.",
        # a lead-in ending in a colon, "viz." or a scripture reference
        "The manner of constituting it seems to embrace these several objects: "
        "The mode of appointing the judges is first.",
        "I proceed now to the second head, viz. Which is the easiest plan to adopt.",
        "The Apostle Paul writes in Rom. viii. The whole creation groaneth and travaileth "
        "in pain together until now.",
    ],
)
def test_round3_blocks_left_out(block):
    doc = TextDoc(block)
    assert tier2.paragraph_topic_flags(doc) == [None]
    assert tier2.paragraph_topic_position(doc) == 0.5


@pytest.mark.usefixtures("fs3")
@needs_spacy
@pytest.mark.parametrize(
    "block",
    [
        # no finite verb: a list item
        "Captain Silas H. Stringharn, now on the retired list, for distinguished services "
        "in the capture of Forts Hatteras and Clark. He served with honour.",
        # a story told in the first person
        "Not long after, one Sunday night I saw another man sitting in the gallery. He "
        "looked at me and smiled.",
        # a past-tense opening followed by he / she in the past: a story
        "The valet seemed to disapprove of this levity. He shook his head and replaced "
        "the figure on the mantelpiece.",
    ],
)
def test_round3_fragments_and_stories_left_out(block):
    assert tier2.paragraph_topic_flags(TextDoc(block)) == [None]


@pytest.mark.usefixtures("fs3")
@needs_spacy
@pytest.mark.parametrize(
    "block",
    [
        "Divine grace is sovereign. It does not wait on the will. It goes before it.",
        "In my last number I argued that the States would keep their authority. This leaves "
        "open to them the greatest part of the revenue.",
        "Territorial disputes have at all times been one of the most fertile sources of "
        "hostility among nations. Perhaps the greatest part of the wars arose from them.",
        "Let each colony be divided into six districts. Each district shall send delegates.",
    ],
)
def test_round3_prose_paragraphs_still_counted(block):
    # counted: True or False by the content-word rule, never left out (None)
    assert tier2.paragraph_topic_flags(TextDoc(block))[0] is not None


@pytest.mark.usefixtures("fs3")
@needs_spacy
def test_round3_quoted_places_match_the_counts():
    """The evidence page quotes from the same span functions the counts use."""
    text = (
        "Divine grace is sovereign. It does not wait on the will. It goes before it.\n\n"
        "The more attentively I consider the reasons, the more I become convinced.\n\n"
        "Then let the country give us troops. It is not for us to pick out some field and "
        "then ask the Spirit to qualify us. I did not go, but he did. Many, indeed, were "
        "deceived; besides, it was late."
    )
    doc = TextDoc(text)
    flags = tier2.paragraph_topic_flags(doc)
    assert flags == [True, None, True]
    opening = ev.read_paper(text, "paragraph_topic_position")
    assert opening is not None and opening.places is not None
    assert len(opening.places) == sum(1 for f in flags if f)
    links = ev.read_paper(text, "transition_density")
    assert links is not None and links.places is not None
    quoted = sorted(text[p.start : p.end] for p in links.places)
    assert quoted == sorted(_transitions(text)) == ["Then", "besides", "but", "indeed"]


# ── Old measurements unchanged ───────────────────────────────────────────────

OLD_TEXT = (
    "All who are not saved, whatever they may know besides, know nothing. "
    "It was not the April shower, but the rough wind shaking the tree. "
    "And while she was sitting there, the house fell. "
    "Then let the country give us troops. At first view it seems odd. "
    "It furnishes an argument to have postponement also.\n\n"
    "The more attentively I consider the reasons, the more I become convinced.\n\n"
    "First.\n\n"
    "Not long after, one Sunday night I saw another man sitting in the gallery. He "
    "looked at me and smiled."
)


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_round3_old_measurements_unchanged(measurement):
    """The round-3 rules live in ``_link_v3`` and the FEATURE_SET=3 paragraph
    flags only: v1 and fs2 still count the places the answer key rejects."""
    with ff.measuring(measurement):
        doc = TextDoc(OLD_TEXT)
        found = {m for m, _ in tier2._find_discourse_markers(doc.clean)}
        assert {"besides", "but", "while", "then", "also"} <= found
        expected = sum(1 for p in doc.paragraphs if tier2._paragraph_fronted(p)) / len(
            doc.paragraphs
        )
        assert tier2.paragraph_topic_position(doc) == expected


@pytest.mark.parametrize(
    "measurement,transitions_per_100",
    [("v1", 7.954545454545454), ("fs2", 6.8181818181818175)],
)
def test_round3_old_values_pinned(measurement, transitions_per_100):
    """The values the code before round 3 gives for ``OLD_TEXT`` (computed from
    the committed tree), so a round-3 rule leaking into v1 or fs2 shows."""
    with ff.measuring(measurement):
        values = tier2.extract_tier2(TextDoc(OLD_TEXT))
    assert values["additive_ratio"] == pytest.approx(1 / 3, abs=0)
    assert values["adversative_ratio"] == pytest.approx(1 / 3, abs=0)
    assert values["temporal_ratio"] == pytest.approx(1 / 3, abs=0)
    assert values["transition_density"] == transitions_per_100
    assert values["paragraph_topic_position"] == 0.75
