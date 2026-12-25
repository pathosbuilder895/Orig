"""Whole-paper structure habits under FEATURE_SET=3 (tier2, tier3, tier6, tier9, tier10).

A 2026-12-07 review found that twelve "structure" numbers counted something
other than their names: theology words included "text", "passage" and
"federal"; the conclusion was cut from the last fifth of the characters; any
"first" or "finally" made a list; citations were counted after they had been
stripped; pronoun reference was per sentence and counted the conjunction
"that"; sentence-opening variety put half of all openings in one bucket; the
argument-step score rose with paper length and found "but" in "contribute";
and sentence spread was the variance, not the size, of distances over
shared function words. Under ``fs3`` each counts what its name says; with
FEATURE_SET unset, 1 or 2 every value is what it was.
"""

from __future__ import annotations

import pytest

from original import evidence as ev
from original.features import feature_flags as ff
from original.features import tier2, tier3, tier6, tier9, tier10
from original.features.pipeline import extract_raw_features
from original.features.preprocess import preprocess
from original.features.tier1 import TextDoc

with ff.measuring("fs3"):
    HAS_SPACY = TextDoc("You may go.").spacy_doc is not None
needs_spacy = pytest.mark.skipif(not HAS_SPACY, reason="en_core_web_sm not installed")


def _v(fn, text: str, measurement: str = "fs3"):
    with ff.measuring(measurement):
        return fn(TextDoc(text))


def _structural(doc: TextDoc) -> float:
    return tier9.extract_tier9_standalone(doc)["structural_centrist_penalty"]


def _spread(doc: TextDoc) -> float:
    return tier10.extract_tier10_standalone(doc)["semantic_field_dispersion"]


# ── Theology words ───────────────────────────────────────────────────────────

ELA = (
    "In this passage from the text, the narrator tells a narrative about a girl "
    "named Ella. The text shows the passage of time."
)
SOCIAL = (
    "The federal government grew after the Civil War. During Reconstruction, the "
    "economic system changed. Reconciliation between North and South was slow, "
    "and states wanted autonomy."
)


@pytest.mark.parametrize("text", [ELA, SOCIAL])
def test_theology_ignores_everyday_and_political_words(text):
    # False positives fixed: v1 gave both the maximum, 1.0.
    assert _v(tier3.theological_register_score, text, "v1") == 1.0
    assert _v(tier3.theological_register_score, text) == 0.0


def test_theology_counts_core_terms_and_phrases_each_time():
    text = (
        "Jesus died on the cross so that sinners could be forgiven by the grace of "
        "God. The Holy Spirit and the Holy Spirit."
    )
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        found = [doc.clean[a:b] for a, b in tier3.theology_spans(doc)]
    # Misses fixed (Jesus, sinners, grace, God, the cross); a phrase counts
    # every time and its words are not counted again.
    assert found == ["Jesus", "the cross", "sinners", "grace", "God", "Holy Spirit", "Holy Spirit"]
    # 7 of 23 words, over the 15% scale, capped at 1.
    assert _v(tier3.theological_register_score, text) == 1.0
    long = text + " " + " ".join(["We walked to the market and bought some bread."] * 4)
    with ff.measuring("fs3"):
        words = TextDoc(long).word_count
    assert _v(tier3.theological_register_score, long) == pytest.approx(7 / words / 0.15)


# ── Conclusion moves ─────────────────────────────────────────────────────────

ESSAY = (
    "Dogs are great pets. They are loyal and friendly, and they love to play with "
    "children in the yard every day.\n\n"
    "Dogs also help people. Some dogs guide people who cannot see, and others help "
    "farmers with their sheep and cows.\n\n"
    "In conclusion, dogs are loyal, friendly, and fun, and they make every family "
    "happier. This matters because a happy family is a strong family. I wonder "
    "whether cats could ever do the same."
)
SUMMER = (
    "We had a long holiday this year and we did many things together as a family.\n\n"
    "We went swimming in summer. The water was cold, and therefore an adventure for "
    "all of us who went into it."
)


def test_conclusion_reads_the_last_paragraph():
    # Miss fixed: "In conclusion" opens the last paragraph but falls before the
    # last fifth of the characters, so v1 found nothing.
    assert _v(tier3.conclusion_strategy_score, ESSAY, "v1") == 0.0
    with ff.measuring("fs3"):
        assert tier3.conclusion_moves(TextDoc(ESSAY)) == (True, True, True)
    assert _v(tier3.conclusion_strategy_score, ESSAY) == 1.0


def test_conclusion_whole_words_and_no_mid_clause_therefore():
    # False positives fixed: "in sum" inside "in summer"; "and therefore an
    # adventure" inside a clause.
    with ff.measuring("fs3"):
        assert tier3.conclusion_moves(TextDoc(SUMMER)) == (False, False, False)


# ── List style ───────────────────────────────────────────────────────────────

NO_LIST = (
    "I finally finished the first book on Monday. At first it was hard. The second "
    "Monday of May was the fourth of the month."
)
INLINE = (
    "There are three reasons. First, dogs are loyal. Second, they are fun. Finally, they guard."
)
NUMBERED = "My plan:\n1. Wake up early.\n2. Eat breakfast.\n3. Walk the dog.\n"
MIXED = "Steps:\n1. Wake up.\n2. Eat.\nThen I think about it. First, rest; second, work."


@pytest.mark.parametrize(
    "text, counts, value, v1",
    [
        (NO_LIST, (0, 0), 0.0, 1.0),  # false positive fixed: v1 read "inline list"
        (INLINE, (0, 3), 1.0, 1.0),
        (NUMBERED, (3, 0), 0.0, 0.2),
        (MIXED, (2, 2), 0.5, 0.2),  # a share now, not a category code
    ],
)
def test_list_style(text, counts, value, v1):
    with ff.measuring("fs3"):
        assert tier6.list_item_counts(TextDoc(text)) == counts
    assert _v(tier6.list_marker_preference, text) == value
    assert _v(tier6.list_marker_preference, text, "v1") == v1


def test_a_single_ordinal_is_not_a_list():
    with ff.measuring("fs3"):
        assert tier6.inline_list_spans(TextDoc("First, we ate. Then we slept.")) == []


def test_formatted_items_run_from_the_marker_to_their_first_sentence_end():
    text = "Plan:\n  1. Wake up early. Then stretch.\n  2. Eat breakfast\n- one bullet only\n"
    doc = TextDoc(text)
    shown = [text[a:b] for a, b in tier6.formatted_item_spans(doc)]
    assert shown == ["1. Wake up early.", "2. Eat breakfast"]  # a lone bullet is no list


def test_lettered_items_are_not_dropped_by_roman_numeral_items():
    # Old count subtracted the roman items from the lettered ones, although
    # "i", "v" and "x" are not among the letters a-h, so both lists vanished.
    text = "Parts:\ni. One.\nii. Two.\na. Apple.\nb. Bean.\n"
    with ff.measuring("fs3"):
        assert tier6.list_item_counts(TextDoc(text)) == (4, 0)


LIST_PAPER = (
    "There are three reasons I care about recycling. First, it keeps our town clean. "
    "Parks look better.\n\nSecond, it saves money for the school. The district sells "
    "the cans.\n\nFinally, it teaches kids to care. My brother now sorts his trash.\n\n"
    "My plan for next month:\n1. Put a bin in every classroom. Each bin gets a label.\n"
    "2. Ask the art club to make posters.\n3. Count the cans every Friday.\n"
)


def test_evidence_shows_each_list_items_first_sentence_under_fs3():
    with ff.measuring("fs3"):
        reading = ev.read_paper(LIST_PAPER, "list_marker_preference")
    assert reading.value == 0.5  # 3 items in sentences, 3 set out on lines
    assert [LIST_PAPER[p.start : p.end] for p in reading.places] == [
        "First, it keeps our town clean.",
        "Second, it saves money for the school.",
        "Finally, it teaches kids to care.",
        "1. Put a bin in every classroom.",
        "2. Ask the art club to make posters.",
        "3. Count the cans every Friday.",
    ]


def test_v1_list_style_has_no_places():
    with ff.measuring("v1"):
        reading = ev.read_paper(LIST_PAPER, "list_marker_preference")
    assert reading.places is None and reading.unplaced == "list_category"


# ── Citation formats ─────────────────────────────────────────────────────────
# Hand-written papers; the right values are worked out in the comments.
# 2026-12-24: formats are the approved families (definition registry
# 2026-12-18): author-date, author-page, note (Ibid. included), scripture. A
# signal phrase is not a format, so naming a source is no longer a mix.

CITE_APA = (
    "Many historians agree that the war changed the town (Smith, 2019). "
    "Trade fell sharply in the first year (Jones, 2020). "
    "The town recovered only slowly (Lee, 2018)."
)  # 3 parenthetical -> 3/3 = 1.0
CITE_MIXED = (
    "Many historians agree that the war changed the town (Smith, 2019). "
    "Trade fell sharply in the first year (Smith, 2019, 44). "
    "Jones (2020) shows that recovery was slow. "
    "Calvin argues that grace comes first."
)  # 3 author-date; the signal phrase is no format -> 3/3 = 1.0
CITE_NOTES = (
    "Augustine taught that grace precedes faith.1 Later writers agreed.2 "
    "Calvin argues that the will is bound. Ibid. The point stands.3"
)  # 3 footnote marks and an ibid., one family -> 4/4 = 1.0
CITE_SCRIPTURE = (
    "The verse in John 3:16 is famous, and Romans 5:8 says the same. "
    "Paul repeats it in Rom. 8:28 as well."
)  # 3 scripture references, kept whole under fs3 -> 1.0
CITE_TWO_FAMILIES = (
    "Many historians agree that the war changed the town (Smith, 2019). "
    "Trade fell sharply in the first year (Jones, 2020). "
    "The town recovered only slowly (Lee, 2018). "
    "Some families never came back (Baker 44)."
)  # 3 author-date and 1 author-page -> the main format has 3/4 = 0.75
NOT_CITATIONS = (
    "This suggests that the town recovered. It suggests more than that. Small "
    "states, or states of less natural strength, joined the league. The Christian "
    "statesmen of this land agreed."
)  # no citation at all -> nothing to measure


def _cite(text: str, with_data: bool = True) -> float:
    with ff.measuring("fs3"):
        prose, data = preprocess(text)
        return tier6.citation_style_consistency(TextDoc(prose), data if with_data else None)


@needs_spacy
@pytest.mark.parametrize(
    "text, value",
    [
        (CITE_APA, 1.0),
        (CITE_MIXED, 1.0),
        (CITE_NOTES, 1.0),
        (CITE_SCRIPTURE, 1.0),
        (CITE_TWO_FAMILIES, 0.75),
    ],
)
def test_citation_share_of_main_format(text, value):
    # Misses fixed: parenthetical citations and footnote marks are taken from
    # preprocess's counts made before stripping; "John 3:16" is kept whole.
    assert _cite(text) == pytest.approx(value)


@needs_spacy
def test_citation_signal_phrase_needs_a_name():
    # False positives fixed: "This suggests", "It suggests", "Small states",
    # "Christian statesmen" are not citations.
    with ff.measuring("fs3"):
        prose, data = preprocess(NOT_CITATIONS)
        counts = tier6.citation_format_counts(TextDoc(prose), data)
    assert sum(counts.values()) == 0
    assert _cite(NOT_CITATIONS) == 0.0  # under MIN_CITATIONS: the old placeholder


@needs_spacy
def test_citation_without_preprocess_data_sees_only_prose_formats():
    # The stripped formats need preprocess's counts (CitationData); without
    # them CITE_APA has nothing left to measure.
    assert _cite(CITE_APA, with_data=False) == 0.0
    assert _cite(CITE_SCRIPTURE, with_data=False) == 1.0


# ── Pronoun reference ────────────────────────────────────────────────────────


@needs_spacy
@pytest.mark.parametrize(
    "text, per_100",
    [
        ("I think that she cheats.", 20.0),  # "that" joining a clause is left out
        ("The book that I read was long.", 0.0),  # relative "that" left out
        ("It is important to recycle.", 0.0),  # dummy "it" left out
        ("My dog found a bone. It was buried in the yard.", 100 / 11),
        ("They hurt themselves.", 200 / 3),  # reflexive counted (v1 missed it)
    ],
)
def test_pronoun_reference_per_100_words(text, per_100):
    assert _v(tier2.pronoun_reference_density, text) == pytest.approx(per_100)


def test_pronoun_reference_v1_is_per_sentence():
    assert _v(tier2.pronoun_reference_density, "I think that she cheats.", "v1") == 2.0


# ── Opening variety ──────────────────────────────────────────────────────────

VARIED = (
    "In the morning we left. Running fast, Sam caught the bus. My dog barked. "
    "Yesterday it rained. There was mud everywhere. Without a word, Mom drove off. "
    "Excited, we cheered. And then we ran home."
)
MONOTONE = (
    "The dog barked. I ran. The cat hid. He laughed. The bus came. I sat. "
    "The ride was long. The day ended."
)


@needs_spacy
def test_opener_variety_sees_kinds_of_opening():
    # False positive fixed: v1 read the varied paper as 0 (every opening was
    # "other") and the monotone one as more varied.
    assert _v(tier2.sentence_opener_variety, VARIED, "v1") == 0.0
    assert _v(tier2.sentence_opener_variety, MONOTONE, "v1") > 0.3
    varied = _v(tier2.sentence_opener_variety, VARIED)
    monotone = _v(tier2.sentence_opener_variety, MONOTONE)
    # Changed 2026-12-24: the habit now counts first words, as its name says,
    # not kinds of opening. By hand: 8 different first words of 8 = 1.0; the
    # monotone paper has The, I, He in 8 sentences = 3/8 (the kinds rule read
    # below 0.35 there).
    assert varied == 1.0 and monotone == pytest.approx(3 / 8)
    with ff.measuring("fs3"):
        kinds = [tier2.opener_kind(s) for s in tier2._sentence_spans(TextDoc(VARIED))]
    assert kinds[:6] == [
        "prepositional", "verbal", "article_noun", "adverb", "there_it", "prepositional",
    ]  # fmt: skip
    assert kinds[-1] == "coordinator"


@needs_spacy
def test_opener_variety_needs_eight_sentences():
    assert _v(tier2.sentence_opener_variety, "The dog ran. I sat. Then it rained.") == 0.0


# ── Paragraph length ─────────────────────────────────────────────────────────

LONG_A = (
    "We went to the lake on the first day of the summer holiday and stayed there for "
    "a whole week with our cousins from the city. It rained only once."
)
LONG_B = (
    "The water was clear and cold, and every morning we swam out to the small wooden "
    "raft before breakfast while our parents watched. We caught fish. We saw a heron."
)
WORD_PASTE = "My Summer Vacation\nJake Miller\n" + LONG_A + "\n" + LONG_B + "\n"


def test_paragraph_length_reads_word_paste_and_drops_title_lines():
    # Miss fixed: a Word paste (single line breaks) was one paragraph whose
    # length was the sentence count; the title lines were glued on too.
    assert _v(tier2.avg_paragraph_length, WORD_PASTE) == 2.5
    assert _v(tier2.avg_paragraph_length, WORD_PASTE, "v1") == 5.0


def test_paragraph_length_leaves_out_headings_and_list_items():
    text = "Introduction\n\n" + LONG_A + "\n\n1. One item.\n2. Another item.\n\n" + LONG_B
    assert _v(tier2.avg_paragraph_length, text) == 2.5


# ── Thematic progression ─────────────────────────────────────────────────────

PROGRESSION = (
    "The farmer planted a tree. The tree grew tall. This pleased the farmer. "
    "Ann bought new shoes. The shoe store was crowded. Ann went home."
)


@needs_spacy
def test_thematic_progression_by_lemma_and_demonstrative():
    # Misses fixed: "shoes" -> "The shoe store" (word form), "This pleased"
    # (a demonstrative taking up the whole previous sentence).
    with ff.measuring("fs3"):
        doc = TextDoc(PROGRESSION)
        hits = [tier2._picks_up(a, b) for a, b in tier2.thematic_pairs(doc)]
    assert hits == [True, True, False, True, False]
    assert _v(tier2.thematic_progression_score, PROGRESSION) == pytest.approx(0.6)


@needs_spacy
def test_thematic_progression_abstains_below_five_pairs():
    text = "My dog found a bone. It was buried in the yard."
    assert _v(tier2.thematic_progression_score, text) == 0.5


# ── Lexical chains and cohesion ──────────────────────────────────────────────


@needs_spacy
def test_lexical_chain_compares_lemmas():
    # Miss fixed: "dogs" / "dog" (v1 0.0). Content {dog} and {dog, brown}: 1/2.
    text = "I have dogs. My dog is brown."
    assert _v(tier2.lexical_chain_density, text, "v1") == 0.0
    assert _v(tier2.lexical_chain_density, text) == 0.5


@needs_spacy
@pytest.mark.parametrize(
    "text, fs3, v1",
    [
        ("I think that we win.", 0.0, 0.6),  # first person and conjunction "that"
        ("I think that she cheats.", 0.2, 0.6),  # only "she" refers back
        ("Brian ran. Brian won.", 0.25, 0.5),  # the repeat counts, not the first mention
    ],
)
def test_cohesion_counts_ties_only(text, fs3, v1):
    assert _v(tier2.cohesion_device_ratio, text) == pytest.approx(fs3)
    assert _v(tier2.cohesion_device_ratio, text, "v1") == pytest.approx(v1)


# ── Argument steps ───────────────────────────────────────────────────────────


@needs_spacy
@pytest.mark.parametrize(
    "sentence, v1, fs3",
    [
        ("We need to contribute to the food drive.", "K", "N"),
        ("They were enthusiastic about the trip.", "R", "N"),
        ("I waited a while for the bus.", "K", "N"),
        ("There are but three conceivable ways.", "K", "N"),
        ("He moved as though sleep had stiffened his joints.", "K", "N"),
        ("Still, the owner may not be thus engaged.", "R", "N"),
        ("In my opinion, school should start later.", "N", "C"),
        ("I believe recess is important.", "N", "C"),
        ("This is why we should recycle.", "N", "C"),
        ("However, the plan failed.", "K", "K"),
        ("Thus we see the point.", "R", "R"),
    ],
)
def test_argument_step_tags(sentence, v1, fs3):
    assert tier9._tag_move(sentence) == v1
    with ff.measuring("fs3"):
        span = tier2._sentence_spans(TextDoc(sentence))[0]
        assert tier9.tag_move_v3(span) == fs3


@needs_spacy
def test_argument_step_score_does_not_grow_with_length():
    def repeated(k: int) -> str:
        return " ".join(["The plan was set.", "The day was long.", "However, the rain came."] * k)

    short, long = (_v(_structural, repeated(k)) for k in (4, 16))
    assert abs(short - long) < 0.05  # v1: 0.73 vs 0.94 for the same pattern
    assert _v(_structural, repeated(16), "v1") - _v(_structural, repeated(4), "v1") > 0.2


@needs_spacy
def test_argument_steps_share_is_zero_when_no_sentence_has_a_cue():
    # fs3 reads the share of sentences that signal an argument step.
    text = " ".join(f"The dog number {i} ran home." for i in range(12))
    assert _v(_structural, text) == 0.0
    assert _v(_structural, "The dog ran home. However, it rained.") == 0.5  # under 10 sentences


# ── Sentence spread ──────────────────────────────────────────────────────────

UNRELATED = (
    "My dog is named Max. The moon orbits the Earth. Pizza was invented in Italy. "
    "Volcanoes erupt molten rock. Violins have four strings. Glaciers carve deep valleys."
)
ONE_DOG = (
    "My dog is named Max. Max is a brown dog. Max likes his dog bed. Every dog needs "
    "a bed. Max sleeps in his bed. My dog Max is happy."
)


@needs_spacy
def test_spread_is_larger_for_unrelated_sentences():
    # False positive fixed: v1 read six unrelated topics as LESS spread.
    assert _v(_spread, UNRELATED, "v1") < _v(_spread, ONE_DOG, "v1")
    assert _v(_spread, UNRELATED) > _v(_spread, ONE_DOG) + 0.15


@needs_spacy
def test_spread_abstains_under_three_sentences():
    assert _v(_spread, "My dog is named Max. The moon orbits the Earth.") == 0.5


# ── v1 and FEATURE_SET=2 unchanged ───────────────────────────────────────────

CODES = (
    "theological_register_score", "conclusion_strategy_score", "list_marker_preference",
    "citation_style_consistency", "pronoun_reference_density", "sentence_opener_variety",
    "avg_paragraph_length", "thematic_progression_score", "lexical_chain_density",
    "cohesion_device_ratio", "structural_centrist_penalty", "semantic_field_dispersion",
)  # fmt: skip
PAPER = ESSAY + "\n\n" + INLINE + "\n\n" + CITE_MIXED + "\n\n" + SOCIAL

#: Values of the untouched v1 code paths for PAPER (FEATURE_SET=2 gives the
#: same on this paper). semantic_field_dispersion's is the TF-IDF backend's,
#: used when sentence-transformers is not installed.
V1_PAPER = {
    "theological_register_score": 0.18779342723004697,
    "conclusion_strategy_score": 0.0,
    "list_marker_preference": 1.0,
    "citation_style_consistency": 1.0,
    "pronoun_reference_density": 0.5555555555555556,
    "sentence_opener_variety": 0.590920397167889,
    "avg_paragraph_length": 3.0,
    "thematic_progression_score": 0.058823529411764705,
    "lexical_chain_density": 0.025816993464052283,
    "cohesion_device_ratio": 0.3028169014084507,
    "structural_centrist_penalty": 0.8235294117647058,
    "semantic_field_dispersion": 0.0720932299802184,
}


def _has_sentence_transformers() -> bool:
    import importlib.util

    return importlib.util.find_spec("sentence_transformers") is not None


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_v1_and_fs2_unchanged(measurement):
    with ff.measuring(measurement):
        raw = extract_raw_features(PAPER)
    for code in CODES:
        if code == "semantic_field_dispersion" and _has_sentence_transformers():
            continue
        assert raw[code] == pytest.approx(V1_PAPER[code], rel=1e-9, abs=1e-12), code


def test_fs3_differs_from_v1_on_the_same_paper():
    with ff.measuring("fs3"):
        raw = extract_raw_features(PAPER)
    changed = [c for c in CODES if raw[c] != pytest.approx(V1_PAPER[c], rel=1e-9, abs=1e-12)]
    assert len(changed) >= 8


@pytest.mark.parametrize(
    "text, found",
    [
        # People named Grace or Christian are not doctrine.
        ("Grace met Faith at school. Grace likes art.", []),
        ("Hope and Joy came too. Christian ate.", []),
        ("Grace laughed. Grace sat down. We all thanked Grace.", []),
        ("Grace Kelly was an actress.", []),
        ("Christian Smith wrote it.", []),
        ("Grace said hello. We rest on Grace alone.", ["Grace"]),
        ("A boy named Christian was late.", []),
        # One such place settles only itself.
        ("Aunt Grace sings. God's Grace is free. Grace abounds.", ["God's", "Grace", "Grace"]),
        ("My friend Christian was late. The Christian faith is old.", ["Christian"]),
        # Even after two, the plain doctrine use still counts.
        (
            "Christian laughed. My friend Christian was late. Christian hope is patient.",
            ["Christian"],
        ),
        # Doctrine words take verbs too, and one believer is not a name.
        ("Grace teaches us. Grace says: yes, the record matters.", ["Grace", "Grace"]),
        ("Grace met me on the road.", ["Grace"]),
        ("Grace joined heaven to earth.", ["Grace", "heaven"]),
        ("Grace ran to meet the prodigal. Grace smiled on him.", ["Grace", "Grace"]),
        ("Grace sent Paul to the Gentiles. Grace is free.", ["Grace", "Gentiles", "Grace"]),
        ("Every Christian ate the bread.", ["Christian"]),
        ("This is the freedom of Christian thought.", ["Christian"]),
        ("Those who are named Christian must love.", ["Christian"]),
        (
            "Our sister Christian churches differ. Christian unity matters.",
            ["Christian", "churches", "Christian"],
        ),
    ],
)
def test_people_named_grace_or_christian_are_not_theology_words(text, found):
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        assert [doc.clean[a:b] for a, b in tier3.theology_spans(doc)] == found
