"""Linking words and argument steps in the way school essays write them.

Real students' essays misspell the common links, join clauses with "so" and "but"
and no comma, and say "I believe that" and "in conclusion" where a published
writer says "thus". Every sentence here is invented.
"""

import time

import pytest

from original.features import feature_flags as ff
from original.features import lexicon_v2, link_spellings, tier3
from original.features.opportunity import OPPORTUNITY_FEATURES
from original.features.tier1 import TextDoc


def _family(text: str, family: str | None) -> list[str]:
    with ff.measuring("fs3"):
        clean = TextDoc(text).clean
        return [clean[a:b] for a, b in lexicon_v2.marker_spans_v3(clean, family)]


def _found(count, text: str) -> list[str]:
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        return [doc.clean[a:b] for a, b in count(doc)]


@pytest.mark.parametrize(
    "text, family, words",
    [
        ("We stayed in becuase it was raining.", "causal", ["becuase"]),
        ("I like the bus cause it is quiet.", "causal", ["cause"]),
        ("The noise can cause it to run away.", "causal", []),
        ("This is the cause we fight for.", "causal", []),
        ("The gym was cold that why we wore coats.", "causal", ["that why"]),
        ("My point is that why we go matters.", "causal", []),
        ("The bus was late so we walked home.", "causal", ["so"]),
        ("I set an alarm so I can get up early.", "causal", ["so"]),
        ("The door was stuck so when the bell rang we waited.", "causal", ["so"]),
        ("The bag was so heavy we left it.", "causal", []),
        ("I think so we can leave.", "causal", []),
        ("He loves the dog because its so small.", "causal", ["because"]),
        ("That's why the team needs a coach.", "causal", ["That's why"]),
        ("The tent was moved because of the storm.", "causal", []),
        ("The soup looks odd but it tastes great.", "adversative", ["but"]),
        ("It looks fun and all but when you try it you get tired.", "adversative", ["but"]),
        ("I wanted nothing but a nap.", "adversative", []),
        ("Dispite this, we played on.", "adversative", ["Dispite"]),
        ("Eventhough it was dark, we kept going.", "adversative", ["Eventhough"]),
        ("I learned it myself first then I showed my brother.", "temporal", ["first", "then"]),
        ("If it rains then we stay inside.", "temporal", []),
        ("When it rains then we stay inside.", "temporal", []),
        ("My brother is taller then he was.", "temporal", []),
        ("Lastly, the park needs lights.", "temporal", ["Lastly"]),
        ("Last year the park had lights.", "temporal", []),
        ("In conclusion, the park needs lights.", "temporal", []),
        ("In conclusion, the park needs lights.", None, ["In conclusion"]),
        ("Futhermore, the park needs lights.", "additive", ["Futhermore"]),
    ],
)
def test_links_in_school_essays(text, family, words):
    assert _family(text, family) == words


@pytest.mark.parametrize(
    "text, words",
    [
        ("I agree with the new rule because it helps.", ["I agree"]),
        ("I totally disagree with the rule.", ["I totally disagree"]),
        ("If I agree with the rule, tell me.", []),
        # counted as softening words, so not a second time as claims
        ("I believe that our school needs a garden.", []),
        ("In my opinion the rule is unfair.", []),
        ("The rule is old.\n\nIn conclusion we should drop it.", ["In conclusion"]),
        ("Lunch is short. That right there shows that we rush.", ["That right there shows"]),
        ("Lunch is short. This explains how kids get sick.", ["This explains"]),
        ("Lunch is short. That is why kids rush.", ["That is why"]),
        ("The coach said, “I agree with the rule.”", []),
        ("The sign that shows how to get there fell down.", []),
        ("We walked to a conclusion in the woods.", []),
    ],
)
def test_claim_phrases(text, words):
    assert _found(tier3.claim_spans, text) == words


@pytest.mark.parametrize(
    "text, words",
    [
        ("It will probaly rain.", ["probaly"]),
        ("Mabey the bus is late.", ["Mabey"]),
        ("I feel like the rule is unfair.", ["feel"]),
        ("I feel very sad, and I told my sister.", []),
        ("The fact that there may not be a bus worries me.", ["may"]),
    ],
)
def test_softening_words(text, words):
    assert _found(tier3.hedge_spans, text) == words


@pytest.mark.parametrize(
    "text, words",
    [
        ("Im sure that the garden will help.", ["sure"]),
        ("You would definetly love the garden.", ["definetly"]),
        ("You would definitely love the garden.", ["definitely"]),
    ],
)
def test_sure_words(text, words):
    assert _found(tier3.assertion_spans, text) == words


@pytest.mark.parametrize(
    "sentence, counts",
    [
        ("Some people might say that gardens cost too much.", True),
        ("Many people think that gardens are dull, but ours is not.", True),
        ("Many people think that gardens are dull.", False),
        ("We all know that it costs money, but the food is free.", True),
        ("I get that it is hard work but it pays off.", True),
        ("I know the way to the garden.", False),
        ("Admittably, the garden is small.", True),
        ("Then again, the garden is small.", True),
        ("People will ask for a garden.", False),
        ("What might some people say about it?", False),
        ("The garden is small, but it is ours.", False),
    ],
)
def test_the_other_side(sentence, counts):
    with ff.measuring("fs3"):
        assert tier3._opens_with_contrast(sentence) is counts


@pytest.mark.parametrize(
    "typed, word",
    [
        ("becuase", "because"),
        ("definetly", "definitely"),
        ("insteed", "instead"),
        ("through", None),
        ("thought", None),
        ("possible", None),
        ("certainty", None),
        ("bit", None),
        ("form", None),
        ("than", None),
        ("wheres", None),
        ("examples", None),
    ],
)
def test_only_a_sure_slip_is_read_as_another_word(typed, word):
    assert link_spellings.meant(typed) == word


def test_places_are_slices_of_the_paper():
    text = "Inaddition it rained becuase, well, it is Mabey, and finaly we left. Alltho we ran."
    spelled = link_spellings.respell(text)
    assert spelled.text != text
    for at, (end, word) in spelled.changed.items():
        assert spelled.text[at:end].lower() == word
        a, b = spelled.back(at, end)
        assert link_spellings.meant(text[a:b].lower()) == word
    for word in ("rained", "well", "left", "ran"):
        at = spelled.text.index(word)
        a, b = spelled.back(at, at + len(word))
        assert text[a:b] == word
    assert spelled.back(0, len(spelled.text)) == (0, len(text))


def test_a_name_is_not_a_slip():
    assert link_spellings.respell("Then Mrs Binstead came in.").changed == {}


def test_the_count_and_the_opportunities_agree():
    text = "We ran becuase it rained so we got wet. In conclusion, bring a coat."
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        uses = len(lexicon_v2.marker_uses_v3(doc.clean))
        for code in ("causal_ratio", "temporal_ratio"):
            assert OPPORTUNITY_FEATURES[code].count(doc, None) == uses == 3


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_other_measurements_do_not_read_misspellings(measurement):
    with ff.measuring(measurement):
        doc = TextDoc("We ran becuase it will probaly rain. I belive that. Im sure that it will.")
        assert tier3.claim_density(doc) == 0.0
        assert not [s for s in tier3.hedge_spans(doc) if doc.clean[slice(*s)] == "probaly"]


def test_a_very_misspelled_paper_is_still_quick():
    text = "definetly becuase probaly " * 1500 + "\n" * 5000 + "I belive"
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        assert doc.spacy_doc is not None or doc.spacy_doc is None  # the parse is not timed
        start = time.monotonic()
        link_spellings.respell(doc.clean)
        tier3._misspelled_hedges(doc.clean, tier3._tokens_by_offset(doc))
        tier3.claim_spans(doc)
        assert time.monotonic() - start < 10


def test_then_beside_its_own_verb_is_the_next_step():
    from original import evidence as ev

    def marked(code, text):
        with ff.measuring("fs3"):
            return [text[p.start : p.end] for p in ev.read_paper(text, code).places]

    assert marked("temporal_ratio", "Sam sat down. He then decided to plant a garden.") == ["then"]
    assert marked("temporal_ratio", "If it rains, he then decides to stay in. We wait.") == []
    assert marked("additive_ratio", "The moon is dry. It aslo has no air.") == ["aslo"]


def test_places_an_unread_set_of_student_essays_showed():
    from original import evidence as ev

    def marked(code, text):
        with ff.measuring("fs3"):
            return [text[p.start : p.end] for p in ev.read_paper(text, code).places]

    # "of" typed for "have", "their" for "there", "built" for "build"
    modals = "There might of been life. But their can be bad reasons. We can built things."
    assert marked("modal_verb_ratio", modals) == ["might", "can", "can"]
    nouns = "The can is red. The might of nations ended. Their will is strong."
    assert marked("modal_verb_ratio", nouns) == []
    could = "Tribes could of lived there. That could of been a face."
    assert marked("hedging_density", could) == ["could"]  # the first was able to
    assert marked("hedging_density", "I also think that many students work.") == ["think"]
    assert marked("claim_density", "I would agree with this plan.") == ["I would agree"]
    assert marked("causal_ratio", "Use it correctly\n\nConsecuently, the technology grows.") == [
        "Consecuently"
    ]
    assert marked("additive_ratio", "In America, al So, I joined the program.") == ["al So"]
    assert marked("additive_ratio", "There is the science too because it helps.") == ["too"]
    assert marked("additive_ratio", "It was far too small.") == []


def test_a_word_with_ing_or_ly_added_keeps_its_ending():
    from original import evidence as ev

    text = (
        "Participating is technically creating. They unconsciously imitate. "
        "The living were giving nearly every evening, arriving early."
    )
    with ff.measuring("fs3"):
        found = [text[p.start : p.end] for p in ev.read_paper(text, "latinate_ratio").places]
    assert found == ["Participating", "technically", "creating", "unconsciously", "imitate"]


def test_so_then_a_comma_does_not_stop_the_reading():
    """ "so, when": the comma after "so" once ended the whole measurement."""
    from original import evidence as ev

    for word in ("when", "if", "once", "now"):
        text = f"It was late so, {word} we were done, we went home. (So, {word} it is."
        with ff.measuring("fs3"):
            assert ev.read_paper(text, "causal_ratio") is not None
