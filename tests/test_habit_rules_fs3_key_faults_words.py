"""Words and phrases the answer key showed fs3 missing or misreading
(validation/answer_key, 2026-12-23). Sentences here are invented; none is
from the answer-key papers."""

from __future__ import annotations

import pytest

from original import evidence as ev
from original.features import feature_flags as ff

pytest.importorskip("spacy")


def places(text: str, code: str) -> list[str]:
    with ff.measuring("fs3"):
        reading = ev.read_paper(text, code)
        return [text[p.start : p.end].lower() for p in reading.places or ()]


def counted(text: str, code: str, words: str) -> bool:
    return any(words.lower() in p for p in places(text, code))


FILLER = (
    " The river rises early in the spring. Farmers near the bank watch the water every day. "
    "The town keeps a record of each flood."
)


@pytest.mark.parametrize(
    ("text", "n"),
    [
        ("The bridge was built in 1920, and the road was paved a year later.", 2),
        ("The letters were lost before the box was opened.", 2),
        ("The class was tired and the room was cold.", 0),
        ("The dog was chased.", 1),
        ("She walked home and ate dinner.", 0),
    ],
)
def test_every_passive_verb_counts(text, n):
    assert len(places(text, "passive_voice_ratio")) == n


@pytest.mark.parametrize("word", ["I'm", "I\u2019ve", "we're", "We'll", "I'd", "we\u2019ve"])
def test_first_person_contractions_count(word):
    assert counted(f"Now {word} sure the plan is a good one.", "first_person_ratio", word)


@pytest.mark.parametrize("word", ["they're", "She'll", "it's", "one's", "who's", "Ivy's"])
def test_other_contractions_are_not_first_person(word):
    assert places(f"Now {word} there by the door.", "first_person_ratio") == []


@pytest.mark.parametrize(
    "text",
    [
        "The road was closed, so fewer people came to the fair.",
        "The price went up, so smaller shops lost money.",
        "The bus was late, so more students walked.",
    ],
)
def test_so_before_a_comparative_links(text):
    assert counted(text, "causal_ratio", "so")


@pytest.mark.parametrize(
    "text",
    ["The road was so icy that nobody drove.", "There were, so few people came, many empty seats."],
)
def test_so_of_degree_does_not_link(text):
    assert not counted(text, "causal_ratio", "so")


def test_in_this_way_links_only_when_it_opens_the_sentence():
    text = "In this way, the town saved its library."
    assert counted(text, "transition_density", "in this way")
    assert places("You should hold the pen in this way.", "transition_density") == []
    assert places("He looked this way, then that.", "transition_density") in ([], ["then"])
    assert places(text, "causal_ratio") == []


@pytest.mark.parametrize(
    "text",
    [
        "The movie was sort of boring.",
        "My uncle kind of liked the plan.",
        "They were kind of slow to answer.",
        "It felt sort of like a dream.",
    ],
)
def test_sort_of_softens(text):
    assert places(text, "hedging_density")


@pytest.mark.parametrize(
    "text",
    [
        "What sort of tree is that?",
        "This kind of soup needs salt.",
        "A new kind of engine powers the boat.",
        "It was kind of you to call.",
        "He sells some sort of bread.",
        "The same kind of rock lines the shore.",
    ],
)
def test_sort_of_as_a_noun_does_not(text):
    assert not any("of" in p for p in places(text, "hedging_density"))


@pytest.mark.parametrize(
    "text",
    [
        "The surveys suggest that rain may slow the work.",
        "Many doctors think that the drug might help.",
        "I believe that the plan may fail.",
    ],
)
def test_may_inside_a_reported_claim_softens(text):
    assert any(p in {"may", "might"} for p in places(text, "hedging_density"))


@pytest.mark.parametrize(
    "text",
    [
        "We pray that the rain may come.",
        "They built the wall so that the town may be safe.",
        "It was the kindest thing that anyone might do.",
    ],
)
def test_may_of_wish_or_purpose_does_not(text):
    assert not any(p in {"may", "might"} for p in places(text, "hedging_density"))


@pytest.mark.parametrize(
    ("text", "frame"),
    [
        ("This essay argues that the law was unfair.", "this essay argues"),
        ("Our results show that the seeds need light.", "our results show"),
        ("These numbers prove that the plan works.", "these numbers prove"),
        ("I will argue that the king was weak.", "i will argue"),
        ("The town grew, which suggests that jobs were easy to find.", "which suggests"),
        ("The findings indicate that sleep matters.", "the findings indicate"),
    ],
)
def test_claim_frames(text, frame):
    assert counted(text, "claim_density", frame)


@pytest.mark.parametrize(
    "text",
    [
        "The study shows a photo of the lake.",
        "Marcus argues with his brother every day.",
        "We argue about the radio in the car.",
        "This picture shows my dog.",
        "The museum shows old maps, which people like.",
    ],
)
def test_not_claim_frames(text):
    assert places(text, "claim_density") == []


@pytest.mark.parametrize(
    "text",
    [
        "So call the office before noon.",
        "Finally, thank the people who helped.",
        "If you are late, wait by the gate.",
        "First, wash the beans in cold water.",
        "Then turn left at the church.",
        "But do not touch the wire.",
        "To save water, turn off the tap.",
        "In the evening, close the windows.",
    ],
)
def test_commands_after_an_opener(text):
    assert places(text, "imperative_density")


@pytest.mark.parametrize(
    "text",
    [
        "So the office called before noon.",
        "Finally, people thanked the crew.",
        "If you are late, we wait by the gate.",
        "First, let me explain the rule.",
        "Then came the rain.",
        "In the evening, birds sing.",
        "Slowly the boats return to the harbor.",
        "Why not take the bus?",
        "At noon the workers rest under the trees.",
    ],
)
def test_not_commands(text):
    assert places(text, "imperative_density") == []


AUTHORITY = "appeal_to_authority_density"
CITES = "source_integration_style"


@pytest.mark.parametrize(
    ("text", "verb"),
    [
        (
            "Dr. Amy Bell, a historian at the city museum, explains that the fort was moved.",
            "explains",
        ),
        (
            "Dr. Bell explains the change in plain words: \u201cThe fort was moved.\u201d",
            "explains",
        ),
        ("Bell argued that the fort was \u201cmoved in one night\u201d (52).", "argued"),
        ("Researchers found that the fort was moved.", "found"),
        ("Dr. Bell said that the fort was moved.", "said"),
        ("Ruiz wrote that the walls were thin (p. 9).", "wrote"),
    ],
)
def test_sources_reported_in_either_tense(text, verb):
    assert counted(text + FILLER, AUTHORITY, verb)


@pytest.mark.parametrize(
    "text",
    [
        "Marcus said that the fort was moved.",
        "My mother explained that the fort was closed.",
        "The guide found the key under a mat.",
        "She wrote a letter to the mayor.",
        "The plan was suggested by nobody.",
    ],
)
def test_ordinary_past_speech_is_not_a_source(text):
    assert places(text + FILLER, AUTHORITY) == []


def test_a_citation_in_brackets_marks_its_sentence():
    text = "The walls were only a foot thick (Ruiz, 2014). The gate faced the river." + FILLER
    found = places(text, CITES)
    assert len(found) == 1
    assert found[0].startswith("the walls were")


def test_brackets_without_a_source_do_not():
    text = "The walls (all four of them) were thin. The gate faced the river." + FILLER
    assert places(text, CITES) == []


# ── Second set of unread papers, 2026-12-23 ──────────────────────────────────

CHAIN = "polysyndeton_ratio"
HEDGE, LINK, SHIFT = "hedging_density", "discourse_marker_density", "transition_density"
COMMAND, THAT = "imperative_density", "that_which_ratio"


@pytest.mark.parametrize(
    ("text", "code", "words", "yes"),
    [
        (
            "Rinse the brush well. Now the paint is dry and you are "
            "done.",
            "passive_voice_ratio", "are done", False,
        ),
        ("The work was done by two builders.", "passive_voice_ratio", "was done", True),
        ("Grab a pencil and get started.", "passive_voice_ratio", "get started", False),
        ("The birds were gone by noon.", "passive_voice_ratio", "were gone", False),
        ("She was born in Peru.", "passive_voice_ratio", "was born", False),
        ("My uncle laughed, and so did I. We went home.", LINK, "so", False),
        ("The road was icy, so walking to school took an hour.", LINK, "so", True),
        ("My sister wanted one too. We went home.", LINK, "too", True),
        ("The bag was too heavy.", LINK, "too", False),
        ("I'm not sure that is fair to the players.", HEDGE, "not sure", True),
        ("I'm not sure how to begin.", HEDGE, "not sure", False),
        ("Rome seemed to be losing the war.", HEDGE, "seemed", True),
        ("The dog may be hurt by the heat.", HEDGE, "may", True),
        ("He worked all night, that he might please the king.", HEDGE, "might", False),
        (
            "The bridge failed, but the storm certainly gave it a "
            "push.",
            "assertion_density", "certainly", True,
        ),
        ("I am sure you will like the new park.", "assertion_density", "sure", True),
        (
            "If you find a turtle, leave it alone. Don\u2019t "
            "shout.",
            COMMAND, "don\u2019t shout", True,
        ),
        ("We would love a guest. Please come visit us on Friday.", COMMAND, "please come", True),
        ("Tuesday is the only day that both teams can meet.", THAT, "that", True),
        ("It is a slide that nobody has time to use.", THAT, "that", True),
        ("We'd seen it before the show.", "modal_verb_ratio", "we'd", False),
        ("They'd be happy to help, and we'll be glad.", "modal_verb_ratio", "we'll", True),
        # third unread set
        (
            "The stain might be paint, or it could have come from the tin, since I "
            "shook it.",
            HEDGE, "could", True,
        ),
        (
            "The stain is odd, or it could have come from the tin, since I shook "
            "it.",
            LINK, "since", True,
        ),
        ("We have been friends since we moved here.", LINK, "since", False),
        ("Everybody clapped, but then it got quiet.", "temporal_ratio", "then", True),
        ("I usually need about a month to finish.", HEDGE, "about", True),
        ("It is a story about two brothers.", HEDGE, "about", False),
        ("If you get bored easily, skip chapter nine.", COMMAND, "skip chapter nine", True),
        ("There is a clue in it that the sisters missed.", THAT, "that", True),
        ("The idea that the sisters lied is silly.", THAT, "that", False),
        (
            "We played cards and burned old boards and told stories, and Ben lost his "
            "hat.",
            "polysyndeton_ratio", "told stories", True,
        ),
        ("They are red and black and a little rusty, but they fit.", CHAIN, "red and black", True),
        ("Kids here like games or snacks or spooky places.", CHAIN, "games or snacks", True),
        ("The gap between right and wrong and a reward is wide.", CHAIN, "right and wrong", False),
        ("They had cars and trucks and the old man went home.", CHAIN, "cars and trucks", False),
        # approved definitions of 2026-12-22
        ("We went in. Later, we ate.", "temporal_ratio", "later", True),
        ("We went in. Later that day we slept.", "temporal_ratio", "later", True),
        ("He was sure. Later botanists agreed.", LINK, "later", False),
        ("He came later, and we ate.", LINK, "later", False),
        ("We went in. Plus, it was free.", "additive_ratio", "plus", True),
        ("Plus signs are green. Six plus six is twelve.", LINK, "plus", False),
        ("Gardens help children learn (Jones, 2021).", "source_integration_style", "gardens", True),
        ("The absorption of water was slow.", "nominalization_density", "absorption", True),
        (
            "Beans grew at 10 °C. However, hot water hurt "
            "them.",
            "counter_argument_ratio", "however", True,
        ),
        ("Lindqvist and Barr went home early.", "latinate_ratio", "lindqvist", False),
    ],
)  # fmt: skip
def test_what_the_second_set_showed(text, code, words, yes):
    assert counted(text, code, words) is yes


@pytest.mark.parametrize(
    ("text", "verb", "yes"),
    [
        ("Hale points out that most sailors could not swim.", "points out", True),
        ("Darwin believed that species change over time.", "believed", True),
        ("Marta believes in ghosts.", "believes", False),
        ("Hale writes as if the sea were a person.", "writes", True),
        ("The arrow points north.", "points", False),
        ("Hill and Barr (2020) noted that the wall fell.", "noted", True),
        (
            "Hill and Barr (2020) found that it fell. Hill and Barr reported a similar fall.",
            "reported",
            True,
        ),
        ("Hill reported a theft to the guard.", "reported", False),
    ],
)
def test_ways_of_bringing_in_a_source(text, verb, yes):
    assert counted(text + FILLER, AUTHORITY, verb) is yes


def test_a_line_from_a_named_writer_is_a_quotation():
    text = "He keeps a line from Clara Hale: \u201cThe sea has no doors at all.\u201d" + FILLER
    assert len(places(text, CITES)) == 1


def test_first_of_all_starts_a_list():
    text = "First of all, the gym is cold. Second, the roof leaks. Finally, it is dark."
    assert len(places(text, "list_marker_preference")) == 3


def test_a_thing_with_an_article_is_not_a_person():
    text = "The Reformation changed many towns. Luther wrote quickly, and his books sold well."
    assert places(text, "pronoun_ambiguity_rate") == []


def test_a_phrase_list_closed_by_and_is_an_ordinary_list():
    from original.features import prosodic

    text = "We met in May, in June, in July, and in August."
    with ff.measuring("fs3"):
        doc = ev.engine_view(text).doc
        assert prosodic._polysyndeton_counts(doc) == (0, 0)


def test_softening_words_are_counted_without_the_language_model(monkeypatch):
    from original.features import tier3
    from original.features.tier1 import TextDoc

    with ff.measuring("fs3"):
        doc = ev.engine_view("Luther seemed to be winning the argument.").doc
        monkeypatch.setattr(TextDoc, "spacy_doc", property(lambda self: None), raising=False)
        tier3.hedge_spans(doc)  # must not raise
