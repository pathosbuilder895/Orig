from original.features.docx_facts import (
    DOCX_TAG,
    FACT_LINE,
    FACT_PREFIX,
    N_BITS,
    ONE,
    ZERO,
    ParagraphFacts,
    decode,
    encode,
    facts_by_paragraph,
    is_docx_read,
    without_facts,
)
from original.features.matter import (
    LONE_PAGE_MARK,
    PDF_TAG,
    _is_mark_line,
    is_pdf_text,
    without_page_breaks,
)
from original.upload_utils import strip_upload, text_digest

F = ParagraphFacts(True, 7, False, True, False, True, False)
Z = ParagraphFacts(False, 0, False, False, False, False, False)


def test_encode_decode_round_trip():
    for tenths in range(16):
        f = ParagraphFacts(False, tenths, False, False, False, False, False)
        assert decode(encode(f)) == f
    for name in ("quote_style", "right_indent", "tight_spacing", "footnote_ref",
                 "list_item", "heading_style"):
        f = ParagraphFacts(**{**Z.__dict__, name: True})
        line = encode(f)
        assert decode(line) == f
        assert line.count(ONE) == 1
    assert len(encode(F)) == len(FACT_PREFIX) + N_BITS
    assert encode(Z) == ZERO * 14


def test_encode_refuses_an_indent_it_cannot_hold():
    """Four bits hold 0 to 15 tenths; anything else is refused, never
    wrapped round to a smaller indent."""
    import pytest

    for tenths in (-1, 16, 99):
        with pytest.raises(ValueError, match="0 to 15"):
            encode(ParagraphFacts(False, tenths, False, False, False, False, False))


def test_bit_layout():
    line = encode(ParagraphFacts(True, 0b1000, True, False, False, False, True))
    assert line == FACT_PREFIX + ONE + ONE + ZERO * 3 + ONE + ZERO * 3 + ONE


def test_decode_rejects_anything_else():
    good = encode(F)
    assert decode(good + ZERO) is None
    assert decode(good[:-1]) is None
    assert decode(good[:-1] + "x") is None
    assert decode("a" + good[1:]) is None
    assert decode(good + "\n") is None
    assert decode("") is None


def test_fact_line_is_whitespace_not_a_word_not_a_line_break():
    line = encode(F)
    assert line.isspace() and len(line) == 14 and len(line.splitlines()) == 1
    assert line.split() == []


def test_dropping_facts_and_tag_restores_the_old_text():
    old = "Intro paragraph.\n\nQuote paragraph.\n\x1f\nNext page."
    new = "Intro paragraph.\n\n" + encode(F) + "\nQuote paragraph.\n\x1f\nNext page." + DOCX_TAG
    assert without_page_breaks(new) == without_page_breaks(old)
    assert without_page_breaks(new) == "Intro paragraph.\n\nQuote paragraph.\n\nNext page."


def test_fact_line_at_the_start_and_after_a_page_break():
    assert without_page_breaks(encode(F) + "\nQuote." + DOCX_TAG) == "Quote."
    assert without_page_breaks("A.\n\x1f\n" + encode(F) + "\nB.") == "A.\n\nB."
    assert without_page_breaks("A.\n\n" + encode(Z) + "\nB.") == "A.\n\nB."


def test_page_marks_and_pdf_tag_are_still_read_as_before():
    assert is_pdf_text("A.\n\x1f\x1f\nB.")
    assert is_pdf_text("A." + PDF_TAG)
    assert not is_pdf_text("A." + DOCX_TAG)
    assert _is_mark_line("\x1f") and _is_mark_line("\x1f\x1f")
    assert not _is_mark_line(encode(Z))
    assert without_page_breaks("A." + PDF_TAG) == "A."
    assert without_page_breaks("A.\n\x1f\nB.") == "A.\n\nB."
    assert LONE_PAGE_MARK.sub("", "A." + DOCX_TAG) == "A."


def test_digest_ignores_facts_and_tag():
    old = "Intro paragraph.\n\nQuote paragraph.\n\nNext page."
    new = "Intro paragraph.\n\n" + encode(F) + "\nQuote paragraph.\n\nNext page." + DOCX_TAG
    assert text_digest(new) == text_digest(old)


def test_strip_upload_keeps_the_docx_tag():
    assert strip_upload("  A.  " + DOCX_TAG) == "A." + DOCX_TAG
    assert strip_upload("  A.  \n") == "A."
    assert strip_upload("  A.  " + PDF_TAG) == "A." + PDF_TAG
    assert is_docx_read(strip_upload("A." + DOCX_TAG))
    assert not is_docx_read("A.")
    assert strip_upload(DOCX_TAG) == ""


def test_fact_line_regex_needs_its_newline():
    assert FACT_LINE.match(encode(F) + "\n")
    assert not FACT_LINE.match(encode(F))


def test_facts_by_paragraph_spans_and_orphans():
    fa, fb = encode(F), encode(Z)
    text = "Intro.\n\n" + fa + "\nQuote one\nquote two\n\nPlain.\n" + fb + "\nLast." + DOCX_TAG
    got = facts_by_paragraph(text)
    assert len(got) == 2
    s, ps, pe, facts = got[0]
    assert text[s:s + 14] == fa and facts == F
    assert text[ps:pe] == "Quote one\nquote two"
    s, ps, pe, facts = got[1]
    assert text[ps:pe] == "Last." and facts == Z
    # Ends at a page mark, another fact line, or the PDF tag.
    t = fa + "\nA\n\x1f\n" + fb + "\nB\n" + fa + "\nC" + PDF_TAG
    spans = [t[ps:pe] for _, ps, pe, _ in facts_by_paragraph(t)]
    assert spans == ["A", "B", "C"]
    # Orphans yield nothing.
    assert facts_by_paragraph(fa + "\n\nText") == []
    assert facts_by_paragraph(fa + "\n" + fb + "\nX") == [(15, 30, 31, Z)]
    assert facts_by_paragraph(fa + "\n" + DOCX_TAG) == []
    assert facts_by_paragraph("No facts.") == []


# ── Edge cases a stored .docx makes reachable ───────────────────────────────


def test_a_fact_line_before_a_tag_or_at_the_end_is_dropped():
    for fact in (encode(F), encode(Z)):
        # The tag needs the newline the fact line would otherwise take.
        assert without_page_breaks("A.\n\n" + fact + DOCX_TAG) == "A.\n\n"
        assert without_page_breaks("A.\n\n" + fact + PDF_TAG) == "A.\n\n"
        assert without_page_breaks("A.\n\n" + fact) == "A.\n\n"  # no tag
        assert without_page_breaks("A.\n\n" + fact + "\n") == "A.\n\n"
        assert without_page_breaks(fact) == ""
        assert without_page_breaks("A.\n\x1f\n" + fact + DOCX_TAG) == "A.\n\n"
    assert without_page_breaks("A.\n\n" + DOCX_TAG) == "A.\n\n"


def test_strip_upload_keeps_a_leading_fact_line():
    fact = encode(F)
    text = fact + "\n  Quote.  \n\nBody.  \n" + DOCX_TAG
    out = strip_upload(text)
    assert out == fact + "\nQuote.  \n\nBody." + DOCX_TAG
    assert without_page_breaks(out) == strip_upload("  Quote.  \n\nBody.  \n")
    assert [out[a:b] for _, a, b, _ in facts_by_paragraph(out)] == ["Quote.  "]
    assert strip_upload(" \n" + fact + "\nQuote." + DOCX_TAG) == fact + "\nQuote." + DOCX_TAG
    # A fact line no paragraph follows is not kept: it would describe the next one.
    assert strip_upload(fact + "\n\nBody." + DOCX_TAG) == "Body." + DOCX_TAG
    assert strip_upload(fact + "\n   \n") == ""


def test_one_definition_of_the_fact_line():
    import itertools
    import re
    from pathlib import Path

    from original.features import docx_facts, matter

    assert docx_facts.FACT_LINE is matter.FACT_LINE
    assert docx_facts.DOCX_TAG == matter.DOCX_TAG
    assert ONE == "\u2007" and ZERO == matter.PAGE_MARK
    assert not hasattr(docx_facts, "_is_mark_line")
    for bits in itertools.product((False, True), repeat=6):
        for tenths in range(16):
            line = encode(ParagraphFacts(bits[0], tenths, *bits[1:]))
            assert re.fullmatch(matter.FACT_LINE_PATTERN, line)
            assert without_page_breaks("A.\n\n" + line + "\nB.") == "A.\n\nB."
    root = Path(matter.__file__).parent
    for name in ("matter.py", "docx_facts.py"):
        assert "\u2007" not in (root / name).read_text(encoding="utf-8"), name


# ── The splitter reads a .docx as the same text without its facts ───────────


def _with_facts(text: str, fact: str, tag: bool = True) -> str:
    """``text`` with ``fact`` on its own line before every paragraph, as the
    .docx reader writes it, and the .docx tag."""
    import re

    out = re.sub(r"(\A|\n\n|\n\x1f\n)(?=\S)", lambda m: m.group(1) + fact + "\n", text)
    return out + DOCX_TAG if tag else out


def _splitter_texts() -> list[str]:
    from pathlib import Path

    from original.features.matter import PAGE_BREAK
    from original.upload_utils import extract_text_from_bytes
    from tests.test_matter_parts_regression import ENTRIES_MLA, TITLE, _paper

    paras = [p for p in _paper("mill").split("\n\n") if p.strip()][:6]
    body = "\n\n".join(paras)
    entries = [
        "Adams, John. A Treatise on the Constitution of the Mind and the",
        "Several Powers of Government. Boston: Press, 1990.",
        "Baker, Ann. Liberty and Its Limits. London: House, 2001.",
        "Clark, Ben. The Majority. Oxford: Clarendon, 1999.",
        "Dunn, Cal. On Custom. New York: Norton, 2005.",
        "Evans, Dee. Habit and Reason. Chicago: Press, 2010.",
        "Fox, Eli. Harm. Boston: Beacon, 2012.",
    ]
    texts = [
        # The witness: an unheaded list whose first entry runs across a page
        # break. Read as blank lines, fact lines cut "Adams" from its entry.
        body + "\n\n" + entries[0] + PAGE_BREAK + "\n\n".join(entries[1:]),
        body + "\n\nReferences\n\n" + entries[0] + PAGE_BREAK + "\n\n".join(entries[1:]),
        TITLE.replace("\n", PAGE_BREAK, 1) + body + "\n\nWorks Cited\n" + ENTRIES_MLA,
        "Title Page Line" + PAGE_BREAK + "A Short Heading\n\n" + body,
    ]
    root = Path(__file__).resolve().parents[1]
    samples = root / "validation" / "diagnostics" / "document_parts_v2" / "samples"
    for path in sorted(samples.glob("*.docx")):
        # As read before fact lines: page markers kept, facts and tag dropped.
        texts.append(without_facts(extract_text_from_bytes(path.read_bytes(), path.name)))
    return texts


def _parts(text: str):
    from collections import Counter

    from original.features import matter

    found = matter.find_parts(text)
    return tuple(
        Counter((r.kind, without_facts(text[r.start : r.end])) for r in rs)
        for rs in (found.set_aside, found.possible)
    )


def test_without_facts_drops_only_fact_lines_and_the_docx_tag():
    fact = encode(F)
    paged = "A.\n\x1f\n" + fact + "\nB.\n\x1f\x1f\nC." + PDF_TAG
    assert without_facts(paged) == "A.\n\x1f\nB.\n\x1f\x1f\nC." + PDF_TAG
    assert without_facts(fact + "\nQ.\n\n" + fact + DOCX_TAG) == "Q.\n\n"
    assert without_facts("A.\n\n" + fact + PDF_TAG) == "A.\n\n" + PDF_TAG
    for plain in ("no marks", "A.\n\x1f\nB.", "A." + PDF_TAG, "a\x1f\x1f\x1fb"):
        assert without_facts(plain) == plain
    assert without_facts("A." + DOCX_TAG) == "A."


def test_the_splitter_reads_fact_lines_as_nothing(monkeypatch):
    from original.features import matter
    from original.features import preprocess as pp

    monkeypatch.setenv("MATTER_SPLITTER_ENABLED", "1")
    for plain in _splitter_texts():
        want = _parts(plain)
        d0 = matter._doc(plain)
        for fact in (encode(Z), encode(F)):
            for tag in (True, False):
                faced = _with_facts(plain, fact, tag)
                assert faced.count(fact) > 2
                d = matter._doc(faced)
                assert (d.lines, d.brk, d.wpos, d.has_breaks) == (
                    d0.lines,
                    d0.brk,
                    d0.wpos,
                    d0.has_breaks,
                )
                assert _parts(faced) == want, plain[:60]
                assert pp._body(faced) == pp._body(plain)


# ── The .docx reader writes them ─────────────────────────────────────────────

LONG = (
    "This is a body paragraph of the paper with well over twenty five words in it, "
    "so that the reader counts it when it works out the indent and the line spacing "
    "that the body of the paper usually has."
)
SHORT = "A short line of the writer's own."


def _read(build) -> str:
    """Extract the text of a .docx that ``build(doc)`` fills."""
    import io

    from docx import Document

    from original.upload_utils import extract_text_from_bytes

    doc = Document()
    build(doc)
    buf = io.BytesIO()
    doc.save(buf)
    return extract_text_from_bytes(buf.getvalue(), "p.docx")


def _facts(text: str) -> dict[str, ParagraphFacts]:
    return {text[a:b]: f for _, a, b, f in facts_by_paragraph(text)}


def _old(text: str) -> str:
    """What the reader returned before fact lines: page markers kept."""
    return without_facts(text)


def test_quote_style_paragraph_gets_facts():
    from original.upload_utils import extract_text_from_bytes
    from tests.test_docx_block_quotes import KJV, _docx_with

    text = extract_text_from_bytes(
        _docx_with([(LONG, "body"), (KJV, "quote_style"), (LONG, "body")]), "p.docx"
    )
    assert _facts(text) == {KJV: ParagraphFacts(True, 0, False, False, False, False, False)}
    assert _old(text) == "\n\n".join([LONG, KJV, LONG])

    def intense(doc):
        doc.add_paragraph(LONG)
        doc.add_paragraph(KJV, style="Intense Quote")  # 0.65 inch both sides

    got = _facts(_read(intense))[KJV]
    assert got.quote_style and got.extra_left_tenths == 6 and got.right_indent


def test_manual_indent_records_tenths():
    from original.upload_utils import extract_text_from_bytes
    from tests.test_docx_block_quotes import KJV, _docx_with

    text = extract_text_from_bytes(
        _docx_with([(LONG, "body"), (KJV, "quote_manual"), (LONG, "body")]), "p.docx"
    )
    assert _facts(text) == {KJV: ParagraphFacts(False, 5, False, False, False, False, False)}
    assert text.index(encode(_facts(text)[KJV])) == len(LONG) + 2  # right before its text

    def sizes(doc):
        from docx.shared import Inches

        doc.add_paragraph(LONG)
        for inches in (0.05, 0.1, 0.39, 0.4, 1.0, 1.5, 3.0):
            doc.add_paragraph(f"Indented {inches}.").paragraph_format.left_indent = Inches(inches)

    got = {k: f.extra_left_tenths for k, f in _facts(_read(sizes)).items()}
    assert got == {
        "Indented 0.1.": 1,
        "Indented 0.39.": 3,
        "Indented 0.4.": 4,
        "Indented 1.0.": 10,
        "Indented 1.5.": 15,
        "Indented 3.0.": 15,  # capped
    }


#: The fact line of a hanging or outdented paragraph: every bit off, meaning
#: "not body prose, and no sign of a quote".
HANGS = ParagraphFacts(False, 0, False, False, False, False, False)


def test_hanging_indent_gets_an_all_zero_fact_line():
    """A hanging entry (a list of sources) is not body prose: it carries a
    fact line with every bit off. Its text is what it was."""
    from original.upload_utils import extract_text_from_bytes
    from tests.test_docx_block_quotes import _docx_with

    entry = "Smith, John. A Book About Things. Boston: Press, 1990."
    text = extract_text_from_bytes(
        _docx_with([(LONG, "body"), ("Works Cited", "body"), (entry, "hanging")]), "p.docx"
    )
    assert _facts(text) == {entry: HANGS}
    assert text == "\n\n".join([LONG, "Works Cited", encode(HANGS) + "\n" + entry]) + DOCX_TAG
    assert _old(text) == "\n\n".join([LONG, "Works Cited", entry])


def test_outdented_and_quote_styled_hanging_paragraphs():
    """Any negative first line (hanging, or outdented past the margin) that is
    not in a quotation style gets the all-zero fact line, whatever else it
    is; a hanging paragraph in a quotation style keeps its quote facts."""
    from docx.shared import Inches

    def build(doc):
        doc.add_paragraph(LONG)
        out = doc.add_paragraph("Outdented, no left indent.")
        out.paragraph_format.first_line_indent = Inches(-0.3)
        deep = doc.add_paragraph("Hanging from a deep indent.")
        deep.paragraph_format.left_indent = Inches(1.5)
        deep.paragraph_format.first_line_indent = Inches(-0.5)
        quote = doc.add_paragraph("A quotation that hangs.", style="Quote")
        quote.paragraph_format.left_indent = Inches(0.5)
        quote.paragraph_format.first_line_indent = Inches(-0.5)

    got = _facts(_read(build))
    assert got["Outdented, no left indent."] == HANGS
    assert got["Hanging from a deep indent."] == HANGS
    assert got["A quotation that hangs."].quote_style
    assert got["A quotation that hangs."].extra_left_tenths == 5


def test_hanging_paragraphs_never_set_the_usual_indent():
    """Long hanging entries at half an inch outnumber the one body paragraph:
    the body still sets the usual indent and spacing, so a line set in half
    an inch by hand is recorded as 5 tenths."""
    from docx.shared import Inches

    entry = (
        "Moo, Douglas J. The Epistle to the Romans. The New International Commentary on "
        "the New Testament. Second edition. Grand Rapids, Michigan: William B. Eerdmans "
        "Publishing Company, 2018."
    )

    def build(doc):
        doc.add_paragraph(LONG).paragraph_format.line_spacing = 2.0
        for _ in range(3):
            p = doc.add_paragraph(entry)
            p.paragraph_format.left_indent = Inches(0.5)
            p.paragraph_format.first_line_indent = Inches(-0.5)
            p.paragraph_format.line_spacing = 1.0
        hand = doc.add_paragraph("Set in by hand, single spaced.")
        hand.paragraph_format.left_indent = Inches(0.5)
        hand.paragraph_format.line_spacing = 1.0

    hand = ParagraphFacts(False, 5, False, True, False, False, False)  # 5 tenths, tight
    assert _facts(_read(build)) == {entry: HANGS, "Set in by hand, single spaced.": hand}


def test_hanging_indent_in_character_units_gets_the_hanging_fact_line():
    """Word may write a hanging or first-line indent in hundredths of a
    character (``w:hangingChars``, ``w:firstLineChars``), which wins over the
    twips value. A hanging entry written that way is a hanging entry."""
    from docx.oxml import OxmlElement

    W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

    def ind(p, **attrs):
        el = OxmlElement("w:ind")
        for name, value in attrs.items():
            el.set(W + name, value)
        p._p.get_or_add_pPr().append(el)

    def build(doc):
        doc.add_paragraph(LONG)
        ind(doc.add_paragraph("Hanging in characters only."), left="720", hangingChars="200")
        ind(
            doc.add_paragraph("Characters win over twips."),
            left="720",
            firstLine="360",
            hangingChars="200",
        )
        ind(doc.add_paragraph("A first line in characters."), left="720", firstLineChars="200")
        ind(
            doc.add_paragraph("Zero characters leave the twips."),
            left="720",
            hangingChars="0",
            hanging="720",
        )
        ind(
            doc.add_paragraph("Zero first-line characters, twips hang."),
            left="720",
            firstLineChars="0",
            hanging="360",
        )
        ind(doc.add_paragraph("Unreadable characters, no hang."), left="720", hangingChars="x")

    got = _facts(_read(build))
    assert got == {
        "Hanging in characters only.": HANGS,
        "Characters win over twips.": HANGS,
        "A first line in characters.": ParagraphFacts(False, 5, *[False] * 5),
        "Zero characters leave the twips.": HANGS,
        "Zero first-line characters, twips hang.": HANGS,
        "Unreadable characters, no hang.": ParagraphFacts(False, 5, *[False] * 5),
    }


def test_list_and_heading_bits():
    from docx.oxml import OxmlElement
    from docx.shared import Inches

    def build(doc):
        doc.add_paragraph(LONG)
        item = doc.add_paragraph("A bulleted point.", style="List Paragraph")  # 0.5 inch
        num = OxmlElement("w:numPr")
        num_id = OxmlElement("w:numId")
        num_id.set("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}val", "1")
        num.append(num_id)
        item._p.get_or_add_pPr().append(num)
        doc.add_paragraph(
            "A numbered point.", style="List Number"
        ).paragraph_format.left_indent = Inches(0.5)
        doc.add_paragraph(
            "An Indented Heading", style="Heading 1"
        ).paragraph_format.left_indent = Inches(0.5)
        doc.add_paragraph("A Title", style="Title").paragraph_format.left_indent = Inches(0.5)
        doc.add_paragraph("No numbering here.", style="List Paragraph")

    got = _facts(_read(build))
    assert got["A bulleted point."] == ParagraphFacts(False, 5, False, False, False, True, False)
    assert got["A numbered point."].list_item  # numPr through its style
    assert got["An Indented Heading"].heading_style
    assert got["A Title"].heading_style and not got["A Title"].list_item
    assert not got["No numbering here."].list_item


def test_every_list_item_and_heading_gets_a_fact_line():
    """Whatever its indent, so no list item or heading can stand in for the
    body (``features.block_quotes``). Their text is what it was."""

    def build(doc):
        doc.add_paragraph(LONG)
        doc.add_paragraph("A numbered point at the body's indent.", style="List Number")
        doc.add_paragraph("A Plain Heading", style="Heading 1")
        doc.add_paragraph("A Title", style="Title")
        doc.add_paragraph("A plain line of the writer's own.")

    text = _read(build)
    got = _facts(text)
    assert set(got) == {"A numbered point at the body's indent.", "A Plain Heading", "A Title"}
    point = got["A numbered point at the body's indent."]
    assert point.list_item and not point.heading_style and point.extra_left_tenths == 0
    for heading in ("A Plain Heading", "A Title"):
        assert got[heading].heading_style and got[heading].extra_left_tenths == 0
    assert _old(text) == "\n\n".join(
        [
            LONG,
            "A numbered point at the body's indent.",
            "A Plain Heading",
            "A Title",
            "A plain line of the writer's own.",
        ]
    )


def test_the_usual_indent_and_spacing_skip_lists_headings_and_quotes():
    """The body's usual indent and spacing come only from long paragraphs
    that are not list items, headings or in a quotation style. Here long list
    items and a long quote, single spaced and set in half an inch, outnumber
    the one double-spaced body paragraph: the body still sets the values."""
    from docx.shared import Inches

    def build(doc):
        doc.add_paragraph(LONG).paragraph_format.line_spacing = 2.0
        for _ in range(3):
            item = doc.add_paragraph(LONG, style="List Number")
            item.paragraph_format.left_indent = Inches(0.5)
            item.paragraph_format.line_spacing = 1.0
        quote = doc.add_paragraph(LONG, style="Quote")
        quote.paragraph_format.left_indent = Inches(0.5)
        quote.paragraph_format.line_spacing = 1.0
        hand = doc.add_paragraph("Set in by hand, single spaced.")
        hand.paragraph_format.left_indent = Inches(0.5)
        hand.paragraph_format.line_spacing = 1.0

    got = _facts(_read(build))
    assert got["Set in by hand, single spaced."] == ParagraphFacts(
        False, 5, False, True, False, False, False
    )


def _read_both(build) -> tuple[str, str]:
    """The text of a .docx that ``build(doc)`` fills, and what the reader
    returned before page markers and fact lines (its own copy, as in
    ``tests/test_upload_structure.py``)."""
    import io

    from docx import Document

    from original.upload_utils import extract_text_from_bytes

    doc = Document()
    build(doc)
    buf = io.BytesIO()
    doc.save(buf)
    old = Document(io.BytesIO(buf.getvalue()))
    return (
        extract_text_from_bytes(buf.getvalue(), "p.docx"),
        "\n\n".join(p.text for p in old.paragraphs if p.text.strip()),
    )


STANZA = "Who shall separate us from the love of Christ?"
CLOSE = "Nay, in all these things we are more than conquerors."
QUOTED = ParagraphFacts(True, 0, False, False, False, False, False)
LISTED = ParagraphFacts(False, 0, False, False, False, True, False)


def test_every_piece_of_a_soft_broken_paragraph_carries_its_fact_line():
    """A soft line break is a newline in the paragraph's text, so two of them
    leave a blank line inside one paragraph. The paragraph's fact line goes
    before each blank-separated piece (after any leading blank lines), so no
    piece of a quote or a list item reads as body prose and no fact line is
    left with a blank line after it. Body prose gets none, broken or not.
    Without the fact lines the text is the old reader's, exactly."""
    from docx.shared import Inches

    def build(doc):
        doc.add_paragraph(LONG)
        r = doc.add_paragraph(style="Quote").add_run(STANZA)
        r.add_break()
        r.add_break()
        r.add_text(CLOSE)
        lead = doc.add_paragraph(style="Quote").add_run()
        lead.add_break()
        lead.add_text(CLOSE + " Again.")
        r = doc.add_paragraph(style="List Number").add_run("First point.")
        r.add_break()
        r.add_tab()  # a line of whitespace is a blank line too
        r.add_break()
        r.add_text("Its second piece.")
        hand = doc.add_paragraph()
        hand.paragraph_format.left_indent = Inches(0.5)
        r = hand.add_run("Line one.")
        r.add_break()  # one soft break: still one piece
        r.add_text("Line two.")
        r.add_break()
        r.add_break()  # trailing breaks: nothing after them to describe
        r = doc.add_paragraph().add_run("Body prose broken once.")
        r.add_break()
        r.add_break()
        r.add_text("Its second piece of body prose.")

    text, old = _read_both(build)
    indented = ParagraphFacts(False, 5, *[False] * 5)
    q, li, hand = (encode(f) + "\n" for f in (QUOTED, LISTED, indented))
    assert text == (
        "\n\n".join(
            [
                LONG,
                q + STANZA + "\n\n" + q + CLOSE,
                "\n" + q + CLOSE + " Again.",
                li + "First point.\n\t\n" + li + "Its second piece.",
                hand + "Line one.\nLine two.\n\n",
                "Body prose broken once.\n\nIts second piece of body prose.",
            ]
        )
        + DOCX_TAG
    )
    assert _old(text) == old
    assert _facts(text) == {
        STANZA: QUOTED,
        CLOSE: QUOTED,
        CLOSE + " Again.": QUOTED,
        "First point.": LISTED,
        "Its second piece.": LISTED,
        "Line one.\nLine two.": indented,
    }

    def first(doc):
        r = doc.add_paragraph(style="Quote").add_run()
        r.add_break()
        r.add_text(CLOSE)
        doc.add_paragraph(LONG)

    text, old = _read_both(first)
    assert text.startswith("\n" + q + CLOSE) and _old(text) == old
    assert strip_upload(text).startswith(q + CLOSE)  # the first piece keeps its facts


def test_centred_and_right_aligned_paragraphs_get_the_all_zero_fact_line():
    """A paragraph set centred or right (``w:jc`` center, right or end;
    directly, through its style chain or from the document defaults) is not
    body prose. Unless it is in a quotation style, a list item or a heading,
    which keep their own facts, it carries the all-zero fact line whatever
    its indent, so it is neither a quote nor the body."""
    from docx.enum.style import WD_STYLE_TYPE
    from docx.enum.text import WD_ALIGN_PARAGRAPH as AL
    from docx.oxml import OxmlElement
    from docx.shared import Inches

    W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

    def build(doc):
        doc.add_paragraph(LONG)
        doc.add_paragraph("Centred.").alignment = AL.CENTER
        doc.add_paragraph("Set right.").alignment = AL.RIGHT
        end = doc.add_paragraph("Set to the end.")
        jc = OxmlElement("w:jc")
        jc.set(W + "val", "end")
        end._p.get_or_add_pPr().append(jc)
        both = doc.add_paragraph("Centred and set in on both sides.")
        both.alignment = AL.CENTER
        both.paragraph_format.left_indent = both.paragraph_format.right_indent = Inches(1)
        epigraph = doc.styles.add_style("Epigraph", WD_STYLE_TYPE.PARAGRAPH)
        epigraph.base_style = doc.styles["Normal"]
        epigraph.paragraph_format.alignment = AL.CENTER
        under = doc.styles.add_style("Under Epigraph", WD_STYLE_TYPE.PARAGRAPH)
        under.base_style = epigraph
        doc.add_paragraph("Centred by its style's base.", style="Under Epigraph")
        doc.add_paragraph("Direct left beats the style.", style="Epigraph").alignment = AL.LEFT
        doc.add_paragraph("Justified.").alignment = AL.JUSTIFY
        doc.add_paragraph("A centred quotation.", style="Quote").alignment = AL.CENTER
        doc.add_paragraph("A Centred Heading", style="Heading 1").alignment = AL.CENTER
        doc.add_paragraph("A centred point.", style="List Number").alignment = AL.CENTER

    text, old = _read_both(build)
    got = _facts(text)
    zero = {
        "Centred.",
        "Set right.",
        "Set to the end.",
        "Centred and set in on both sides.",
        "Centred by its style's base.",
    }
    assert set(got) == zero | {"A centred quotation.", "A Centred Heading", "A centred point."}
    assert {k: got[k] for k in zero} == dict.fromkeys(zero, HANGS)
    assert got["A centred quotation."].quote_style
    assert got["A Centred Heading"].heading_style
    assert got["A centred point."].list_item
    assert _old(text) == old

    def defaults(doc):
        styles = doc.styles.element
        dd = styles.find(W + "docDefaults")
        ppd = dd.find(W + "pPrDefault")
        if ppd is None:
            ppd = OxmlElement("w:pPrDefault")
            dd.append(ppd)
        ppr = ppd.find(W + "pPr")
        if ppr is None:
            ppr = OxmlElement("w:pPr")
            ppd.append(ppr)
        jc = OxmlElement("w:jc")
        jc.set(W + "val", "center")
        ppr.append(jc)
        doc.add_paragraph(LONG)
        doc.add_paragraph("Direct left.").alignment = AL.LEFT

    text, old = _read_both(defaults)
    assert _facts(text) == {LONG: HANGS} and _old(text) == old


def test_centred_paragraphs_never_set_the_usual_indent():
    """Long centred paragraphs, single spaced and set in half an inch,
    outnumber the one double-spaced body paragraph: the body still sets the
    usual indent and spacing, so a line set in half an inch by hand is
    recorded as 5 tenths and tight."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH as AL
    from docx.shared import Inches

    def build(doc):
        doc.add_paragraph(LONG).paragraph_format.line_spacing = 2.0
        for _ in range(3):
            p = doc.add_paragraph(LONG + " Centred.")
            p.alignment = AL.CENTER
            p.paragraph_format.left_indent = Inches(0.5)
            p.paragraph_format.line_spacing = 1.0
        hand = doc.add_paragraph("Set in by hand, single spaced.")
        hand.paragraph_format.left_indent = Inches(0.5)
        hand.paragraph_format.line_spacing = 1.0

    hand = ParagraphFacts(False, 5, False, True, False, False, False)  # 5 tenths, tight
    got = _facts(_read(build))
    assert got == {LONG + " Centred.": HANGS, "Set in by hand, single spaced.": hand}


def test_footnote_reference_bit():
    from docx.oxml import OxmlElement
    from docx.shared import Inches

    def build(doc):
        doc.add_paragraph(LONG)
        p = doc.add_paragraph("An indented quotation with a note.")
        p.paragraph_format.left_indent = Inches(0.5)
        ref = OxmlElement("w:footnoteReference")
        ref.set("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}id", "1")
        p.add_run()._r.append(ref)
        q = doc.add_paragraph("An indented quotation without one.")
        q.paragraph_format.left_indent = Inches(0.5)

    got = _facts(_read(build))
    assert got["An indented quotation with a note."].footnote_ref
    assert not got["An indented quotation without one."].footnote_ref


def test_right_indent_and_tight_spacing_bits():
    from docx.shared import Inches

    def build(doc):
        for _ in range(3):
            doc.add_paragraph(LONG).paragraph_format.line_spacing = 2.0
        q = doc.add_paragraph("Single spaced and indented on both sides.")
        q.paragraph_format.left_indent = Inches(1)
        q.paragraph_format.right_indent = Inches(1)
        q.paragraph_format.line_spacing = 1.0
        doc.add_paragraph("Double spaced and indented.").paragraph_format.left_indent = Inches(1)
        doc.paragraphs[-1].paragraph_format.line_spacing = 2.0
        # No spacing of its own: the document default (1.15 lines) is tighter.
        doc.add_paragraph("Default spacing, indented.").paragraph_format.left_indent = Inches(1)

    got = _facts(_read(build))
    assert got["Single spaced and indented on both sides."] == ParagraphFacts(
        False, 10, True, True, False, False, False
    )
    assert not got["Double spaced and indented."].tight_spacing
    assert not got["Double spaced and indented."].right_indent
    assert got["Default spacing, indented."].tight_spacing


def test_no_long_paragraph_means_no_usual_spacing():
    from docx.shared import Inches

    def build(doc):
        doc.add_paragraph(SHORT).paragraph_format.line_spacing = 2.0
        q = doc.add_paragraph("Single spaced and indented.")
        q.paragraph_format.left_indent = Inches(0.5)
        q.paragraph_format.line_spacing = 1.0

    got = _facts(_read(build))
    assert got == {"Single spaced and indented.": ParagraphFacts(False, 5, *[False] * 5)}


def test_values_resolve_through_the_style_chain():
    from docx.enum.style import WD_STYLE_TYPE
    from docx.shared import Inches

    def build(doc):
        passage = doc.styles.add_style("Long Passage", WD_STYLE_TYPE.PARAGRAPH)
        passage.base_style = doc.styles["Normal"]
        passage.paragraph_format.left_indent = Inches(0.8)
        passage.paragraph_format.first_line_indent = Inches(0)
        cite = doc.styles.add_style("Indented Citation", WD_STYLE_TYPE.PARAGRAPH)
        cite.base_style = doc.styles["Quote"]
        under = doc.styles.add_style("Under Passage", WD_STYLE_TYPE.PARAGRAPH)
        under.base_style = passage
        doc.add_paragraph(LONG)
        doc.add_paragraph("In the passage style.", style="Long Passage")
        doc.add_paragraph("Based on Quote.", style="Indented Citation")
        doc.add_paragraph("Two steps down.", style="Under Passage")
        p = doc.add_paragraph("Direct beats the style.", style="Long Passage")
        p.paragraph_format.left_indent = Inches(0)

    got = _facts(_read(build))
    assert got["In the passage style."].extra_left_tenths == 8
    assert got["Based on Quote."].quote_style
    assert got["Two steps down."].extra_left_tenths == 8
    assert "Direct beats the style." not in got


def test_indent_written_as_start_is_read():
    """``w:start``/``w:end`` are the newer names for ``w:left``/``w:right``."""
    from docx.oxml import OxmlElement

    W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

    def build(doc):
        doc.add_paragraph(LONG)
        p = doc.add_paragraph("Indented with w:start.")
        ind = OxmlElement("w:ind")
        ind.set(W + "start", "720")
        ind.set(W + "end", "360")
        p._p.get_or_add_pPr().append(ind)

    got = _facts(_read(build))
    assert got["Indented with w:start."] == ParagraphFacts(
        False, 5, True, False, False, False, False
    )


def test_a_paper_indented_throughout_records_no_facts():
    from docx.shared import Inches

    def build(doc):
        for text in (LONG, SHORT, LONG, LONG):
            doc.add_paragraph(text).paragraph_format.left_indent = Inches(0.5)
        doc.add_paragraph("Further in.").paragraph_format.left_indent = Inches(1)

    text = _read(build)
    assert _facts(text) == {"Further in.": ParagraphFacts(False, 5, *[False] * 5)}

    def even(doc):
        for text in (LONG, SHORT, LONG):
            p = doc.add_paragraph(text)
            p.paragraph_format.left_indent = Inches(0.5)
            p.paragraph_format.first_line_indent = Inches(0.5)

    text = _read(even)
    assert _facts(text) == {} and without_facts(text) + DOCX_TAG == text  # no fact line


def test_every_docx_ends_with_the_tag_and_empty_stays_empty():
    from docx.enum.text import WD_BREAK

    assert _read(lambda doc: doc.add_paragraph("One line.")) == "One line." + DOCX_TAG
    assert is_docx_read(_read(lambda doc: doc.add_paragraph(LONG)))
    assert _read(lambda doc: None) == ""
    assert _read(lambda doc: doc.add_paragraph("   ")) == ""

    def only_a_break(doc):
        doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)

    assert _read(only_a_break) == ""


def test_exact_spacing_and_list_removal():
    from docx.oxml import OxmlElement
    from docx.shared import Inches, Pt

    W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

    def build(doc):
        for _ in range(2):
            doc.add_paragraph(LONG).paragraph_format.line_spacing = Pt(24)  # exact
        q = doc.add_paragraph("Exactly twelve points, indented.")
        q.paragraph_format.left_indent = Inches(0.5)
        q.paragraph_format.line_spacing = Pt(12)
        m = doc.add_paragraph("Single by lines, indented.")
        m.paragraph_format.left_indent = Inches(0.5)
        m.paragraph_format.line_spacing = 1.0  # lines, not points: not comparable
        out = doc.add_paragraph("Taken out of its list.", style="List Number")
        out.paragraph_format.left_indent = Inches(0.5)
        num = OxmlElement("w:numPr")
        num_id = OxmlElement("w:numId")
        num_id.set(W + "val", "0")
        num.append(num_id)
        out._p.get_or_add_pPr().append(num)
        doc.add_paragraph("A Subtitle", style="Subtitle").paragraph_format.left_indent = Inches(0.5)

    got = _facts(_read(build))
    assert got["Exactly twelve points, indented."].tight_spacing
    assert not got["Single by lines, indented."].tight_spacing
    assert not got["Taken out of its list."].list_item
    assert got["A Subtitle"].heading_style and not got["A Subtitle"].list_item


def test_measures_in_twips_or_universal_units():
    from original.upload_utils import _twips

    assert [_twips(v) for v in ("720", "-360", "720.0", " 720 ")] == [720, -360, 720, 720]
    assert [_twips(v) for v in ("0.5in", "1.27cm", "12.7mm", "36pt", "3pc")] == [720] * 5
    assert [_twips(v) for v in (None, "", "auto", "1.2.3")] == [None] * 4


# ── Reading facts fails safe ─────────────────────────────────────────────────


def _unreadable(doc) -> None:
    from docx.oxml import OxmlElement
    from docx.shared import Inches

    W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    doc.add_paragraph(LONG)
    p = doc.add_paragraph("An indent no number can hold.")
    ind = OxmlElement("w:ind")
    ind.set(W + "left", "1" * 400)
    p._p.get_or_add_pPr().append(ind)
    doc.add_paragraph("Broken formatting.").paragraph_format.left_indent = Inches(0.5)
    doc.add_paragraph("Indented.").paragraph_format.left_indent = Inches(0.5)


OLD_UNREADABLE = "\n\n".join(
    [LONG, "An indent no number can hold.", "Broken formatting.", "Indented."]
)


def test_an_unreadable_indent_records_no_fact_and_keeps_the_old_text():
    text = _read(_unreadable)
    assert without_facts(text) == OLD_UNREADABLE and text.endswith(DOCX_TAG)
    assert set(_facts(text)) == {"Broken formatting.", "Indented."}


def test_a_paragraph_whose_facts_fail_gets_none_and_the_rest_keep_theirs(monkeypatch):
    from original import upload_utils as uu

    real = uu._paragraph_format

    def flaky(p, defaults):
        if p.text.startswith("Broken"):
            raise RuntimeError("unreadable formatting")
        return real(p, defaults)

    monkeypatch.setattr(uu, "_paragraph_format", flaky)
    text = _read(_unreadable)
    assert without_facts(text) == OLD_UNREADABLE and text.endswith(DOCX_TAG)
    assert set(_facts(text)) == {"Indented."}


def test_when_the_bodys_usual_values_fail_the_text_is_the_old_readers(monkeypatch):
    from original import upload_utils as uu

    def broken(values):
        raise ArithmeticError("no usual value")

    monkeypatch.setattr(uu, "_usual", broken)
    assert _read(_unreadable) == OLD_UNREADABLE  # no fact line, no tag


def test_one_paragraphs_failing_facts_or_unreadable_defaults_fail_safe(monkeypatch):
    from original import upload_utils as uu

    real = uu._facts_of

    def flaky(f, usual_left, usual_spacing):
        if f["left"] == 720 and f["note"] is False and flaky.calls == 0:
            flaky.calls += 1
            raise OverflowError("unreadable fact")
        return real(f, usual_left, usual_spacing)

    flaky.calls = 0
    monkeypatch.setattr(uu, "_facts_of", flaky)
    text = _read(_unreadable)
    assert without_facts(text) == OLD_UNREADABLE and set(_facts(text)) == {"Indented."}

    class NoStyles:
        @property
        def styles(self):
            raise KeyError("styles part")

    assert uu._paragraph_facts(NoStyles(), []) is None  # no facts, no tag
