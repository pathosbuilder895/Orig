"""Which words the noun, verb, adjective and adverb habits count (FEATURE_SET=3)."""

from __future__ import annotations

import pytest

from original.features import feature_flags, tier5, word_class_v3
from original.features.tier1 import TextDoc

pytest.importorskip("en_core_web_sm")


def _counted(text: str) -> dict[str, list[str]]:
    with feature_flags.measuring("fs3"):
        doc = TextDoc(text).spacy_doc
        return {
            "noun": [t.text for t in doc if tier5._noun_or_verb(t) == "NOUN"],
            "verb": [t.text for t in doc if tier5._noun_or_verb(t) == "VERB"],
            "adj": [t.text for t in doc if tier5._is_word(t) and tier5._is_descriptive(t)],
            "adv": [t.text for t in doc if tier5._is_word(t) and tier5._is_adverb(t)],
        }


@pytest.mark.parametrize(
    "text, adverbs",
    [
        ("He invited friends as well as neighbors.", []),
        ("He came, even though it was late.", []),
        ("As soon as he left, she cried.", []),
        ("She chose tea rather than coffee.", []),
        ("It rained, so we stayed.", []),
        ("Of course the plan failed.", []),
        # The same words used as adverbs still count.
        ("She sings well.", ["well"]),
        ("Even the teacher laughed.", ["Even"]),
        ("The room was so quiet.", ["so"]),
        ("He stayed as long as he could, very quietly.", ["very", "quietly"]),
    ],
)
def test_connectives_are_not_adverbs(text, adverbs):
    assert _counted(text)["adv"] == adverbs


def test_alone_after_left_describes_the_person():
    counted = _counted("The child was left alone.")
    assert counted["adv"] == [] and counted["adj"] == ["alone"]
    assert _counted("Faith alone saves.")["adj"] == []


def test_nouns_tagged_as_adjectives_are_nouns():
    for text, word in (
        ("This traces the evolution of ritual in the church.", "ritual"),
        ("My bunkmate snored.", "bunkmate"),
        ("The lantern flickers, she knows.", "lantern"),
        ("She looked down at her instrument panel.", "instrument"),
    ):
        counted = _counted(text)
        assert word in counted["noun"] and word not in counted["adj"], text


def test_a_name_is_not_an_adjective():
    counted = _counted("In the novel, Ifemelu moves to America.")
    assert "Ifemelu" not in counted["adj"] + counted["noun"]


def test_describing_words_stay_adjectives():
    counted = _counted("The rich help the poor. The day was fun.")
    assert counted["adj"] == ["rich", "poor", "fun"]


@pytest.mark.parametrize(
    "text, verb",
    [
        ("This results in poverty.", "results"),
        ("Simon Belmont hunts through a vast castle for the count.", "hunts"),
        ("The daily prayer of the Church sanctifies the entire day.", "sanctifies"),
        ("The wind bloweth where it listeth.", "bloweth"),
    ],
)
def test_verbs_tagged_as_nouns_are_verbs(text, verb):
    counted = _counted(text)
    assert verb in counted["verb"] and verb not in counted["noun"]


def test_plural_nouns_stay_nouns():
    text = "Put the M cups in the closet. By this means the listeners consider them martyrs."
    assert _counted(text)["noun"] == ["cups", "closet", "means", "listeners", "martyrs"]


def test_nouns_tagged_as_verbs_are_nouns():
    text = "They believe that vampires really exist. This is field work rather than academia."
    counted = _counted(text)
    assert {"vampires", "academia"} <= set(counted["noun"])
    assert counted["verb"] == ["believe", "exist"]


def test_forms_of_be_and_prepositions_are_not_verbs():
    text = "There is a map. I'm tired. According to him, many left, including his sister."
    assert _counted(text)["verb"] == ["left"]


def test_marks_numbers_pronouns_and_prefixes_are_no_class():
    counted = _counted("On the 13th, 40% of others used a non-violent method at 5 p.m. today.")
    every = [w for words in counted.values() for w in words]
    assert not {"13th", "%", "others", "non", "p.m."} & set(every)
    assert counted["adj"] == ["violent"]


def test_the_parse_is_left_alone():
    with feature_flags.measuring("fs3"):
        doc = TextDoc("This results in poverty, as well as ritual.").spacy_doc
        before = [(t.pos_, t.tag_, t.dep_) for t in doc]
        first = word_class_v3.word_classes(doc)
        assert [(t.pos_, t.tag_, t.dep_) for t in doc] == before
        assert word_class_v3.word_classes(doc) is first


def test_without_word_lists_the_tags_stand(monkeypatch):
    monkeypatch.setattr(word_class_v3, "_word_lists", lambda: None)
    counted = _counted("This results in poverty, as well as sorrow.")
    assert "results" in counted["noun"] and counted["adv"] == []


def test_word_lists_missing_from_the_model(monkeypatch):
    from original.features import spacy_model, word_forms

    def fail():
        raise OSError("no model")

    word_forms.word_tables.cache_clear()
    monkeypatch.setattr(spacy_model, "shared_nlp", fail)
    try:
        assert word_class_v3._word_lists() is None
    finally:
        word_forms.word_tables.cache_clear()
    assert word_class_v3._listed("notebook", None, {}) == frozenset()


def test_the_default_measurement_reads_the_tags_as_before():
    doc = TextDoc("He came, as well as others, even though it was late.")
    tags = [t.pos_ for t in doc.spacy_doc]
    assert tier5.adverb_rate(doc) == pytest.approx(tags.count("ADV") / len(tags) * 100)


#: Places from real papers where the model's own tag is wrong or could mislead:
#: (sentence, word, the class it counts as, or None for no class).
PLACES = [
    ("In general terms, the plan worked.", "general", "ADJ"),
    ("He made progress in general.", "general", None),
    ("So, we went home early.", "So", None),
    ("Amtrak has stops in Maine.", "stops", "NOUN"),
    ("The class believes that wives obey.", "wives", "NOUN"),
    ("This people is proud.", "people", "NOUN"),
    ("This all results in improved driving dynamics.", "results", "VERB"),
    ("A NATO coalition intervenes in the war.", "intervenes", "VERB"),
    ("He made amends therefor and gave the reasons therefor.", "therefor", "ADV"),
    ("I leisured in the tropical breezes of the sea.", "leisured", "VERB"),
    ("I was given a fair chance to showcase these abilities.", "showcase", "VERB"),
    ("But as he is solely dedicated to him he quickly losses interest.", "losses", "VERB"),
    ("At this price point and its uses its considered a luxury.", "uses", "NOUN"),
    ("Issues in them are more susceptible to arrest.", "arrest", "NOUN"),
    ("We have some conflicts between bodies and states subservient to them.", "subservient", "ADJ"),
    ("I herewith return to your body.", "herewith", "ADV"),
    ("It involves paying less in salaries.", "less", None),
    ("It could not be less.", "less", "ADJ"),
    ("He was burned in a ritual.", "ritual", "NOUN"),
    ("The students range from moderate to severe.", "moderate", "ADJ"),
    ("A Moldovan official spoke of ecclesial life.", "ecclesial", "ADJ"),
    ("I learned from her incredibly scholarship.", "incredibly", "ADV"),
    ("They saw the numbers of an Arab man and climb.", "Arab", "ADJ"),
    ("Those who profess faith are few.", "profess", "VERB"),
    ("Reading involves more than a smooth voice.", "more", None),
    ("Her well-being matters.", "well", None),
    ("We post brand news online.", "online", "ADV"),
    ("Can a person be treated with contumely?", "contumely", "NOUN"),
    ("He was no coward, morally or physically.", "coward", "NOUN"),
    ("They re-elected him.", "re", None),
    ("They want to live and detox in peace.", "detox", "VERB"),
    ("He tends and guards the gate.", "guards", "VERB"),
]


@pytest.mark.parametrize("text, word, expected", PLACES)
def test_places(text, word, expected):
    with feature_flags.measuring("fs3"):
        doc = TextDoc(text).spacy_doc
        got = [
            c for t, c in zip(doc, word_class_v3.word_classes(doc), strict=True) if t.text == word
        ]
    assert got and got[-1] == expected


def _tagged(rows):
    """A parse written by hand: (word, class, tag, relation, head)."""
    from spacy.tokens import Doc

    from original.features.spacy_model import shared_nlp

    words, pos, tags, deps, heads = zip(*rows, strict=True)
    return Doc(
        shared_nlp().vocab,
        words=list(words),
        pos=list(pos),
        tags=list(tags),
        deps=list(deps),
        heads=list(heads),
    )


SHE = ("She", "PRON", "PRP", "nsubj", 1)


@pytest.mark.parametrize(
    "rows, at, expected",
    [
        # A verb form with no verb sense in the lists.
        ([SHE, ("notebook", "VERB", "VB", "ROOT", 1)], 1, "VERB"),
        ([("My", "PRON", "PRP$", "poss", 1), ("notebook", "VERB", "VB", "ROOT", 1)], 1, "NOUN"),
        ([("A", "DET", "DT", "det", 1), ("walk", "VERB", "VB", "ROOT", 1)], 1, "NOUN"),
        ([("quickly", "VERB", "VB", "ROOT", 0)], 0, "ADV"),
        # Adjective tags.
        ([("statistics", "NOUN", "NNS", "nsubj", 1), ("climb", "ADJ", "JJ", "ROOT", 1)], 1, "VERB"),
        ([("a", "DET", "DT", "det", 1), ("webinar", "ADJ", "JJ", "ROOT", 1)], 1, "ADJ"),
        ([("a", "DET", "DT", "det", 1), ("webinar", "ADJ", "JJ", "attr", 1)], 1, "NOUN"),
        ([("in", "ADP", "IN", "ROOT", 0), ("Moldovan", "ADJ", "JJ", "pobj", 0)], 1, "ADJ"),
        ([("in", "ADP", "IN", "ROOT", 0), ("Ifemelu", "ADJ", "JJ", "pobj", 0)], 1, None),
        ([("a", "DET", "DT", "det", 2), ("humanoid", "ADJ", "JJ", "amod", 2),
          ("robot", "NOUN", "NN", "ROOT", 2)], 1, "ADJ"),
        ([("the", "DET", "DT", "det", 2), ("manacled", "ADJ", "JJ", "amod", 2),
          ("men", "NOUN", "NNS", "ROOT", 2)], 1, "ADJ"),
        ([("doubtless", "ADJ", "JJ", "ROOT", 0)], 0, "ADV"),
        # Adverb tags.
        ([("with", "ADP", "IN", "ROOT", 0), ("contumely", "ADV", "RB", "pobj", 0)], 1, "NOUN"),
        ([("unfriendly", "ADV", "RB", "ROOT", 0)], 0, "ADJ"),
        ([("involves", "VERB", "VBZ", "ROOT", 0), ("more", "ADV", "RBR", "dobj", 0),
          ("than", "ADP", "IN", "prep", 1)], 1, None),
        # Noun tags.
        ([("a", "DET", "DT", "det", 1), ("physical", "NOUN", "NN", "ROOT", 1)], 1, "NOUN"),
        ([("sinless", "NOUN", "NN", "ROOT", 0)], 0, "ADJ"),
        ([("therefor", "NOUN", "NN", "ROOT", 0)], 0, "ADV"),
        ([("offer", "NOUN", "NN", "ROOT", 0), ("to", "PART", "TO", "aux", 2),
          ("mentor", "NOUN", "NN", "acl", 0)], 2, "VERB"),
        ([("rows", "NOUN", "NNS", "ROOT", 0), ("Algerians", "PROPN", "NNPS", "nsubj", 2),
          ("face", "NOUN", "NN", "relcl", 0)], 2, "VERB"),
        ([("images", "NOUN", "NNS", "nsubj", 2), ("did", "AUX", "VBD", "aux", 2),
          ("load", "NOUN", "NN", "ROOT", 2)], 2, "VERB"),
        ([("NATO", "PROPN", "NNP", "compound", 1), ("coalition", "NOUN", "NN", "ROOT", 1),
          ("intervenes", "NOUN", "NNS", "dobj", 1)], 2, "VERB"),
        ([("we", "PRON", "PRP", "nsubj", 1), ("commence", "NOUN", "NN", "ROOT", 1)], 1, "VERB"),
        ([("iridescent", "NOUN", "NN", "compound", 1), ("clip", "NOUN", "NN", "ROOT", 1)],
         0, "ADJ"),
        ([("in", "ADP", "IN", "ROOT", 0), ("a", "DET", "DT", "det", 2),
          ("ritual", "ADJ", "JJ", "pobj", 0)], 2, "NOUN"),
        ([("find", "VERB", "VB", "ROOT", 0), ("ritual", "ADJ", "JJ", "dobj", 0)], 1, "ADJ"),
        ([("in", "ADP", "IN", "ROOT", 0), ("Nuerian", "ADJ", "JJ", "pobj", 0)], 1, "ADJ"),
        ([("in", "ADP", "IN", "ROOT", 0), ("Nueran", "ADJ", "JJ", "pobj", 0)], 1, "ADJ"),
        ([("So", "ADV", "RB", "advmod", 2), (",", "PUNCT", ",", "punct", 2),
          ("go", "VERB", "VB", "ROOT", 2)], 0, None),
        # A word the paper mostly uses as a name.
        ([("More", "PROPN", "NNP", "ROOT", 0), ("More", "PROPN", "NNP", "appos", 0),
          ("More", "ADV", "RBR", "advmod", 0)], 2, None),
        ([("Pelagian", "PROPN", "NNP", "ROOT", 0), ("Pelagian", "PROPN", "NNP", "appos", 0),
          ("Pelagian", "ADJ", "JJ", "amod", 0)], 2, "ADJ"),
        # Joined verbs.
        ([("to", "PART", "TO", "aux", 1), ("live", "VERB", "VB", "ROOT", 1),
          ("and", "CCONJ", "CC", "cc", 1), ("work", "NOUN", "NN", "conj", 1)], 3, "VERB"),
        ([SHE, ("thinks", "VERB", "VBZ", "ROOT", 1), ("and", "CCONJ", "CC", "cc", 1),
          ("acts", "NOUN", "NNS", "conj", 1)], 3, "VERB"),
        ([SHE, ("sells", "VERB", "VBZ", "ROOT", 1), ("and", "CCONJ", "CC", "cc", 1),
          ("the", "DET", "DT", "det", 4), ("acts", "NOUN", "NNS", "conj", 1)], 4, "NOUN"),
        ([("cakes", "NOUN", "NNS", "ROOT", 0), ("and", "CCONJ", "CC", "cc", 0),
          ("walks", "NOUN", "NNS", "conj", 0)], 2, "NOUN"),
        ([SHE, ("thinks", "VERB", "VBZ", "ROOT", 1), ("and", "CCONJ", "CC", "cc", 1),
          ("cookies", "NOUN", "NNS", "conj", 1)], 3, "NOUN"),
    ],
)  # fmt: skip
def test_hand_tagged_places(rows, at, expected):
    assert word_class_v3.word_classes(_tagged(rows))[at] == expected


@pytest.mark.parametrize(
    "rows, at, expected",
    [
        # "The story centers on loss." with no other verb in the sentence.
        ([("The", "DET", "DT", "det", 2), ("story", "NOUN", "NN", "compound", 2),
          ("centers", "NOUN", "NNS", "ROOT", 2), ("on", "ADP", "IN", "prep", 2),
          ("loss", "NOUN", "NN", "pobj", 3), (".", "PUNCT", ".", "punct", 2)], 2, "VERB"),
        # A heading has no article and no full stop.
        ([("Web", "NOUN", "NN", "compound", 1), ("updates", "NOUN", "NNS", "ROOT", 1),
          ("to", "ADP", "IN", "prep", 1), ("sites", "NOUN", "NNS", "pobj", 2)], 1, "NOUN"),
        ([("Web", "NOUN", "NN", "compound", 1), ("updates", "NOUN", "NNS", "ROOT", 1),
          ("to", "ADP", "IN", "prep", 1), ("sites", "NOUN", "NNS", "pobj", 2),
          (".", "PUNCT", ".", "punct", 1)], 1, "NOUN"),
        ([("those", "DET", "DT", "det", 2), ("car", "NOUN", "NN", "compound", 2),
          ("parts", "NOUN", "NNS", "ROOT", 2), ("on", "ADP", "IN", "prep", 2),
          (".", "PUNCT", ".", "punct", 2)], 2, "NOUN"),
        ([("mass", "NOUN", "NN", "compound", 1), ("forms", "NOUN", "NNS", "ROOT", 1),
          ("the", "DET", "DT", "det", 3), ("people", "NOUN", "NNS", "dobj", 1),
          (".", "PUNCT", ".", "punct", 1)], 1, "VERB"),
        ([("see", "VERB", "VB", "ROOT", 0), ("car", "NOUN", "NN", "compound", 2),
          ("parts", "NOUN", "NNS", "dobj", 0), ("on", "ADP", "IN", "prep", 2),
          (".", "PUNCT", ".", "punct", 0)], 2, "NOUN"),
        # "She consider them martyrs", "By this means".
        ([("consider", "VERB", "VB", "ROOT", 0), ("them", "PRON", "PRP", "nsubj", 2),
          ("works", "NOUN", "NNS", "ccomp", 0)], 2, "NOUN"),
        ([("by", "ADP", "IN", "ROOT", 0), ("this", "DET", "DT", "det", 2),
          ("means", "NOUN", "NNS", "pobj", 0)], 2, "NOUN"),
        # "It quickly results", "Camus wryly states".
        ([("It", "PRON", "PRP", "nsubj", 2), ("quickly", "ADV", "RB", "advmod", 2),
          ("results", "NOUN", "NNS", "ROOT", 2)], 2, "VERB"),
        ([("Camus", "PROPN", "NNP", "nsubj", 1), ("states", "NOUN", "NNS", "ROOT", 1)], 1, "VERB"),
    ],
)  # fmt: skip
def test_hand_tagged_s_forms(rows, at, expected):
    assert word_class_v3.word_classes(_tagged(rows))[at] == expected
