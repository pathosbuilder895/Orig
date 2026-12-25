"""FEATURE_SET=3: sentence starters, ties, argument steps and theology words.

Every expected number was worked out by hand from the published definition
before the counter was run (2026-12-24): first words by rarefaction (Hurlbert
1971), cohesive ties (Halliday & Hasan 1976), finite dependent clauses (Hunt
1965), simple linear progression (Danes 1974), signalled argument steps.
"""

from __future__ import annotations

import pytest

from original.features import feature_flags as ff
from original.features import opportunity, tier2, tier3, tier5, tier9
from original.features.tier1 import TextDoc

with ff.measuring("fs3"):
    HAS_SPACY = TextDoc("You may go.").spacy_doc is not None
needs_spacy = pytest.mark.skipif(not HAS_SPACY, reason="en_core_web_sm not installed")


@pytest.fixture(autouse=True)
def _fs3():
    with ff.measuring("fs3"):
        yield


# ── Variety in sentence starters ─────────────────────────────────────────────


def _starts(words: str) -> str:
    return " ".join(f"{w} saw the bus go by." for w in words.split())


@pytest.mark.parametrize(
    "text, value",
    [
        (_starts("Mom Dad Sam We They Everyone Nobody I"), 1.0),  # 8 of 8
        (_starts("I " * 8), 1 / 8),
        (_starts("I We " * 4), 2 / 8),
        (_starts("I We He She " * 2), 4 / 8),
        # Nine sentences, one "We": "I" is in every draw of 8; "We" is missed in
        # 1 draw of 9. (1 + 8/9) / 8 = 17/72.
        (_starts("I " * 8 + "We"), 17 / 72),
        # Quotation marks are skipped and capitals ignored: stop, the, the,
        # the, i, i, i, my = 4 words.
        (
            '"Stop!" he said. The bus left. The dog ran. The end came. I sat. I ate. I slept. '
            "My mom called.",
            4 / 8,
        ),
        # "I'm" is a word of its own as typed; so is a number: i'm, i, 20, the,
        # the, the, a, a = 5 words.
        (
            "I\u2019m tall. I ran home. 20 students came. The bus left. The dog ran. The end came. "
            "A cat hid. A bird sang.",
            5 / 8,
        ),
        # A heading is not a sentence: 8 sentences, all "The".
        ("My Report\n\n" + _starts("The " * 8), 1 / 8),
        # Ten different articles-and-nouns are not ten different starters.
        (_starts("The A " * 5), 2 / 8),
        (_starts("The A My Every This Some Our Each"), 1.0),  # one kind, eight words
    ],
)
def test_starter_variety_by_hand(text, value):
    # Two words that each open half of 10 sentences: each is missed only if all
    # 8 drawn come from the other 5, which cannot happen, so 2/8.
    assert tier2.sentence_opener_variety(TextDoc(text)) == pytest.approx(value, abs=1e-6)


def test_starter_variety_does_not_fall_as_the_same_paper_goes_on():
    pattern = "The I We He She They It Then "
    short, long = (tier2.sentence_opener_variety(TextDoc(_starts(pattern * k))) for k in (2, 10))
    # Different words / sentences would read 8/16 and 8/80. Here each word is
    # missed by a draw of 8 with chance C(14,8)/C(16,8) = 3003/12870 = 7/30.
    assert short == pytest.approx(23 / 30)
    assert abs(short - long) < 0.12


def test_starter_variety_needs_eight_sentences_and_no_parser():
    seven = TextDoc(_starts("I We He She They Mom Dad"))
    assert tier2.opener_opportunities(seven) == 7
    assert tier2.sentence_opener_variety(seven) == 0.0
    assert "sentence_opener_variety" in opportunity.below_floor(
        opportunity.opportunity_counts(seven.raw)
    )


def test_a_sentence_opening_with_a_removed_quotation_has_no_starter():
    from original.features.text_rules import GAP

    doc = TextDoc("The bus left. The dog ran.")
    doc.sentences = ["The bus left.", f"{GAP} is what Paul wrote.", "He agreed."]
    assert tier2.first_words(doc) == ["the", "he"]


# ── Words tying the text together ────────────────────────────────────────────


@needs_spacy
@pytest.mark.parametrize(
    "text, ties, words",
    [
        ("Maya has a dog. The dog is old. However, she loves him.", 4, 12),  # dog However she him
        ("I like bread and butter. We eat at noon.", 0, 9),  # "and" joins two words
        ("It is raining. It is important to stay dry.", 0, 9),  # "it" points at nothing
        ("The book that I read was long. My sister has a cat.", 0, 12),
        ("Sam found a map. The map was torn. He fixed it with tape.", 3, 13),
        # "river" comes back after three sentences: too far.
        ("The river flooded. We moved upstairs. Mom made soup. The river fell.", 0, 12),
        ("The class planted seeds. As a result, the seeds grew. This surprised the class.", 4, 14),
        # dog, For example, dog: "for example" links, and "Dogs" is the plural of "dog".
        ("Dogs need walks. A dog gets bored. For example, my dog chews shoes.", 3, 13),
        # This, For example: the "example" inside the link is not a second tie.
        ("This is an example of luck. For example, Sam won.", 2, 10),
        ("We lost our key. Because of this, we sat outside.", 1, 10),  # one tie, not two
        ("The storm hit at noon. After that, the lights died.", 1, 10),
        ("You should study. You will pass if you try.", 0, 9),
    ],
)
def test_ties_by_hand(text, ties, words):
    doc = TextDoc(text)
    assert doc.word_count == words
    assert tier2.cohesion_device_ratio(doc) * words == pytest.approx(ties)


@needs_spacy
def test_a_name_opening_a_sentence_keeps_its_own_form():
    # "James" is not the plural of anything the paper uses.
    doc = TextDoc("James ran. Then James sat.")
    assert [tier2._lemma(t) for t in doc.spacy_doc if t.text == "James"] == ["james", "james"]


@needs_spacy
@pytest.mark.parametrize(
    "text", ["Dogs bark. A dog ran.", "Boxes fell. One box broke.", "Puppies ran. A puppy sat."]
)
def test_a_plural_opening_a_sentence_matches_its_singular(text):
    doc = TextDoc(text).spacy_doc
    doc[0].tag_, doc[0].pos_ = "NNP", "PROPN"  # as the parser often reads it
    singular = next(t for t in doc if t.lower_ in {"dog", "box", "puppy"})
    assert tier2._lemma(doc[0]) == tier2._lemma(singular)


# ── Building on the previous sentence ────────────────────────────────────────


@needs_spacy
@pytest.mark.parametrize(
    "text, builds",
    [
        ("The farmer planted a tree. The tree grew tall.", True),
        ("Our town passed a new law. This law bans plastic bags.", True),
        ("The storm broke our window. This made my dad angry.", True),
        ("I bought a kite. It flew very high.", True),
        ("My uncle fixes cars. Cars are his whole life.", True),
        ("The team won the game. Winning the game made us proud.", True),
        ("She wrote about whales. Because whales sing, she recorded them.", True),
        ("Rivers carry sand. Such a load slows the water.", True),
        ("Sam ran home. Sam ate lunch.", False),  # same subject
        ("Ann has a brother. She likes him.", False),
        ("The dog barked. It was hungry.", False),
        ("We visited the zoo. The lions were asleep.", False),
        ("The teacher read a story. The class liked the story.", False),  # repeated at the end
        ("We saw a movie. It was raining outside.", False),
    ],
)
def test_builds_on_the_previous_sentence_by_hand(text, builds):
    ((a, b),) = tier2.thematic_pairs(TextDoc(text))
    assert tier2._picks_up(a, b) is builds


# ── Subordinate clauses ──────────────────────────────────────────────────────


@needs_spacy
@pytest.mark.parametrize(
    "text, clauses, words",
    [
        ("Because it rained, we stayed inside.", 1, 6),
        ("I think that she is right.", 1, 6),
        ("The dog that barked woke me.", 1, 6),
        ("The book I read was long.", 1, 6),
        ("I want to go home.", 0, 5),
        ("Running fast, Sam caught the bus.", 0, 6),
        ("She sang and he danced.", 0, 5),
        ("I know that he left because he was tired.", 2, 9),
        ("Whoever broke the lamp should pay.", 1, 6),
        ("After lunch we played soccer.", 0, 5),
        ("She asked if we were ready.", 1, 6),
        ("My mom made me clean my room.", 0, 7),
        ("The song played by the band was loud.", 0, 8),
        ("If you help me, I will finish before the bus comes.", 2, 11),
        ("The cat is bigger than the dog.", 0, 7),
    ],
)
def test_subordinate_clauses_by_hand(text, clauses, words):
    assert tier5.subordination_ratio(TextDoc(text)) == pytest.approx(100 * clauses / words)


# ── Sentences that signal an argument step ───────────────────────────────────


@needs_spacy
@pytest.mark.parametrize(
    "sentence, step",
    [
        ("Why do we need homework?", "Q"),
        ("But the plan failed.", "K"),
        ("Although it was late, we stayed.", "K"),
        ("While dogs are loud, cats are quiet.", "K"),
        ("On the other hand, cats are quiet.", "K"),
        ("Therefore, we need more buses.", "R"),
        ("As a result, the team lost.", "R"),
        ("In conclusion, dogs are the best pets.", "R"),
        ("To summarize, the plan worked.", "R"),
        ("For example, my school has no gym.", "E"),
        ("According to the article, bees are dying.", "E"),
        ("The article states that bees are dying.", "E"),
        ("Another example would be the lunch line.", "E"),
        ("To name one good example, we recycle.", "E"),
        ("I believe recess is important.", "C"),
        ("Schools should start later.", "C"),
        ("Students must wear a helmet.", "C"),
        ("This proves that the law works.", "C"),
        # Tempting words that signal nothing.
        ("We walked to the store.", "N"),
        ("The butterfly landed on a leaf.", "N"),
        ("While I slept, the cat ate my dinner.", "N"),  # time
        ("While we were waiting, the bell rang.", "N"),
        ("I hummed while walking home.", "N"),
        ("Everyone but Sam left.", "N"),  # except
        ("Not only did it rain but it snowed.", "N"),  # adds
        ("She drank water instead of milk.", "N"),
        ("He must be tired by now.", "N"),  # a guess
        ("He wrote notes to summarize the talk.", "N"),
        ("Leaders share ideas, thus helping the team grow.", "N"),
        ("The score was tied at 4:30.", "N"),
        ("My brother set an example of courage.", "N"),
    ],
)
def test_argument_steps_by_hand(sentence, step):
    (span,) = tier2._sentence_spans(TextDoc(sentence))
    assert tier9.tag_move_v3(span) == step


@needs_spacy
def test_dialogue_in_a_story_is_not_evidence():
    (span,) = tier2._sentence_spans(TextDoc('Mia said, "I am never going back there again."'))
    assert tier9.tag_move_v3(span) == "E"  # a quotation in an essay
    assert tier9.tag_move_v3(span, story=True) == "N"


@needs_spacy
def test_share_of_signalling_sentences_by_hand():
    # Steps: C, E, K, R of ten sentences = 0.4.
    text = (
        "I think our town needs a pool. For example, the lake is far away. The bus is slow. "
        "My friends swim on Fridays. However, the lake has no guard. The water is cold. "
        "Two kids got sick. The town owns a big field. Therefore, the pool could go there. "
        "The field is flat."
    )
    assert tier9.extract_tier9_standalone(TextDoc(text)) == {"structural_centrist_penalty": 0.4}


# ── Theology words ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text, found",
    [
        ("Jesus taught his disciples to pray.", ["Jesus", "pray"]),
        ("The church teaches that salvation comes by grace.", ["church", "salvation", "grace"]),
        ("The Holy Spirit came at Pentecost.", ["Holy Spirit", "Pentecost"]),
        ("Christ died on the cross for sinners.", ["Christ", "the cross", "sinners"]),
        ("The Lord is my shepherd.", ["The Lord"]),
        ("The pastor preached about sin.", ["pastor", "preached", "sin"]),
        ("God's grace leads to regeneration.", ["God's", "grace", "regeneration"]),
        ("Calvin's doctrine of providence comforts us.", ["doctrine", "providence"]),
        ("Israel worshipped other gods, but God was patient.", ["worshipped", "gods", "God"]),
        # The same words in other school subjects.
        ("A starfish can regenerate an arm. Regeneration takes a year.", []),
        ("We drove to Providence, Rhode Island, for the game.", []),
        ("The Greek gods lived on Mount Olympus. Ares was the god of war.", []),
        ("The serfs worked the land and paid the lord in grain.", []),
        ("In the Lord of the Flies the boys make a fire.", []),
        ("My sister joined the cross country team.", []),
        ("The cross section of a stem shows tubes.", []),
        ("The poem is a pastoral about sheep.", []),
        ("In this passage the narrator describes winter.", []),
    ],
)
def test_theology_words_by_hand(text, found):
    doc = TextDoc(text)
    assert [doc.clean[a:b] for a, b in tier3.theology_spans(doc)] == found
