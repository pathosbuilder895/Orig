"""Hand-worked cases for two FEATURE_SET=3 habits, written from the reading
guide (does a sentence openly signal a step in an argument; does a sentence
open on what the one before ended with), never from the counters' output.

Two sheets of real essay sentences were also marked blind by two readers. First
look at the second sheet, before any rule was changed for it: argument steps
96 of 110 answers the readers shared were right (precision 35 of 39, recall 35
of 45), sentence pairs 109 of 115 (precision 40 of 42, recall 40 of 44). The
rules were then repaired on its mistakes, so both sheets are now development
data: later figures on them are not a fresh check."""

import pytest

from original.features import feature_flags as ff
from original.features import tier2, tier9
from original.features.tier1 import TextDoc


def _nlp_ready() -> bool:
    return TextDoc("A dog ran home.").spacy_doc is not None


pytestmark = pytest.mark.skipif(not _nlp_ready(), reason="needs the spaCy model")


@pytest.fixture(autouse=True)
def _fs3():
    with ff.measuring("fs3"):
        yield


@pytest.mark.parametrize(
    "sentence, step",
    [
        # "so" that draws a conclusion
        ("So, when the rain stopped, we went back outside.", "R"),
        ("So I will talk about the other causes.", "R"),
        ("And so the town built a new bridge.", "R"),
        ("The bus was late, so we walked to school.", "R"),
        ("My phone was dead so I did not see your message.", "R"),
        # "so" that does not
        ("I was so tired that I fell asleep.", "N"),
        ("So far, nobody has complained.", "N"),
        ("She wrote it down so that she would remember.", "N"),
        ("We left early so we could get good seats.", "N"),
        ("My sister likes soccer, and so do I.", "N"),
        ("There were so many people at the fair.", "N"),
        ("He said so yesterday.", "N"),
        ("It takes an hour or so to get there.", "N"),
        ("Thus far, two people have signed up.", "N"),
        # what was just said is made to prove a point
        ("This may explain why the birds left.", "C"),
        ("These examples show how much the river has changed.", "C"),
        ("This also means longer lines at lunch.", "C"),
        ("It's clear that the plan worked.", "C"),
        ("It is important to save water.", "C"),
        ("This sign is red.", "N"),
        ("This photo shows my dog.", "N"),
        ("The movie shows at seven.", "N"),
        # a source that is named
        ("The Bureau of Justice Statistics explains that most of them are young.", "E"),
        ("Butler describes how the law hurts small towns.", "E"),
        ("Researchers found that sleep helps memory.", "E"),
        ("Figure 2 shows the number of students in each club.", "E"),
        ("Garcia argued that the tax was unfair.", "E"),
        ("Sam explained that he was late.", "N"),  # telling, not citing
        ("Mom says that dinner is ready.", "N"),
        ("My brother found that funny.", "N"),
        ("Butler lives in Ohio.", "N"),
        # quotation marks
        ('Lee writes, "The river was never clean again."', "E"),
        ('"The river was never clean again," says Lee.', "E"),
        ('The company calls this room the "quiet study corner" of the building.', "N"),
        ('We sang "The Star Spangled Banner" at the game.', "N"),
        # contrast
        ("Despite the cold, the game went on.", "K"),
        ("In spite of the noise, she slept well.", "K"),
        ("He dropped the ball yet again.", "N"),
        ("I cannot help but laugh at that joke.", "N"),
        ("Unlike in the city, the nights here are quiet.", "K"),
        ("It was unlike him to be late.", "N"),
        # conclusions in other words
        ("The answer, then, is to plant more trees.", "R"),
        ("It is likely, then, that the letter was lost.", "R"),
        ("We ate lunch and then, after a nap, went swimming.", "N"),
        ("The show is at six, then, at eight, we eat.", "N"),
        ("Dogs need exercise, and as such, they should not live in a closet.", "R"),
        ("He never cared for politics as such.", "N"),
        ("Because of this, the store closed early.", "R"),
        ("The game was moved because of this storm.", "N"),
        ("Thusly, the plan failed.", "R"),
        ("The roof leaked, and so instead of painting, the crew fixed it.", "R"),
        ("He was cold and so in need of a coat.", "N"),
        # evidence
        ("The empty shelves are evidence of poor planning.", "E"),
        ("Evidence of this change can be seen in the lunch room.", "E"),
        ("There was no evidence of a fire.", "N"),
        ("The police took the evidence of the crime to the station.", "N"),
        ("The \u201cbroken window\u201d theory describes a street.", "N"),
        ("\u201cThe river was never clean again,\u201d the author writes.", "E"),
        # people talking
        ("\u201cYou will never guess what I found,\u201d he says with a grin.", "N"),
        ("Tom walked over to her and said, \u201cYou need help with that bag.\u201d", "N"),
        ("King said, \u201cInjustice anywhere is a threat to justice everywhere.\u201d", "E"),
        # the writer's position, and a duty against a fact
        ("The problem with this is that nobody has the time.", "C"),
        ("The problem with my car was that it had no brakes.", "N"),
        ("It is absolutely imperative that the signs come down.", "C"),
        ("The driver must cross a desert and is often alone.", "N"),
        ("The mayor must listen to the people.", "C"),
    ],
)
def test_argument_steps_by_hand(sentence, step):
    (span,) = tier2._sentence_spans(TextDoc(sentence))
    assert tier9.tag_move_v3(span) == step


def test_naming_a_speaker_in_a_story_is_not_evidence():
    (span,) = tier2._sentence_spans(TextDoc("Garcia argued that the door was locked."))
    assert tier9.tag_move_v3(span, story=True) == "N"


@pytest.mark.parametrize(
    "text, builds",
    [
        # a pointing word inside the opening phrase or clause
        ("The storm knocked out the power. In spite of this, the store stayed open.", True),
        ("The old bridge is too weak. For this reason, trucks must go around.", True),
        ("We lost our keys and our map. All of these problems slowed us down.", True),
        ("The town banned plastic bags. After this decision, the beach got cleaner.", True),
        ("My uncle collects old radios. One of the best ways of doing this is online.", True),
        # the first main clause sets the opening, however long the sentence runs
        ("The city wants to close the pool. This is not just sad; it can hurt families.", True),
        # a cleft sentence opens on what it singles out
        ("The coach gave us a strict plan. It is because of this plan that we won.", True),
        # "it" in an opening clause
        ("I bought a used car. While it is not fast, I enjoy driving to work.", True),
        # another form of the same word
        ("The doctor studied medicine. Medical school took eight years.", True),
        ("The school hired a mentor. Mentoring helps new students.", True),
        # an amount opens on what it counts
        ("The store sells old records and maps. A lot of these.", True),
        # one word written apart or together
        ("The class was split into sub-groups. Subgroups met on Friday.", True),
        # tempting, but nothing is picked up
        ("There is a mistake in the report. As strange as it sounds, nobody noticed.", False),
        ("The office needs better access. The Citrix Access Gateway is small.", False),
        ("My aunt baked a cake. This morning we slept late.", False),
        ("The road was icy. Those who drove had to be careful.", False),
        ("The road was icy. Animals such as deer stayed in the woods.", False),
        ("The article is from a newspaper. This article came out in May.", False),
        ("The room was dark. While light came through the bars, those bars were rusty.", False),
        ("The team practiced hard. This essay is about my grandmother.", False),
        ("We painted the fence. It is important that everyone helps.", False),
        ("The dog barked at the mailman. It wanted to go outside.", False),
        ("My sister moved to Texas. She found a job.", False),
    ],
)
def test_builds_on_the_previous_sentence_by_hand(text, builds):
    ((a, b),) = tier2.thematic_pairs(TextDoc(text))
    assert tier2._picks_up(a, b) is builds
