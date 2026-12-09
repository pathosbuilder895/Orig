"""Block quotes in a .docx, decided from the facts its reader kept
(``original/features/block_quotes.py``; ``matter.find_parts`` with
MATTER_SPLITTER_ENABLED).

The .docx reader writes a fact line before each piece (a run of lines a
blank one ends) of each paragraph that is not body prose: one in a
quotation style, a list item, a heading, one indented past the body, one
whose first line hangs or is outdented, one set centred or right
(``features.docx_facts``; the hanging, centred and right ones get the
all-zero line). The decision is made here, at measurement: a paragraph in
a quotation style is a verified block quote; any other set in at least 0.4
inch past the body is only possible (measured as prose and listed for the
teacher), whatever else it carries: a right indent, tighter spacing, a
footnote reference, a citation in brackets, a colon ending the paragraph
before (final review, Ruling 25: the writer's own text carries each of
those). A list item or a heading is never a quote, and a quote inside a
part already set aside is not a part of its own. ``find_matter`` and
``kept_ranges`` do not cut quotes: the measurement rewrites each one that
counts as an indented paste (``counted_ranges``, ``body_ops``; measured
end to end in ``tests/test_docx_block_quotes.py``).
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
    assert bq.MIN_EXTRA_TENTHS == 4
    assert bq.GUARD is True
    # The own-writing body check went with indent-based verification.
    assert not hasattr(bq, "BODY_WORDS") and not hasattr(bq, "_CITATION_END")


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


def test_a_colon_introduced_quote_with_a_citation_or_a_note_is_only_possible():
    """Set in by hand, a quotation's citation or footnote reference is no
    proof either (the writer's own lines carry both): only possible, and
    listed."""
    cited = QUOTE + " (Romans 8:37-39)."
    real = _read([(LONG, "body"), (INTRO, "body"), (cited, "quote_manual"), (LONG, "body")])
    assert bq.find(real) == bq.QuoteParts([], [_line_range(real, cited)])
    noted = _noted([LONG, INTRO], QUOTE, [LONG])
    assert bq.find(noted) == bq.QuoteParts([], [_line_range(noted, QUOTE)])
    assert find_parts(noted).quotes == []
    listed = [(r.start, r.end) for r in find_parts(noted).possible if r.kind == "block_quote"]
    assert listed == [_line_range(noted, QUOTE)]


@pytest.mark.parametrize(
    "ending",
    [
        " (Romans 8:37-39).",
        " (Rom. 8:37)",
        " (Mill, On Liberty)!",
        ' (Augustine 12)."',
        " (p. 4)”",
        " (my notes).",  # the writer's own bracket
        " (Romans 8:37) and more after it.",
        " (" + "x" * 81 + ").",
        " (Romans (8:37)).",
    ],
)
def test_indent_with_any_ending_is_only_possible(ending):
    """A closing citation in brackets is no sign: the writer's own lines end
    in a verse reference or any bracketed words too."""
    text = _stored([(LONG, None), (QUOTE + ending, INDENT), (LONG, None)])
    assert bq.find(text) == bq.QuoteParts([], [_line_range(text, QUOTE + ending)])


def test_indent_with_footnote_reference_is_only_possible():
    text = _stored([(LONG, None), (QUOTE, _f(extra_left_tenths=5, footnote_ref=True))])
    assert bq.find(text) == bq.QuoteParts([], [_line_range(text, QUOTE)])
    real = _noted([LONG], QUOTE, [LONG])
    assert bq.find(real) == bq.QuoteParts([], [_line_range(real, QUOTE)])


@pytest.mark.parametrize("sign", ["right_indent", "tight_spacing"])
def test_indent_with_a_right_indent_or_tighter_spacing_is_only_possible(sign):
    text = _stored([(LONG, None), (QUOTE, _f(extra_left_tenths=4, **{sign: True})), (LONG, None)])
    assert bq.find(text) == bq.QuoteParts([], [_line_range(text, QUOTE)])
    # Every sign at once: still only possible.
    every = _f(extra_left_tenths=15, right_indent=True, tight_spacing=True, footnote_ref=True)
    cited = QUOTE + " (Rom. 8:37)."
    text = _stored([(LONG + " " + INTRO, None), (cited, every), (LONG, None)])
    assert bq.find(text) == bq.QuoteParts([], [_line_range(text, cited)])


def test_the_last_paragraph_ends_before_the_tag_and_lines_stay_whole():
    hymn = "Amazing grace, how sweet the sound\nThat saved a wretch like me (Newton)."
    for facts, kind in ((_f(quote_style=True), "verified"), (INDENT, "possible")):
        text = _stored([(LONG, None), (hymn, facts)])
        ((a, b),) = getattr(bq.find(text), kind)
        assert text[a:b] == hymn and b == len(text) - len(DOCX_TAG)
        mid = _stored([(LONG, None), (hymn, facts), (LONG, None)])
        ((a, b),) = getattr(bq.find(mid), kind)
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
        [_line_range(docx, KJV)], [_line_range(docx, cited), _line_range(docx, QUOTE, nth=1)]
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
    for tenths, listed in ((3, False), (4, True)):
        f = _f(extra_left_tenths=tenths, right_indent=True)
        text = _stored([(LONG + " " + INTRO, None), (QUOTE + " (Rom. 8:37).", f), (LONG, None)])
        want = [_line_range(text, QUOTE + " (Rom. 8:37).")] if listed else []
        assert bq.find(text) == bq.QuoteParts([], want)
        alone = _stored([(LONG, None), (QUOTE, _f(extra_left_tenths=tenths)), (LONG, None)])
        want = [_line_range(alone, QUOTE)] if listed else []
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
    so the writer's own outline set in an inch, then a bibliography hanging
    at half an inch, has nothing verified: each outline line is possible and
    no entry is either."""
    text = _hanging_paper([], OUTLINE, 1.0)
    found = bq.find(text)
    assert found.verified == []
    assert found.possible == [_line_range(text, t) for t in OUTLINE]
    assert find_parts(text).quotes == []


def test_a_cited_quote_beside_a_hanging_bibliography_is_only_possible(monkeypatch):
    """With a real body paragraph, a hand-indented quote ending in its
    citation is only possible (listed); no bibliography entry is a quote or
    possible; and the splitter finds the list of sources exactly as without
    fact lines."""
    monkeypatch.setenv("MATTER_SPLITTER_ENABLED", "1")
    paras = _paras()
    cited = QUOTE + " (Romans 8:37-39)."
    text = _hanging_paper(paras, [], 0.5, cited)
    found = bq.find(text)
    assert found == bq.QuoteParts([], [_line_range(text, cited)])
    parts = find_parts(text)
    assert parts.quotes == []
    listed = [(r.start, r.end) for r in parts.possible if r.kind == "block_quote"]
    assert listed == [_line_range(text, cited)]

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
    indented paragraph carries a fact line. Indent signs prove nothing here
    or anywhere: none is verified, with a body or without."""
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
    # A long paragraph at the body's indent changes nothing: still possible.
    measured = _stored([(LONG, None), (cited, INDENT)])
    assert bq.find(measured) == bq.QuoteParts([], [_line_range(measured, cited)])
    # A long paragraph that is itself indented past the body: both possible.
    indented = _stored([(LONG, INDENT), (cited, INDENT)])
    assert bq.find(indented) == bq.QuoteParts(
        [], [_line_range(indented, LONG), _line_range(indented, cited)]
    )


def test_a_long_list_item_or_heading_is_never_the_body():
    """Every list item and heading carries a fact line, and the reader leaves
    them out of the body's usual indent and spacing. In a paper whose only
    long paragraphs are list items or a heading, the writer's own lines set
    in by hand, citations and all, stay possible, and the list item is never
    a quote."""
    text = _read([(LONG_POINTS[0], "list"), *[(t, "own_indented") for t in OUTLINE]])
    found = bq.find(text)
    assert found.verified == []
    assert found.possible == [_line_range(text, t) for t in OUTLINE]
    facts = {text[a:b]: f for _, a, b, f in facts_by_paragraph(text)}
    assert facts[LONG_POINTS[0]].list_item  # recorded, so never the body
    # A short quote set in by hand with its citation: only possible here, as
    # beside a body (test_a_cited_quote_set_in_by_hand_is_only_possible).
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


def test_a_cited_quote_set_in_by_hand_is_only_possible():
    """Beside a body paragraph, with or without a list: a quote set in by
    hand with its citation is possible, never verified."""
    cited = QUOTE + " (Romans 8:37-39)."
    for items in (
        [(LONG, "body"), (cited, "quote_manual")],
        [(LONG, "body"), *[(t, "list") for t in LONG_POINTS], (cited, "quote_manual")],
    ):
        text = _read(items)
        assert bq.find(text) == bq.QuoteParts([], [_line_range(text, cited)])
        assert find_parts(text).quotes == []


# ── soft line breaks, centred paragraphs, parts set aside ────────────────────


def _built(build) -> str:
    """The stored text of a .docx that ``build(doc)`` fills."""
    from docx import Document

    doc = Document()
    build(doc)
    buf = io.BytesIO()
    doc.save(buf)
    return extract_text_from_bytes(buf.getvalue(), "p.docx")


def _outline(doc, inches: float = 0.5) -> None:
    from docx.shared import Inches

    for t in OUTLINE:
        doc.add_paragraph(t).paragraph_format.left_indent = Inches(inches)


def _broken(p, pieces: list[str], lead: bool = False) -> None:
    """Fill paragraph ``p`` with ``pieces`` two soft line breaks apart (a
    blank line inside one paragraph), after one soft break if ``lead``."""
    r = p.add_run()
    if lead:
        r.add_break()
    for k, piece in enumerate(pieces):
        if k:
            r.add_break()
            r.add_break()
        r.add_text(piece)


#: A short first piece and a long second one (25 words or more).
STANZA = "Who shall separate us from the love of Christ? shall tribulation, or distress?"


def test_a_soft_broken_paragraph_is_never_the_body():
    """Two soft line breaks leave a blank line inside one paragraph. The
    reader writes the paragraph's fact line before each piece, so a long
    piece of a quotation or of a list item is never taken as the body, and a
    fact line before a leading soft break describes the piece after it. The
    writer's own lines set in by hand stay possible, citations and all."""

    def quote(doc):
        _broken(doc.add_paragraph(style="Quote"), [STANZA, QUOTE])
        _outline(doc)

    def item(doc):
        _broken(doc.add_paragraph(style="List Number"), ["First point.", QUOTE])
        _outline(doc)

    def lead(doc):
        _broken(doc.add_paragraph(style="Quote"), [QUOTE], lead=True)
        _outline(doc)

    for build, quoted in ((quote, [STANZA, QUOTE]), (item, []), (lead, [QUOTE])):
        text = _built(build)
        found = bq.find(text)
        assert found.verified == [_line_range(text, t) for t in quoted], build.__name__
        assert found.possible == [_line_range(text, t) for t in OUTLINE], build.__name__
        assert [(r.start, r.end) for r in find_parts(text).quotes] == found.verified


def test_a_soft_broken_quote_is_decided_in_every_piece():
    """A quotation typed as one paragraph with a blank line made of soft
    breaks: in a quotation style, every piece is verified; set in by hand
    (on both sides, or on the left with its citation ending the last piece),
    every piece is only possible."""
    from docx.shared import Inches

    paras = _paras()
    cited = QUOTE + " (Romans 8:35-39)."

    def paper(fill):
        def build(doc):
            for t in paras[:2]:
                doc.add_paragraph(t)
            fill(doc)
            for t in paras[2:]:
                doc.add_paragraph(t)

        return _built(build)

    def styled(doc):
        _broken(doc.add_paragraph(style="Quote"), [STANZA, cited])

    def both_sides(doc):
        p = doc.add_paragraph()
        p.paragraph_format.left_indent = p.paragraph_format.right_indent = Inches(0.5)
        _broken(p, [STANZA, QUOTE])

    def left_only(doc):
        p = doc.add_paragraph()
        p.paragraph_format.left_indent = Inches(0.5)
        _broken(p, [STANZA, cited])

    text = paper(styled)
    assert bq.find(text) == bq.QuoteParts([_line_range(text, STANZA), _line_range(text, cited)], [])
    text = paper(both_sides)
    assert bq.find(text) == bq.QuoteParts([], [_line_range(text, STANZA), _line_range(text, QUOTE)])
    text = paper(left_only)
    assert bq.find(text) == bq.QuoteParts([], [_line_range(text, STANZA), _line_range(text, cited)])


def test_a_centred_paragraph_is_never_the_body():
    """A long epigraph set centred (or right) carries the all-zero fact line
    and never sets the usual indent, so it is not the body: the writer's own
    outline set in by hand stays possible."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH as AL

    for align in (AL.CENTER, AL.RIGHT):

        def build(doc, align=align):
            doc.add_paragraph(QUOTE + " (Romans 8:38-39)").alignment = align
            _outline(doc)

        text = _built(build)
        found = bq.find(text)
        assert found == bq.QuoteParts([], [_line_range(text, t) for t in OUTLINE]), align
        assert find_parts(text).quotes == []


#: A title page typed as one paragraph, its lines soft breaks apart (34 words).
TITLE_LINES = [
    "The Love of God in Romans Eight: An Outline for Study",
    "A Paper Submitted to Dr. John Hale",
    "In Partial Fulfillment of the Requirements for NT 501, Romans",
    "by Mary Smith",
    "November 30, 2026",
]


def _title_page_paper(centred: bool) -> str:
    from docx.enum.text import WD_ALIGN_PARAGRAPH as AL
    from docx.enum.text import WD_BREAK

    def build(doc):
        p = doc.add_paragraph()
        if centred:
            p.alignment = AL.CENTER
        r = p.add_run(TITLE_LINES[0])
        for line in TITLE_LINES[1:]:
            r.add_break()
            r.add_text(line)
        r.add_break(WD_BREAK.PAGE)
        _outline(doc)

    return _built(build)


def test_a_title_page_changes_nothing_for_the_writers_outline():
    """A title page typed as one paragraph of 34 words, then a page break and
    the writer's own outline (two lines end in brackets). Centred, the title
    page carries the all-zero fact line; flush left it carries none and
    ``find_parts`` sets it aside. Either way every outline line is possible
    and listed, none verified."""
    for centred in (True, False):
        text = _title_page_paper(centred)
        parts = find_parts(text)
        assert [r.kind for r in parts.set_aside] == ["title_page"], centred
        found = bq.find(text)
        assert found == bq.QuoteParts([], [_line_range(text, t) for t in OUTLINE]), centred
        assert parts.quotes == []
        assert [r for r in parts.possible if r.kind == "block_quote"] == [
            matter.MatterRange(a, b, "block_quote") for a, b in found.possible
        ]


def test_a_cited_indent_is_possible_whatever_the_body():
    """``find`` no longer looks for a body paragraph: an indent with a
    citation is possible beside a long body paragraph, beside a later part
    and beside a two-line body paragraph alike."""
    cited = QUOTE + " (Rom. 8:37)."
    two = LONG.replace("it, so", "it,\nso")
    for items in (
        [(LONG, None), (cited, INDENT)],
        [(LONG, None), (cited, INDENT), ("Works Cited", None)],
        [(two, None), (cited, INDENT)],
    ):
        text = _stored(items)
        assert bq.find(text) == bq.QuoteParts([], [_line_range(text, cited)])


def test_a_centred_title_changes_nothing_for_real_quotes():
    """A centred title line (the all-zero fact line) in an otherwise normal
    paper: the Quote-style quotation is verified, and the cited one set in by
    hand possible, exactly as when the title is set flush left."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH as AL
    from docx.shared import Inches

    paras = _paras()
    cited = QUOTE + " (Romans 8:37-39)."

    def paper(centred: bool) -> str:
        def build(doc):
            title = doc.add_paragraph("On Liberty and the Love of God")
            if centred:
                title.alignment = AL.CENTER
            for t in paras[:2]:
                doc.add_paragraph(t)
            doc.add_paragraph(KJV, style="Quote")
            for t in paras[2:4]:
                doc.add_paragraph(t)
            doc.add_paragraph(cited).paragraph_format.left_indent = Inches(0.5)
            for t in paras[4:]:
                doc.add_paragraph(t)

        return _built(build)

    centred, flush = paper(True), paper(False)
    assert len(facts_by_paragraph(centred)) == len(facts_by_paragraph(flush)) + 1

    def words(text: str):
        found = bq.find(text)
        parts = find_parts(text)
        return (
            [text[a:b] for a, b in found.verified],
            [text[a:b] for a, b in found.possible],
            [text[r.start : r.end] for r in parts.quotes],
        )

    assert words(centred) == words(flush)
    assert words(flush) == ([KJV + "\n"], [cited + "\n"], [KJV + "\n"])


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
    assert bq.find(titled) == bq.QuoteParts([], [_line_range(titled, "A motto: (Mill 1)")])
    assert parts.quotes == [] and not [r for r in parts.possible if r.kind == "block_quote"]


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
    assert parts.quotes == []  # set in by hand: listed as possible
    assert [(r.start, r.end) for r in parts.possible if r.kind == "block_quote"] == [want]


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
    verified; a hand-indented one, ending in its citation in brackets or
    carrying a footnote reference, is only possible, as is the writer's own
    indented prayer, poem, outline and letter."""
    from tests.test_document_parts_v2_quotes import MC

    for author in ("edwards", "newman"):

        def found(variant: str, author: str = author) -> bq.QuoteParts:
            data = MC.render_docx(MC.build(author, variant, "docx"))
            return bq.find(extract_text_from_bytes(data, f"{variant}.docx"))

        assert len(found("block_quote").verified) == 1
        assert len(found("block_quotes_many").verified) == 3
        for manual in ("block_quote_manual", "block_quote_note", "scripture_block"):
            quotes = found(manual)
            assert quotes.verified == [] and len(quotes.possible) == 1, manual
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


# ── measuring: the indented shape, what counts, the ops ──────────────────────


def test_indented_wraps_like_a_paste_and_splits_a_short_one():
    """``indented`` wraps at 70 characters and indents four spaces; a quote
    that fits on one line is split at the space nearest its middle, so the
    citation cleaner (which removes only blocks of two lines or more) still
    reads it as a block; one with no space stays as it is."""
    from original.features import preprocess as pp

    assert bq.indented("Jesus wept.") == "    Jesus\n    wept."
    assert bq.indented("one two three four") == "    one two\n    three four"
    assert bq.indented("Selah") == "Selah"
    assert bq.indented("") == "" and bq.indented("   ") == "   "  # nothing to wrap
    for q in (QUOTE, KJV, "Jesus wept."):
        block = bq.indented(q)
        assert block.split() == q.split()
        assert all(line.startswith("    ") and len(line) <= 74 for line in block.split("\n"))
        assert pp._INDENT_BLOCK.fullmatch(block)


def _two_quotes() -> str:
    return _stored(
        [
            (LONG + " " + INTRO, None),
            (KJV, _f(quote_style=True)),
            (LONG, None),
            (QUOTE, INDENT),
            *[(LONG, None)] * 4,
        ]
    )


def test_counted_ranges_follow_the_switch_and_the_tag(monkeypatch):
    text = _two_quotes()
    monkeypatch.delenv("MATTER_SPLITTER_ENABLED", raising=False)
    assert bq.counted_ranges(text) == []
    assert bq.body_ops(text, [(0, len(text))]) == []
    assert bq.counted_by_rules(text) == [_line_range(text, KJV)]  # the rules alone
    monkeypatch.setenv("MATTER_SPLITTER_ENABLED", "1")
    assert bq.counted_ranges(text) == [_line_range(text, KJV)]
    untagged = text[: -len(DOCX_TAG)]
    assert bq.counted_ranges(untagged) == [] and bq.counted_by_rules(untagged) == []


def test_body_ops_replace_fact_line_and_paragraph_in_body_offsets(monkeypatch):
    """Each op is in body offsets (the segments joined), covers the quote's
    fact line and its text but not its last newline, and holds the indented
    shape; a quote not wholly inside one segment gets no op."""
    from original.features.pdf_reflow import apply_ops

    monkeypatch.setenv("MATTER_SPLITTER_ENABLED", "1")
    text = _two_quotes()
    a, b = _line_range(text, KJV)
    ((start, end, repl),) = bq.body_ops(text, [(0, len(text))])
    assert (start, end) == (a - 15, b - 1) and repl == bq.indented(KJV)
    # Two segments with a gap before the quote: the op moves by the gap.
    gap = (5, 10)
    segs = [(0, gap[0]), (gap[1], len(text))]
    ((start2, end2, _),) = bq.body_ops(text, segs)
    assert (start2, end2) == (start - 5, end - 5)
    body = "".join(text[x:y] for x, y in segs)
    assert bq.indented(KJV) in apply_ops(body, bq.body_ops(text, segs))
    # The quote cut through by a segment boundary: no op.
    assert bq.body_ops(text, [(0, a + 10), (a + 20, len(text))]) == []


def test_only_an_exact_exclude_of_a_possible_quote_counts(monkeypatch):
    """A teacher's exclude equal to a possible quote counts it, and
    ``part_overrides.apply`` leaves it in the body for the rewrite; a wider
    exclude around a quote (or around a verified one) is plain removal."""
    monkeypatch.setenv("MATTER_SPLITTER_ENABLED", "1")
    monkeypatch.setenv("PAPER_PROFILE_ENABLED", "1")
    text = _two_quotes()
    verified, possible = _line_range(text, KJV), _line_range(text, QUOTE)
    exact = po.chosen(text, po.validate(text, [list(possible)], None))
    assert bq.counted_ranges(exact) == [verified, possible]
    kept = matter.kept_ranges(text)
    assert po.apply(exact, kept) == kept  # nothing removed: the rewrite takes it
    wide = po.chosen(text, po.validate(text, [[possible[0], possible[1] + 1]], None))
    assert bq.counted_ranges(wide) == [verified]
    assert not any(a <= possible[0] < b for a, b in po.apply(wide, kept))
    around = po.validate(text, [[verified[0] - 15, verified[1]]], None)
    around_text = po.chosen(text, around)
    assert bq.counted_ranges(around_text) == []
    assert not any(a <= verified[0] < b for a, b in po.apply(around_text, kept))


def test_a_one_word_quote_stays_prose_and_does_not_count(monkeypatch):
    """A quote with no space cannot take the indented shape (the cleaner
    removes only blocks of two lines), so it is not counted: it stays prose,
    and nothing claims it was kept out."""
    from original.features import preprocess as pp

    monkeypatch.setenv("MATTER_SPLITTER_ENABLED", "1")
    text = _stored([(LONG, None), ("Maranatha!", _f(quote_style=True)), *[(LONG, None)] * 2])
    assert bq.find(text).verified == [_line_range(text, "Maranatha!")]
    assert bq.counted_ranges(text) == [] and bq.counted_by_rules(text) == []
    assert bq.body_ops(text, [(0, len(text))]) == []
    assert "Maranatha!" in pp.preprocess(text)[0]


def test_only_an_include_equal_to_a_verified_quote_measures_it_as_prose(monkeypatch):
    """A verified quote stops counting only on an include equal to it; an
    include that merely holds it (here with its fact line) changes nothing."""
    monkeypatch.setenv("MATTER_SPLITTER_ENABLED", "1")
    monkeypatch.setenv("PAPER_PROFILE_ENABLED", "1")
    text = _two_quotes()
    verified = _line_range(text, KJV)
    wider = po.chosen(text, po.PartOverride((), ((verified[0] - 15, verified[1]),)))
    assert bq.counted_ranges(wider) == [verified]
    exact = po.chosen(text, po.PartOverride((), (verified,)))
    assert bq.counted_ranges(exact) == []
