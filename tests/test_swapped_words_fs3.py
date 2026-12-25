"""Small words students swap or lose, under FEATURE_SET=3: "its" for "it's",
"to" for "too", a relative "that" the parse misreads, and passives whose
participle is misspelled or lost its ending. Every sentence here is invented."""

from __future__ import annotations

import time

import pytest

from original import evidence
from original.features import feature_flags as ff
from original.features.typed_words import bare_contractions


@pytest.fixture(autouse=True)
def _fs3():
    with ff.measuring("fs3"):
        yield


def places(text: str, habit: str) -> list[str]:
    read = evidence.read_paper(text, habit)
    return [text[p.start : p.end] for p in read.places or ()]


def its(text: str) -> int:
    return sum(text[c.start : c.end].lower() == "its" for c in bare_contractions(text))


# ── "its" for "it's" ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text",
    [
        "The barn is cold but trust me its all worth it.",
        "I want to keep the garden because its so green in the spring.",
        "The bridge is old and its no good for trucks.",
        "We play the drum and its kind of like a storm.",
        "I read about the harbor and its one of the oldest towns.",
        "Everyone knows its called a lantern.",
        "Its official: the pool will open in June.",
        "Practice every night since its crucial for the team.",
        "The lake is far and its something new to see.",
        "I like the trail because its either sunny or shady there.",
    ],
)
def test_its_where_only_it_is_fits(text):
    assert its(text) == 1


@pytest.mark.parametrize(
    "text",
    [
        "The town lost its only bridge and its so-called mayor. I dont care.",
        "The river reached its all-time high. I dont care.",
        "The museum opened its crucial new wing. I dont care.",
        "The band played its one hit. I dont care.",
        "We saw the fox and its kind of den. I dont care.",
        "The ship lost its official flag. I dont care.",
        "I like the town and its dusty, narrow streets. I dont care.",
        "The song reached its No. 1 spot. I dont care.",
        "The city is proud of its unfair advantage. I dont care.",
        "The cat licked its paw because its paw hurt. I dont care.",
    ],
)
def test_possessive_its_is_never_marked(text):
    assert its(text) == 0


def test_a_slip_for_count_is_no_contraction():
    text = "Every vote should coun't the same. We couldn't agree."
    assert places(text, "contraction_rate") == ["couldn't"]


# ── "to" for "too" ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text",
    [
        "My brother plays the drum and my sister plays it to.",
        "I know you will enjoy the farm and you do to.",
        "The boat had cows and it had other animals to. We fed them all.",
        "He is a big fan of the comet and I am to!",
        "He built a boat on the lake to but eventually it sank in a storm.",
    ],
)
def test_to_for_too_at_the_end_of_a_clause(text):
    assert places(text, "additive_ratio") == ["to"]


@pytest.mark.parametrize(
    "text",
    [
        "You can leave early if you want to.",
        "The coach did what we asked him to.",
        "I will stop the car when you need it to.",
        "The dog went to the place we walked it to.",
        "She is the friend I gave it to.",
        "We never had the chance to. It rained all day.",
        "It is a person you can talk to. That helps a lot.",
        "They would play more if their parents would like them to.",
        "I do not run as much as I used to.",
        "This is something we all look forward to.",
        "He told me what to do and what not to.",
        "It was hard to get to but we made it.",
        "They pay a lot of attention to. I saw it.",
        "We went to the store to buy bread.",
    ],
)
def test_ordinary_to_is_never_marked(text):
    assert "to" not in places(text, "additive_ratio")


# ── "that" opening a relative clause ─────────────────────────────────────────

FILLER = (
    " We saw the horse that lives on the hill. I like the song that she wrote."
    " He has a hat that is red. She found the key that opens the gate."
    " They fixed the clock that was broken."
)


@pytest.mark.parametrize(
    "text",
    [
        "Last summer something happened that was so funny.",
        "The judge was not happy with the evidence that they came up with.",
        "We can set goals that we would like to reach.",
        "I went to the shop to buy somthing that you like.",
        "We have to fix the problems that blocking our way to the river.",
    ],
)
def test_relative_that_on_a_broken_parse(text):
    base = len(places(FILLER.strip(), "that_which_ratio"))
    assert base >= 4
    found = evidence.read_paper(text + FILLER, "that_which_ratio").places or ()
    first = [p for p in found if p.start < len(text)]
    assert [text[p.start : p.end] for p in first] == ["that"]


@pytest.mark.parametrize(
    "text",
    [
        "I like the fact that my school has a garden.",
        "There is a high chance that it could rain today.",
        "The teacher told the students that they could leave.",
        "The roads were icy that is why the bus was late.",
        "He was so tired that he slept all day.",
        "We had the idea that we should move on.",
        "Nobody could hide something that big from the town.",
        "She had such a cold that we stayed home.",
    ],
)
def test_other_uses_of_that_are_left_out(text):
    found = evidence.read_paper(text + FILLER, "that_which_ratio").places or ()
    assert [p for p in found if p.start < len(text)] == []


# ── Passives ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("The thief was cought by the guard.", "was cought"),
        ("The valley was probably coverd in snow.", "was probably coverd"),
        ("Phones should be allow in the lunch room.", "be allow"),
        ("The old rule should be remove for good.", "be remove"),
        ("They do the chores that they are ask for every day.", "are ask"),
        ("The crops can get affect by the frost.", "get affect"),
        ("The hidden door was ment for the king.", "was ment"),
    ],
)
def test_passive_with_a_slip_in_the_participle(text, want):
    assert places(text, "passive_voice_ratio") == [want]


@pytest.mark.parametrize(
    "text",
    [
        "The boy was bumed because the game was over.",
        "You should not be embarresed if you fall.",
        "The people were dissapointed.",
        "Now if am rght then you owe me a drink.",
        "The road is verry long and the hills are mant.",
        "All we have to do is remember to lock the gate.",
        "There can be change if we all vote.",
        "That is something that is make you happy.",
        "I want to be doctor in the city.",
        "People can be mean when they are tired.",
        "It's ruind people's lives.",
    ],
)
def test_what_is_not_a_passive(text):
    assert places(text, "passive_voice_ratio") == []


# ── Other measurements, speed ────────────────────────────────────────────────


def test_v1_does_not_see_any_of_this():
    text = "My sister plays it to. The thief was cought. Trust me its all worth it."
    with ff.measuring("v1"):
        for habit in ("additive_ratio", "contraction_rate"):
            read = evidence.read_paper(text, habit)
            got = [text[p.start : p.end] for p in (read.places if read else None) or ()]
            assert "to" not in got and "its" not in got


def test_long_runs_stay_fast():
    from original.features import lexicon_v2

    text = "I like it to. its so its all to but " * 3000
    began = time.perf_counter()
    bare_contractions(text)
    lexicon_v2._to_for_too(text, None)
    assert time.perf_counter() - began < 5
