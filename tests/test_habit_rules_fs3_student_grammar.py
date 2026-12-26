"""FEATURE_SET=3 habits in sentences written the way students write them:
misspelled, with broken grammar, with commas for full stops. All invented."""

from __future__ import annotations

import time

import pytest

from original.features import feature_flags as ff
from original.features import misspelt_v3, prosodic, splices_v3, tier1, tier3, tier6, word_class_v3
from original.features.tier1 import TextDoc

pytestmark = pytest.mark.skipif(
    TextDoc("You may go.").spacy_doc is None, reason="en_core_web_sm not installed"
)


def _found(spans_of, text: str) -> list[str]:
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        return [doc.clean[s[0] : s[1]] for s in spans_of(doc)]


def _classes(text: str) -> dict[str, str | None]:
    with ff.measuring("fs3"):
        parsed = TextDoc(text).spacy_doc
        return {t.text: c for t, c in zip(parsed, word_class_v3.word_classes(parsed), strict=True)}


# ── The word a misspelled word stands for ────────────────────────────────────


@pytest.mark.parametrize(
    "word, meant",
    [
        ("goverment", {"government"}),
        ("oppertunity", {"opportunity"}),
        ("government", set()),  # a known word is not looked up
        ("govt", set()),  # too short to tell
        ("caf\u00e9teria", set()),
        ("xqzvbnmk", set()),
        ("ecclesial", set()),  # only a rare word is near: not what was meant
    ],
)
def test_word_meant(word, meant):
    assert misspelt_v3.meant(word) == meant


def test_without_word_lists_nothing_is_misspelled(monkeypatch):
    monkeypatch.setattr(misspelt_v3, "word_tables", lambda: None)
    misspelt_v3.is_known.cache_clear()
    try:
        assert misspelt_v3.is_known("goverment")
    finally:
        misspelt_v3.is_known.cache_clear()


# ── Comma splices ────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text",
    [
        "The bus was late , we missed the whole first lesson.",
        "Eating breakfast at school makes us calm, there would be fewer arguments.",
        "School lunches are a good idea, however they cost my family a lot.",
        "The library is quiet and warm, however if you talk loudly, they ask you to leave.",
        "Solar panels are a smart choice, they save the town a lot of money.",
        "The gym is old, also people see mold on the walls every week.",
    ],
)
def test_splice(text):
    assert _found(prosodic.comma_splice_spans, text) == [text]


@pytest.mark.parametrize(
    "text",
    [
        "If the bus is late, we miss the whole first lesson.",
        "Each time the bell rings, the dogs run outside.",
        "The more we read, the more we learn about the ocean.",
        "However many people think so, the pool is not safe.",
        "The practice was so hard, we slept for ten hours.",
        "The food was good, the music was loud and the end of the night was great.",
        "The food was good, the music was loud, and the lights were bright.",
        "She was the pilot, she was the cook, she was the leader of the crew.",
        "The chores done, we went out on the lake.",
        "The dogs ran home, their tails tucked under them.",
        "It is obvious, it could not be done without the whole team.",
        "The rink is closed, it is true; we skate on the pond.",
        "The bridge is safe, he said to the class.",
        "The lake was a sheet of ice, whereon small birds sat still.",
        "I think, the pool is not safe for children.",
        '"The pool is closed, we have to go," said the guard.',
        "The pool is closed, can we go to the lake?",
        "Knowing it is far, we left the house early.",
        "I know that in the winter, the roads are bad.",
        "He said that when it rains, the field is closed.",
        "Strictly speaking, there is no rule about hats.",
        "My sister likes apples, pears, and the plums our neighbor grows.",
    ],
)
def test_no_splice(text):
    assert _found(prosodic.comma_splice_spans, text) == []


@pytest.mark.parametrize(
    "text, spliced",
    [
        ("Not using a phone keeps us close, there would be fewer arguments.", True),
        ("And now the bus is really slow, we often miss the first lesson.", True),
        ("People want to swim because it is hot, they need a new pool.", True),
        ("The coach was sick and the bus was slow, we lost the first game.", True),
        ("The pool is not only cheap, it is good for the town.", False),
        ("The raft finished, we went out on the lake.", False),
        ("The raft slowly finished, we went out on the lake.", False),
        ("Not swimming when it is cold, we stayed on the warm beach.", False),
        ("Swimming all day in the cold lake, we all got very tired.", False),
        ("The boats used in the big race, they are very old now.", False),
        ("The team run to the old store, he buys some milk.", True),
        ("The town in the hills, it has a very old church.", False),
        ("The pool is open and then when it rains, they close the doors.", False),
        ("The pool is open but quickly, they close the doors again.", False),
        ("The town likes the pool and depending on the day, we swim there.", False),
        ("The coach says that even though it is late, we can swim there.", False),
        ("The coach was happy because when we swim, we are very loud.", False),
        ("The town built it and every time it rains, the roof leaks badly.", False),
        ("The pool is open but each time it rains, they close the doors.", False),
        ("The pool is open and if it rains, they close the doors.", False),
        ("The coach thinks in the winter, we should swim less often.", False),
        ("The problem is when it rains, the roof leaks very badly.", False),
        ("The pool is safe unless it rains, they close the doors then.", False),
        ("The pool is the best way we know, they are all proud.", False),
        ("The pool is open for, they close the doors at night.", False),
        ("Good Pools Are Coming, it is a story about our town.", False),
        ("The pool is open, however if it rains, they close the doors.", True),
        ("The pool is open, however, they close the doors at night.", True),
        ("The pool is open, also this town has two big lakes.", False),
        ("The pool is open, tall blue doors.", False),
        ("The pool is open, he says.", False),
        ("The pool is open, it says in the town paper.", False),
        ("The pool is open, you could say.", False),
        ("The pool is open, it is said, for the whole summer.", False),
        ("The water is warm, their boats look new, which is nice.", False),
        ("The pool is open, their boats drifted past the old dock.", False),
        ("The pool is open, the boat needs a push each night.", True),
        ("The pool is open; the doors are blue, they close at night.", True),
        ("If the pool is open, it is warm, we swim there.", False),
    ],
)
def test_word_order_reading(text, spliced):
    """The second reading alone, whatever the parse-based rule says."""
    with ff.measuring("fs3"):
        assert splices_v3.spliced_by_word_order(list(TextDoc(text).spacy_doc)) is spliced


def test_splice_reading_stays_fast_and_never_fails():
    texts = [
        "the dog is big, " * 400,
        "that if when because, " * 300,
        ", , , , ; : . ! ?" * 50,
        "and and and and and, and and and",
        "Not , it",
        "",
    ]
    with ff.measuring("fs3"):
        for text in texts:
            parsed = list(TextDoc(text).spacy_doc or ())
            began = time.perf_counter()
            splices_v3.spliced_by_word_order(parsed)
            splices_v3.spliced_by_word_order(parsed[:300])
            assert time.perf_counter() - began < 1.0


# ── "That" and "which" ───────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text, n",
    [
        ("There is another reason that you should visit the farm.", 1),
        ("It is something that your family will enjoy.", 1),
        ("It was not for nothing that the coach had asked us to rest.", 0),
        ("They told the visitors that you can swim there.", 0),
        ("She spoke in such a way that everyone could hear.", 0),
    ],
)
def test_that(text, n):
    assert len(_found(lambda d: tier6._relative_spans(d)[0], text)) == n


# ── The passive ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text",
    [
        "I am agree with the coach about the new rule.",
        "This is make the kids happy at lunch.",
        "We got rid of the old couch.",
        "We are came here to play chess.",
        "I was bored in the car.",
    ],
)
def test_no_passive(text):
    assert _found(tier1.passive_spans, text) == []


@pytest.mark.parametrize(
    "text",
    [
        "His bones would be fractured by the fall.",
        "A leader can then be elected by the club.",
        "Two players got hit by the ball.",
        "Someone could get hurt on the ice.",
        "The song is widely regarded as her best.",
    ],
)
def test_passive(text):
    assert len(_found(tier1.passive_spans, text)) == 1


# ── Commands ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text, n",
    [
        ("Don't feel bad about the test.", 1),
        ("Always be yourself.", 1),
        ("If you like horses then join our club!", 1),
        ("Hope to see you there soon!", 0),
        ("Want to be a nurse one day.", 0),
        ("Not be safer for boats.", 0),
        ("With the pool so near, why drive to the lake.", 0),
    ],
)
def test_commands(text, n):
    with ff.measuring("fs3"):
        assert tier3._is_imperative(text) is bool(n)


# ── Long words, misspelled ───────────────────────────────────────────────────


@pytest.mark.parametrize("word", ["goverment", "oppertunity", "government"])
def test_abstract_noun(word):
    assert _found(prosodic.nominalization_spans, f"The {word} helped our town.") == [word]


@pytest.mark.parametrize(
    "word, counts",
    [("differnce", True), ("difference", True), ("sanctifier", False), ("reasonable", False)],
)
def test_latin_ending(word, counts):
    assert prosodic._is_latinate_v3(word) is counts


# ── Adjectives and adverbs ───────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text, word, expected",
    [
        ("My roommate snored.", "snored", "VERB"),
        ("The candle flickers.", "flickers", "VERB"),
        ("Bring water instead of juice.", "instead", None),
        ("We stayed home because of the storm.", "because", None),
        ("They sell fruits such as plums.", "such", None),
        ("Sleep is more important then homework.", "then", None),
        ("First we ate and then we slept.", "then", "ADV"),
        ("She saved the file so the teacher could read it.", "so", None),
        ("The hill was so steep.", "so", "ADV"),
        ("That was one dangerouse road.", "dangerouse", "ADJ"),
        ("We were definitley late for class.", "definitley", "ADV"),
    ],
)
def test_word_class(text, word, expected):
    assert _classes(text)[word] == expected


# ── The other measurements are as they were ──────────────────────────────────


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_old_measurements_do_not_look_words_up(measurement, monkeypatch):
    def refuse(*_):
        raise AssertionError("read under an older measurement")

    monkeypatch.setattr(misspelt_v3, "meant", refuse)
    monkeypatch.setattr(splices_v3, "spliced_by_word_order", refuse)
    text = "The goverment is good, we like the oppertunity that it gives. It was maked. Live well!"
    with ff.measuring(measurement):
        doc = TextDoc(text)
        prosodic._nominalization_density(doc)
        prosodic._latinate_ratio(doc)
        tier1.passive_voice_ratio(doc)
        tier3.imperative_density(doc)
        tier6.that_which_ratio(doc)
