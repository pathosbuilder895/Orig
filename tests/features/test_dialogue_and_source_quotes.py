"""Hand-written cases: a story's dialogue is the student's writing, a cited
quotation is not (FEATURE_SET=3).

Each case is a short passage a school student could write, with the measured
text we want. ``KEPT`` passages must come through whole. ``REMOVED`` ones lose
exactly the source's words. ``MISSED`` are cases the rules get wrong on
purpose or for lack of evidence in the paper; the test pins what happens so a
change in either direction is seen. The rules were written against these
cases, so passing them is not evidence about real student papers.
"""

import re

import pytest

from original import evidence
from original.features import feature_flags as ff
from original.features import opportunity, pipeline, prosodic, tier1, tier4, tier7, tier8, tier16
from original.features.preprocess import cited_names, preprocess
from original.features.text_rules import GAP
from original.features.tier1 import TextDoc


def curly(text):
    out, opening = [], True
    for c in text:
        if c == '"':
            c = "\u201c" if opening else "\u201d"
            opening = not opening
        out.append(c)
    return "".join(out)


CITED = "\n\nWorks Cited\n\nSmith, John. Hope and Home. Penguin, 2020."

KEPT = {
    "tag before": 'Mom said, "We are out of milk."',
    "tag before, many turns": (
        'Mom said, "We are out of milk." I asked, "Can I go to the store?" '
        'She said "yes" and gave me five dollars.'
    ),
    "tag after": '"We are out of milk," said Mom. I got my coat.',
    "tag after, name first": '"Come back here," my dad yelled. I ran.',
    "tag in the middle": '"I think," said Rosa, "we should go home now."',
    "question then tag": '"Where did you go?" asked Ben. "To the park," I said.',
    "shout": 'The coach yelled, "Run faster!" We all ran.',
    "one word": 'I said "no" and he said "fine" and we went inside.',
    "nine words": 'My brother said, "I am never going back to that old house."',
    "misspelled tags": 'Mom sayed, "Were out of milk." I askd, "Can I go too the store?"',
    "misspelled, no comma": 'my frend said "lets go to the libary befor it closes" so we did',
    "no capitals": 'she said "i dont know wat to do" and then she cryed.',
    "own lines": '"Where are you going?"\n\n"To the store," I said.\n\n"Bring me some gum."',
    "no tag": 'The door opened. "Who is there?" Nobody spoke.',
    "colon": 'Grandpa told me: "Always wear a hat."',
    "speech at the end": 'We won the game, and all I could think was, "We did it."',
    "name with a title": 'Mr. Lopez said, "Sit down." We sat down.',
    "animal story": 'The fox said, "I am hungry." The hen said, "Not today."',
    "a term": 'People call this "global warming" in the news.',
    "tag before, other speaker cited": (
        'Mom said, "We need hope." Other people agree with her (Smith, 2020).'
    ),
    "not the cited person": 'Unlike Smith, Mom said, "We need hope."' + CITED,
    "the king is not the author King": (
        'The King said, "Bring me bread." This is like the speech by King (King, 1963).'
    ),
    "name far from the verb": 'Smith is a writer. She said, "We need hope."' + CITED,
    "unclosed mark": 'Smith writes, "We need hope. I agree with him (Smith, 2020).',
    "number after speech": '"We need ten," she said. "3 is not enough." I nodded.',
}

# name: (passage, measured text)
REMOVED = {
    "citation after": (
        'Smith argues, "Hope grows slowly" (Smith, 2020). I agree.',
        f"Smith argues {GAP}. I agree.",
    ),
    "end mark inside": (
        'Smith argues, "Hope grows slowly." (Smith, 2020) I agree.',
        "Smith argues. I agree.",
    ),
    "page only": (
        'The author says, "The wolf was hungry" (12). I felt sad.',
        f"The author says {GAP} (12). I felt sad.",
    ),
    "book style": (
        'The text says, "The wolf was hungry" (Smith 12). I felt sad.',
        f"The text says {GAP}. I felt sad.",
    ),
    "misspelled tag, cited": (
        'Smith argus, "Hope grows slowly" (Smith, 2020). I dont agree.',
        f"Smith argus {GAP}. I dont agree.",
    ),
    "name in the list": (
        'Smith says, "Hope grows slowly." I agree.' + CITED,
        "Smith says. I agree.",
    ),
    "full name, adverb": (
        'John Smith clearly states that "hope grows slowly" in most towns.' + CITED,
        f"John Smith clearly states that {GAP} in most towns.",
    ),
    "tag after": (
        'It rained. "Hope grows slowly," argues Smith. I agree.' + CITED,
        f"It rained. {GAP} argues Smith. I agree.",
    ),
    "tag after, name first": (
        'It rained. "Hope grows slowly," Smith writes. I agree.' + CITED,
        "It rained. Smith writes. I agree.",
    ),
    "tag after a question": (
        'It rained. "Does hope grow slowly?" Smith asks. I agree.' + CITED,
        "It rained. Smith asks. I agree.",
    ),
    "tag in the middle": (
        '"Hope," Smith argues, "grows slowly in most people." I agree.' + CITED,
        "Smith argues. I agree.",
    ),
    "name and year": (
        'Smith (2020) says, "Hope grows slowly." I agree.',
        "Smith (2020) says. I agree.",
    ),
    "two authors": (
        'Smith and Jones write, "Hope grows slowly." I agree (Smith and Jones, 2020).',
        "Smith and Jones write. I agree.",
    ),
    "according to": (
        'According to Smith, "hope grows slowly" in most people.' + CITED,
        "According to Smith, in most people.",
    ),
    "a sentence of its own": (
        'Smith was right. "Hope grows slowly" (Smith, 2020). I agree.',
        "Smith was right. I agree.",
    ),
    "a sentence of its own, mark inside": (
        'Smith was right. "Hope grows slowly." (Smith, 2020) I agree.',
        "Smith was right. I agree.",
    ),
    "own line, cited": (
        'Smith was right.\n\n"Hope grows slowly" (Smith, 2020).\n\nI agree with him.',
        "Smith was right.\n\nI agree with him.",
    ),
    "hard line breaks": (
        'Smith argues,\n"Hope grows slowly" (Smith, 2020)\nand I agree with him.',
        "Smith argues,\nand I agree with him.",
    ),
    "scripture": (
        'Paul writes, "Love is patient and kind" (1 Cor 13:4). I try to be.',
        f"Paul writes {GAP}. I try to be.",
    ),
    "story speech beside a source": (
        'Mom said, "We need hope." Smith says, "Hope grows slowly." I agree.' + CITED,
        'Mom said, "We need hope." Smith says. I agree.',
    ),
}

# What the rules get wrong today: (passage, measured text now, text we would want).
MISSED = {
    "source with no citation in the paper": (
        'Smith argues, "Hope grows slowly." I agree.',
        'Smith argues, "Hope grows slowly." I agree.',
        "Smith argues. I agree.",
    ),
    "misspelled author name": (
        'Smtih says, "Hope grows slowly." I agree.' + CITED,
        'Smtih says, "Hope grows slowly." I agree.',
        "Smtih says. I agree.",
    ),
    "author in small letters": (
        'smith says, "Hope grows slowly." I agree.' + CITED,
        'smith says, "Hope grows slowly." I agree.',
        "smith says. I agree.",
    ),
    "second of two joined quotations": (
        'Smith says "hope grows slowly" and "hope can fail" too.' + CITED,
        f'Smith says {GAP} and "hope can fail" too.',
        f"Smith says {GAP} and {GAP} too.",
    ),
    "speech of over 40 words": (
        'Dad said, "' + "We walked and walked all day. " * 8 + 'We slept." I was tired.',
        "Dad said. I was tired.",
        'Dad said, "' + "We walked and walked all day. " * 8 + 'We slept." I was tired.',
    ),
}


def cases(table):
    return [
        pytest.param(form, *(v if isinstance(v, tuple) else (v,)), id=f"{name}-{form.__name__}")
        for name, v in table.items()
        for form in (str, curly)
    ]


@pytest.fixture(autouse=True)
def fs3():
    with ff.measuring("fs3"):
        yield


def prose_of(text):
    """The measured text, without the list of sources the cleaner leaves out."""
    return preprocess(text)[0]


@pytest.mark.parametrize("form, text", cases(KEPT))
def test_dialogue_stays_whole(form, text):
    text = form(text)
    body = text.split("\n\nWorks Cited")[0]
    prose, data = preprocess(text)
    assert prose == body.replace(" (Smith, 2020)", "").replace(" (King, 1963)", "")
    assert data.quote_cuts == () and data.quoted_frames == ()


@pytest.mark.parametrize("form, text, want", cases(REMOVED))
def test_a_cited_quotation_goes_and_nothing_else(form, text, want):
    got = re.sub(r"\n{3,}", "\n\n", prose_of(form(text)))
    assert got == form(want)
    assert evidence.engine_view(form(text)) is not None


@pytest.mark.parametrize("form, text, now, _wanted", cases(MISSED))
def test_known_misses_are_unchanged(form, text, now, _wanted):
    assert prose_of(form(text)) == form(now)


# ── What the habits read ─────────────────────────────────────────────────────


def paper_of(text):
    prose, data = preprocess(text)
    return TextDoc.for_paper(prose, data)


def marks_shown(text):
    reading = evidence.read_paper(text, "quote_rate")
    assert reading.places is not None
    return [text[p.start : p.end] for p in reading.places], reading.value


@pytest.mark.parametrize("form, text", cases(KEPT))
def test_every_quotation_kept_is_counted_and_shown(form, text):
    text = form(text)
    shown, value = marks_shown(text)
    doc = paper_of(text)
    assert value == pytest.approx(len(shown) / doc.word_count * 100)
    assert tier4.quote_rate(TextDoc(doc.raw)) == value  # none was removed


@pytest.mark.parametrize("form", [str, curly])
def test_quotations_are_counted_before_they_are_removed(form):
    quotes = ['"hope grows slowly"', '"hope can fail"', '"we need homes"', '"love is patient"']
    text = form(
        f"Smith says {quotes[0]} (Smith, 2020). The author adds {quotes[1]} (Smith, 2020). "
        f"I think people want more. The text states {quotes[2]} (44). My mom said {quotes[3]} too."
    )
    shown, value = marks_shown(text)
    assert shown == [q if form is str else curly(q) for q in quotes]
    doc = paper_of(text)
    assert "slowly" not in doc.clean  # the source's words are not the student's
    assert value == pytest.approx(4 / doc.word_count * 100)
    assert pipeline.extract_raw_features(text)["quote_rate"] == pytest.approx(value)
    # The words inside a source quotation change nothing.
    assert pipeline.extract_raw_features(text.replace("slowly", "fast"))[
        "quote_rate"
    ] == pytest.approx(value)
    # A place shows the student's reader the quotation, not a lone mark.
    places = evidence.read_paper(text, "quote_rate").places
    assert "hope grows slowly" in text[places[0].sentence_start : places[0].sentence_end]


def test_marks_inside_an_indented_block_are_the_source_s():
    block = '    He called it "home" and "hope" for years.\n    Then he left it all.'
    text = f'I like this part of the book.\n\n{block}\n\nMy mom said "yes" to me.'
    assert marks_shown(text)[0] == ['"yes"']


def test_a_quotation_over_40_short_words_is_counted_and_is_a_block_quote():
    long_quote = '"' + "we go to it " * 11 + 'now."'
    text = f"Smith writes: {long_quote} (Smith, 2020). I agree with him."
    prose, data = preprocess(text)
    assert "go to it" not in prose and data.quotation_count == 1
    assert tier16._v3(data).block_quote_words == 45
    text = f"Dad said, {long_quote} I agree with him."
    assert tier16._v3(preprocess(text)[1]).block_quote_words == 0  # a speech, no source


STORY = (
    "My family went to the lake on Sunday morning. The water was cold but we swam in it. "
    "My brother found a small green frog under a log. We ate lunch on the grass near the trees. "
    "Then the sky turned dark and it started to rain hard. We ran back to the car with our bags. "
    "My dad drove home slowly because the road was wet. I fell asleep before we got back. "
    "It was the best day of the whole summer for me."
)


@pytest.mark.parametrize(
    "stub",
    [
        'Smith argues, "Hope grows slowly" (Smith, 2020).',
        'Smith argues, "Hope grows slowly." (Smith, 2020)',
        '"Hope grows slowly," argues Smith (Smith, 2020).',
        '"Hope," says Smith, "grows slowly in most of us" (Smith, 2020).',
        'Smith (2020) argues that "hope grows slowly" too.',
    ],
)
def test_a_stub_is_no_short_sentence(stub):
    first, rest = STORY.split(". ", 1)
    text = f"{first}. {stub} {rest}"
    a, b = paper_of(text), paper_of(STORY)
    assert a.whole.count(False) == 1 and len(a.sentences) == len(b.sentences) + 1
    assert a.whole_sentences == b.sentences
    assert tier1.mean_sentence_length(a) == tier1.mean_sentence_length(b)
    assert tier1.sentence_length_variance(a) == tier1.sentence_length_variance(b)
    assert tier7.burstiness(a) == tier7.burstiness(b)
    assert prosodic.breath_groups_v3(a) == prosodic.breath_groups_v3(b)
    assert prosodic._arc_resolution_score_v3(a) == prosodic._arc_resolution_score_v3(b)
    rhythm = [tier8.extract_tier8(d)["breath_group_variance"] for d in (a, b)]
    assert rhythm[0] == rhythm[1]


def test_a_paper_of_stubs_has_no_sentence_length_to_compare():
    text = 'Smith argues, "Hope grows slowly" (Smith, 2020). He adds, "Hope can fail" (12).'
    counts = opportunity.opportunity_counts(text)
    codes = {"mean_sentence_length", "burstiness", "breath_group_variance", "arc_resolution_score"}
    assert {counts[c] for c in codes} == {0}
    assert codes <= opportunity.below_floor(counts)
    doc = paper_of(text)
    assert tier1.mean_sentence_length(doc) == tier1.sentence_length_variance(doc) == 0.0


def test_the_line_before_a_set_off_quotation_is_a_stub():
    block = "    Hope grows very slowly here.\n    It can also fail us."
    for quoted in (block, '"Hope grows slowly" (Smith, 2020).'):
        doc = paper_of(f"Smith writes:\n\n{quoted}\n\nI agree with all of this.")
        assert doc.whole_sentences == ["I agree with all of this."]
        doc = paper_of(f"I like him.\n\n{quoted}\n\nI agree with all of this.")
        assert doc.whole_sentences == ["I like him.", "I agree with all of this."]


def test_a_source_credited_after_its_quotation_still_earns_credit():
    text = 'It rained all day. "Hope grows slowly," argues Smith. I agree with him.' + CITED
    reading = evidence.read_paper(text, "source_integration_style")
    assert reading.value == pytest.approx(1 / 3)


def test_names_the_paper_cites():
    text = (
        'He said "hi". Lee (2019) and Cole and Diaz (2018, p. 4) agree (Ortiz 45; Room 12). '
        "In June (2020) it rained (John 3:16)."
    )
    full = text + (
        "\n\nReferences\n\nSmith, J., & Jones, K. (2020). Mom and Dad.\n"
        "Reed, Ann, and Sue Hall. The Road and River. 2001.\n\n1. Paul Tan, Homes (NY, 1999), p. 4."
    )
    assert cited_names(text, full) == set("lee cole diaz ortiz smith jones reed hall tan".split())
    assert cited_names("No marks here (Smith, 2020).", "") == frozenset()


def test_other_measurements_do_not_change():
    text = 'Smith argues, "Hope grows slowly" (Smith, 2020). I agree.'
    for mode in ("v1", "fs2"):
        with ff.measuring(mode):
            prose, data = preprocess(text)
            assert prose == 'Smith argues, "Hope grows slowly". I agree.'
            assert (data.quote_cuts, data.quotation_count) == ((), None)
            assert paper_of(text).whole == [True, True]
