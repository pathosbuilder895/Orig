"""Hand-worked texts for the reference measurements of structure, words and
sources (``validation/habit_accuracy/reference_structure.py``,
``reference_words.py``, ``reference_sources.py``).

Every expected number is worked out in the comment beside it from the settled
definition, never copied from the code's output.
"""

from __future__ import annotations

import itertools

import pytest

from validation.habit_accuracy import plain_text
from validation.habit_accuracy import reference_sources as sources
from validation.habit_accuracy import reference_structure as structure
from validation.habit_accuracy import reference_words as ref_words

REFS = {**structure.REFERENCES, **ref_words.REFERENCES, **sources.REFERENCES}


def _made_up(n: int) -> list[str]:
    """n different made-up words of four letters."""
    return ["".join(p) for p in itertools.islice(itertools.product("bdfgkl", repeat=4), n)]


def _n(n: int) -> str:
    """A sentence of n words."""
    return " ".join(["Stone", *["stone"] * (n - 1)]) + "."


FIVE = "Rivers and forests and castles and gardens and mountains shine. "  # 10 words
SMALL = "It was to be as he was to us. "  # 9 words, none of 4 letters

EIGHT = "Rain fell. Dogs ran. Birds sang. Men slept. Bells rang. Boys sat. Snow melted. Kings died."
FIVE_VERBS = (
    "Calvin argues that grace is free. Luther claims that faith is a gift. Barth says that God "
    "speaks. Augustine writes that love is the law. Wesley shows that holiness grows."
)
QUOTE_40 = " ".join(["faith"] * 40)

CASES = [
    # -- sentence_opener_variety: expected different first words in 8, over 8
    # Eight sentences, eight openers: all 8 are drawn, 8/8.
    ("sentence_opener_variety", EIGHT, 1.0),
    # Eight sentences, all "The": 1/8.
    ("sentence_opener_variety", "The dog ran. " * 8, 1 / 8),
    # Nine sentences, eight "The" and one "Dogs". "The" is always drawn; "Dogs" is
    # left out in 1 of the 9 draws, so 1 + 8/9 = 17/9, over 8 = 17/72.
    ("sentence_opener_variety", "The dog ran. " * 8 + "Dogs bark.", 17 / 72),
    # Seven sentences: below the floor. "Mr. Hart" does not make an eighth.
    ("sentence_opener_variety", "The dog ran. " * 6 + "The man met Mr. Hart.", None),
    # -- cohesion_device_ratio
    # 3 + 2 + 3 = 8 words. "It" points back; the second "dog" repeats. 2/8.
    ("cohesion_device_ratio", "The dog ran. It barked. The dog slept.", 2 / 8),
    # 5 words: "He", "she", and "and" between two clauses. 3/5.
    ("cohesion_device_ratio", "He came and she left.", 3 / 5),
    # 5 words: "He" only; "and" joins two nouns. 1/5.
    ("cohesion_device_ratio", "He bought bread and milk.", 1 / 5),
    # 4 + 5 = 9 words: "However" and, in it, "rain" again. "Birds", "sang" are new.
    # First sentence nothing; 2/9.
    ("cohesion_device_ratio", "Rain fell all night. However, rain helps the grass.", 2 / 9),
    # -- structural_centrist_penalty: share of sentences with an open cue
    # Question yes; "everyone but Sam" no; example yes; "while I slept" is time, no.
    (
        "structural_centrist_penalty",
        "Is water free? Everyone but Sam left. For example, rivers flood. He read while I slept.",
        2 / 4,
    ),
    # "not only ... but" no; "However" yes; "I believe" yes; plain statement no.
    (
        "structural_centrist_penalty",
        "She was not only tired but hungry. However, the rain stopped. I believe the plan is "
        "wise. The town is old.",
        2 / 4,
    ),
    # "While some praise" contrasts, ", but the cat stayed" contrasts inside the
    # sentence, "Therefore" concludes; the last two signal nothing. 3/5.
    (
        "structural_centrist_penalty",
        "While some praise the law, others fear it. The dog ran, but the cat stayed. Therefore "
        "the king must go. The sea is cold. Birds sing.",
        3 / 5,
    ),
    # -- thematic_progression_score: pairs whose opening picks up the last end
    # "castle" ends one and opens the next: yes. "Birds": no. 1/2.
    ("thematic_progression_score", "The king built a castle. The castle burned. Birds sang.", 0.5),
    # "This defeat" sums up the end: yes. "This morning" is a time: no. 1/2.
    (
        "thematic_progression_score",
        "The king lost the war. This defeat ended the reign. This morning the sun rose.",
        0.5,
    ),
    # "It" is the lamp: yes. "It is clear that" points to nothing: no. 1/2.
    (
        "thematic_progression_score",
        "She bought a lamp. It was broken. It is clear that rain fell.",
        0.5,
    ),
    # One sentence has no pair.
    ("thematic_progression_score", "The king built a castle.", None),
    # -- subordination_ratio: finite dependent clauses per 100 words
    # 8 words; "that he left", "because she cried": 2/8 = 25 per 100.
    ("subordination_ratio", "I know that he left because she cried.", 25.0),
    # 6 words; "I saw" is a relative clause with "that" dropped: 1/6.
    ("subordination_ratio", "The man I saw was tall.", 100 / 6),
    # 4 words; "to leave" is not finite.
    ("subordination_ratio", "He wants to leave.", 0.0),
    # 5 words; what is said stands on its own, it does not depend on "he said".
    ("subordination_ratio", '"I will go," he said.', 0.0),
    # -- conclusion_strategy_score: how many of three closing moves, over 3
    # Sums up ("In conclusion"), draws ("Therefore"), opens a question: 3/3.
    (
        "conclusion_strategy_score",
        "The sea is wide.\n\nIn conclusion, the sea matters. Therefore we must sail. Who will go?",
        1.0,
    ),
    # Only "thus" in the last paragraph; the question stands in the first. 1/3.
    ("conclusion_strategy_score", "Who will go?\n\nThe sea is thus a road.", 1 / 3),
    # No move.
    ("conclusion_strategy_score", "The sea is wide.\n\nThe sea is cold.", 0.0),
    # One paragraph has no conclusion of its own.
    ("conclusion_strategy_score", "In conclusion, the sea matters.", None),
    # -- theological_register_score: per 100 words
    # 5 words; "God" and "sinners" plain, "grace" beside them: 3/5 = 60.
    ("theological_register_score", "God gives grace to sinners.", 60.0),
    # "justified" and "election" in their everyday sense, no theology near: 0.
    ("theological_register_score", "The expense was justified by the election.", 0.0),
    # Grace is a woman: 0.
    ("theological_register_score", "Grace walked home. She was tired.", 0.0),
    # 7 words, "sacrament": 100/7.
    ("theological_register_score", "He talked about the sacrament every day.", 100 / 7),
    # -- burstiness: SD / mean of words per sentence
    # 2, 4, 6, 8, 10 words: mean 6, squares 16+4+0+4+16 = 40, 40/5 = 8, sqrt(8)/6.
    ("burstiness", " ".join(_n(k) for k in (2, 4, 6, 8, 10)), 8**0.5 / 6),
    # Five sentences of three words; "Mr." and "J. S." end nothing. SD 0... the
    # third has "Mr. Hart met J. S. Bell." = 6 words, the others 3: mean 18/5 = 3.6,
    # squares 4 x 0.36 + 5.76 = 7.2, 7.2/5 = 1.44, SD 1.2, 1.2/3.6 = 1/3.
    ("burstiness", "The dog ran. " * 2 + "Mr. Hart met J. S. Bell. " + "The dog ran. " * 2, 1 / 3),
    # Four sentences: below the floor.
    ("burstiness", "The dog ran. " * 4, None),
    # -- perplexity_proxy: share of letter-only words off the common list
    # 5 words, "thaumaturge" is rare: 1/5.
    ("perplexity_proxy", "The church has a thaumaturge.", 1 / 5),
    # "Zwingli" (a name inside the sentence) and "1523" are left out; the four
    # left (the, people, saw, in) are common.
    ("perplexity_proxy", "The people saw Zwingli in 1523.", 0.0),
    # 6 words; "can't" and "day's" are common because "can" and "day" are. 1/6.
    ("perplexity_proxy", "He can't see the day's perspicacity.", 1 / 6),
    # -- vocabulary_introduction_rate
    # 120 different words, tenths every 12: 0.1, 0.2, ... 1.0, mean 0.55.
    ("vocabulary_introduction_rate", " ".join(_made_up(120)), 0.55),
    # 60 different words, then the same 60: 12/60 = 0.2, 0.4, 0.6, 0.8, 1.0, then five
    # more of 1.0. Sum 3 + 5 = 8, mean 0.8.
    ("vocabulary_introduction_rate", " ".join(_made_up(60) * 2), 0.8),
    # 300 different words: 51 stretches of 250, each 0.55.
    ("vocabulary_introduction_rate", " ".join(_made_up(300)), 0.55),
    # 100 words: below the floor.
    ("vocabulary_introduction_rate", " ".join(_made_up(100)), None),
    # -- repetition_gap_entropy
    # The 10-word sentence 12 times, 120 words: every word used 12 times, gap 10,
    # average spacing 120/12 = 10, so every scaled gap is 1 and the SD is 0.
    ("repetition_gap_entropy", FIVE * 12, 0.0),
    # Uses at the 1st, 2nd and 12th ten of 120 words: gaps 10 and 100, average spacing
    # 120/3 = 40, scaled 0.25 and 2.5. Mean 1.375, SD 1.125, ratio 9/11.
    ("repetition_gap_entropy", FIVE * 2 + SMALL * 10 + FIVE, 9 / 11),
    # No content word of 4 letters is repeated: under 5 repeated words.
    ("repetition_gap_entropy", FIVE + SMALL * 13, None),
    # -- transition_predictability: mean cosine of neighbouring paragraphs
    # (cat, chase, mouse) with (cat, chase, bird): 2/(sqrt 3 x sqrt 3) = 2/3; then the
    # same words again, 1. Mean 5/6.
    (
        "transition_predictability",
        "Cats chase mice.\n\nCats chase birds.\n\nCats chase birds.",
        5 / 6,
    ),
    # Nothing in common.
    (
        "transition_predictability",
        "Cats chase mice.\n\nRivers flood towns.\n\nTeachers write books.",
        0.0,
    ),
    # Dictionary forms: "Dogs chased" and "The dog chases" are the same two words.
    (
        "transition_predictability",
        "Dogs chased cats.\n\nThe dog chases a cat.\n\nA dog chased the cats.",
        1.0,
    ),
    # Two paragraphs: below the floor.
    ("transition_predictability", "Cats chase mice.\n\nCats chase birds.", None),
    # -- filler_hedge_cluster_rate
    # Five sentences soften; only "might possibly" holds two. 1/5.
    (
        "filler_hedge_cluster_rate",
        "Perhaps he left. It might possibly rain. The plan may work. This is probably true. "
        "The cost is somewhat high.",
        1 / 5,
    ),
    # Purpose ("so that we may"), concession ("though they may") and duty do not
    # soften, so five softened sentences remain, none with two. 0/5.
    (
        "filler_hedge_cluster_rate",
        "Perhaps he left. It might rain. The plan seems good. This is probably true. The cost "
        "is somewhat high. He died so that we may live. Though they may shout, he stays. We "
        "must pray.",
        0.0,
    ),
    # Six soften; "perhaps ... about fifty" and "seems ... almost all" hold two. 2/6.
    (
        "filler_hedge_cluster_rate",
        "Perhaps he walked about fifty miles. It seems that almost all men died. The plan may "
        "work. This is probably true. The cost is somewhat high. Maybe he left.",
        2 / 6,
    ),
    # Four softened sentences: below the floor.
    ("filler_hedge_cluster_rate", "Perhaps he left. " * 4, None),
    # -- signal_verb_entropy: expected different citing verbs in 5, over 5
    # argue, claim, say, write, show: 5/5.
    ("signal_verb_entropy", FIVE_VERBS, 1.0),
    # Five times "argue": 1/5.
    ("signal_verb_entropy", "Calvin argues that grace is free. " * 5, 1 / 5),
    # argue x 5 and show x 1. "Argue" is always drawn; "show" is missed in 1 draw of
    # 6: 1 + 5/6 = 11/6, over 5 = 11/30.
    (
        "signal_verb_entropy",
        "Calvin argues that grace is free. " * 5 + "Wesley shows that holiness grows.",
        11 / 30,
    ),
    # Four verbs; "some say" names no source.
    (
        "signal_verb_entropy",
        "Calvin argues that grace is free. " * 4 + "Some say that grace is free.",
        None,
    ),
    # -- signal_verb_assertiveness
    # 0.5 (argue, claim, say, write) x 4 and 1 (show): 3/5.
    ("signal_verb_assertiveness", FIVE_VERBS, 0.6),
    # Denied "show" 0.5, suggest 0, believe 0, prove 1, point out 1: 2.5/5.
    (
        "signal_verb_assertiveness",
        "Calvin does not show that grace is free. Luther suggests that faith is a gift. Barth "
        "believes that God speaks. Augustine proves that love is the law. Wesley points out "
        "that holiness grows.",
        0.5,
    ),
    # All tentative.
    ("signal_verb_assertiveness", "Calvin suggests that grace is free. " * 5, 0.0),
    # -- source_loyalty_index: chance that two citations share a source
    # Smith, Smith, Jones: 2 x 1 / (3 x 2) = 1/3.
    (
        "source_loyalty_index",
        "Grace is free (Smith 12). Faith is a gift (Smith 14). Love is the law (Jones 4).",
        1 / 3,
    ),
    # Ibid. and a bare page repeat Smith: 3 x 2 / (3 x 2) = 1.
    (
        "source_loyalty_index",
        "Grace is free (Smith 12). Faith is a gift (Ibid.). Love is the law (15).",
        1.0,
    ),
    # Four sources once each; one bracket holds two of them.
    (
        "source_loyalty_index",
        "Grace is free (Smith 2001; Jones 1999). Faith is a gift (Rom. 8:28). Love is the "
        "law (Barth 4).",
        0.0,
    ),
    # Two citations: below the floor.
    ("source_loyalty_index", "Grace is free (Smith 12). Faith is a gift (Smith 14).", None),
    # -- citation_position_pref: share with the source named in the sentence
    # "Calvin argues ... (45)" is one citation, named; the other two are not. 1/3.
    (
        "citation_position_pref",
        "Calvin argues that grace is free (45). Faith is a gift (Luther 3). Love is the law "
        "(Barth 9).",
        1 / 3,
    ),
    # Smith (2001) and John 3:16 are named in the sentence, Jones is not. 2/3.
    (
        "citation_position_pref",
        "Smith (2001) argues that grace is free. Faith is a gift (Jones 1999). In John 3:16 we "
        "read of love.",
        2 / 3,
    ),
    # Note marks with nobody named.
    ("citation_position_pref", "Grace is free.[1] Faith is a gift.[2] Love is the law.[3]", 0.0),
    # -- paraphrase_density: crediting sentences with no quotation of 3+ words
    # Four credit a source; one quotes five words. The two-word quotation is too
    # short to count, and the last sentence credits nobody. 3/4.
    (
        "paraphrase_density",
        'Calvin argues that grace is free (45). Luther writes, "faith is a living thing" (3). '
        'Barth calls this "strange grace" (9). Love is the law (Smith 4). The sea is cold.',
        3 / 4,
    ),
    # All three in the writer's own words, a note mark included.
    (
        "paraphrase_density",
        "Grace is free (Calvin 45). Faith is a gift.[1] Love is the law (Smith 4).",
        1.0,
    ),
    # Three of three quote.
    ("paraphrase_density", 'The text says "grace is always free" (Calvin 45). ' * 3, 0.0),
    # Two crediting sentences: below the floor.
    ("paraphrase_density", "Grace is free (Calvin 45). " * 2, None),
    # -- citation_style_consistency: share of the most used format
    # Page: Smith 12 and the bare 45; date: Jones 1999; scripture: Rom. 8:28. 2/4.
    (
        "citation_style_consistency",
        "Grace is free (Smith 12). It is given (45). Faith is a gift (Jones 1999). Love is the "
        "law (Rom. 8:28).",
        2 / 4,
    ),
    # Three marks, one format. "Calvin argues" is no format.
    (
        "citation_style_consistency",
        "Calvin argues that grace is free. Faith is a gift.[1] Love is the law.[2] Hope is "
        "sure.[3]",
        1.0,
    ),
    # Scripture and play are one group: 3 of 4, against one note.
    (
        "citation_style_consistency",
        "Grace is free (John 3:16). Life is short (Hamlet 3.1.56). Love is the law (Rom. "
        "8:28). Hope is sure.[1]",
        3 / 4,
    ),
    # Two markers: below the floor; "(1845)" after "that year" is only a date.
    (
        "citation_style_consistency",
        "Grace is free (Smith 12). Faith is a gift (Smith 14). He died that year (1845).",
        None,
    ),
    # -- ibid_usage_rate
    # Four notes, two of them ibid. or op. cit.
    (
        "ibid_usage_rate",
        "Grace is free.[1] Faith is a gift.[2] Love is the law.[3] Hope is sure.[4]\n\nNotes\n\n"
        "1. John Calvin, Institutes, 45.\n2. Ibid., 46.\n3. Karl Barth, Dogmatics, 9.\n"
        "4. Calvin, op. cit., 50.",
        2 / 4,
    ),
    # Used in brackets: two of three bracketed citations.
    (
        "ibid_usage_rate",
        "Grace is free (Smith 3). Faith is a gift (ibid.). Love is the law (ibid., 4).",
        2 / 3,
    ),
    # Three bracketed citations, no ibid.
    (
        "ibid_usage_rate",
        "Grace is free (Smith 3). Faith is a gift (Jones 5). Love is the law (Barth 4).",
        0.0,
    ),
    # Two notes: below the floor.
    (
        "ibid_usage_rate",
        "Grace is free.[1] Faith is a gift.[2]\n\nNotes\n\n1. Calvin, Institutes, 45.\n2. Ibid.",
        None,
    ),
    # -- citation_density_cv: SD / mean of citations per paragraph
    # 2, 0 and 1: mean 1, squares 1 + 1 + 0 = 2, sqrt(2/3).
    (
        "citation_density_cv",
        "Grace is free (Smith 12). Faith is a gift (Jones 4).\n\nThe sea is cold.\n\nLove is the "
        "law (Barth 9).",
        (2 / 3) ** 0.5,
    ),
    # One each: even.
    ("citation_density_cv", "Grace is free (Smith 12).\n\nFaith is a gift (Jones 4).", 0.0),
    # 3 and 1: mean 2, SD 1.
    (
        "citation_density_cv",
        "Grace is free (Smith 12). Faith is a gift (Jones 4). Hope is sure (Rom. 8:28).\n\n"
        "Love is the law (Barth 9).",
        0.5,
    ),
    # No citation at all.
    ("citation_density_cv", "The sea is cold.\n\nThe sea is wide.", None),
    # -- block_quote_rate: words per 1,000
    # 60 words of prose and an indented quotation of 40; "(Smith 12)" is not counted:
    # 40/100 = 400 per 1,000.
    ("block_quote_rate", f"{_n(60)}\n\n        {QUOTE_40} (Smith 12).", 400.0),
    # Not indented, after a colon, cited at its end: 40 of 60 + 40.
    ("block_quote_rate", f"{_n(60)[:-1]}:\n\n{QUOTE_40} (Smith 12).", 400.0),
    # Four ">" lines of 5 words are long enough by lines: 20 of 80 + 20 = 200.
    ("block_quote_rate", _n(80) + "\n\n" + "\n".join(["> faith and hope and love"] * 4), 200.0),
    # Ten indented words on one line reach neither 40 words nor 4 lines.
    ("block_quote_rate", f"{_n(60)}\n\n        {' '.join(['faith'] * 9)} ends.", 0.0),
    # A character's speech in a story, set in.
    (
        "block_quote_rate",
        f'{_n(60)}\n\n        "{" ".join(["go"] * 45)}," he said, and left the room.',
        0.0,
    ),
    # An indented heading.
    ("block_quote_rate", f"{_n(60)}\n\n        The Marks of the Church\n\n{_n(60)}", 0.0),
    # -- list_marker_preference: share of items written inside sentences
    # Three in sentences, two set out: 3/5.
    (
        "list_marker_preference",
        "First, we eat. Second, we sleep. Finally, we work.\n\n1. Bread\n2. Milk",
        3 / 5,
    ),
    # Run-in numbers only: 2/2.
    ("list_marker_preference", "We need (1) bread and (2) milk before the storm.", 1.0),
    # Set out only: 0/3.
    ("list_marker_preference", "We need these:\n\n- bread\n- milk\n- salt", 0.0),
    # A lone "First" is not a list.
    ("list_marker_preference", "First, a word of thanks. The sea is cold.", None),
]

_SETTLED = """
sentence_opener_variety cohesion_device_ratio structural_centrist_penalty
thematic_progression_score subordination_ratio conclusion_strategy_score
theological_register_score burstiness perplexity_proxy vocabulary_introduction_rate
repetition_gap_entropy transition_predictability filler_hedge_cluster_rate
signal_verb_entropy signal_verb_assertiveness source_loyalty_index citation_position_pref
paraphrase_density citation_style_consistency ibid_usage_rate citation_density_cv
block_quote_rate list_marker_preference
""".split()


@pytest.mark.parametrize(
    ("code", "text", "expected"), CASES, ids=[f"{c[0]}-{i}" for i, c in enumerate(CASES)]
)
def test_hand_worked(code, text, expected):
    got = REFS[code]["fn"](text)
    if expected is None:
        assert got is None
    else:
        assert got == pytest.approx(expected, abs=1e-9)


def test_every_settled_habit_has_three_worked_texts():
    count = {c: sum(1 for case in CASES if case[0] == c) for c in _SETTLED}
    assert min(count.values()) >= 3, count


@pytest.mark.parametrize("code", _SETTLED)
def test_nothing_to_read_gives_no_reading(code):
    assert REFS[code]["fn"]("") is None


def test_hard_wrapped_lines_without_blank_lines_are_joined():
    # A full margin of about 60 characters; the third line stops short after a
    # full stop, so a paragraph ends there.
    text = (
        "The church is the body of Christ and the assembly of all the\n"
        "people who are called by his name in every place and in each\n"
        "age of the world.\n"
        "The marks of the church are the preaching of the word and of\n"
        "the sacraments, and where these are found the church is also\n"
        "found.\n"
    )
    assert [len(p) for p in plain_text.paper(text).paragraphs] == [1, 1]


def test_sentences_do_not_end_after_titles_initials_or_chapter_numbers():
    s = "Col. J. S. Hart met Dr. Bell at St. Paul. He read John xx. 22 there. So am I. We left."
    assert plain_text.split_sentences(s) == [
        "Col. J. S. Hart met Dr. Bell at St. Paul.",
        "He read John xx. 22 there.",
        "So am I.",
        "We left.",
    ]


def test_headings_notes_and_set_off_quotations_are_not_sentences():
    text = (
        "The Marks of the Church\n\nThe church is one. It is holy.\n\n"
        "        Hear, O Israel, the word of the prophet.\n\n[1] Calvin, Institutes, 45."
    )
    assert plain_text.paper(text).sentences == ["The church is one.", "It is holy."]
