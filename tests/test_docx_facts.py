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
    assert ONE == " " and ZERO == matter.PAGE_MARK
    assert not hasattr(docx_facts, "_is_mark_line")
    for bits in itertools.product((False, True), repeat=6):
        for tenths in range(16):
            line = encode(ParagraphFacts(bits[0], tenths, *bits[1:]))
            assert re.fullmatch(matter.FACT_LINE_PATTERN, line)
            assert without_page_breaks("A.\n\n" + line + "\nB.") == "A.\n\nB."
    root = Path(matter.__file__).parent
    for name in ("matter.py", "docx_facts.py"):
        assert " " not in (root / name).read_text(encoding="utf-8"), name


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
                    d0.lines, d0.brk, d0.wpos, d0.has_breaks
                )
                assert _parts(faced) == want, plain[:60]
                assert pp._body(faced) == pp._body(plain)
