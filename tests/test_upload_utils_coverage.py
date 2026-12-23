"""
tests/test_upload_utils_coverage.py — original/upload_utils.py contract.

``extract_text_from_bytes`` is the canonical extractor shared by the Bbook
upload path and the dormant v1 shim. Its documented contract is narrow but
load-bearing for callers that build per-file error reports:

  * dispatch is by *filename extension*, case-insensitively;
  * every failure mode surfaces as ``ValueError`` with a human-readable
    reason — never a raw pypdf/python-docx exception, which callers do not
    catch;
  * a blank PDF is an empty string, not an error.

Each test below names one of those and fails if it regresses.
"""

from __future__ import annotations

import io

import pytest

from original.features.matter import DOCX_TAG
from original.upload_utils import extract_text_from_bytes, word_count

# ── .txt ──────────────────────────────────────────────────────────────────────


def test_txt_decodes_utf8():
    """A .txt file is decoded as UTF-8 (round-trips non-ASCII prose)."""
    text = "Grace and peace — καὶ εἰρήνη — to the saints."
    assert extract_text_from_bytes(text.encode("utf-8"), "essay.txt") == text


def test_a_txt_that_is_not_utf8_is_read_as_windows_1252():
    """A latin-1 byte must not abort a whole batch import, and since TI-11 it
    is read as the letter it is: it used to become U+FFFD, silently.

    Catches a switch to strict decoding, which would turn one mis-encoded
    student file into a UnicodeDecodeError the callers don't handle.
    """
    assert extract_text_from_bytes(b"caf\xe9 au lait", "note.txt") == "caf\u00e9 au lait"


# ── extension dispatch ────────────────────────────────────────────────────────


def test_extension_match_is_case_insensitive():
    """`REPORT.TXT` from a Windows upload must dispatch to the txt branch.

    Catches removal of the `filename.lower()` normalisation, which would send
    every uppercase filename to the 'unsupported type' error.
    """
    assert extract_text_from_bytes(b"hello", "REPORT.TXT") == "hello"


def test_unsupported_extension_reports_extension_and_accepted_formats():
    """An unsupported type raises ValueError naming the ext + accepted list.

    The professor-facing batch importer pastes this string straight into its
    per-file error report, so both halves are part of the contract.
    """
    with pytest.raises(ValueError) as exc:
        extract_text_from_bytes(b"data", "notes.rtf")
    msg = str(exc.value)
    assert ".rtf" in msg
    assert ".txt" in msg and ".pdf" in msg and ".docx" in msg


def test_extensionless_filename_reports_unknown():
    """A filename with no dot reports '.unknown' rather than crashing on rsplit."""
    with pytest.raises(ValueError) as exc:
        extract_text_from_bytes(b"data", "README")
    assert "unknown" in str(exc.value)


def test_dotfile_without_real_extension_is_rejected():
    """'.gitignore' has a dot but no supported suffix — still a clean ValueError."""
    with pytest.raises(ValueError):
        extract_text_from_bytes(b"data", ".gitignore")


# ── .docx ─────────────────────────────────────────────────────────────────────


def _docx_bytes(paragraphs: list[str]) -> bytes:
    from docx import Document

    doc = Document()
    for p in paragraphs:
        doc.add_paragraph(p)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_docx_round_trip_joins_paragraphs_and_drops_blanks():
    """Paragraphs are joined with a blank line; whitespace-only ones are dropped.

    Catches a regression that emits empty paragraphs (which would inflate the
    word/`\\n\\n` structure the downstream feature pipeline segments on).
    """
    raw = _docx_bytes(["First paragraph.", "   ", "", "Second paragraph."])
    out = extract_text_from_bytes(raw, "paper.docx")
    assert out == "First paragraph.\n\nSecond paragraph." + DOCX_TAG  # a .docx's tag


def test_corrupt_docx_raises_valueerror_not_the_library_exception():
    """A non-docx payload surfaces as ValueError('DOCX extraction failed: ...').

    python-docx raises PackageNotFoundError; callers only catch ValueError, so
    losing this wrapper turns one bad upload into a 500.
    """
    with pytest.raises(ValueError) as exc:
        extract_text_from_bytes(b"this is definitely not a zip archive", "broken.docx")
    assert "DOCX extraction failed" in str(exc.value)


# ── .pdf ──────────────────────────────────────────────────────────────────────


def test_blank_pdf_returns_empty_string_not_an_error():
    """A text-free PDF is an empty string — the docstring's explicit promise.

    The batch importer distinguishes 'no text extracted' (skip with a note)
    from 'extraction failed' (hard error); raising here would collapse the two.
    """
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    writer.write(buf)

    assert extract_text_from_bytes(buf.getvalue(), "blank.pdf").strip() == ""


def test_corrupt_pdf_raises_valueerror_not_the_library_exception():
    """A non-PDF payload surfaces as ValueError('PDF extraction failed: ...')."""
    with pytest.raises(ValueError) as exc:
        extract_text_from_bytes(b"%NOT-A-PDF% garbage", "broken.pdf")
    assert "PDF extraction failed" in str(exc.value)


# ── optional-dependency `except ImportError` guards ────────────────────────────
# Both pypdf and python-docx ARE installed in this venv (used by the round-trip
# tests above), so their `except ImportError:` branches are unreachable without
# faking the import failure. Same technique as tests/test_tier5.py's
# `_get_nlp` spaCy-unavailable test and tests/test_students_router_branches.py's
# students.py upload-route equivalents (a separate, duplicate implementation —
# this module's own guards were not covered by those): setting
# `sys.modules[name] = None` forces the next `from X import Y` to raise
# ImportError (CPython import-system contract).


def test_pdf_extraction_raises_when_pypdf_is_not_installed(monkeypatch):
    """upload_utils.py:[43,44] — `except ImportError:` around `from pypdf
    import PdfReader`, raising the documented pip-install hint."""
    import sys

    monkeypatch.setitem(sys.modules, "pypdf", None)

    with pytest.raises(ValueError) as exc:
        extract_text_from_bytes(b"not a real pdf", "scan.pdf")
    assert "pypdf is not installed" in str(exc.value)
    assert "pip install pypdf" in str(exc.value)


def test_docx_extraction_raises_when_python_docx_is_not_installed(monkeypatch):
    """upload_utils.py:[55,56] — `except ImportError:` around `from docx
    import Document`, raising the documented pip-install hint."""
    import sys

    monkeypatch.setitem(sys.modules, "docx", None)

    with pytest.raises(ValueError) as exc:
        extract_text_from_bytes(b"not a real docx", "paper.docx")
    assert "python-docx is not installed" in str(exc.value)
    assert "pip install python-docx" in str(exc.value)


# ── word_count ────────────────────────────────────────────────────────────────


def test_word_count_splits_on_arbitrary_whitespace():
    """Counting is whitespace-split, so newlines/tabs/runs collapse."""
    assert word_count("one two\tthree\n\nfour   five") == 5


def test_word_count_of_blank_text_is_zero():
    """Whitespace-only text counts zero — the readiness surfaces divide by this."""
    assert word_count("   \n\t ") == 0


def test_a_docx_with_an_absurd_number_of_paragraphs_is_refused(monkeypatch):
    """Hundreds of thousands of table cells in a small file kept the server busy."""
    from docx import Document

    from original import upload_utils

    doc = Document()
    for _ in range(4):
        doc.add_paragraph("A short line.")
    raw = io.BytesIO()
    doc.save(raw)
    monkeypatch.setattr(upload_utils, "_MAX_PARAGRAPHS", 3)
    with pytest.raises(ValueError, match="too many paragraphs"):
        extract_text_from_bytes(raw.getvalue(), "cells.docx")
