"""How students type, under FEATURE_SET=3: contractions without their
apostrophe, sentences run together or opened in small letters, and quotation
marks with a stray or a missing space. Every sentence here is invented."""

from __future__ import annotations

import time

import pytest

from original import evidence
from original.features import feature_flags as ff
from original.features import opportunity, preprocess, text_rules, tier1, tier3, tier4, tier6
from original.features.quotes import quote_spans, typed_quote_spans
from original.features.typed_words import bare_contractions, straighten


@pytest.fixture(autouse=True)
def _fs3():
    with ff.measuring("fs3"):
        yield


def found(text: str) -> list[str]:
    return [text[c.start : c.end] for c in bare_contractions(text)]


# ── Contractions without their apostrophe ────────────────────────────────────


@pytest.mark.parametrize(
    "text, words",
    [
        ("I dont know and she doesnt care.", ["dont", "doesnt"]),
        ("It wasent hard but we couldent win.", ["wasent", "couldent"]),
        ("They would'nt listen and he did't ask.", ["would'nt", "did't"]),
        ("im sure thats fine, ive seen it.", ["im", "thats", "ive"]),
        ("Theyre late so theyll run.", ["Theyre", "theyll"]),
        ("You cant leave and it wont help.", ["cant", "wont"]),
        ("They think its a good idea.", ["its"]),
        ("I like it because its really easy to use.", ["its"]),
        ("Its important that we vote.", ["Its"]),
        ("We had to start over its going to break.", ["its"]),
        ("Lets look at the map. So lets go.", ["Lets", "lets"]),
        ("If were going to win we need help.", ["were"]),
        ("The team lost and id like a rematch.", ["id"]),
        ("Sit down and ill tell you more.", ["ill"]),
        ("They asked whos to blame.", ["whos"]),
    ],
)
def test_contractions_typed_without_the_apostrophe(text, words):
    assert found(text) == words


@pytest.mark.parametrize(
    "text",
    [
        "The dog wagged its tail and its very long ears moved.",
        "The town is proud of its good schools and its own park.",
        "The river found its way to the sea.",
        "The law must quit its proper place and its just claims.",
        "He rose early, as was his wont.",
        "She was wont to sing. If you wont to go, ask.",
        "The preacher hated cant and hypocrisy, and the cant of fools.",
        "By dint of hard work they won.",
        "The app lets you draw and it lets people share.",
        "They were going home because nothing was open.",
        "He felt ill and had a school ID card.",
        "The well was deep, the shell was pink, and we wed in June.",
        "Is't not strange? Was't luxury?",
        "Der Glaube im Neuen Testament ist wichtig.",
        "whos fault is it",
        "Your going to like it.",
    ],
)
def test_real_words_are_not_contractions(text):
    assert found(text) == []


def test_an_unclear_its_needs_another_missing_apostrophe():
    assert found("In the end its just rock.") == []
    assert found("Every rose has a thorn, every cloud its good.") == []
    assert found("I dont mind. In the end its just rock.") == ["dont", "its"]


def test_contraction_pronoun_and_modal_habits_share_the_finder():
    text = "Im sure you wouldnt mind. We cant stay but lets try, and its true."
    doc = tier1.TextDoc(text)
    spans = [text[a:b] for a, b in tier6.contraction_spans(doc)]
    assert spans == ["Im", "wouldnt", "cant", "lets", "its"]
    firsts = [text[a:b] for a, b in tier3.pronoun_spans(doc, True)]
    assert firsts == ["Im", "We", "lets"]
    assert tier1.modal_verb_ratio(doc) == pytest.approx(2 / doc.word_count)


def test_modal_inside_should_have():
    doc = tier1.TextDoc("They should've asked. You shouldve waited.")
    assert tier1.modal_verb_ratio(doc) == pytest.approx(2 / doc.word_count)


# ── Marks from old files and keyboards ───────────────────────────────────────


def test_straighten_keeps_every_offset():
    raw = "\x93It\x92s late\x94 \x97 she don\u00b4t care, won\"t wait, can;t stop ''ever''."
    out = straighten(raw)
    assert len(out) == len(raw)
    assert out.startswith(
        "\u201cIt\u2019s late\u201d \u2014 she don't care, won't wait, can't stop"
    )
    assert ' "ever" ' in out
    assert straighten("Plain text, isn't it? 'Twas.") == "Plain text, isn't it? 'Twas."


def test_control_characters_are_read_as_the_marks_they_were():
    prose, data = preprocess.preprocess("The guide said \x93we don\x92t swim here\x94 to us all.")
    assert data.quotation_count == 1
    assert len(tier6.contraction_spans(tier1.TextDoc(prose))) == 1


# ── Sentences ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text, n",
    [
        ("They fed the horses.The boat was full.", 2),
        ("We went home in 1950.After that it rained.", 2),
        ("Why paint the fence? or mow the grass?", 2),
        ("The trip was long. it took a week. then we slept.", 3),
        ("Is school too long?. Many people think so.", 2),
        ('Come and join the crew."The trips were fun for me" said Sam.', 2),
        ('He said "Come and join us."Then he left the room.', 2),
        ("We had cows, pigs, etc. They were loud.", 2),
        ("The answer is no. We should not go.", 2),
        ("I went with my friend Josh. He was nice.", 2),
    ],
)
def test_sentence_ends_as_students_type_them(text, n):
    sentences = text_rules.split_sentences(text)
    assert len(sentences) == n, sentences
    assert "".join(sentences).replace(" ", "") == text.replace(" ", "")


@pytest.mark.parametrize(
    "text",
    [
        "Go to www.Example.Com or mail Sam.Lee@school.Org for help.",
        "We left at 9 p. m. on a cold night.",
        "Mr.Smith and Dr.King spoke in St.Louis about J.K.Rowling.",
        "It cost approx. five dollars, i.e. nothing at all.",
        "The U.S. is large and has a Ph.D. program.",
        '"Are you ready?" she asked me quietly.',
        "Is it true? she wondered.",
        "My aunt watches Jeopardy! and the news.",
        "I waited ... and nothing came.",
        "Oh! dear friends, listen to me.",
        "Read chapter xiii. of the book by Charles VII. of France.",
        "1. The first reason is the cost.",
        "It rained about 2.5 inches (Par. 2).",
        "No. 5 was my favorite, not no. 6 at all.",
    ],
)
def test_no_split_inside_a_sentence(text):
    assert text_rules.split_sentences(text) == [text]


def test_small_letter_openings_reach_the_conjunction_habit():
    doc = tier1.TextDoc("Why wait? or why hurry at all? He needs to focus. and he will pass.")
    assert [
        doc.clean[a:b].split()[0] for a, b in tier6.sentence_initial_conjunction_spans(doc)
    ] == [
        "or",
        "and",
    ]


# ── Questions ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "sentence, yes",
    [
        ("Should we choose a job at a young age?.", True),
        ('He asked me, "Are you coming with us?"', True),
        ("How can this be helpful to our school.", True),
        ("Have you ever fed a horse on a ship.", True),
        ("What I like is the food.", False),
        ("How we got there is a long story.", False),
        ("Should you need help, call me.", False),
        ("Don't you ever do that again.", False),
        ("I wonder what it is.", False),
    ],
)
def test_questions(sentence, yes):
    assert tier3.is_question(sentence) is yes


def test_question_rule_is_unchanged_outside_fs3():
    with ff.measuring("v1"):
        assert not tier3.is_question("How can this be helpful to our school.")
        assert not tier3.is_question("At a young age?.")


# ── Quotation marks ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text, n",
    [
        ('The guide said " the river is too cold to swim in." So we left.', 1),
        ('Come and join the crew."The trips were fun for me" said Sam.', 1),
        ('It was a shape with"shadows and light" on it.', 1),
        ("\" 'When I had a dog I was happy' said Ann.\" That is all.", 1),
        ('He said " yes " and she said " no " to me.', 2),
        ("They call it ''the big rock'' at home.", 1),
        ("He is 5'10\" tall and she is 5'2\" tall.", 0),
        ('One mark" is left alone.', 0),
    ],
)
def test_quotations_typed_with_odd_spaces(text, n):
    assert len(typed_quote_spans(straighten(text))) == n


def test_well_typed_quotations_are_read_as_before():
    text = 'She wrote "one" and (“two”), then "three words here".'
    assert typed_quote_spans(text) == quote_spans(text)


def test_quote_rate_of_a_bare_text():
    doc = tier1.TextDoc('The guide said " do not feed the birds " to us.')
    assert tier4.quote_rate(doc) == pytest.approx(100 / doc.word_count)


# ── Together ─────────────────────────────────────────────────────────────────

ESSAY = (
    "People should visit the farm.The animals are friendly and its fun to feed them. dont be "
    'scared! the guide said " nobody ever got hurt here " and I believe him.\n\n'
    "Why stay at home? or watch TV all day? Im sure you wouldnt regret it. My friend Sam\x92s dad "
    "says ''its the best place in town'' and hes right.\n\n"
    "How can you say no to that. Lets go there on friday .We can take the bus"
)


@pytest.mark.parametrize(
    "code",
    [
        "contraction_rate",
        "modal_verb_ratio",
        "first_person_ratio",
        "quote_rate",
        "question_ratio",
        "sentence_initial_conjunction_rate",
    ],
)
def test_evidence_quotes_what_is_counted(code):
    reading = evidence.read_paper(ESSAY, code)
    assert reading is not None and reading.places
    prose, data = preprocess.preprocess(ESSAY)
    doc = tier1.TextDoc.for_paper(prose, data)
    count = {
        "contraction_rate": lambda: len(tier6.contraction_spans(doc)),
        "modal_verb_ratio": lambda: round(tier1.modal_verb_ratio(doc) * doc.word_count),
        "first_person_ratio": lambda: len(tier3.pronoun_spans(doc, True)),
        "quote_rate": lambda: round(tier4.quote_rate(doc) * doc.word_count / 100),
        "question_ratio": lambda: round(tier3.question_ratio(doc) * doc.sentence_count),
        "sentence_initial_conjunction_rate": lambda: len(
            tier6.sentence_initial_conjunction_spans(doc)
        ),
    }[code]()
    assert len(reading.places) == count
    if code == "first_person_ratio":
        feature = opportunity.OPPORTUNITY_FEATURES[code]
        assert feature.count(doc, data) == len(tier3.pronoun_spans(doc))


def test_the_old_measurement_is_untouched():
    with ff.measuring("v1"):
        doc = tier1.TextDoc(preprocess.preprocess(ESSAY)[0])
        assert tier6.contraction_rate(doc) == 0.0
        assert "\x92" in doc.raw


@pytest.mark.parametrize(
    "text",
    ["." * 60000, "aa.Aa" * 12000, 'aa."Aa' * 10000, '" ' * 30000, "its" + " " * 60000,
     "its so very " * 6000, "''a " * 15000, "? a" * 20000, "a\u00b4" * 30000],
)  # fmt: skip
def test_odd_typing_never_slows_the_counting(text):
    start = time.perf_counter()
    text = straighten(text)
    text_rules.split_sentences(text)
    typed_quote_spans(text)
    bare_contractions(text)
    assert time.perf_counter() - start < 5
