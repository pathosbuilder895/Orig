"""FEATURE_SET=3, eighth round of stance rules (features/stance_v3.py) and
the speakers-inside-the-work rules for appeals to authority (tier3).

Confidence words are now counted by a whitelist of unmistakable forms (Hyland
2005 boosters; Biber et al. 1999 stance adverbials; Coates 1983 epistemic
"must"): a stance adverb as a sentence adverbial, "it is clear that", "there
is no doubt that", "I am sure that", and "must have" + participle, "must be"
+ -ing or "must be" + complement with a pronoun subject. Everything else is
left out. An appeal to authority whose speaker is a character of the work or
a voice in a first-person story is left out. v1 and fs2 never reach either.
"""

from __future__ import annotations

import pytest

from original.features import feature_flags as ff
from original.features import lexicon_v2, stance_v3, tier3
from original.features.tier1 import TextDoc


def _marked(spans_fn, text: str, measurement: str = "fs3") -> list[str]:
    with ff.measuring(measurement):
        doc = TextDoc(text)
        return [doc.clean[a:b] for a, b in spans_fn(doc)]


@pytest.mark.parametrize(
    "text, word",
    [
        # form 1: sentence adverbials
        ("Clearly, the plan failed.", "Clearly"),
        ("Certainly the author knew the answer.", "Certainly"),
        ("But surely the reader can see the point.", "surely"),
        ("Of course, nobody ever showed up.", "Of course"),
        ("Indeed, the number of deaths has quadrupled.", "Indeed"),
        ("Evidently the plan failed.", "Evidently"),
        ("Most evidently, he was a wretched man.", "evidently"),
        ("She has told me this story many times; clearly it stuck.", "clearly"),
        ("This is clearly wrong.", "clearly"),
        ("He was certainly aware of the danger.", "certainly"),
        ("It will undoubtedly fail in the end.", "undoubtedly"),
        # rules 5: "undoubtedly" never says how a thing is done, so a plain verb
        # after it changes nothing (Biber et al. 1999, 10.2)
        ("They undoubtedly merit the attention of countries.", "undoubtedly"),
        ("The result is obviously a disaster.", "obviously"),
        ("He certainly was.", "certainly"),
        ("This, of course, is wrong.", "of course"),
        ("This idea certainly seems to be the case.", "certainly"),
        ("She saw that I made, as I certainly did, an awkward appearance.", "certainly"),
        ("Prayer, certainly, when the conditions are met, is omnipotent.", "certainly"),
        ("If he is right, then certainly the others were wrong.", "certainly"),
        ("He is no doubt right about the cost.", "no doubt"),
        ("No doubt he came home late.", "No doubt"),
        ("It is without doubt the best account we have.", "without doubt"),
        ("This was plainly a mistake.", "plainly"),
        ("If he is right, the others certainly were wrong.", "certainly"),
        ("He was certainly", "certainly"),
        # form 2
        ("It is clear that he lied.", "is clear"),
        ("It is evident that this could not have been the intention.", "is evident"),
        ("It is certain that the war will end.", "It is certain"),
        ("It is obvious that the plan failed.", "It is obvious"),
        ("There is no doubt that he lied.", "no doubt"),
        ("I am sure that most caregivers are kind.", "sure"),
        # form 3: epistemic "must"
        ("It must have been late when they arrived.", "must"),
        ("He must surely have known the answer.", "must"),
        ("She must be joking.", "must"),
        ("It must be the end of the matter.", "must"),
        ("There must be sin somewhere causing it.", "must"),
        ("This must be the highest good of all.", "must"),
    ],
)
def test_fs3_whitelist_counted(text, word):
    assert _marked(tier3.assertion_spans, text) == [word]


@pytest.mark.parametrize(
    "text",
    [
        # an adverb that may say how an action is done (decision 6)
        "I can clearly demarcate the boundaries of the pen.",
        "Chaucer is able to clearly demonstrate how silly we look.",
        "The reader is unable to clearly decide if there is illness.",
        "He clearly decided to go home.",
        "Thus doth it plainly appear how seldom we weigh our neighbour.",
        "This obviously limits the pool of owners.",
        "We can certainly know nothing of it.",
        "He was evidently tired.",
        "Mrs. Auld evidently felt the force of his remarks.",
        # negated, lowered or graded forms
        "You have almost certainly seen one.",
        "Low fat foods are not necessarily good for you.",
        "These insinuations were so evidently directed against me.",
        "This is a property sometimes clearly present in touch.",
        # words dropped from the list (form 4)
        "This is necessarily true.",
        "The plan will inevitably fail.",
        "That is absolutely false.",
        "There is no question that the plan will fail.",
        # "clear" and "evident" without "that" + clause
        "It is clear whether students meet the benchmarks.",
        "His desire is evident throughout the novel.",
        "One thing is clear: it is a debt.",
        # "must" outside form 3
        "The church must also be intentional about giving.",
        "Their input and output pairs must be exactly the same.",
        "It must be our first duty to see her tomorrow.",
        "Allegory must be unequivocal.",
        "Taylor offers three conclusions that must occur.",
        "If the will is bound, then regeneration must precede faith.",
        "He must certainly arrange for committing me to some one.",
        "The former must be familiar with systems if they are to assist the latter.",
        "He must be able to read the room.",
        "We must be going now.",
        "He argues that there must be choices so that individuals can select plans.",
        "For the critique to function there must be a real gender.",
        "Snow tells Katniss her district must be very proud.",
        # questions, conditions, replies, quoted mentions
        "Is it clearly so?",
        "If he clearly saw it, he would say so.",
        "Certainly.",
        "“Most certainly.”",
        "“Definitely,” he said.",
        "The phrase “of course” is overused.",
        "I have no doubt he came.",
        "There was no doubt about it.",
        "If it must be the end, so be it.",
        "It is most clearly seen in the second act.",
        "Obviously",
        "So it must have.",
        "So it must be.",
        "Do you think there is no doubt that he lied?",
        "Why do you say it is clear that he lied?",
        "Are certainly all of them here?",
    ],
)
def test_fs3_whitelist_not_counted(text):
    assert _marked(tier3.assertion_spans, text) == []


@pytest.mark.parametrize(
    "text, words",
    [
        ("Clearly, the plan failed.", ["Clearly"]),
        ("Certainly the author knew.", ["Certainly"]),
        ("Clearly demarcate the line.", []),
        ("This is clearly a mistake.", ["clearly"]),
        ("This is clearly stated.", []),
        ("It will undoubtedly fail.", ["undoubtedly"]),
        ("We can certainly know nothing.", []),
        ("He certainly was.", ["certainly"]),
        ("He was evidently tired.", []),
        ("It must have been late.", ["must"]),
        ("He must have looked.", ["must"]),
        ("She must be joking.", ["must"]),
        ("We must be going.", []),
        ("It must be the end.", ["must"]),
        ("It must be possible to go.", []),
        ("It must be able.", []),
        ("Allegory must be unequivocal.", []),
        ("He must go.", []),
        ("He must surely have known.", ["must"]),
        ("It must have faith.", []),
    ],
)
def test_no_spacy_word_patterns(text, words):
    """Without a parse every form falls back to a plain word pattern."""
    assert [text[a:b] for a, b in stance_v3.booster_spans(text, None)] == words


def test_fs3_whitelist_reaches_epistemic_ratio():
    with ff.measuring("fs3"):
        doc = TextDoc("The church must also be intentional. Perhaps it is so.")
        assert tier3.assertion_spans(doc) == []
        assert tier3.epistemic_certainty_ratio(doc) == 0.0
        doc = TextDoc("It is clear that he lied. Perhaps it is so.")
        assert tier3.epistemic_certainty_ratio(doc) == 0.5


_NOVEL = (
    "Maggie begins to see the world anew. Both Maggie and Kai are meant to become "
    "the new stars of the story. Maggie says that water is life, and Kai answers her."
)
_POEM = "Within the tale, young Wiglaf rejoins him. Wiglaf explains that they will be wiped out."
_STORY = (
    "I went down to the river. I sat on the bank and I watched the raft. I waited a "
    "long time and I thought about home. When I was fifty yards off, Jim says: “Dah "
    "you goes, Huck.” I said nothing. I looked back and I waved."
)


@pytest.mark.parametrize("text", [_NOVEL, _POEM, _STORY])
def test_fs3_speakers_inside_the_work_not_counted(text):
    assert _marked(tier3.authority_spans, text) == []


def test_fs3_named_thing_before_the_verb_not_counted():
    text = (
        "A healed world could be possible for Dinétah, the existence of capitalism "
        "as a remainder of colonialism suggests that there is no escape."
    )
    assert _marked(tier3.authority_spans, text) == []


@pytest.mark.parametrize(
    "text, word",
    [
        ("Butler argues that the act is unconstitutional.", "argues"),
        ("Nietzsche explains that the student is connected by the ear.", "explains"),
        ("Lin and Huang assert that there are rewards in sharing.", "assert"),
        ("Kovner and Fink both demonstrate that the weak can stand up.", "demonstrate"),
        # a scholar given a full name elsewhere is never a character
        (
            "Maria Cohen and Kai discuss the case. Cohen and Kai are meant to agree. "
            "Cohen argues that the dichotomy misleads.",
            "argues",
        ),
        # a title in front is never a bare name
        ("I went home. I said: “No.” Mr. Wright says, “Often I found her reading.”", "says"),
    ],
)
def test_fs3_sources_still_counted(text, word):
    assert _marked(tier3.authority_spans, text) == [word]


def test_dialogue_tag_needs_a_first_person_story():
    # The same dialogue tag in a paper that tells no story in the first
    # person is left to the earlier rules ("he says" is a speech tag there).
    text = "In the novel, Jim says: “Dah you goes, Huck.” The scene ends there."
    assert _marked(tier3.authority_spans, text) == ["says"]


def test_authority_without_spacy_unchanged(monkeypatch):
    text = "Scholars argue that the plan failed."
    with ff.measuring("fs3"):
        before = [(a, b) for a, b, _ in tier3._authority_places(TextDoc(text))]
    monkeypatch.setattr(TextDoc, "spacy_doc", property(lambda self: None))
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        assert tier3.authority_spans(doc) == [(a, b) for a, b, _ in tier3._authority_places(doc)]
    assert before


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_v1_and_fs2_unchanged(measurement, monkeypatch):
    text = "Clearly, the plan failed. The church must also be intentional. " + _NOVEL

    def boom(*_a, **_k):
        raise AssertionError("eighth round reached outside FEATURE_SET=3")

    monkeypatch.setattr(stance_v3, "booster_spans", boom)
    monkeypatch.setattr(tier3, "_character_of_the_work", boom)
    with ff.measuring(measurement):
        doc = TextDoc(text)
        assert tier3.assertion_spans(doc) == lexicon_v2.assertion_spans(doc)
        tier3.assertion_density(doc)
        tier3.epistemic_certainty_ratio(doc)
        tier3.appeal_to_authority_density(doc)
