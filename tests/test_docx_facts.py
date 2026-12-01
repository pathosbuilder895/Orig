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
