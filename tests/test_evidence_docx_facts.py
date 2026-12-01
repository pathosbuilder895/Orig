"""Evidence shows a .docx read with fact lines as it showed the same text before.

A .docx read since fact lines were kept carries a line of U+001F and U+2007
before some paragraphs and ends with the .docx tag (``features.docx_facts``).
They are not the writer's words: every quoted passage, counted match, closing
sentence and set-aside preview shows exactly what it showed for the same
file's text without them, quotes are cut at the same place (the length limit
counts only those characters), and every offset still points into the stored
text the teacher's paper is kept as.
"""

from __future__ import annotations

from collections.abc import Iterator

from original import evidence as ev
from original.features.docx_facts import without_facts
from original.features.matter import DOCX_TAG, FACT_LINE, PAGE_MARK
from original.upload_utils import extract_text_from_bytes
from tests.test_docx_block_quotes import KJV, _docx_with, _paras
from tests.test_upload_structure import ENTRIES

# A sentence that runs from its paragraph into a Quote-style paragraph (a
# colon before a block quote) and, without the fact line between them, is
# just under the quote-length limit.
INTRO = (
    "In the eighth chapter of the letter to the church at Rome, in words that "
    "every reader of this course has met before and that the writer meant to "
    "comfort a frightened congregation, the apostle asks"
)
QUESTION = "Who shall separate us from the love of Christ?"


def _intro() -> str:
    """``INTRO`` padded so the sentence it opens is 350 characters without
    the fact line (and 365 with it)."""
    pad = ev.MAX_QUOTE_CHARS - 10 - len(INTRO) - len(":\n\n") - len(QUESTION)
    return INTRO + " and asks again" * (pad // len(" and asks again")) + ":"


def _texts(quote: str = KJV) -> tuple[str, str]:
    """(a .docx read with fact lines, the same text without them)."""
    paras = _paras()
    items = [(t, "body") for t in paras[:3]]
    items += [(_intro(), "body"), (quote, "quote_style")]
    items += [(t, "body") for t in paras[3:6]]
    # A list of sources set aside whatever the switch says, its first entry's
    # second line typed as an indented paragraph (a fact line inside the
    # set-aside stretch, within its preview's first 80 characters).
    items += [("Works Cited", "body"), (ENTRIES[0], "body"), (ENTRIES[1], "quote_manual")]
    items += [(e, "hanging") for e in ENTRIES[2:]]
    text = extract_text_from_bytes(_docx_with(items), "paper.docx")
    assert FACT_LINE.search(text) and text.endswith(DOCX_TAG)
    return text, without_facts(text)


def _strings(node, keys=("passage", "match", "preview")) -> Iterator[tuple[str, object]]:
    """Every shown string and clip flag in an evidence object, in order."""
    if isinstance(node, dict):
        for k in sorted(node):
            v = node[k]
            if k in keys or k in ("clipped_start", "clipped_end", "words"):
                yield k, v
            else:
                yield from _strings(v, keys)
    elif isinstance(node, list):
        for v in node:
            yield from _strings(v, keys)


def _offsets_hold(text: str, node) -> None:
    """Each quote's offsets point into ``text`` and name what is shown."""
    if isinstance(node, dict):
        if "passage_start" in node and "passage" in node:
            a, b = node["passage_start"], node["passage_end"]
            assert 0 <= a <= b <= len(text)
            assert node["passage"] == without_facts(text[a:b]).replace(PAGE_MARK, " ")
        if "preview" in node:
            a, b = node["start"], node["preview_end"]
            assert node["preview"] == without_facts(text[a:b]).replace(PAGE_MARK, " ")
        for v in node.values():
            _offsets_hold(text, v)
    elif isinstance(node, list):
        for v in node:
            _offsets_hold(text, v)


def _read(text: str, code: str) -> list[tuple]:
    reading = ev.read_paper(text, code)
    if reading is None or reading.places is None:
        return [reading and reading.value]
    quotes = [ev._quote(text, p, "this paper") for p in reading.places]
    _offsets_hold(text, quotes)
    return [reading.value, *[tuple(_strings(q)) for q in quotes]]


def test_every_habits_quotes_show_the_text_without_facts():
    text, plain = _texts()
    for code in ev.LOCATABLE:
        assert _read(text, code) == _read(plain, code), code


def test_the_quote_length_limit_counts_only_the_writers_text():
    # The question ends the sentence here, so it is whole without the fact
    # line (350 characters) and would be cut with it (365).
    text, plain = _texts(KJV.replace("Christ? shall", "Christ? Shall"))
    sentence = next(
        q
        for q in _read(plain, "mean_sentence_length")[1:]
        if dict(q)["passage"].startswith(INTRO)
    )
    assert len(dict(sentence)["passage"]) <= ev.MAX_QUOTE_CHARS
    assert dict(sentence)["clipped_end"] is False  # whole, as without the fact line
    assert sentence in _read(text, "mean_sentence_length")


def test_set_aside_previews_and_closing_sentences(monkeypatch):
    for switch in ("0", "1"):
        monkeypatch.setenv("MATTER_SPLITTER_ENABLED", switch)
        ev.engine_view.cache_clear()
        text, plain = _texts()
        got, want = ev.measured_coverage(text), ev.measured_coverage(plain)
        assert want["set_aside"], switch  # the long quotation is set aside
        assert list(_strings(got)) == list(_strings(want))
        assert got["set_aside_count"] == want["set_aside_count"]
        _offsets_hold(text, got)
        closing = ev.build_breakdown("arc_resolution_score", text, [("past paper 1", text)])
        expect = ev.build_breakdown("arc_resolution_score", plain, [("past paper 1", plain)])
        assert list(_strings(closing["closing"])) == list(_strings(expect["closing"]))
        _offsets_hold(text, closing["closing"])
    ev.engine_view.cache_clear()


def test_a_scored_docx_shows_the_same_passages_as_without_facts(
    live_client, store_reset, monkeypatch
):
    """Through the route with evidence on: a .docx with a colon before a
    Quote-style paragraph shows the passages of the same text without its
    fact lines and tag."""
    from tests.test_upload_structure import _paper

    monkeypatch.setenv("EVIDENCE_PASSAGES_ENABLED", "1")
    monkeypatch.setenv("PAPER_PROFILE_ENABLED", "0")
    text, plain = _texts()
    pasts = []
    for i in (1, 2, 3):
        paras = _paper(i)[:5000].split("\n\n")
        items = [(t, "body") for t in paras[:2]] + [("As the text says:", "body")]
        items += [(KJV, "quote_style")] + [(t, "body") for t in paras[2:]]
        pasts.append(extract_text_from_bytes(_docx_with(items), f"p{i}.docx"))
    out = []
    for sid, read in (("demo:ev_plain", without_facts), ("demo:ev_facts", lambda t: t)):
        for i, past in enumerate(pasts):
            r = live_client.post(
                f"/students/{sid}/baseline",
                json={"text": read(past), "provenance": "verified"},
            )
            assert r.status_code == 200, r.text[:300]
        r = live_client.post(f"/students/{sid}/score", json={"text": read(text), "submission_id": "s"})
        assert r.status_code == 200, r.text[:300]
        out.append(r.json()["evidence"])
    a, b = out
    shown = list(_strings(a))
    assert any(k == "passage" for k, _ in shown) and any(k == "preview" for k, _ in shown)
    assert list(_strings(b)) == shown
    _offsets_hold(text, b["measured"]["this_paper"])
    for feature in b["features"]:
        _offsets_hold(text, feature.get("this_paper", {}).get("examples", []))
