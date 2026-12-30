"""The writer fingerprint beside the class reading (WRITER_FINGERPRINT).

What these pin:
* off by default, and off reads, stores and adds nothing;
* the class reading's own answer and total are the same with it and without it;
* no folder, no packages or a different model: nothing computed, nothing raised;
* made once per past paper, kept in that paper's rule D row, redone for another model;
* shadow only logs; on adds a block for staff that says it does not count.
"""

from __future__ import annotations

import json
import sys
from types import SimpleNamespace

import numpy as np
import pytest

from original import class_reading as cr
from original import writer_fingerprint as wf
from original.rule_d.core import text_sha256
from tests.test_class_reading import Repo, World, _observe, _state, klass  # noqa: F401
from tests.test_classmates import _canon, _score

SIZE = 512


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(wf, "_loaded", {})
    monkeypatch.delenv(wf.FLAG, raising=False)
    monkeypatch.delenv(wf.DIR, raising=False)


def fake(text):
    """Stands in for the model: the same text always gives the same direction."""
    v = np.random.default_rng([ord(c) for c in text[:40]]).standard_normal(SIZE)
    return v / np.linalg.norm(v)


def test_off_unless_asked_and_a_typo_is_off(monkeypatch):
    assert wf.mode() == "off"
    for raw, want in (("on", "on"), (" Shadow ", "shadow"), ("1", "off"), ("", "off")):
        monkeypatch.setenv(wf.FLAG, raw)
        assert wf.mode() == want


def test_the_committed_numbers_are_in_order():
    s = wf.spec()
    assert set(s["weights"]) == {*cr.VIEWS, wf.KEY}
    assert sum(s["weights"].values()) == pytest.approx(1, abs=0.01)
    assert [n for n, _, _ in s["lines"]] == [8, 12, 24]
    assert all(low <= high for _, low, high in s["lines"])
    assert len(s["check"]["vector"]) == SIZE
    for n, low, high in s["lines"]:
        assert wf.lines_for(n) == pytest.approx((low, high))
    assert wf.lines_for(60) == wf.lines_for(24)


# ── loading ──────────────────────────────────────────────────────────────────


def _install(monkeypatch, folder, out):
    """Fake packages and a folder whose model gives every piece the row ``out``."""
    runs = []

    class Session:
        def __init__(self, path, options, providers):
            assert path.endswith("model.onnx") and options.intra_op_num_threads == 1

        def run(self, _, feed):
            runs.append(feed)
            return [np.tile(out, (len(feed["input_ids"]), 1))]

    class Tokenizer:
        @staticmethod
        def from_file(path):
            return Tokenizer()

        def no_truncation(self): ...

        def no_padding(self): ...

        def encode(self, text, add_special_tokens):
            return SimpleNamespace(ids=[7] * len(text.split()))

    monkeypatch.setitem(
        sys.modules,
        "onnxruntime",
        SimpleNamespace(SessionOptions=SimpleNamespace, InferenceSession=Session),
    )
    monkeypatch.setitem(sys.modules, "tokenizers", SimpleNamespace(Tokenizer=Tokenizer))
    np.savez(folder / "head.npz", weight=np.eye(len(out)), bias=np.zeros(len(out)))
    monkeypatch.setenv(wf.DIR, str(folder))
    return runs


def test_no_folder_or_a_broken_one_means_no_model(monkeypatch, tmp_path, caplog):
    assert wf.model() is None
    assert wf.model() is None
    assert sum(wf.DIR in m for m in caplog.messages) == 1  # said once
    monkeypatch.setenv(wf.DIR, str(tmp_path / "missing"))
    assert wf.model() is None


def test_only_the_measured_model_is_used(monkeypatch, tmp_path, caplog):
    right = np.asarray(wf.spec()["check"]["vector"])
    _install(monkeypatch, tmp_path, right)
    found = wf.model()
    assert found is not None and wf.model() is found
    monkeypatch.setattr(wf, "_loaded", {})
    _install(monkeypatch, tmp_path, -right)
    assert wf.model() is None
    assert any("not the measured model" in m for m in caplog.messages)


def test_a_paper_is_cut_into_pieces_as_it_was_in_the_study(monkeypatch, tmp_path):
    runs = _install(monkeypatch, tmp_path, np.asarray(wf.spec()["check"]["vector"]))
    use = wf.model()

    def pieces(words):
        runs.clear()
        values = use("word " * words)
        assert np.linalg.norm(values) == pytest.approx(1)
        masks = [row.sum() - 2 for feed in runs for row in feed["attention_mask"]]
        return [int(m) for m in masks]

    assert pieces(0) == [0]
    assert pieces(5) == [5]  # a lone short piece stays
    assert pieces(32 + 15) == [32]  # a short tail goes
    assert pieces(32 + 16) == [32, 16]
    assert len(pieces(32 * (wf.MAX_PIECES + 40))) == wf.MAX_PIECES
    assert all(len(feed["input_ids"]) <= wf.BATCH for feed in runs)
    first = runs[0]["input_ids"][0]
    assert first[0] == wf.BOS and first[-1] == wf.EOS


def test_page_marks_do_not_change_a_fingerprint():
    seen = []

    def use(text):
        seen.append(text)
        return fake(text)

    values = wf.of_text("one\n\x1f\ntwo", use)
    assert len(values) == SIZE and "\x1f" not in seen[0] and "two" in seen[0]


# ── the reading ──────────────────────────────────────────────────────────────


def _with(paper, v):
    return cr.Paper(
        paper.char, paper.masked, paper.vector, paper.same_assignment, paper.words, list(v)
    )


@pytest.mark.parametrize("topic", [False, True])
def test_todays_reading_is_the_same_to_the_last_digit(topic):
    world, rng = World(), np.random.default_rng(1)
    style = rng.standard_normal((16, SIZE))

    def paper(w, on_task=False):
        return world.paper(w, on_task), style[w] + 0.6 * rng.standard_normal(SIZE)

    past = [paper(0) for _ in range(4)]
    mates = [[paper(w) for _ in range(3)] + [paper(w, True)] * topic for w in range(2, 16)]
    seen = []
    for author in (0, 1):
        new = paper(author, topic)
        plain = cr.read(new[0], [p for p, _ in past], [[p for p, _ in m] for m in mates])
        four = cr.read(
            _with(*new), [_with(*p) for p in past], [[_with(*p) for p in m] for m in mates]
        )
        assert (four.values, four.closer, four.total) == (plain.values, plain.closer, plain.total)
        assert four.own_totals == plain.own_totals and len(four.own_fourth) == 14 * topic
        assert plain.fourth == {} and plain.own_fourth == ()
        seen.append((four.fourth[wf.KEY], wf.total(four.fourth)))
    assert seen[0][0] > seen[1][0] and seen[0][1] > seen[1][1]
    assert seen[0][1] >= wf.lines_for(14)[1]


def test_the_block_says_it_does_not_count_and_holds_back_on_a_class_shift():
    all_ = lambda x: dict.fromkeys(wf.spec()["weights"], x)  # noqa: E731
    say = lambda x, own=(): wf.block(all_(x), own, 24, cr.too_many_moved)  # noqa: E731
    low, high = wf.lines_for(24)
    assert say(9)["reading"] == "like" and say(-9)["reading"] == "less_like"
    assert say((low + high) / 2 + 1e-6)["reading"] in ("cant_tell", "like")
    held = say(-9, [all_(-9)] * 6)
    assert held["reading"] == "cant_tell" and held["summary"] == wf.SUMMARIES["held"]
    assert say(-9, [all_(9)] * 6)["reading"] == "less_like"
    assert say(9)["counts"] is False
    for words in (*wf.SUMMARIES.values(), wf.NOTE):
        assert "%" not in words and "fingerprint" not in words.lower()


def _observing(monkeypatch, use, **kw):
    real = cr.observe_for
    with monkeypatch.context() as m:
        m.setattr(cr, "observe_for", lambda **k: real(**k, load_fingerprint=lambda: use))
        return _observe(**kw)


def test_todays_reading_survives_a_failing_store_or_sum(monkeypatch):
    plain = _observe()

    class Full(Repo):
        def put_rule_d_profile(self, sid, sha, prof):
            if wf.KEY in prof:
                raise OSError("disk full")
            super().put_rule_d_profile(sid, sha, prof)

    assert _observing(monkeypatch, fake, repo=Full()) == plain
    monkeypatch.setattr(wf, "MAX_NEW", 99)
    odd = iter(range(1, 999))  # every paper a different length: they can't be stacked
    assert _observing(monkeypatch, lambda t: np.ones(next(odd))) == plain


def test_a_paper_removed_while_it_is_read_leaves_no_row():
    repo, me = Repo(), _state("ws:me", 1)
    sha = text_sha256(me.samples[0].text)
    assert wf.ensure(repo, me, [{"sha": sha}], fake) == 0 and not repo.rows


def test_a_request_reads_a_limited_number_of_past_papers(monkeypatch):
    monkeypatch.setattr(wf, "MAX_NEW", 20)
    repo, asked = Repo(), []

    def use(text):
        asked.append(text)
        return fake(text)

    first, _ = _observing(monkeypatch, use, repo=repo)
    assert wf.KEY not in first and len(asked) == 21  # 20 past papers and the new one
    second, _ = _observing(monkeypatch, use, repo=repo)
    assert wf.KEY in second and len(asked) == 3 * (cr.MIN_CLASSMATES + 1) + 2


def test_the_model_is_not_loaded_below_the_floors():
    block, _ = cr.observe_for(
        repo=Repo(),
        state=_state("ws:me"),
        sources=None,
        text="too short",
        vector=None,
        assignment="",
        measurement="v1",
        peer_states=[],
        sources_of=lambda *a: None,
        feature_fn=None,
        load_fingerprint=lambda: pytest.fail("loaded"),
    )
    assert block["status"] == "inconclusive"


def test_past_papers_are_read_once_and_again_for_another_model(monkeypatch):
    monkeypatch.setattr(wf, "MAX_NEW", 99)
    repo, asked = Repo(), []

    def use(text):
        asked.append(text)
        return fake(text)

    def observe():
        real = cr.observe_for
        monkeypatch.setattr(
            cr, "observe_for", lambda **kw: real(**kw, load_fingerprint=lambda: use)
        )
        out = _observe(repo=repo)
        monkeypatch.setattr(cr, "observe_for", real)
        return out

    papers = 3 * (cr.MIN_CLASSMATES + 1)
    plain, t0 = _observe()
    block, t1 = observe()
    second = block.pop(wf.KEY)
    assert (block, t0) == (plain, t1) and second["counts"] is False
    assert len(asked) == papers + 1  # every past paper, and the new one
    observe()
    assert len(asked) == papers + 2  # only the new one again

    def breaks(text):
        raise RuntimeError("no")

    assert wf.of_text("a paper", breaks) is None
    me = _state("ws:me")
    assert wf.ensure(Repo(), me, [{"sha": text_sha256(me.samples[0].text)}], breaks) == 0
    monkeypatch.setitem(wf.spec(), "model", "another")
    observe()
    assert len(asked) == 2 * papers + 3
    row = next(iter(repo.rows["ws:me"].values()))
    assert row[wf.KEY]["model"] == "another" and json.dumps(row[wf.KEY])


def test_a_profile_without_its_paper_is_left_alone():
    state, repo = _state("ws:me", 1), Repo()
    assert wf.ensure(repo, state, [{"sha": "gone"}], fake) == 0 and not repo.rows


# ── the routes ───────────────────────────────────────────────────────────────


def test_route_off_shadow_on(klass, monkeypatch, caplog):  # noqa: F811
    client, new = klass
    monkeypatch.setenv(cr.FLAG, "on")
    monkeypatch.setattr(wf, "model", lambda: pytest.fail("off must not load a model"))
    off = _score(client, "cr_alice", new, 1).json()
    assert wf.KEY not in off["evidence"][cr.EVIDENCE_KEY]

    monkeypatch.setattr(wf, "model", lambda: fake)
    monkeypatch.setenv(wf.FLAG, "shadow")
    with caplog.at_level("INFO"):
        shadow = _score(client, "cr_alice", new, 1).json()
    assert _canon(shadow) == _canon(off)
    line = next(m for m in caplog.messages if m.startswith("writer_fingerprint "))
    assert "mode=shadow reading=" in line and "cr_" not in line and "total=-" not in line

    monkeypatch.setenv(wf.FLAG, "on")
    on = _score(client, "cr_alice", new, 1).json()
    second = on["evidence"][cr.EVIDENCE_KEY].pop(wf.KEY)
    assert set(second) == {"reading", "summary", "counts", "note"}
    assert _canon(on) == _canon(off)

    # No model on this server: today's reading, unchanged.
    monkeypatch.setattr(wf, "model", lambda: None)
    caplog.clear()
    with caplog.at_level("INFO"):
        assert _canon(_score(client, "cr_alice", new, 1).json()) == _canon(off)
    assert any(
        m.startswith("writer_fingerprint mode=on reading=- total=-") for m in caplog.messages
    )


@pytest.mark.parametrize("flag,use,made", [("off", fake, 0), ("on", None, 0), ("on", fake, 3)])
def test_adding_a_paper_makes_its_fingerprint_only_when_on(klass, monkeypatch, flag, use, made):  # noqa: F811
    from original.routers import students_baseline as sb

    monkeypatch.setenv(cr.FLAG, "shadow")
    monkeypatch.setenv(wf.FLAG, flag)
    monkeypatch.setattr(wf, "model", lambda: use)
    repo = sb._repo()
    sid = next(s.student_id for s in repo.all_states() if s.student_id.endswith("cr_alice"))
    sb._sync_rule_d(sid)
    rows = repo.get_rule_d_profiles(sid).values()
    assert len(rows) == 3 and sum(wf.stored(r) is not None for r in rows) == made


def test_teacher_page_shows_it_only_when_sent():
    from pathlib import Path

    js = (Path(__file__).parents[1] / "demo/original/js/class-reading.js").read_text("utf-8")
    assert "var f = b.fingerprint;" in js and "isObj(f) && typeof f.summary === 'string'" in js
