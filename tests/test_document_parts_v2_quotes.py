"""The document-parts v2 builder labels quotations, and its negative controls
(hand-indented student writing) stay prose.

``validation/diagnostics/document_parts_v2/`` is a diagnostic; these checks keep
the quotation cases honest: every quoted character carries the label
``quotation`` in a pasted text and in a .docx, nothing else does, a paste
indents a block quote while a Word paste does not, and the .docx uses the
styles the later measurement work reads.
"""

from __future__ import annotations

import importlib.util
import io
import json
import sys
from pathlib import Path

import pytest

FOLDER = Path(__file__).resolve().parents[1] / "validation" / "diagnostics" / "document_parts_v2"


def _load(name: str):
    key = f"_document_parts_v2_{name}"
    if key not in sys.modules:
        spec = importlib.util.spec_from_file_location(key, FOLDER / f"{name}.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[key] = mod
        spec.loader.exec_module(mod)
    return sys.modules[key]


MC = _load("make_cases")
C = MC.C
QUOTATION = "quotation"


def _quote_paras(doc):
    return [p for p in doc.paras if p.style in ("quote", "quote_manual")]


def _docx(variant: str, author: str = "edwards"):
    from docx import Document

    doc = MC.build(author, variant, "docx")
    return doc, Document(io.BytesIO(MC.render_docx(doc)))


def _rendered(variant: str, mode: str, author: str = "edwards"):
    if mode == "docx":
        doc = MC.build(author, variant, "docx")
        return doc, *MC.render_paste(doc, "\n\n", True)
    doc = MC.build(author, variant, "paste")
    return doc, *MC.render_paste(doc, "\n\n" if mode == "paste" else "\n", mode == "paste")


@pytest.mark.parametrize("mode", ["paste", "paste_word", "docx"])
@pytest.mark.parametrize("variant", ["block_quote", "block_quote_manual", "scripture_block"])
def test_block_quote_is_labelled_quotation(mode, variant):
    doc, text, kinds = _rendered(variant, mode)
    assert len(kinds) == len(text)
    quote_chars = {ch for p in _quote_paras(doc) for ch in p.text if not ch.isspace()}
    assert quote_chars
    labelled = [
        ch for ch, k in zip(text, kinds, strict=True) if k == QUOTATION and not ch.isspace()
    ]
    expected = [ch for p in _quote_paras(doc) for ch in p.text if not ch.isspace()]
    assert labelled == expected
    # the paper's own words around it stay prose
    assert any(k == "prose" for k in kinds)


def test_block_quote_note_is_labelled_and_marked():
    doc, text, kinds = _rendered("block_quote_note", "paste")
    (para,) = _quote_paras(doc)
    assert para.note_ref
    assert "note_marker" in kinds
    quoted = "".join(ch for ch, k in zip(text, kinds, strict=True) if k == QUOTATION)
    assert quoted.split() == [t for t, k in para.segs if k == QUOTATION][0].split()


def test_paste_indents_the_quote_and_word_paste_does_not():
    doc = MC.build("edwards", "block_quote", "paste")
    (q,) = _quote_paras(doc)
    text, _ = MC.render_paste(doc, "\n\n", True)
    lines = [ln for ln in text.splitlines() if ln.startswith("    ")]
    assert len(lines) >= 2
    assert all(ln.startswith("    ") for ln in lines)
    assert "".join(ln.strip() for ln in lines).replace(" ", "") == q.text.replace(" ", "")
    word, _ = MC.render_paste(doc, "\n", False)
    assert q.text in word.split("\n")
    assert not any(ln.startswith(" ") for ln in word.splitlines())


def test_indenting_leaves_quote_free_documents_unchanged():
    doc = MC.build("edwards", "mla", "paste")
    assert MC.render_paste(doc, "\n\n", True) == MC.render_paste(doc, "\n\n", False)
    assert MC.render_paste(doc, "\n\n") == MC.render_paste(doc, "\n\n", False)


def test_docx_quote_styles():
    from docx.shared import Inches

    _, d = _docx("block_quote")
    quotes = [p for p in d.paragraphs if p.style.name == "Quote"]
    assert len(quotes) == 1

    _, d = _docx("block_quote_manual")
    manual = [p for p in d.paragraphs if p.paragraph_format.left_indent == Inches(0.5)]
    assert len(manual) == 1
    assert manual[0].style.name == "Normal"
    assert manual[0].paragraph_format.first_line_indent in (None, 0)

    _, d = _docx("block_quote_note")
    noted = [p for p in d.paragraphs if p._p.xpath(".//w:footnoteReference")]
    assert len(noted) == 1
    assert noted[0].text.strip() != ""


def test_negative_controls_are_prose_and_indented_by_hand():
    from docx.shared import Inches

    doc, d = _docx("neg_indented_own")
    assert _quote_paras(doc)
    indented = [p for p in d.paragraphs if p.paragraph_format.left_indent == Inches(0.5)]
    texts = " ".join(p.text for p in indented)
    for needle in (
        "Let us pray.",
        "The morning comes",
        "1. The problem of attention",
        "Dear Thomas,",
    ):
        assert needle in texts
    assert all(k != QUOTATION for p in doc.paras for _, k in p.segs)
    for p in _quote_paras(doc):
        assert all(k == "prose" for _, k in p.segs)
    assert MC.CONTROL_OF["neg_indented_own"] == "prose_indented_own"
    control = MC.build("edwards", "prose_indented_own", "paste")
    assert all(k == "prose" for p in control.paras for _, k in p.segs)
    assert any("Let us pray." in p.text for p in control.paras)


def test_quote_variants_and_controls():
    assert MC.QUOTE_VARIANTS == [
        "block_quote",
        "block_quote_manual",
        "block_quote_note",
        "block_quotes_many",
        "scripture_short",
        "scripture_block",
        "turabian_discursive_notes",
        "neg_indented_own",
    ]
    for v in MC.QUOTE_VARIANTS:
        assert MC.CONTROL_OF[v] == ("prose_indented_own" if v == "neg_indented_own" else "prose")
    assert "prose_indented_own" in MC.QUOTE_CONTROLS


def test_block_quotes_many_has_three_quotes():
    doc = MC.build("edwards", "block_quotes_many", "paste")
    assert len(_quote_paras(doc)) == 3


def test_block_quote_comes_from_a_different_author():
    for a in C.AUTHORS + C.SPLIT["fresh"]:
        doc = MC.build(a, "block_quote", "paste")
        (q,) = _quote_paras(doc)
        own = C.META[a]["name"]
        assert f"({own}," not in q.text


def test_scripture_short_quotes_are_under_40_words():
    doc = MC.build("edwards", "scripture_short", "paste")
    quoted = [t for p in doc.paras for t, k in p.segs if k == QUOTATION]
    assert len(quoted) == 3
    for t in quoted:
        assert t.startswith('"') and t.endswith('"')
        assert len(t.split()) < 40
    assert not _quote_paras(doc)


def test_scripture_block_is_at_least_60_words():
    doc = MC.build("edwards", "scripture_block", "paste")
    (q,) = _quote_paras(doc)
    assert len(q.text.split()) >= 60


def test_block_quote_is_about_110_words():
    for a in C.AUTHORS + C.SPLIT["fresh"]:
        doc = MC.build(a, "block_quote", "paste")
        (q,) = _quote_paras(doc)
        assert 100 <= len(q.text.split()) <= 120, a


def test_discursive_notes_add_the_writers_own_sentence():
    doc = MC.build("edwards", "turabian_discursive_notes", "docx")
    assert len(doc.footnotes) == MC.N_NOTES
    for note, own in zip(doc.footnotes, C.DISCURSIVE_NOTES, strict=True):
        assert note.endswith(own)


def test_fresh_authors_have_five_files_never_in_parts_work():
    assert C.SPLIT["fresh"] == ["emerson", "thoreau", "franklin"]
    for a in C.SPLIT["fresh"]:
        files = MC.author_files(a)
        assert len(files) == 5
        assert a not in C.SPLIT["dev"] + C.SPLIT["holdout"]
        assert a not in C.AUTHORS
        assert a in C.META
    assert all("franklin" in f for f in MC.author_files("franklin"))
    for a in C.SPLIT["fresh"]:
        assert len(MC.baseline_texts(a)) == 4
        assert len(MC.probe(a)["paras"]) >= 5


def test_every_quote_variant_builds_for_every_author():
    for a in C.AUTHORS + C.SPLIT["fresh"]:
        for v in [*MC.QUOTE_VARIANTS, *MC.QUOTE_CONTROLS]:
            for mode in ("paste", "docx"):
                doc = MC.build(a, v, mode)
                text, kinds = MC.render_paste(doc, "\n\n", True)
                assert len(text) == len(kinds)


def _run():
    return _load("run")


def _hand_record():
    """Prose, then an indented two-line quote labelled ``quotation``, then
    prose again, as a plain paste."""
    body = (
        "The argument begins with a plain claim about habit and how a writer comes "
        "to hold one over many years of quiet practice at the desk. "
    ) * 6
    quote = (
        "    A long quotation from another writer that runs on for a good many words "
        "and so is the kind of block\n    a teacher would call a block quote here."
    )
    after = "The paper then goes on in its own words to say what follows from this. " * 4
    text = body.strip() + "\n\n" + quote + "\n\n" + after.strip()
    kinds = []
    lo = len(body.strip()) + 2
    for i, ch in enumerate(text):
        kinds.append("quotation" if lo <= i < lo + len(quote) and not ch.isspace() else "prose")
    return {
        "case_id": "x/block_quote/paste",
        "author": "x",
        "variant": "block_quote",
        "format": "MLA",
        "input": "paste",
        "text": text,
        "labels": MC.L.rle(kinds),
    }, quote


def test_measured_out_counts_what_the_cleaner_removes():
    R = _run()
    rec, quote = _hand_record()
    row = R.segment(rec, "off")
    assert row["measured_out"]["quotation"] == sum(not c.isspace() for c in quote)
    assert row["set_aside"].get("quotation", 0) == 0
    assert "quotation" in R.PART_KINDS
    assert row["measured_out"].get("prose", 0) < row["chars"]["prose"] * 0.5


def test_measured_out_and_hash_do_not_change_old_rows():
    R = _run()
    rec, _ = _hand_record()
    row = R.segment(rec, "off")
    assert "vector_sha256" not in row
    assert set(row["measured_out"]) <= set(row["chars"])


def test_vector_hash_is_stable_and_flag_aware():
    R = _run()
    rec, _ = _hand_record()
    a = R.segment(rec, "off", with_hash=True)["vector_sha256"]
    b = R.segment(rec, "off", with_hash=True)["vector_sha256"]
    assert a == b and len(a) == 64


def test_quotes_table_renders_share_measured_out():
    R = _run()
    cell = {"chars": 100, "measured_out": 40}
    summary = {
        "quotes": {
            "off": {"docx": {"block_quote": {"n_cases": 6, "quotation": cell, "prose": cell}}},
            "on": {"docx": {"block_quote": {"n_cases": 6, "quotation": cell, "prose": cell}}},
        },
        "reading": {
            "off": {"docx": {"block_quote": {"mean": 0.01}}},
            "on": {"docx": {"block_quote": {"mean": 0.02}}},
        },
    }
    out = R.quotes_table(summary)
    assert "block_quote" in out and "40% / 40%" in out and "+0.010 / +0.020" in out


def test_fresh_split_refuses_a_second_run(tmp_path, monkeypatch):
    R = _run()
    monkeypatch.setattr(R, "HERE", tmp_path)
    (tmp_path / "summary_fresh_quotes_after.json").write_text("{}")
    monkeypatch.setattr(sys, "argv", ["run.py", "--cases", "quotes", "--split", "fresh"])
    with pytest.raises(SystemExit) as e:
        R.main()
    assert "summary_fresh_quotes_after.json" in str(e.value)


def test_hashes_only_writes_only_hashes(tmp_path, monkeypatch, capsys):
    R = _run()
    rec, _ = _hand_record()
    rec["split"] = "fresh"
    monkeypatch.setattr(R, "HERE", tmp_path)
    monkeypatch.setattr(R, "load", lambda split, cases="": ({}, [rec]))
    monkeypatch.setattr(
        sys,
        "argv",
        ["run.py", "--cases", "quotes", "--split", "fresh", "--hashes-only", "--workers", "1"],
    )
    R.main()
    out = json.loads((tmp_path / "hashes_fresh_quotes_before.json").read_text())
    assert [(r["case_id"], r["flag"]) for r in out["rows"]] == [
        (rec["case_id"], "off"),
        (rec["case_id"], "on"),
    ]
    assert all(len(r["vector_sha256"]) == 64 for r in out["rows"])
    assert sorted(p.name for p in tmp_path.iterdir()) == ["hashes_fresh_quotes_before.json"]
    printed = capsys.readouterr().out
    assert "2" in printed and "deviation" not in printed
