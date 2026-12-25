"""FEATURE_SET=3: sentence endings and long vowel sounds, worked out by hand.

Every expected value here was written from the definition before the counter was
changed. The definitions are the ones approved on 2026-12-18:

* A beat is the main stress of a content word (noun, main verb, adjective,
  adverb), read from the CMU Pronouncing Dictionary 0.7b. Small grammatical
  words (articles, prepositions, conjunctions, pronouns, auxiliaries, "not",
  "so") carry none.
* A sentence ending is one of four kinds, by its last word: a small word; a word
  stressed on its last syllable (every one-syllable content word); on its next
  to last; earlier.
* Heavy or light: how many of the last four syllables carry a beat.
* A long vowel is IY EY AY OW UW AW OY: see, say, sigh, so, sue, now, boy.
"""

from __future__ import annotations

import pytest

from original.features import feature_flags as ff
from original.features import opportunity, pipeline, prosodic, tier8
from original.features.preprocess import preprocess
from original.features.tier1 import TextDoc

HAS_SPACY = TextDoc("You may go.").spacy_doc is not None
needs_spacy = pytest.mark.skipif(not HAS_SPACY, reason="en_core_web_sm not installed")

# sentence, kind of ending, beats of the last four syllables (all of them when
# the sentence is shorter), the beats said aloud.
ENDINGS = [
    ("We went home.", "final", [0, 1, 1]),  # we WENT HOME
    ("My favorite subject is science.", "penult", [0, 0, 1, 0]),  # -ject is SCI-ence
    ("I think so.", "function", [0, 1, 0]),  # "so" is a small word
    ("That is what I was looking for.", "function", [0, 1, 0, 0]),  # was LOOK-ing for
    # The dictionary's first listing has four syllables. (First worked out with
    # three, IN-trest-ing; corrected from the printed entry, IH1 N T AH0 R EH2 S T
    # IH0 NG.)
    ("The book was interesting.", "earlier", [1, 0, 0, 0]),  # IN-ter-est-ing
    ("We live in a small community.", "earlier", [0, 1, 0, 0]),  # com-MU-ni-ty
    ("He shot three times.", "final", [0, 1, 1, 1]),  # he SHOT THREE TIMES
    ("We visited the museum.", "penult", [0, 0, 1, 0]),  # the mu-SE-um
    # A word on the small-word list used as a noun, main verb or adverb.
    ("I learned a lot about the past.", "final", [0, 0, 0, 1]),  # a-bout the PAST
    ("She is a kind human being.", "penult", [1, 0, 1, 0]),  # HU-man BE-ing
    ("That is the life we have.", "final", [0, 1, 0, 1]),  # the LIFE we HAVE
    ("We went outside.", "final", [0, 1, 0, 1]),  # we WENT out-SIDE
    ("I want to go there.", "final", [1, 0, 1, 1]),  # WANT to GO THERE
    ("My brother gave up.", "final", [1, 0, 1, 1]),  # BROTH-er GAVE UP
    # An apostrophe word is one word: its "'s" or "n't" is not a syllable more.
    ("It is my sister's.", "penult", [0, 0, 1, 0]),  # is my SIS-ter's
    ("You know that I can't.", "function", [1, 0, 0, 0]),  # KNOW that I can't
    ("The books are the students'.", "penult", [0, 0, 1, 0]),  # are the STU-dents'
    # A figure is not a word: the word before it closes the sentence.
    ("The war ended in 1945.", "function", [1, 1, 0, 0]),  # WAR END-ed in
    # Words the spelling rule got wrong.
    ("She has a lot of experience.", "earlier", [0, 1, 0, 0]),  # ex-PE-ri-ence
    ("Those are difficult circumstances.", "earlier", [1, 0, 0, 0]),  # CIR-cum-stan-ces
    ("It was his opinion.", "penult", [0, 0, 1, 0]),  # his o-PIN-ion
    # "had" is the main verb here, so it carries a beat. (First worked out as an
    # auxiliary, by mistake.)
    ("The team had success.", "final", [1, 1, 0, 1]),  # TEAM HAD suc-CESS
]


def _closes(text: str):
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        return prosodic.closing_words_v3(doc)


@needs_spacy
@pytest.mark.parametrize("sentence,kind,beats", ENDINGS)
def test_one_sentence_ending(sentence, kind, beats):
    (words,) = _closes(sentence)
    assert prosodic.sentence_ending_type_v3(words) == kind
    assert prosodic.sentence_stress_v3(words)[-4:] == beats


FINAL = "We went home."
PENULT = "I like my teacher."
FUNCTION = "That is what I was looking for."
EARLIER = "The book was interesting."


def _three(sentences) -> tuple[float, float, float]:
    text = " ".join(sentences)
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        return (
            prosodic._clausula_type_consistency(doc),
            tier8.extract_tier8(doc)["clausulae_consistency"],
            prosodic._clausula_shape_preference(doc),
        )


@needs_spacy
@pytest.mark.parametrize(
    "sentences,same_kind,same_beat",
    [
        # The last column changed on 2026-12-24 with the definition: it is the
        # share of sentences whose last syllable is stressed, not how alike the
        # last syllables are.
        # All alike: always on a beat, never on one.
        ([FINAL] * 8, 1.0, 1.0),
        ([PENULT] * 8, 1.0, 0.0),
        # Two of each kind: entropy 2 bits, so 0. Stressed last syllable in 2 of 8.
        ([FINAL, PENULT, FUNCTION, EARLIER] * 2, 0.0, 0.25),
        # Half and half: 1 bit of 2, so 0.5; stressed in 4 of 8.
        ([FINAL, PENULT] * 4, 0.5, 0.5),
        # 4, 2, 2, 0: entropy 0.5 + 0.5 + 0.5 = 1.5 bits, so 0.25; half stressed.
        ([FINAL, FINAL, PENULT, FUNCTION] * 2, 0.25, 0.5),
        # Three unstressed kinds, never a stressed close.
        ([PENULT, FUNCTION, EARLIER, PENULT] * 2, 0.25, 0.0),
        # Six of eight stressed.
        ([FINAL] * 6 + [PENULT] * 2, 1 - 0.8112781244591328 / 2, 0.75),
    ],
)
def test_how_alike_the_endings_are(sentences, same_kind, same_beat):
    kind, beat, _ = _three(sentences)
    assert kind == pytest.approx(same_kind)
    assert beat == pytest.approx(same_beat)


@needs_spacy
def test_heavy_or_light_is_the_share_of_beats_in_the_last_four_syllables():
    # Three of four, and one of four; then the mean of the two.
    heavy, light = "He shot three times.", "We live in a small community."
    assert _three([heavy] * 8)[2] == pytest.approx(0.75)
    assert _three([light] * 8)[2] == pytest.approx(0.25)
    assert _three([heavy, light] * 4)[2] == pytest.approx(0.5)
    # A three-syllable sentence has no last four, so it is left out.
    assert _three([heavy, light, FINAL] * 4)[2] == pytest.approx(0.5)


@needs_spacy
def test_under_eight_sentences_nothing_is_read():
    text = " ".join([PENULT] * 7)
    assert _three([PENULT] * 7) == (0.5, 0.5, 0.5)
    with ff.measuring("fs3"):
        prose, cd = preprocess(text)
        counts = opportunity.counts_for(TextDoc.for_paper(prose, cd), cd)
        low = opportunity.below_floor(counts)
    ends = {"clausula_type_consistency", "clausulae_consistency", "clausula_shape_preference"}
    assert ends <= low
    with ff.measuring("fs3"):
        assert not ends & opportunity.below_floor(
            opportunity.opportunity_counts(" ".join([PENULT] * 8))
        )


@needs_spacy
def test_a_removed_quotation_does_not_lend_the_sentence_an_ending():
    text = 'Smith argues that "hope grows slowly over many hard and lonely years." We went home.'
    with ff.measuring("fs3+quote"):
        prose, cd = preprocess(text)
        doc = TextDoc.for_paper(prose, cd)
        assert "lonely" not in doc.clean
        closes = prosodic.closing_words_v3(doc)
    assert [[w for w, _ in s] for s in closes] == [["We", "went", "home"]]
    # A quotation in the middle leaves the writer's own ending in place.
    text = 'He says "hope grows slowly over many hard and lonely years" to his teacher.'
    with ff.measuring("fs3+quote"):
        prose, cd = preprocess(text)
        closes = prosodic.closing_words_v3(TextDoc.for_paper(prose, cd))
    assert [s[-1][0] for s in closes] == ["teacher"]


# word, long vowel sounds, vowel sounds: read off the dictionary by hand.
LONG = [
    ("home", 1, 1),  # OW
    ("only", 2, 2),  # OW, IY
    ("nature", 1, 2),  # EY, ER
    ("human", 1, 2),  # UW, AH
    ("even", 1, 2),  # IY, AH
    ("teacher", 1, 2),  # IY, ER
    ("people", 1, 2),  # IY, AH
    ("city", 1, 2),  # IH, IY
    ("history", 1, 3),  # IH, ER, IY
    ("moment", 1, 2),  # OW, AH
    ("great", 1, 1),  # EY
    ("school", 1, 1),  # UW
    ("house", 1, 1),  # AW
    ("jealousy", 1, 3),  # EH, AH, IY
    # Spelled like a long vowel, said short.
    ("because", 0, 2),  # IH, AO
    ("become", 0, 2),  # IH, AH
    ("comes", 0, 1),  # AH
    ("national", 0, 3),  # AE, AH, AH
    ("practice", 0, 2),  # AE, AH
    ("knowledge", 0, 2),  # AA, AH
    ("friend", 0, 1),  # EH
    ("book", 0, 1),  # UH
    ("foreign", 0, 2),  # AO, AH
    ("looked", 0, 1),  # UH
]


@pytest.mark.parametrize("word,long_n,all_n", LONG)
def test_long_vowels_in_a_word(word, long_n, all_n):
    assert prosodic.long_vowels_v3(word) == (long_n, all_n)


@needs_spacy
def test_live_is_read_by_its_word_class():
    assert prosodic.long_vowels_v3("live", "VERB") == (0, 1)  # we live here
    assert prosodic.long_vowels_v3("live", "ADJ") == (1, 1)  # live music
    assert prosodic.long_vowels_v3("lives", "NOUN") == (1, 1)  # our lives


@needs_spacy
@pytest.mark.parametrize(
    "text,share",
    [
        # my AY; TEACH-er IY,ER; likes AY; the AH; old OW; school UW: 5 of 7.
        ("My teacher likes the old school.", 5 / 7),
        # the AH; dog AO; ran AE; back AE: 0 of 4.
        ("The dog ran back.", 0.0),
        # we IY; go OW; home OW: 3 of 3.
        ("We go home.", 1.0),
        # The number is not a word: we IY, ate EY, plums AH: 2 of 3.
        ("We ate 12 plums.", 2 / 3),
        # didn't IH, AH; she IY; know OW: she DID-n't know 2 of 4.
        ("She didn't know.", 2 / 4),
    ],
)
def test_share_of_long_vowels(text, share):
    with ff.measuring("fs3"):
        assert prosodic._vowel_sonority_ratio(TextDoc(text)) == pytest.approx(share)


# ── The dictionary ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "word,pos,stress",
    [
        ("record", "NOUN", [1, 0]),  # a REC-ord
        ("record", "VERB", [0, 1]),  # to re-CORD
        ("objects", "NOUN", [1, 0]),
        ("conduct", "VERB", [0, 1]),
        ("present", "VERB", [0, 1]),
        ("present", "ADJ", [1, 0]),
        ("perfect", "ADJ", [1, 0]),
        ("content", "NOUN", [1, 0]),
        ("content", "ADJ", [0, 1]),
        ("effect", "NOUN", [0, 1]),  # not a noun and verb pair
        ("mankind", "NOUN", [0, 1]),  # two main stresses listed: the last one
        ("baseball", "NOUN", [1, 0]),  # BASE-ball
        ("café", "NOUN", [0, 1]),  # accents are letters
        ("don’t", "AUX", [0]),
        ("church's", "NOUN", [1, 0]),  # CHURCH-es
    ],
)
def test_stress_from_the_dictionary(word, pos, stress):
    assert prosodic._word_stress_v3(word, pos) == stress


def test_a_word_not_in_the_dictionary_falls_back_to_spelling():
    assert prosodic._dictionary_sounds("smartphone") is None
    assert prosodic._word_stress_v3("smartphone", "NOUN") == [1, 0]  # SMART-phone
    assert prosodic.long_vowels_v3("smartphone") == (1, 2)


def test_a_name_with_an_apostrophe_s_is_read_from_the_name():
    # Neither is listed: SOC-ra-tes's has one syllable more, De-LIL-ah's none.
    assert prosodic._listed("socrates's") == () == prosodic._listed("delilah's")
    assert prosodic._word_stress_v3("Socrates's", "PROPN") == [1, 0, 0, 0]
    assert prosodic._word_stress_v3("Delilah's", "PROPN") == [0, 1, 0]


def test_small_words_without_a_parse_come_from_the_list():
    assert prosodic._word_stress_v3("because") == [0, 0]
    assert prosodic._word_stress_v3("don't") == [0]
    assert prosodic._word_stress_v3("here") == [1]


def test_the_dictionary_is_not_read_outside_fs3(monkeypatch):
    def boom(*_a):  # pragma: no cover - must not run
        raise AssertionError("the live counters must not read the dictionary")

    monkeypatch.setattr(prosodic, "_dictionary_sounds", boom)
    with ff.measuring("v1"):
        pipeline.extract_raw_features("We went home. I like my teacher. It rained.")
