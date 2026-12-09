"""Evidence shows a .docx read with fact lines as it showed the same text before.

A .docx read since fact lines were kept carries a line of U+001F and U+2007
before some paragraphs and ends with the .docx tag (``features.docx_facts``).
They are not the writer's words: every quoted passage, counted match, closing
sentence and set-aside preview shows exactly what it showed for the same
file's text without them, quotes are cut at the same place (the length limit
counts only those characters), and every offset still points into the stored
text the teacher's paper is kept as. With the splitter on, a block quote the
facts reveal (``features.block_quotes``) is one more stretch set aside.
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
        q for q in _read(plain, "mean_sentence_length")[1:] if dict(q)["passage"].startswith(INTRO)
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
        _offsets_hold(text, got)
        if switch == "1":
            # With the splitter on, the Quote-style paragraph is a block quote
            # (features.block_quotes): one more stretch set aside, starting at
            # its own text, never at its fact line. The rest is as without.
            (quote,) = [s for s in got["set_aside"] if s["start"] == text.index(KJV)]
            assert quote["words"] == len(KJV.split())
            assert text[quote["start"] : quote["end"]] == KJV
            assert got["measured_words"] == want["measured_words"] - len(KJV.split())
            rest = [s for s in got["set_aside"] if s is not quote]
            got = {**got, "set_aside": rest, "set_aside_count": got["set_aside_count"] - 1}
        assert list(_strings(got)) == list(_strings(want))
        assert got["set_aside_count"] == want["set_aside_count"]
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
        for past in pasts:
            r = live_client.post(
                f"/students/{sid}/baseline",
                json={"text": read(past), "provenance": "verified"},
            )
            assert r.status_code == 200, r.text[:300]
        r = live_client.post(
            f"/students/{sid}/score", json={"text": read(text), "submission_id": "s"}
        )
        assert r.status_code == 200, r.text[:300]
        out.append(r.json()["evidence"])
    a, b = out
    shown = list(_strings(a))
    assert any(k == "passage" for k, _ in shown) and any(k == "preview" for k, _ in shown)
    assert list(_strings(b)) == shown
    _offsets_hold(text, b["measured"]["this_paper"])
    for feature in b["features"]:
        _offsets_hold(text, feature.get("this_paper", {}).get("examples", []))


# ── The counted words are marked where they are without facts ───────────────


def _old_md_quote(q):
    """``evidence._md_quote`` before fact lines existed (the reference)."""
    a, b, p = (
        q["match_start"] - q["passage_start"],
        q["match_end"] - q["passage_start"],
        q["passage"],
    )
    whole = a == 0 and b == len(p)
    body = p if ("words" in q or whole) else f"{p[:a]}**{p[a:b]}**{p[b:]}"
    body = " ".join(body.split()).replace("|", "\\|")
    lead = "… " if q["clipped_start"] else ""
    tail = " …" if q["clipped_end"] else ""
    extra = f" ({q['words']} words)" if "words" in q else ""
    if q.get("crosses_set_aside"):
        extra += " (as Original read it, this runs across text it set aside)"
    return f"{lead}“{body}”{tail}{extra} \u2014 *{q['paper']}*, chars {q['start']}–{q['end']}"


def _old_html_quote(q):
    """``evidence._html_quote`` before fact lines existed (the reference)."""
    import html

    a, b, p = (
        q["match_start"] - q["passage_start"],
        q["match_end"] - q["passage_start"],
        q["passage"],
    )
    if "words" in q or (a == 0 and b == len(p)):
        inner = html.escape(p)
        extra = f" <small>({q['words']} words)</small>" if "words" in q else ""
    else:
        inner = f"{html.escape(p[:a])}<mark>{html.escape(p[a:b])}</mark>{html.escape(p[b:])}"
        extra = ""
    lead = "… " if q["clipped_start"] else ""
    tail = " …" if q["clipped_end"] else ""
    return (
        f"<blockquote>{lead}{inner}{tail}{extra}<br><small>{html.escape(q['paper'])}, "
        f"chars {q['start']}–{q['end']}</small></blockquote>"
    )


def _quote_pairs(quote: str = KJV) -> list[tuple[dict, dict]]:
    text, plain = _texts(quote)
    pairs = []
    for code in ev.LOCATABLE:
        got, want = ev.read_paper(text, code), ev.read_paper(plain, code)
        if got is None or got.places is None:
            continue
        for a, b in zip(got.places, want.places, strict=True):
            pairs.append((ev._quote(text, a, "this paper"), ev._quote(plain, b, "this paper")))
    return pairs


#: A comma one fact line (15 characters) after the counted comma after "Who".
WE = (
    "Who, then shall we, go home to? Shall tribulation, or distress, or "
    "persecution, or famine, or nakedness, or peril, or sword?"
)


def test_no_counted_part_is_marked_on_other_characters_than_without_facts():
    """Every quote of the three fixtures is marked where the text without
    facts marks it, or not at all; by the Markdown and HTML renderers too.
    Only a quote with a copy of its counted words one fact line away is left
    unmarked (the "we," witness)."""
    fixtures = (KJV, KJV.replace("Christ? shall", "Christ? Shall"), WE)
    pairs = [pair for quote in fixtures for pair in _quote_pairs(quote)]
    assert len(pairs) > 1300
    shifted = unmarked = 0
    for got, want in pairs:
        raw = (got["match_start"] - got["passage_start"], got["match_end"] - got["passage_start"])
        span = ev._mark_at(want)
        assert span is not None
        mark = ev._mark_at(got)
        assert mark in (span, None)
        unmarked += mark is None
        shifted += mark is not None and raw != mark
        if mark is not None:
            assert (
                ev._md_quote(got).rsplit(", chars ", 1)[0]
                == ev._md_quote(want).rsplit(", chars ", 1)[0]
            )
            assert (
                ev._html_quote(got).rsplit("chars ", 1)[0]
                == ev._html_quote(want).rsplit("chars ", 1)[0]
            )
    assert shifted >= 20  # the shifted places really are found
    assert unmarked == 1  # the "we," comma: two candidates, so nothing is marked


def test_a_copy_of_the_counted_words_one_fact_line_away_is_never_marked():
    """Fact lines shift the offsets by whole fact lines only: a comma a few
    characters after the counted one is not taken for it, and when a copy
    sits exactly one fact line away nothing is marked."""
    p = "As he says:\n\nWho, then, shall part us, now?"
    t = p.index(", then")
    lost = ev.FACT_LINE_CHARS
    q = {
        "passage": p,
        "match": ",",
        "passage_start": 100,
        "passage_end": 100 + len(p) + lost,
        "match_start": 100 + t + lost,
        "match_end": 100 + t + lost + 1,
    }
    assert p.rfind(",", 0, t + lost + 1) != t  # a plain search backwards would mark another comma
    assert ev._mark_at(q) == (t, t + 1)
    assert ev._mark_at({**q, "passage_end": 100 + len(p)}) is None  # lost nothing: not moved
    assert (
        ev._mark_at({**q, "match_start": q["match_start"] + 1, "match_end": q["match_end"] + 1})
        is None
    )
    # Offsets that cannot name the counted words are never marked.
    for bad in (
        {"match": ""},  # nothing counted
        {"match_start": 99, "match_end": 100},  # before the passage
        {"match_end": q["match_start"]},  # a span shorter than the words
        {"match_end": q["match_end"] + 1},  # not whole fact lines inside it
    ):
        assert ev._mark_at({**q, **bad}) is None, bad
    whole = {**q, "match": p, "match_start": 100, "match_end": 100 + len(p) + lost}
    assert ev._mark_at(whole) == (0, len(p))
    # "we," sits exactly one fact line after "Who,": either could be the counted comma.
    we = "As he says:\n\nWho, then shall we, go home?"
    t = we.index(", then")
    assert we[t + lost] == ","
    q = {**q, "passage": we, "passage_end": 100 + len(we) + lost}
    assert ev._mark_at(q) is None
    assert ev._mark_at({**q, "passage_end": 100 + len(we)}) == (t + lost, t + lost + 1)


def test_a_text_without_facts_renders_exactly_as_before(monkeypatch):
    from tests.test_evidence import EDGE, LONG_SENTENCE, PLAIN, QUOTE_GAP

    feats = [
        {"code": c, "submission_value": 0.7, "baseline_value": 0.4, "delta": 0.3}
        for c in ev.LOCATABLE
    ]
    seen = 0
    for text in (EDGE, LONG_SENTENCE, QUOTE_GAP, *PLAIN, _texts()[1]):
        evidence = ev.build_evidence(feats, text, [("past paper 1", PLAIN[0])], top_n=len(feats))
        for feature in evidence["features"]:
            for side in ("this_paper", "past_papers"):
                for q in feature.get(side, {}).get("examples", []):
                    a = q["match_start"] - q["passage_start"]
                    assert ev._mark_at(q) == (a, a + len(q["match"]))
                    assert ev._md_quote(q) == _old_md_quote(q)
                    assert ev._html_quote(q) == _old_html_quote(q)
                    seen += 1
        md, page = ev.render_markdown("s", evidence, None), ev.render_html("s", evidence, None)
        with monkeypatch.context() as m:
            m.setattr(ev, "_md_quote", _old_md_quote)
            m.setattr(ev, "_html_quote", _old_html_quote)
            assert ev.render_markdown("s", evidence, None) == md
            assert ev.render_html("s", evidence, None) == page
    assert seen > 100
