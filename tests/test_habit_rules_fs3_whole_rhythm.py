"""FEATURE_SET=3 rules for the "rhythm" group of whole-paper habits.

The 2026-12-07 whole-paper review (validation/habit_accuracy/, group rhythm)
found the shared syllable and stress rule wrong on most common words, the
sentence-ending tail reversed inside every word, breath groups that ignored
sentence ends, and four habits stuck on one value. Each case below is a false
positive or a miss from that review fixed under fs3, or a documented limit.
Under FEATURE_SET unset / 1 / 2 every value is the old one.
"""

from __future__ import annotations

import pytest

from original.features import feature_flags as ff
from original.features import pipeline, prosodic, tier8
from original.features.tier1 import TextDoc

HAS_SPACY = TextDoc("You may go.").spacy_doc is not None
needs_spacy = pytest.mark.skipif(not HAS_SPACY, reason="en_core_web_sm not installed")


def _fs3(fn, text: str):
    with ff.measuring("fs3"):
        return fn(TextDoc(text))


def _t8(text: str, measurement: str = "fs3") -> dict:
    with ff.measuring(measurement):
        return tier8.extract_tier8(TextDoc(text))


@pytest.fixture
def no_spacy(monkeypatch):
    monkeypatch.setattr(TextDoc, "spacy_doc", property(lambda self: None))


# ── Syllables and stress ─────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "word,n",
    [
        # Silent e / -ed / -es read as syllables under v1.
        ("have", 1),
        ("are", 1),
        ("one", 1),
        ("there", 1),
        ("were", 1),
        ("more", 1),
        ("some", 1),
        ("these", 1),
        ("made", 1),
        ("time", 1),
        ("make", 1),
        ("cake", 1),
        ("house", 1),
        ("walked", 1),
        ("makes", 1),
        ("lately", 2),
        ("statement", 2),
        # y as a vowel, and vowel pairs said as two (missed under v1).
        ("any", 2),
        ("only", 2),
        ("very", 2),
        ("many", 2),
        ("country", 2),
        ("body", 2),
        ("city", 2),
        ("really", 2),
        ("happy", 2),
        ("story", 2),
        ("myself", 2),
        ("going", 2),
        ("doing", 2),
        ("being", 2),
        ("quiet", 2),
        ("saying", 2),
        ("theology", 4),
        ("created", 3),
        ("media", 3),
        # Kept right.
        ("table", 2),
        ("wanted", 2),
        ("places", 2),
        ("nation", 2),
        ("social", 2),
        ("the", 1),
        ("be", 1),
    ],
)
def test_syllables(word, n):
    assert prosodic._syllables_v3(word) == n


@pytest.mark.parametrize(
    "word,pos,stress",
    [
        ("teacher", "NOUN", [1, 0]),  # v1 tail read TEACH-er as iambic
        ("simple", "ADJ", [1, 0]),
        ("happy", "ADJ", [1, 0]),
        ("believe", "VERB", [0, 1]),
        ("decide", "VERB", [0, 1]),
        ("support", "VERB", [0, 1]),
        ("problem", "NOUN", [1, 0]),
        ("understand", "VERB", [0, 0, 1]),
        ("afternoon", "NOUN", [0, 0, 1]),
        ("beautiful", "ADJ", [1, 0, 0]),
        ("nation", "NOUN", [1, 0]),
        ("national", "ADJ", [1, 0, 0]),
        ("theology", "NOUN", [0, 1, 0, 0]),
        ("liberty", "NOUN", [1, 0, 0]),
        ("important", "ADJ", [0, 1, 0]),
        ("intended", "VERB", [0, 1, 0]),
        # Function words are not stressed in a sentence (Selkirk 1984).
        ("the", "DET", [0]),
        ("of", "ADP", [0]),
        ("about", "ADP", [0, 0]),
        ("is", "AUX", [0]),
        # One-syllable content words are.
        ("cat", "NOUN", [1]),
        ("house", "NOUN", [1]),
    ],
)
def test_word_stress(word, pos, stress):
    assert prosodic._word_stress_v3(word, pos) == stress


def test_function_words_unstressed_without_a_parse():
    assert prosodic._word_stress_v3("the") == [0]
    assert prosodic._word_stress_v3("cat") == [1]


# ── Sentence endings ─────────────────────────────────────────────────────────


@needs_spacy
@pytest.mark.parametrize(
    "sentence,ending",
    [
        ("I like my teacher.", "penult"),  # v1: iambic (reversed word stress)
        ("The answer is simple.", "penult"),  # v1: iambic
        ("The cat is happy.", "penult"),  # v1: 'other' (happy one syllable)
        ("My dog is named Max.", "final"),  # v1: 'other' (named two syllables)
        ("Then I understand.", "final"),  # v1: unstressed ending
        ("We met in the afternoon.", "final"),
        ("It was what I decide.", "final"),
        ("We went to the park by my house.", "final"),  # v1: house two syllables
        ("This is the cause we stand for.", "function"),
        ("It was beautiful.", "earlier"),
    ],
)
def test_sentence_ending_type(sentence, ending):
    with ff.measuring("fs3"):
        words = prosodic.rhythm_sentences(TextDoc(sentence))[0]
    assert prosodic.sentence_ending_type_v3(words) == ending


@needs_spacy
def test_clausula_type_consistency_uses_a_fixed_number_of_types():
    # Two ending types half and half: v1 divided by log2 of the types seen
    # (2), giving 0; over the four possible types it is 1 - 1/2. Each text is
    # read twice: since 2026-12-24 eight endings are needed (the floor on the
    # approved definition card; three endings can only give three values).
    text = "I like my teacher. Then I understand. The answer is simple. We sat by my house. " * 2
    assert _fs3(prosodic._clausula_type_consistency, text) == pytest.approx(0.5)
    same = "I like my teacher. The answer is simple. The cat is happy. It was a sunny Monday. " * 2
    assert _fs3(prosodic._clausula_type_consistency, same) == pytest.approx(1.0)


def test_clausula_type_consistency_short_text_is_neutral():
    assert _fs3(prosodic._clausula_type_consistency, "I like it. Yes.") == 0.5


@needs_spacy
def test_clausula_shape_is_the_stressed_share_of_the_last_four_syllables():
    # "... the CAT sat on the MAT": last four syllables on-the-MAT preceded by
    # SAT: [1, 0, 0, 1] -> 0.5; "... I like my TEACH-er": [1, 0, 1, 0] -> 0.5.
    # (Repeated to reach the eight endings needed since 2026-12-24.)
    text = "The cat sat on the mat. Yes I like my teacher. " * 4
    assert _fs3(prosodic._clausula_shape_preference, text) == pytest.approx(0.5)
    heavy = "Dogs bark loud each night. Big ships sail fast. " * 4
    light = "It was a remedy. It is a tragedy. " * 4
    assert _fs3(prosodic._clausula_shape_preference, heavy) > _fs3(
        prosodic._clausula_shape_preference, light
    )


@needs_spacy
def test_clausulae_consistency_reads_the_final_stress():
    # Each text twice: eight endings are needed since 2026-12-24.
    stressed = "We went home. Then I understand. We met in the afternoon. It is what I decide. " * 2
    assert _t8(stressed)["clausulae_consistency"] == pytest.approx(1.0)
    mixed = "We went home. I like my teacher. It was cold. The answer is simple. " * 2
    # home and cold end on a beat, teacher and simple do not: 4 of 8. (Until
    # 2026-12-24 the habit was how alike the endings are, and an even split read 0.)
    assert _t8(mixed)["clausulae_consistency"] == pytest.approx(0.5)
    never = "I like my teacher. The answer is simple. " * 4
    assert _t8(never)["clausulae_consistency"] == pytest.approx(0.0)


# ── Stress entropy ───────────────────────────────────────────────────────────


@needs_spacy
def test_stress_entropy_unigram_counts_function_words_unstressed():
    # the CAT SAT on the MAT: 3 of 6 syllables stressed -> 1 bit. Under v1
    # every one-syllable word was stressed (entropy 0).
    t = _t8("The cat sat on the mat.")
    assert t["stress_entropy_unigram"] == pytest.approx(1.0)
    assert _t8("The cat sat on the mat.", "v1")["stress_entropy_unigram"] == 0.0


@needs_spacy
def test_stress_entropy_bigram_stays_inside_sentences():
    one = _t8("The cat sat. The dog ran.")["stress_entropy_bigram"]
    # Pairs: (0,1),(1,1) and (0,1),(1,1); the step from "sat" to "The" is
    # not a pair, so two kinds half and half: 1 bit / 2.
    assert one == pytest.approx(0.5)


# ── Breath groups ────────────────────────────────────────────────────────────


def test_breath_groups_split_at_sentence_ends():
    text = (
        "I woke up early. I ate breakfast, brushed my teeth, and got dressed. "
        "My bus came at seven. I sat with Jake."
    )
    with ff.measuring("fs3"):
        groups = prosodic.breath_groups_v3(TextDoc(text))
    assert groups == [4, 3, 3, 3, 5, 4]


def test_breath_groups_split_at_double_hyphen_and_spaced_hyphen():
    with ff.measuring("fs3"):
        groups = prosodic.breath_groups_v3(TextDoc("He came--he saw - he left; nobody knew why."))
    assert groups == [2, 2, 2, 3]


def test_comma_inside_a_number_is_not_a_pause():
    with ff.measuring("fs3"):
        groups = prosodic.breath_groups_v3(TextDoc("They paid 1,000 dollars for it, and left."))
    assert groups == [5, 2]


def test_breath_group_regularity_measures_text_without_commas():
    # v1: 0.5 (no commas); every stretch is two words, perfectly regular.
    text = "We ran. We hid. We waited. Nobody came. It rained. We left."
    assert _fs3(prosodic._breath_group_regularity, text) == pytest.approx(1.0)
    with ff.measuring("v1"):
        assert prosodic._breath_group_regularity(TextDoc(text)) == 0.5


def test_breath_group_regularity_needs_five_groups():
    assert _fs3(prosodic._breath_group_regularity, "We ran. We hid.") == 0.5


# ── Shorter sentences toward the end ─────────────────────────────────────────

# Twelve sentences in all: the approved floor rose from 8 to 12 (2026-12-18,
# question 27; in force 2026-12-24), so the same shapes are built longer.
_NINE = "One two three four five six. " * 9


def test_arc_resolution_equal_ending_is_half():
    assert _fs3(prosodic._arc_resolution_score, _NINE + "One two three four five six. " * 3) == (
        pytest.approx(0.5)
    )


def test_arc_resolution_compares_with_the_mean_not_the_longest_quarter():
    # Quarters of 4, 30 and 4 words, then 14: v1 divided by the longest
    # quarter (30) and read the ending as short; against the mean (12.7) it
    # is a little longer, so below 0.5.
    four = "One two three four. "
    thirty = "Word " + " ".join(["word"] * 28) + " end. "
    fourteen = "Word " + " ".join(["word"] * 12) + " end. "
    text = four * 3 + thirty * 3 + four * 3 + fourteen * 3
    assert _fs3(prosodic._arc_resolution_score, text) < 0.5


def test_arc_resolution_shorter_ending_scores_higher():
    text = _NINE + "One two three. " * 3
    assert _fs3(prosodic._arc_resolution_score, text) == pytest.approx(0.75)


def test_arc_resolution_under_twelve_sentences_is_neutral():
    assert _fs3(prosodic._arc_resolution_score, "One. Two. Three.") == 0.5


# ── Rhythm evenness across paragraphs ────────────────────────────────────────

_P_PLAIN = "The cat sat on the mat and the dog lay by the door. " * 4
_P_LONG = "Theological considerations necessarily illuminate fundamental difficulties. " * 6


def test_metric_flatness_needs_three_paragraphs():
    assert _fs3(prosodic._metric_flatness_score, _P_PLAIN + "\n\n" + _P_PLAIN) == 0.5


def test_metric_flatness_even_paragraphs_score_one():
    text = "\n\n".join([_P_PLAIN] * 3)
    assert _fs3(prosodic._metric_flatness_score, text) == pytest.approx(1.0)


def test_metric_flatness_uneven_paragraphs_score_lower():
    text = "\n\n".join([_P_PLAIN, _P_LONG, _P_PLAIN, _P_LONG])
    assert _fs3(prosodic._metric_flatness_score, text) < 0.9


def test_metric_flatness_joins_one_line_paragraphs():
    # Three-word paragraphs are joined to the next, so they do not count as
    # paragraphs of their own: two real paragraphs -> neutral.
    text = "\n\n".join(["Short one here.", _P_PLAIN, "Short one here.", _P_PLAIN])
    assert _fs3(prosodic._metric_flatness_score, text) == 0.5


# ── Long vowel sounds ────────────────────────────────────────────────────────


@pytest.mark.parametrize("word", ["be", "he", "we", "go", "my", "make", "time", "these", "rain"])
def test_long_vowel_counted(word):
    assert prosodic.long_vowels_v3(word) == (1, 1)


@pytest.mark.parametrize("word", ["would", "could", "should", "good", "said", "have", "more"])
def test_not_a_long_vowel(word):
    # v1 counted the spellings ou, oo, ai.
    assert prosodic.long_vowels_v3(word)[0] == 0


def test_vowel_ratio_is_per_spoken_vowel():
    assert _fs3(prosodic._vowel_sonority_ratio, "We go home.") == pytest.approx(1.0)
    assert _fs3(prosodic._vowel_sonority_ratio, "It was bad.") == 0.0


# ── Missing articles ─────────────────────────────────────────────────────────


def _bare(text: str) -> list[str]:
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        return [doc.clean[a:b] for a, b in prosodic.article_noun_sites(doc)[0]]


@needs_spacy
@pytest.mark.parametrize(
    "text,noun",
    [
        ("Teacher gave us homework.", "Teacher"),  # subject position (v1 never looked)
        ("I have dog.", "dog"),  # object position
    ],
)
def test_bare_count_noun_is_counted(text, noun):
    assert noun in _bare(text)


@needs_spacy
@pytest.mark.parametrize(
    "text",
    [
        "Many teenagers use their phones late at night.",
        "In my opinion, both screens and stress matter.",
        "In conclusion, Steinbeck reveals the theme.",
        "We went for ice cream.",
        "He was thrown away like his old dog.",
        "She bought a cat and dog.",
        "He was distinguished for cruelty and intemperance.",
        "It is a kind of person we rarely meet.",
    ],
)
def test_not_a_missing_article(text):
    assert _bare(text) == []


@needs_spacy
def test_article_rate_does_not_depend_on_length():
    # v1 parsed the first 4,000 characters but divided by every word.
    text = "Teacher gave us homework. I have dog. The boy took a book from the shelf. " * 4
    short = _fs3(prosodic._article_omission_rate, text)
    long_ = _fs3(prosodic._article_omission_rate, text * 6)
    assert short == pytest.approx(long_)
    assert 0 < short < 1


@needs_spacy
def test_article_rate_needs_ten_nouns():
    assert _fs3(prosodic._article_omission_rate, "Teacher gave us homework. I have dog.") == 0.0


# ── Not measured / rare ──────────────────────────────────────────────────────


@needs_spacy
def test_semantic_field_concentration_counts_returning_nouns_under_fs3():
    # Renamed under fs3 (tests/test_habit_rules_fs3_renamed.py): Simpson's index
    # over noun lemmas. Five nouns, each used 5 times: 5 * (5*4) / (25*24).
    text = "The beach, the ocean, the sand and the waves filled the summer. " * 5
    assert _fs3(prosodic._semantic_field_concentration, text) == pytest.approx(100 / 600)


@needs_spacy
def test_error_topology_uses_the_fs3_splice_rule():
    para = "It was cold outside, I wore my coat. We walked to town. The shop was shut."
    text = "\n\n".join([para] * 4)
    with ff.measuring("fs3"):
        assert prosodic.splice_positions_v3(TextDoc(text)) == ["early"] * 4
    assert _fs3(prosodic._error_topology_consistency, text) == pytest.approx(1.0)


@needs_spacy
def test_error_topology_needs_four_placed_splices():
    para = "It was cold outside, I wore my coat. We walked to town. The shop was shut."
    assert _fs3(prosodic._error_topology_consistency, "\n\n".join([para] * 3)) == 0.5
    # An opening "if" clause is not a splice (v1 counted it).
    not_splice = (
        "If you have been in ministry for any length of time, you have probably sat with "
        "someone in grief. We walked to town. The shop was shut."
    )
    with ff.measuring("fs3"):
        assert prosodic.splice_positions_v3(TextDoc("\n\n".join([not_splice] * 4))) == []


@needs_spacy
@pytest.mark.parametrize(
    "text",
    [
        "We eat to live. We do not live to eat.",
        "Fair is foul. Foul is fair.",
        "The root produces the fruit; the fruit does not produce the root.",
        "He let money be his master, or he be master of money.",
    ],
)
def test_chiasmus_is_counted(text):
    with ff.measuring("fs3"):
        assert prosodic.chiasmus_spans(TextDoc(text))


@needs_spacy
@pytest.mark.parametrize(
    "text",
    [
        # v1: a palindrome of word classes across a sentence end, no words repeated.
        "They kept cattle and swine. Horses and men walked on.",
        # Plain repetition, not a reversal.
        "I preached grace, grace, grace. I preached hope.",
        "A sad day for me, a sad day for him, and a sad day for her.",
    ],
)
def test_not_chiasmus(text):
    with ff.measuring("fs3"):
        assert prosodic.chiasmus_spans(TextDoc(text)) == []


@needs_spacy
def test_chiasmus_rate_counts_from_the_spans():
    text = "We eat to live. We do not live to eat. It rained. The town slept. Dogs barked."
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        expected = min(len(prosodic.chiasmus_spans(doc)) / doc.sentence_count * 100 / 5, 1.0)
        assert prosodic._chiasmus_rate(doc) == pytest.approx(expected)


def test_chiasmus_without_spacy_counts_nothing(no_spacy):
    text = "We eat to live. We do not live to eat. It rained. The town slept."
    assert _fs3(prosodic._chiasmus_rate, text) == 0.0


# ── Loose ends across paragraphs ─────────────────────────────────────────────


@pytest.mark.parametrize(
    "sentence,is_open",
    [
        ("Should students have homework every night?", True),
        ("And then he waited...", True),
        ("But nobody knew why.", True),
        ("However, the matter rests there.", True),
        ("The troops were ready for war, but indisposed to mutiny.", False),
        ("I am, however, digressing.", False),
        ("It was done.", False),
    ],
)
def test_paragraph_left_open(sentence, is_open):
    assert pipeline.paragraph_left_open_v3(sentence) is is_open


_CLOSED = "We studied the problem. We found the answer."
_OPEN = "We studied the problem. Who could say what it meant?"


def test_catastrophe_index_varies_with_open_paragraphs():
    # v1 read 0 on 99% of papers. All closed: 0; one open of four: > 0.
    with ff.measuring("fs3"):
        closed = pipeline._extract_catastrophe_index(TextDoc("\n\n".join([_CLOSED] * 4)))
        mixed = pipeline._extract_catastrophe_index(TextDoc("\n\n".join([_CLOSED] * 3 + [_OPEN])))
    assert closed == 0.0
    # One paragraph of four ends open. (Until 2026-12-24 this was the
    # tension-arc formula, 0.361 here, which fell back to 0 when every
    # paragraph ended open; the approved value is the plain share.)
    assert mixed == pytest.approx(0.25)


def test_catastrophe_index_needs_three_paragraphs():
    with ff.measuring("fs3"):
        assert pipeline._extract_catastrophe_index(TextDoc(_CLOSED + "\n\n" + _OPEN)) == 0.5


# ── Without spaCy the rhythm habits still read words ────────────────────────


def test_rhythm_without_spacy(no_spacy):
    t = _t8("The cat sat on the mat.")
    assert t["stress_entropy_unigram"] == pytest.approx(1.0)


# ── v1 and fs2 unchanged ─────────────────────────────────────────────────────

V1_TEXT = (
    "I like my teacher. The answer is simple. My dog is named Max. The cat is happy. "
    "I woke up early. I ate breakfast, brushed my teeth, and got dressed. My bus came at seven."
    "\n\nShould students have homework every night? Many teenagers use their phones late at "
    "night. In my opinion, both screens and stress matter. We went for ice cream.\n\n"
    "We eat to live. We do not live to eat. The cattle and swine. Horses and men walked on. "
    "It was cold outside, I wore my coat. But nobody knew why."
)

# Values of the unchanged v1 code on V1_TEXT.
V1_VALUES = {
    "arc_resolution_score": 0.42399999999999993,
    "breath_group_regularity": 0.6230436947750695,
    "breath_group_variance": 0.18916952465588358,
    "catastrophe_index": 0.0,
    "clausula_shape_preference": 0.39705882352941174,
    "clausula_type_consistency": 0.022582182471828416,
    "clausulae_consistency": 0.01569408643049941,
    "error_topology_consistency": 0.5,
    "metric_flatness_score": 0.6853109990047104,
    "semantic_field_concentration": 0.05,
    "stress_entropy_bigram": 0.7987322578377425,
    "stress_entropy_unigram": 0.8541802051521676,
    "vowel_sonority_ratio": 0.13114754098360656,
}
V1_SPACY_VALUES = {"article_omission_rate": 0.16129032258064516, "chiasmus_rate": 1.0}


def _all(measurement: str) -> dict:
    with ff.measuring(measurement):
        doc = TextDoc(V1_TEXT)
        out = dict(tier8.extract_tier8(doc))
        out.update(prosodic.extract_prosodic(doc))
        out["catastrophe_index"] = pipeline._extract_catastrophe_index(doc)
    return out


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_old_rules_unchanged_outside_fs3(measurement):
    got = _all(measurement)
    for code, value in V1_VALUES.items():
        assert got[code] == value, code


@needs_spacy
@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_old_parse_rules_unchanged_outside_fs3(measurement):
    got = _all(measurement)
    for code, value in V1_SPACY_VALUES.items():
        assert got[code] == value, code


def test_fs3_values_stay_in_bounds():
    got = _all("fs3")
    for code in [*V1_VALUES, *V1_SPACY_VALUES]:
        assert 0.0 <= got[code] <= 1.0, code
