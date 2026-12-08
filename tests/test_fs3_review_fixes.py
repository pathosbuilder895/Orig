"""Review fixes for FEATURE_SET=3 (PR 398).

1. The genre label is computed with the old text handling. Citation data
   built under FEATURE_SET=3 (where "John 3:16" and "20,000" are no longer
   read as footnote marks) must not reach the genre rules, so the label is
   identical under FEATURE_SET=1 and FEATURE_SET=3.
2. The fs3 bounds table is read on first fs3 use, not at import, so a broken
   ``norm_bounds_fs3.json`` cannot break v1 extraction.
"""

from __future__ import annotations

import pytest

from original.context import resolvers
from original.features import feature_flags as ff
from original.features import norm_v3, pipeline
from original.features.preprocess import preprocess

# Chapter:verse references and thousands separators: footnote marks under the
# old handling, plain numbers under fs3. Signal verbs and long sentences put
# the old rules on the citation-density branch, so the count decides the label.
GENRE_TEXT = (
    "As Paul argues in John 3:16, the gift was given to 20,000 people. Smith argues "
    "that 1,500 readers agree, and Jones notes 3:4 too; Brown observes that 12,000 "
    "followers in Acts 2:38 heard it. Scholars contend that 4:12 and 5:1 mean what "
    "they say, and Wright claims 6:23 settles 40,000 doubts. "
) * 3

MODES = ["off", "shadow", "on"]


def _citations(measurement: str):
    with ff.measuring(measurement):
        return preprocess(GENRE_TEXT)[1]


def test_witness_fs3_citation_data_differs():
    """The text exercises the fault: its footnote count moves under fs3."""
    v1 = _citations("v1")
    fs3 = _citations("fs3")
    assert v1.footnote_marker_count > 0
    assert fs3.footnote_marker_count != v1.footnote_marker_count


@pytest.mark.parametrize("mode", MODES)
def test_witness_old_path_moves_label(monkeypatch, mode):
    """Before the fix, resolve_genre ran the rules on the fs3 citation data
    inside without_text_v3. That path gives a different result, so the tests
    below would fail on the old code."""
    monkeypatch.setenv("GENRE_RESOLVER_V2", mode)
    with ff.measuring("v1"):
        want = resolvers.resolve_genre(GENRE_TEXT, _citations("v1"))
    with ff.measuring("fs3"), ff.without_text_v3():
        old = resolvers._resolve_genre(GENRE_TEXT, _citations("fs3"))
    assert old != want


@pytest.mark.parametrize("mode", MODES)
def test_resolve_genre_same_under_fs1_and_fs3_with_citation_data(monkeypatch, mode):
    monkeypatch.setenv("GENRE_RESOLVER_V2", mode)
    monkeypatch.setenv("FEATURE_SET", "1")
    want = resolvers.resolve_genre(GENRE_TEXT, preprocess(GENRE_TEXT)[1])
    monkeypatch.setenv("FEATURE_SET", "3")
    got = resolvers.resolve_genre(GENRE_TEXT, preprocess(GENRE_TEXT)[1])
    assert got == want


@pytest.mark.parametrize("mode", MODES)
def test_resolve_genre_same_under_fs1_and_fs3_without_citation_data(monkeypatch, mode):
    monkeypatch.setenv("GENRE_RESOLVER_V2", mode)
    monkeypatch.setenv("FEATURE_SET", "1")
    want = resolvers.resolve_genre(GENRE_TEXT)
    monkeypatch.setenv("FEATURE_SET", "3")
    assert resolvers.resolve_genre(GENRE_TEXT) == want


@pytest.mark.parametrize("mode", MODES)
def test_run_resolvers_genre_same_under_fs1_and_fs3(monkeypatch, mode):
    """The orchestrator builds citation data once under the measurement in
    force and hands it to resolve_genre: the path the review found."""
    monkeypatch.setenv("GENRE_RESOLVER_V2", mode)
    monkeypatch.setenv("FEATURE_SET", "1")
    want = resolvers.run_resolvers(GENRE_TEXT, [])["genre"]
    monkeypatch.setenv("FEATURE_SET", "3")
    got = resolvers.run_resolvers(GENRE_TEXT, [])["genre"]
    assert got == want


def test_citations_resolver_still_follows_fs3(monkeypatch):
    """Only the genre label is pinned to the old handling; the citation
    resolver keeps reading the measurement in force."""
    monkeypatch.setenv("FEATURE_SET", "1")
    v1 = resolvers.run_resolvers(GENRE_TEXT, [])["citations"]
    monkeypatch.setenv("FEATURE_SET", "3")
    fs3 = resolvers.run_resolvers(GENRE_TEXT, [])["citations"]
    assert v1 != fs3


# ── Lazy fs3 bounds ─────────────────────────────────────────────────────────

TEXT = (
    "The argument begins with a claim about grace. It is not obvious, and yet it "
    "matters. Paul writes to a church in trouble; he does not soften the point.\n\n"
    "Second, the letter turns to practice. What should the reader do? The answer "
    "is patient, careful and plain, though some will find it hard to accept.\n\n"
    "Finally, the conclusion returns to the opening claim and states it again."
)


def _drop_patched_table(monkeypatch):
    # A monkeypatch elsewhere may leave the table as a plain module attribute,
    # which would shadow the lazy load.
    if "NORM_BOUNDS_V3" in vars(norm_v3):
        monkeypatch.delitem(vars(norm_v3), "NORM_BOUNDS_V3")


@pytest.fixture
def broken_bounds(tmp_path, monkeypatch):
    path = tmp_path / "norm_bounds_fs3.json"
    path.write_text('{"schema": 1, "measurement": "fs3", "bounds": {')
    monkeypatch.setattr(norm_v3, "DATA_PATH", path)
    monkeypatch.setattr(norm_v3, "_CACHE", None)
    _drop_patched_table(monkeypatch)
    return path


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_v1_and_fs2_extraction_ignore_a_broken_table(broken_bounds, measurement):
    with ff.measuring(measurement):
        feats = pipeline.extract_features(TEXT)
    assert feats
    assert norm_v3._CACHE is None, "the fs3 table was read outside fs3"


def test_fs3_extraction_raises_a_clear_error(broken_bounds):
    with ff.measuring("fs3"), pytest.raises(ValueError, match="fs3 bounds file"):
        pipeline.extract_features(TEXT)


def test_public_functions_raise_on_a_broken_table(broken_bounds):
    code = "burstiness"
    assert norm_v3.bounds_for(code, False) == pipeline.NORM_BOUNDS[code]
    with ff.measuring("v1"):
        assert norm_v3.bounds(code) == pipeline.NORM_BOUNDS[code]
    with pytest.raises(ValueError, match=str(broken_bounds.name)):
        norm_v3.bounds_digest()
    with pytest.raises(ValueError, match="fs3 bounds file"):
        norm_v3.bounds_for(code, True)
    with ff.measuring("fs3"), pytest.raises(ValueError, match="fs3 bounds file"):
        norm_v3.bounds(code)


def test_table_is_read_once_and_cached(monkeypatch):
    monkeypatch.setattr(norm_v3, "_CACHE", None)
    _drop_patched_table(monkeypatch)
    calls = []
    real = norm_v3.load

    def counting(path=norm_v3.DATA_PATH):
        calls.append(path)
        return real(path)

    monkeypatch.setattr(norm_v3, "load", counting)
    first = norm_v3.NORM_BOUNDS_V3
    norm_v3.bounds_digest()
    assert norm_v3.NORM_BOUNDS_V3 is first
    assert norm_v3.PROVENANCE
    assert len(calls) == 1
