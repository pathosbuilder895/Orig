"""FEATURE_SET=3, fifth round of source rules, from the modern-writer sample
(split fresh3) of appeal_to_authority_density and source_integration_style.

Research basis: Hyland (1999, "Academic attribution") and Swales (1990, ch. 7):
a citation brings in someone's claim as evidence, with the cited author as the
subject of the reporting verb. So a verb that only names what someone talks
about ("the things Trump says"), a concept as subject ("That gender schema
suggests"), the writer's reading of an author's choice in a story ("In
sending the asteroid, Mazzucchelli demonstrates"), a person known only as
"he"/"she" speaking about themselves, and the listener in a dialogue ("Thou
didst maintain") cite no one. For source integration (labelling_brief.md
decision 5) a place needs a named or quoted source and then the writer's own
comment: more of the same source's report is not a comment (Hyland 1999), and
"US" in capitals is the country, not the writer's self mention (Hyland 2005).
v1 and fs2 never reach these rules.
"""

from __future__ import annotations

import pytest

from original.features import feature_flags as ff
from original.features import sources_v3, tier3
from original.features.tier1 import TextDoc


def _marked(text: str) -> list[str]:
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        return [doc.clean[a:b] for a, b in tier3.authority_spans(doc)]


def _citing(text: str) -> list[int]:
    with ff.measuring("fs3"):
        return tier3._citing_sentences_v3(TextDoc(text))


def _places(text: str) -> list[tuple[int, int]]:
    with ff.measuring("fs3"):
        return tier3.source_integration_places_v3(TextDoc(text))


# ── appeal_to_authority_density: not counted ────────────────────────────────


@pytest.mark.parametrize(
    "text",
    [
        # a relative clause on a noun: what someone talks about, no claim
        "The narrator Lowell of course says all the things Trump says, but in a calm tone.",
        "The dialect in the South that he writes of is that that has been handed down.",
        # a concept the parser took for a name ("schema", lower case)
        "Many people fit into the gender schemas of white Americans. That gender schema "
        "suggests that men in this group are assertive and independent.",
        # the writer's reading of an author's choice in the story
        "In sending the asteroid, however, Mazzucchelli demonstrates that something is "
        "always going to be missed.",
        # a person known only as "he"/"she" speaking about themselves
        "The baseline will be obtained from Carla. She states that she does not visit "
        "family at all.",
        "For example, when Brown travels with the devil, he argues that his family "
        "couldn't possibly be corrupted.",
        # the listener in a dialogue
        "Thou didst maintain, also, that God rules the universe by the governance of goodness.",
    ],
)
def test_not_an_appeal(text):
    assert _marked(text) == []


@pytest.mark.parametrize(
    ("text", "verb"),
    [
        # a named author speaking of his own method is still a cited source
        ("Regarding these inclinations, Descartes says that he never had to think "
         "about whether they were correct.", "says"),
        # "he" with a claim not about himself
        ("Smith wrote a book on health. He suggests that this is done through reforms "
         "and giving consumers greater access to medical information.", "suggests"),
        # a named author, no means phrase
        ("Baudrillard argues that society accepts maps of reality television as more "
         "real than our actual lives.", "argues"),
        # "demonstrates" without a means phrase
        ("Subbotsky demonstrates that children keep magical beliefs into adulthood.",
         "demonstrates"),
        # "All that Shakspeare says": a relative clause on a pronoun
        ("All that Shakspeare says of the king, yonder slip of a boy feels to be true "
         "of himself.", "says"),
    ],
)  # fmt: skip
def test_still_an_appeal(text, verb):
    assert verb in _marked(text)


def test_helpers_on_the_parse():
    with ff.measuring("fs3"):
        doc = TextDoc("She states that she does not visit family.").spacy_doc
    verb = next(t for t in doc if t.lower_ == "states")
    assert sources_v3.speaks_of_self(verb, verb.doc[0])
    assert not sources_v3.relative_on_a_thing(verb)
    assert not sources_v3.shown_by_doing(verb)


# ── source_integration_style: not a citing sentence ─────────────────────────


@pytest.mark.parametrize(
    "text",
    [
        # "he" with no quotation: the sentence names and quotes no one
        "He argues that many people will buy insurance if it is easily available. "
        "This would still lead to near universal healthcare coverage for everyone.",
        # the source reports the writer's own experience
        "According to Jane, we were visibly shaking before the race began. "
        "I know for sure that my palms were sweating that whole morning.",
        "Let me restate the objectives first. Mr. Smith states that here I will learn "
        "what it takes to deliver networking to a university.",
    ],
)
def test_no_source_brought_in(text):
    assert _citing(text) == []


def test_generic_we_in_the_present_is_still_a_source():
    text = (
        "We please Him best when, according to the Fable, we put our shoulder to the "
        "wheel and use what we have."
    )
    assert _citing(text) == [0]


def test_he_with_a_quotation_is_still_a_source():
    text = (
        'Nietzsche builds this image when he states "people sacrificed the strongest '
        'instincts they had." Here he equates morality with sacrifice.'
    )
    assert _citing(text) == [0]


# ── source_integration_style: a source, but no comment ──────────────────────


@pytest.mark.parametrize(
    "text",
    [
        # the next sentence opens on the source again ("Therefore, Derrida points")
        "Derrida argues that philosophical constructs are rendered unstable. Therefore, "
        "Derrida points to the fact that language itself is merely subjective.",
        # "This report went on to say": more of the same source
        "As noted by a Green Car Reports comparison, the Bolt is peppier than the Leaf. "
        "This report went on to say that both cars feel stable and grounded.",
        # "Sinfield's history makes the further distinction": the source's book
        "Alan Sinfield argues that movements of male homosexuality have been typified by "
        "gender subversion. Sinfield's history makes the further distinction that such "
        "discourses are recent.",
        # "the US": a country, not the writer
        'Brexit Secretary David Davis said "We will not be paying 100 billion euros", '
        "according to the BBC. The British pound is worth less after the referendum in "
        "both the US and the EU.",
        # the attribution closes the sentence: all of it is the source's claim
        'Type 1 diabetes is also known as a "juvenile disease" because it mostly develops '
        "in children, according to the Diabetes Research Institute Foundation.",
        # an unmarked block quotation: the writer's words cannot be told apart
        "Grossman writes: Grendal fights inhumanly, and Beowulf must meet him alone. "
        "The power of the situation comes from this simple fact: we all struggle alone.",
    ],
)
def test_no_writer_comment(text):
    assert _places(text) == []


@pytest.mark.parametrize(
    "text",
    [
        # a real comment after a source still counts
        "According to Greene County Public Health, residents with disabilities are more "
        "likely to live in poverty. From this one might surmise that mental illness "
        "contributes to the elevated poverty rate in the city.",
        # "us" in lower case is still the writer
        'Christ says, "And I, if I be lifted up, will draw all men unto Me"; and the '
        "business of us all is just to lift up Christ.",
    ],
)
def test_commented_source_still_a_place(text):
    assert _places(text) != []


def test_text_helpers():
    assert sources_v3.attribution_at_end("It rose, according to the BBC.")
    assert not sources_v3.attribution_at_end("According to the BBC, it rose.")
    verbs = frozenset({"writes", "states"})
    assert sources_v3.unmarked_block_quote("Grossman writes: Grendal fights.", verbs)
    assert not sources_v3.unmarked_block_quote('Bowles states: "The film fails."', verbs)
    assert not sources_v3.unmarked_block_quote("Bowles states: (USA Today).", verbs)
    assert not sources_v3.unmarked_block_quote("Bowles notes: the film fails.", verbs)
