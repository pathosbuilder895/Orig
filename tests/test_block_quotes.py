"""Block quotes in a .docx, decided from the facts its reader kept
(``original/features/block_quotes.py``; ``matter.find_parts`` with
MATTER_SPLITTER_ENABLED).

The .docx reader writes a fact line before each paragraph in a quotation
style or indented past the body (``features.docx_facts``). The decision is
made here, at measurement: a quotation style, or an extra left indent of at
least 0.4 inch with one more sign, is a verified block quote; an indent alone
is only possible (measured as prose and listed for the teacher). A colon
ending the paragraph before is not a sign: writers introduce their own points
and letters that way. A list item
or a heading is never a quote, a quote inside a part already set aside is
not a part of its own, and a paper whose body indent the reader never
measured (no long paragraph at it) has no indent-based quote verified. This
task only decides: nothing is measured differently (``find_matter`` and
``kept_ranges`` do not cut quotes yet).
"""

from __future__ import annotations

import io
from collections import Counter

import pytest

from original.features import block_quotes as bq
from original.features import matter
from original.features import part_overrides as po
from original.features.docx_facts import (
    DOCX_TAG,
    ParagraphFacts,
    encode,
    facts_by_paragraph,
    without_facts,
)
from original.features.matter import PAGE_BREAK, find_matter, find_parts, kept_ranges
from original.upload_utils import extract_text_from_bytes
from tests.test_docx_block_quotes import AFTER_COLON, KJV, OWN, _docx_with, _paras

LONG = (
    "This is a body paragraph of the paper with well over twenty five words in it, "
    "so that the reader counts it when it works out the indent and the line spacing "
    "that the body of the paper usually has."
)
INTRO = "Paul puts the matter in these words:"
QUOTE = (
    "Nay, in all these things we are more than conquerors through him that loved us, "
    "for neither death nor life shall separate us from the love of God."
)


def _f(**kw) -> ParagraphFacts:
    base = {
        "quote_style": False,
        "extra_left_tenths": 0,
        "right_indent": False,
        "tight_spacing": False,
        "footnote_ref": False,
        "list_item": False,
        "heading_style": False,
    }
    return ParagraphFacts(**{**base, **kw})


INDENT = _f(extra_left_tenths=5)


def _stored(items: list[tuple[str, ParagraphFacts | None]], tag: bool = True) -> str:
    """Stored text as the .docx reader writes it: paragraphs a blank line
    apart, a fact line before each one that has facts, the tag at the end."""
    out = []
    for k, (text, facts) in enumerate(items):
        if k:
            out.append("\n\n")
        if facts is not None:
            out.append(encode(facts) + "\n")
        out.append(text)
    return "".join(out) + (DOCX_TAG if tag else "")


def _line_range(text: str, para: str, nth: int = 0) -> tuple[int, int]:
    """The whole lines of ``para`` in ``text``: its newline included, never
    the .docx tag."""
    a = -1
    for _ in range(nth + 1):
        a = text.index(para, a + 1)
    b = a + len(para)
    end = len(text) - len(DOCX_TAG) if text.endswith(DOCX_TAG) else len(text)
    return a, (b + 1 if b < end else b)


def _read(items: list[tuple[str, str]]) -> str:
    return extract_text_from_bytes(_docx_with(items), "p.docx")


def _noted(before: list[str], quote: str, after: list[str]) -> str:
    """A .docx with ``quote`` set in half an inch by hand and carrying a real
    footnote reference, between body paragraphs."""
    from docx import Document
    from docx.oxml import OxmlElement
    from docx.shared import Inches

    doc = Document()
    for t in before:
        doc.add_paragraph(t)
    p = doc.add_paragraph(quote)
    p.paragraph_format.left_indent = Inches(0.5)
    ref = OxmlElement("w:footnoteReference")
    ref.set("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}id", "1")
    p.add_run()._r.append(ref)
    for t in after:
        doc.add_paragraph(t)
    buf = io.BytesIO()
    doc.save(buf)
    return extract_text_from_bytes(buf.getvalue(), "p.docx")


# ── the module's values ──────────────────────────────────────────────────────


def test_the_values_the_plan_names():
    from original import upload_utils

    assert bq.MIN_EXTRA_TENTHS == 4
    assert bq.GUARD is True
    # The own-writing guard mirrors the reader's idea of a body paragraph.
    assert bq.BODY_WORDS == upload_utils._BODY_WORDS


def test_text_without_fact_lines_has_no_quotes():
    for text in ("", "Plain prose.", LONG + "\n\n    an indented paste\n    of two lines"):
        assert bq.find(text) == bq.QuoteParts([], [])
        assert find_parts(text).quotes == []


# ── verified ─────────────────────────────────────────────────────────────────


def test_quote_style_is_verified():
    text = _stored([(LONG, None), (KJV, _f(quote_style=True)), (LONG, None)])
    assert bq.find(text) == bq.QuoteParts([_line_range(text, KJV)], [])
    # The same from a real .docx (Word's Quote style, no indent of its own).
    real = _read([(LONG, "body"), (KJV, "quote_style"), (LONG, "body")])
    assert bq.find(real) == bq.QuoteParts([_line_range(real, KJV)], [])


def test_a_colon_before_an_indent_is_not_a_sign():
    """A colon ending the paragraph before introduces a writer's own points
    or letter too: with no other sign, only possible."""
    text = _stored([(LONG + " " + INTRO, None), (QUOTE, INDENT), (LONG, None)])
    assert bq.find(text) == bq.QuoteParts([], [_line_range(text, QUOTE)])
    paged = text.replace(INTRO + "\n\n", INTRO + PAGE_BREAK)
    assert bq.find(paged) == bq.QuoteParts([], [_line_range(paged, QUOTE)])
    real = _read([(LONG, "body"), (INTRO, "body"), (QUOTE, "quote_manual"), (LONG, "body")])
    assert bq.find(real) == bq.QuoteParts([], [_line_range(real, QUOTE)])


def test_own_points_and_a_letter_after_a_colon_are_only_possible():
    """A paper of long body paragraphs. "My points are these:" ends a body
    paragraph and three of the writer's own points follow, set in by hand;
    later "Dear Professor Hale:" stands alone and the letter's paragraph is
    set in by hand. No citation, note, right indent or tighter spacing:
    nothing is verified, each is possible."""
    paras = _paras()
    lead, points = AFTER_COLON["points"]
    salutation, letter = AFTER_COLON["letter"]
    items = [(t, "body") for t in paras[:2]] + [(paras[2] + " " + lead, "body")]
    items += [(t, "own_indented") for t in points] + [(t, "body") for t in paras[3:5]]
    items += [(salutation, "body"), *[(t, "own_indented") for t in letter]]
    items += [(t, "body") for t in paras[5:]]
    text = _read(items)
    found = bq.find(text)
    assert found.verified == []
    assert found.possible == [_line_range(text, t) for t in [*points, *letter]]
    parts = find_parts(text)
    assert parts.quotes == []
    listed = [(r.start, r.end) for r in parts.possible if r.kind == "block_quote"]
    assert listed == found.possible


def test_a_colon_introduced_quote_with_a_citation_or_a_note_is_verified():
    cited = QUOTE + " (Romans 8:37-39)."
    real = _read([(LONG, "body"), (INTRO, "body"), (cited, "quote_manual"), (LONG, "body")])
    assert bq.find(real) == bq.QuoteParts([_line_range(real, cited)], [])
    noted = _noted([LONG, INTRO], QUOTE, [LONG])
    assert bq.find(noted) == bq.QuoteParts([_line_range(noted, QUOTE)], [])
    assert [(r.start, r.end) for r in find_parts(noted).quotes] == [_line_range(noted, QUOTE)]


@pytest.mark.parametrize(
    "ending",
    [" (Romans 8:37-39).", " (Rom. 8:37)", " (Mill, On Liberty)!", ' (Augustine 12)."', " (p. 4)”"],
)
def test_indent_with_citation_at_end_is_verified(ending):
    text = _stored([(LONG, None), (QUOTE + ending, INDENT), (LONG, None)])
    assert bq.find(text).verified == [_line_range(text, QUOTE + ending)]


@pytest.mark.parametrize(
    "ending",
    [
        " (Romans 8:37) and more after it.",  # not at the end
        " (" + "x" * 81 + ").",  # longer than a citation
        " (Romans (8:37)).",  # brackets inside brackets
    ],
)
def test_brackets_that_are_not_a_closing_citation_are_no_sign(ending):
    text = _stored([(LONG, None), (QUOTE + ending, INDENT), (LONG, None)])
    assert bq.find(text) == bq.QuoteParts([], [_line_range(text, QUOTE + ending)])


def test_indent_with_footnote_reference_is_verified():
    text = _stored([(LONG, None), (QUOTE, _f(extra_left_tenths=5, footnote_ref=True))])
    assert bq.find(text).verified == [_line_range(text, QUOTE)]
    real = _noted([LONG], QUOTE, [LONG])
    assert bq.find(real) == bq.QuoteParts([_line_range(real, QUOTE)], [])


@pytest.mark.parametrize("sign", ["right_indent", "tight_spacing"])
def test_indent_with_a_right_indent_or_tighter_spacing_is_verified(sign):
    text = _stored([(LONG, None), (QUOTE, _f(extra_left_tenths=4, **{sign: True})), (LONG, None)])
    assert bq.find(text).verified == [_line_range(text, QUOTE)]


def test_the_last_paragraph_ends_before_the_tag_and_lines_stay_whole():
    hymn = "Amazing grace, how sweet the sound\nThat saved a wretch like me (Newton)."
    text = _stored([(LONG, None), (hymn, INDENT)])
    a, b = bq.find(text).verified[0]
    assert text[a:b] == hymn and b == len(text) - len(DOCX_TAG)
    mid = _stored([(LONG, None), (hymn, INDENT), (LONG, None)])
    a, b = bq.find(mid).verified[0]
    assert mid[a:b] == hymn + "\n"


def test_fact_lines_count_only_in_a_docx_read_with_facts():
    """Only a text ending with the .docx tag was read from a .docx with
    facts. Typed or pasted text carrying fact lines, a PDF's text, or a text
    whose tag is not at its end has no block quote and no possible one, so a
    submission cannot claim one."""
    cited = QUOTE + " (Rom. 8:37)."
    items = [
        (LONG, None),
        (KJV, _f(quote_style=True)),
        (LONG, None),
        (cited, INDENT),
        (QUOTE, INDENT),
        (LONG, None),
    ]
    docx = _stored(items)
    assert bq.find(docx) == bq.QuoteParts(
        [_line_range(docx, KJV), _line_range(docx, cited)], [_line_range(docx, QUOTE, nth=1)]
    )
    pasted = _stored(items, tag=False)
    for text in (
        pasted,
        pasted + matter.PDF_TAG,
        docx + "\n\nA closing line typed after the tag.",
    ):
        assert bq.find(text) == bq.QuoteParts([], [])
        parts = find_parts(text)
        assert parts.quotes == []
        assert not [r for r in parts.possible if r.kind == "block_quote"]


# ── possible, and nothing ────────────────────────────────────────────────────


def test_indent_alone_is_possible():
    text = _stored([(LONG, None), (QUOTE, INDENT), (LONG, None)])
    assert bq.find(text) == bq.QuoteParts([], [_line_range(text, QUOTE)])
    real = _read([(LONG, "body"), (QUOTE, "quote_manual"), (LONG, "body")])
    assert bq.find(real) == bq.QuoteParts([], [_line_range(real, QUOTE)])


def test_indent_below_four_tenths_is_nothing():
    for tenths, verified in ((3, False), (4, True)):
        f = _f(extra_left_tenths=tenths, right_indent=True)
        text = _stored([(LONG + " " + INTRO, None), (QUOTE + " (Rom. 8:37).", f), (LONG, None)])
        want = [_line_range(text, QUOTE + " (Rom. 8:37).")] if verified else []
        assert bq.find(text) == bq.QuoteParts(want, [])
        alone = _stored([(LONG, None), (QUOTE, _f(extra_left_tenths=tenths)), (LONG, None)])
        want = [_line_range(alone, QUOTE)] if verified else []
        assert bq.find(alone) == bq.QuoteParts([], want)


def test_list_items_and_headings_are_never_quotes():
    every_sign = {
        "quote_style": True,
        "extra_left_tenths": 15,
        "right_indent": True,
        "tight_spacing": True,
        "footnote_ref": True,
    }
    for never in ("list_item", "heading_style"):
        f = _f(**every_sign, **{never: True})
        text = _stored([(LONG + " " + INTRO, None), (QUOTE + " (Rom. 8:37).", f), (LONG, None)])
        assert bq.find(text) == bq.QuoteParts([], [])
        assert find_parts(text).quotes == []
        assert not [r for r in find_parts(text).possible if r.kind == "block_quote"]


def test_word_bullets_are_never_quotes():
    """Word's own bullets ("List Paragraph" plus numbering) sit half an inch
    in and carry a fact line with the list bit: never a quote, whatever comes
    before them."""
    from docx import Document
    from docx.oxml import OxmlElement

    W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    doc = Document()
    doc.add_paragraph(LONG + " The points are these:")
    points = ["First, the reader.", "Second, the text (Mill 3).", "Third, the habit."]
    for point in points:
        item = doc.add_paragraph(point, style="List Paragraph")
        num = OxmlElement("w:numPr")
        num_id = OxmlElement("w:numId")
        num_id.set(W + "val", "1")
        num.append(num_id)
        item._p.get_or_add_pPr().append(num)
    for point in ("A numbered point (Mill 4).", "Another numbered point."):
        doc.add_paragraph(point, style="List Number")
    doc.add_paragraph(LONG)
    buf = io.BytesIO()
    doc.save(buf)
    text = extract_text_from_bytes(buf.getvalue(), "p.docx")
    facts = {text[a:b]: f for _, a, b, f in facts_by_paragraph(text)}
    assert facts[points[0]].list_item and facts[points[0]].extra_left_tenths >= 4
    assert bq.find(text) == bq.QuoteParts([], [])


def test_hanging_entries_are_never_quotes():
    """A hanging entry carries the all-zero fact line ("not body prose, no
    sign of a quote"): neither verified nor possible."""
    entry = "Smith, John. A Book About Things. Boston: Press, 1990."
    text = _read([(LONG, "body"), ("Works Cited:", "body"), (entry, "hanging")])
    assert [f for _, _, _, f in facts_by_paragraph(text)] == [_f()]
    assert bq.find(text) == bq.QuoteParts([], [])
    zero = _stored([(LONG + " " + INTRO, None), (QUOTE + " (Rom. 8:37).", _f()), (LONG, None)])
    assert bq.find(zero) == bq.QuoteParts([], [])


#: Long bibliography entries, each over 25 words.
ENTRIES = [
    "Moo, Douglas J. The Epistle to the Romans. The New International Commentary on the "
    "New Testament. Second edition. Grand Rapids, Michigan: William B. Eerdmans "
    "Publishing Company, 2018.",
    "Wright, N. T. Paul and the Faithfulness of God. Christian Origins and the Question of "
    "God, volume four. Minneapolis, Minnesota: Fortress Press, in two parts, 2013.",
]


def _hanging_paper(body: list[str], own: list[str], own_inches: float, quote: str = "") -> str:
    """A .docx: ``body`` paragraphs, ``own`` lines set in by hand, an optional
    hand-indented ``quote``, then "Works Cited" and ``ENTRIES`` hanging at
    half an inch."""
    from docx import Document
    from docx.shared import Inches

    doc = Document()
    for t in body:
        doc.add_paragraph(t)
    for t in own:
        doc.add_paragraph(t).paragraph_format.left_indent = Inches(own_inches)
    if quote:
        doc.add_paragraph(quote).paragraph_format.left_indent = Inches(0.5)
    doc.add_paragraph("Works Cited")
    for t in ENTRIES:
        p = doc.add_paragraph(t)
        p.paragraph_format.left_indent = Inches(0.5)
        p.paragraph_format.first_line_indent = Inches(-0.5)
    buf = io.BytesIO()
    doc.save(buf)
    return extract_text_from_bytes(buf.getvalue(), "p.docx")


def test_a_long_hanging_entry_is_never_the_body():
    """Long hanging entries carry a fact line and never set the usual indent,
    so a paper with no body prose (the writer's own outline set in an inch,
    then a bibliography hanging at half an inch) has nothing verified."""
    text = _hanging_paper([], OUTLINE, 1.0)
    found = bq.find(text)
    assert found.verified == []
    assert found.possible == [_line_range(text, t) for t in OUTLINE]
    assert find_parts(text).quotes == []


def test_a_cited_quote_verifies_beside_a_hanging_bibliography(monkeypatch):
    """With a real body paragraph, a hand-indented quote ending in its
    citation verifies; no bibliography entry is a quote or possible; and the
    splitter finds the list of sources exactly as without fact lines."""
    monkeypatch.setenv("MATTER_SPLITTER_ENABLED", "1")
    paras = _paras()
    cited = QUOTE + " (Romans 8:37-39)."
    text = _hanging_paper(paras, [], 0.5, cited)
    found = bq.find(text)
    assert found == bq.QuoteParts([_line_range(text, cited)], [])
    parts = find_parts(text)
    assert [(r.start, r.end) for r in parts.quotes] == [_line_range(text, cited)]
    assert not [r for r in parts.possible if r.kind == "block_quote"]

    def aside(t: str):
        return [(r.kind, without_facts(t[r.start : r.end])) for r in find_parts(t).set_aside]

    assert aside(text) == aside(without_facts(text))
    back = [r for r in parts.set_aside if r.kind == "back_matter"]
    assert len(back) == 1 and all(e in text[back[0].start : back[0].end] for e in ENTRIES)


def test_orphan_fact_line_sets_nothing_aside(monkeypatch):
    """A teacher who deleted the paragraph after a fact line (or the text
    before it) leaves the fact line alone: it describes nothing, so nothing
    is a quote, and it is still dropped from what is measured."""
    from original.features import preprocess as pp

    monkeypatch.setenv("MATTER_SPLITTER_ENABLED", "1")
    q = encode(_f(quote_style=True, extra_left_tenths=8, right_indent=True))
    for text in (
        LONG + " " + INTRO + "\n\n" + q + "\n\n" + LONG + DOCX_TAG,  # a blank line after it
        LONG + " " + INTRO + "\n\n" + q + DOCX_TAG,  # the end of the text
        LONG + " " + INTRO + "\n\n" + q,  # the end, no tag
        LONG + " " + INTRO + "\n\n" + q + PAGE_BREAK + LONG + DOCX_TAG,  # a page break
        q + "\n\n" + LONG + DOCX_TAG,  # the text before it deleted, and its paragraph
    ):
        assert bq.find(text) == bq.QuoteParts([], []), repr(text[-40:])
        assert find_parts(text).quotes == []
        plain = without_facts(text)
        parts, parts_plain = find_parts(text), find_parts(plain)
        assert [r.kind for r in parts.set_aside] == [r.kind for r in parts_plain.set_aside]
        assert [r.kind for r in parts.possible] == [r.kind for r in parts_plain.possible]
        assert pp._body(text) == pp._body(plain)
    # Two fact lines in a row: only the second describes the paragraph.
    double = LONG + "\n\n" + q + "\n" + encode(INDENT) + "\n" + QUOTE + "\n\n" + LONG + DOCX_TAG
    assert bq.find(double) == bq.QuoteParts([], [_line_range(double, QUOTE)])


# ── the writer's own indented text ───────────────────────────────────────────


@pytest.mark.parametrize("own", sorted(OWN))
def test_own_indented_writing_is_not_verified(own):
    """The negative controls of tests/test_docx_block_quotes.py: a prayer, a
    poem, an outline and a letter the writer indented by hand. At most
    possible (measured as prose and listed), never verified."""
    paras = _paras()
    items = [(t, "body") for t in paras[:3]] + [(t, "own_indented") for t in OWN[own]]
    items += [(t, "body") for t in paras[3:]]
    text = _read(items)
    found = bq.find(text)
    assert found.verified == [] and len(found.possible) == len(OWN[own])
    assert find_parts(text).quotes == []


#: The writer's own outline, five short lines set in by hand; two end in a
#: citation in brackets, two in a colon.
OUTLINE = [
    "My outline for the term:",
    "First, read the whole letter (Romans 1-8).",
    "Then the hard chapter, slowly:",
    "Last, write it out in my own words (my notes).",
    "And pray over it.",
]
#: Long items of the writer's own numbered list (25 words or more each).
LONG_POINTS = [
    "I will read the letter slowly over the whole term and keep a notebook of every "
    "question I have about it so that by the end I can answer most of them myself.",
    "I will meet with two others from the class each week and compare what we have "
    "written, so that each of us hears the questions the others could not answer alone.",
]


def test_a_paper_of_short_indented_paragraphs_has_nothing_verified():
    """No paragraph of 25 words or more free of fact lines: the reader never
    measured the body's indent (it took 0, or a long quote's), so every
    indented paragraph carries a fact line. Indent signs then prove nothing;
    none is verified."""
    lines = OUTLINE
    text = _read([(t, "own_indented") for t in lines])
    found = bq.find(text)
    assert found.verified == [] and len(found.possible) == len(lines)
    # With a right indent too (both sides set in), still not verified.
    both = _stored([(t, _f(extra_left_tenths=5, right_indent=True)) for t in lines])
    assert bq.find(both).verified == []
    # A quotation style is a style, not an indent: it is still verified.
    styled = _stored([(lines[0], INDENT), (QUOTE, _f(quote_style=True))])
    assert bq.find(styled).verified == [_line_range(styled, QUOTE)]
    # A long paragraph in a quotation style is a quote, not the body: when it
    # is the only long one, the reader's usual indent is the quote's, and the
    # writer's own lines set in by hand stay possible.
    quoted = _read([(KJV, "quote_style"), *[(t, "own_indented") for t in lines]])
    found = bq.find(quoted)
    assert found.verified == [_line_range(quoted, KJV)]
    assert found.possible == [_line_range(quoted, t) for t in lines]
    cited = QUOTE + " (Rom. 8:37)."
    synthetic = _stored([(KJV, _f(quote_style=True)), (cited, INDENT)])
    assert bq.find(synthetic) == bq.QuoteParts(
        [_line_range(synthetic, KJV)], [_line_range(synthetic, cited)]
    )
    # One long paragraph at the body's indent is what lets indent signs count.
    measured = _stored([(LONG, None), (cited, INDENT)])
    assert bq.find(measured).verified == [_line_range(measured, cited)]
    # A long paragraph that is itself indented past the body does not.
    indented = _stored([(LONG, INDENT), (cited, INDENT)])
    assert bq.find(indented).verified == []


def test_a_long_list_item_or_heading_is_never_the_body():
    """Every list item and heading carries a fact line, and the reader leaves
    them out of the body's usual indent and spacing. So a long numbered item
    is never the measured body: in a paper whose only long paragraphs are
    list items or a heading, the writer's own lines set in by hand, citations
    and all, stay possible, and the list item is never a quote."""
    text = _read([(LONG_POINTS[0], "list"), *[(t, "own_indented") for t in OUTLINE]])
    found = bq.find(text)
    assert found.verified == []
    assert found.possible == [_line_range(text, t) for t in OUTLINE]
    facts = {text[a:b]: f for _, a, b, f in facts_by_paragraph(text)}
    assert facts[LONG_POINTS[0]].list_item  # recorded, so never the body
    # A short quote set in by hand with its citation: verified beside a body,
    # only possible when the long paragraphs are list items or a heading.
    cited = "Nay, in all these things we are more than conquerors (Romans 8:37)."
    for items in (
        [(t, "list") for t in LONG_POINTS] + [(cited, "quote_manual")],
        [(LONG, "heading"), *[(t, "own_indented") for t in OUTLINE], (cited, "quote_manual")],
    ):
        text = _read(items)
        found = bq.find(text)
        assert found.verified == [], [i[1] for i in items]
        assert _line_range(text, cited) in found.possible
        assert find_parts(text).quotes == []


def test_a_body_paragraph_lets_a_cited_quote_verify_beside_a_list():
    cited = QUOTE + " (Romans 8:37-39)."
    for items in (
        [(LONG, "body"), (cited, "quote_manual")],
        [(LONG, "body"), *[(t, "list") for t in LONG_POINTS], (cited, "quote_manual")],
    ):
        text = _read(items)
        assert bq.find(text) == bq.QuoteParts([_line_range(text, cited)], [])
        assert [(r.start, r.end) for r in find_parts(text).quotes] == [_line_range(text, cited)]


# ── matter.find_parts ────────────────────────────────────────────────────────


def test_find_parts_lists_quotes_without_measuring_differently():
    text = _stored(
        [
            (LONG + " " + INTRO, None),
            (KJV, _f(quote_style=True)),
            (LONG, None),
            (QUOTE, INDENT),
            (LONG, None),
        ]
    )
    parts = find_parts(text)
    assert [(r.start, r.end, r.kind) for r in parts.quotes] == [
        (*_line_range(text, KJV), "block_quote")
    ]
    assert [(r.start, r.end) for r in parts.possible if r.kind == "block_quote"] == [
        _line_range(text, QUOTE)
    ]
    # Not set aside yet: the set-aside parts and the measured body are those
    # of the same text without fact lines.
    plain = without_facts(text)
    assert find_matter(text) == parts.set_aside
    assert [r.kind for r in parts.set_aside] == [r.kind for r in find_parts(plain).set_aside]
    kept = "".join(text[a:b] for a, b in kept_ranges(text))
    assert KJV in kept and QUOTE in kept


def test_quote_inside_list_of_sources_is_not_a_separate_part():
    """An annotation set in under an entry of an annotated bibliography, or
    an indented line on the title page, is already set aside with its part:
    never a block quote of its own, verified or possible."""
    paras = _paras()
    entries = [
        ("Arendt, Hannah. The Human Condition. U of Chicago P, 1998.", "body"),
        ("An annotation that sums up the book: it argues for action.", "quote_style"),
        ("Berlin, Isaiah. Four Essays on Liberty. Oxford UP, 1969.", "body"),
        ("Set in by hand, a note on the essays.", "quote_manual"),
        ("Rawls, John. A Theory of Justice. Harvard UP, 1971.", "body"),
        ("Riley, Jonathan. Mill's On Liberty. Routledge, 1998.", "body"),
    ]
    items = [(t, "body") for t in paras] + [("Annotated Bibliography", "body"), *entries]
    text = _read(items)
    parts = find_parts(text)
    back = [r for r in parts.set_aside if r.kind == "back_matter"]
    assert back and "Arendt" in text[back[0].start : back[0].end]
    assert len(bq.find(text).verified) == 1 and len(bq.find(text).possible) == 1
    assert parts.quotes == []
    assert not [r for r in parts.possible if r.kind == "block_quote"]

    # On the title page: a set-in line is part of the page.
    from docx import Document
    from docx.shared import Inches

    doc = Document()
    for line in ("Jordan Reyes", "Professor Hartley", "PHIL 210", "14 March 2026"):
        doc.add_paragraph(line)
    doc.add_paragraph("A motto: (Mill 1)").paragraph_format.left_indent = Inches(1)
    body = doc.add_paragraph(paras[0])
    body.paragraph_format.page_break_before = True
    for p in paras[1:]:
        doc.add_paragraph(p)
    buf = io.BytesIO()
    doc.save(buf)
    titled = extract_text_from_bytes(buf.getvalue(), "p.docx")
    parts = find_parts(titled)
    assert [r.kind for r in parts.set_aside][:1] == ["title_page"]
    assert bq.find(titled).verified and parts.quotes == []


def test_a_quote_after_an_appendix_ended_list_is_found():
    paras = _paras()
    items = [(t, "body") for t in paras] + [
        ("Works Cited", "body"),
        ("Arendt, Hannah. The Human Condition. U of Chicago P, 1998.", "body"),
        ("Berlin, Isaiah. Four Essays on Liberty. Oxford UP, 1969.", "body"),
        ("Rawls, John. A Theory of Justice. Harvard UP, 1971.", "body"),
        ("Appendix A", "body"),
        ("The letter the essay discusses reads in full:", "body"),
        (KJV + " (Romans 8:35-39).", "quote_manual"),
        (paras[0], "body"),
    ]
    text = _read(items)
    parts = find_parts(text)
    back = next(r for r in parts.set_aside if r.kind == "back_matter")
    assert text[back.end :].lstrip().startswith("Appendix A")
    want = _line_range(text, KJV + " (Romans 8:35-39).")
    assert [(r.start, r.end) for r in parts.quotes] == [want]


def test_other_parts_unchanged_by_fact_lines():
    """Every part the splitter finds in a .docx built by the document-parts
    harness (two dev authors; the quotation variants and the main formats)
    is the same, kind and text, with the reader's fact lines and tag as
    without them. Block quotes, the one new kind, are left aside."""
    from tests.test_document_parts_v2_quotes import MC

    def parts(text: str):
        found = find_parts(text)
        return tuple(
            Counter(
                (r.kind, without_facts(text[r.start : r.end]))
                for r in rs
                if r.kind != "block_quote"
            )
            for rs in (found.set_aside, found.possible)
        )

    n_facts = 0
    for author in ("edwards", "newman"):
        for variant in [*MC.QUOTE_VARIANTS, *MC.MAIN]:
            data = MC.render_docx(MC.build(author, variant, "docx"))
            text = extract_text_from_bytes(data, f"{variant}.docx")
            assert text.endswith(DOCX_TAG), variant
            n_facts += len(facts_by_paragraph(text))
            assert parts(text) == parts(without_facts(text)), (author, variant)
    assert n_facts  # some case carried a fact line


def test_the_harness_quote_variants_are_decided_as_designed():
    """The document-parts harness's .docx cases: a Word Quote style quote is
    verified, and so is a hand-indented one ending in its citation in
    brackets or carrying a footnote reference; the writer's own indented
    prayer, poem, outline and letter never are."""
    from tests.test_document_parts_v2_quotes import MC

    for author in ("edwards", "newman"):

        def found(variant: str, author: str = author) -> bq.QuoteParts:
            data = MC.render_docx(MC.build(author, variant, "docx"))
            return bq.find(extract_text_from_bytes(data, f"{variant}.docx"))

        assert len(found("block_quote").verified) == 1
        assert len(found("block_quotes_many").verified) == 3
        assert len(found("block_quote_manual").verified) == 1
        assert len(found("block_quote_note").verified) == 1
        own = found("neg_indented_own")
        assert own.verified == [] and own.possible, author
        assert found("mla") == bq.QuoteParts([], [])


# ── a teacher's choice ───────────────────────────────────────────────────────


def test_a_teacher_may_include_exactly_a_block_quote():
    text = _stored(
        [
            (LONG + " " + INTRO, None),
            (KJV, _f(quote_style=True)),
            (LONG, None),
            (QUOTE, INDENT),
            (LONG, None),
        ]
    )
    verified = _line_range(text, KJV)
    possible = _line_range(text, QUOTE)
    assert po.validate(text, None, [list(verified)]).include == (verified,)
    assert po.validate(text, None, [list(possible)]).include == (possible,)
    with pytest.raises(po.OverrideError, match="not a part"):
        po.validate(text, None, [[verified[0], verified[1] - 5]])
    with pytest.raises(po.OverrideError, match="not a part"):
        po.validate(text, None, [[verified[0] - 1, verified[1]]])


def test_a_range_on_the_last_paragraph_of_a_docx_never_reaches_the_tag():
    """``part_overrides`` snaps a teacher's range to whole lines and stops at
    the .docx tag, as it stops at the PDF tag: the tag is never inside a
    range."""
    paras = _paras()
    text = _read([(t, "body") for t in paras])
    assert text.endswith(DOCX_TAG)
    n, end = len(text), len(text) - len(DOCX_TAG)
    last = text.rfind("\n", 0, end) + 1
    choice = po.validate(text, [[last + 1, n]], None)
    assert choice.exclude == ((last, end),)
    choice = po.validate(text, [[last + 1, end]], None)
    assert choice.exclude == ((last, end),)
    with pytest.raises(po.OverrideError, match="no words"):
        po.validate(text, [[end, n]], None)
    assert po._content_end(text) == end
    assert po._snap(text, last, n) == (last, end)
    # A PDF's text and an untagged one are read as before.
    assert po._content_end("A." + matter.PDF_TAG) == 2
    assert po._content_end("A.\n") == 3
