"""Gate G9P (band rates on the committed proxy calibration set) and the
manifest it reads. See validation/proxy_bands/README.md."""

from __future__ import annotations

import json
import os

import pytest

from validation import calibration_gate
from validation.calibration_gate import evaluate_g9p_proxy_bands
from validation.proxy_bands import build_manifest


def _rec(kind, action, writer="w0", dev=0.5, pool="p"):
    return {"kind": kind, "action": action, "writer": writer, "deviation_score": dev, "pool": pool}


def _records(n_own, own_flagged, n_other, other_flagged, writers=10):
    out = [
        _rec(
            "own",
            "schedule_conversation" if i < own_flagged else "no_action",
            f"w{i % writers}",
            0.3,
        )
        for i in range(n_own)
    ]
    out += [
        _rec(
            "other",
            "schedule_conversation" if i < other_flagged else "no_action",
            f"w{i % writers}",
            0.7,
        )
        for i in range(n_other)
    ]
    return out


class TestEvaluateG9P:
    def test_passes_when_both_legs_clear_their_bars(self):
        r = evaluate_g9p_proxy_bands(_records(80, 0, 80, 60))
        assert r.verdict == "pass" and r.name == "G9P"
        assert r.detail["honest"]["decidable"] == "below"
        assert r.detail["catch"]["decidable"] == "above"

    def test_fails_when_other_writers_mostly_read_as_their_own(self):
        r = evaluate_g9p_proxy_bands(_records(80, 0, 80, 10))
        assert r.verdict == "fail"
        assert r.detail["other_read_as_no_action"] == pytest.approx(70 / 80)

    def test_fails_on_honest_false_alarms_even_with_a_good_catch(self):
        assert evaluate_g9p_proxy_bands(_records(80, 20, 80, 70)).verdict == "fail"

    def test_thin_set_never_passes(self):
        # 3 writers: both legs decidable, still not a pass.
        r = evaluate_g9p_proxy_bands(_records(80, 0, 80, 70, writers=3))
        assert r.verdict == "uninformative" and r.detail["thin"]

    def test_ai_rows_are_reported_and_carry_no_criterion(self):
        recs = _records(80, 0, 80, 60) + [_rec("ai", "no_action", "w1", 0.2) for _ in range(20)]
        r = evaluate_g9p_proxy_bands(recs)
        assert r.verdict == "pass"
        assert r.detail["bands"]["ai"]["no_action"]["in_band"] == 1.0
        assert r.detail["auc"]["ai_vs_own_same_writers"] == 0.0

    def test_verdict_reads_the_holdout_split_only(self):
        hold = [dict(r, split="holdout") for r in _records(80, 0, 80, 60)]
        # Derivation writers would fail the catch leg; the verdict ignores them.
        der = [dict(r, split="derivation") for r in _records(80, 0, 80, 5)]
        r = evaluate_g9p_proxy_bands(hold + der)
        assert r.verdict == "pass" and r.detail["verdict_split"] == "holdout"
        assert r.detail["per_split"]["derivation"]["other"]["n"] == 80
        assert evaluate_g9p_proxy_bands(hold + der, verdict_split=None).verdict == "fail"

    def test_unknown_action_is_machinery(self):
        with pytest.raises(ValueError):
            evaluate_g9p_proxy_bands([_rec("own", "accuse")])

    def test_auc_counts_ties_as_half(self):
        assert calibration_gate._g9p_auc([0.5], [0.5]) == 0.5
        assert calibration_gate._g9p_auc([0.1, 0.2], [0.9]) == 1.0


class TestManifest:
    def test_committed_manifest_is_what_the_builder_makes(self):
        committed = json.loads(build_manifest.OUT.read_text(encoding="utf-8"))
        assert committed == build_manifest.build()

    def test_manifest_holds_no_student_writing_and_hashes_match(self):
        m = calibration_gate._load_g9p_manifest(build_manifest.OUT)
        assert m["student_writing"] is False
        assert all(not rel.startswith("validation/student_bands") for rel in m["sha256"])

    def test_no_text_is_both_a_past_paper_and_a_trial(self):
        m = json.loads(build_manifest.OUT.read_text(encoding="utf-8"))
        past = {rel for w in m["writers"].values() for rel in w["past"]}
        assert not past & {t["paper"] for t in m["trials"]}

    def test_other_writer_trials_name_a_different_writer(self):
        m = json.loads(build_manifest.OUT.read_text(encoding="utf-8"))
        for t in m["trials"]:
            assert (t["by"] == t["writer"]) == (t["kind"] == "own")

    def test_writer_ids_and_splits_match_the_habit_weights_split(self):
        # The habit-weights work fits on these; they must never be holdout.
        m = json.loads(build_manifest.OUT.read_text(encoding="utf-8"))
        for w in ("rj_00b941", "rj_071975", "rj_f0932e", "seminary_06", "seminary_11"):
            assert m["writers"][w]["split"] == "derivation"
        for w in ("seminary_07", "seminary_10"):
            assert m["writers"][w]["split"] == "holdout"
        for t in m["trials"]:
            if t["kind"] == "ai":
                n = int(t["paper"].rsplit("_", 1)[1][:3])
                assert (n >= 11) == (m["writers"][t["writer"]]["split"] == "holdout")
            if t["kind"] == "other":
                assert m["writers"][t["writer"]]["split"] == m["writers"][t["by"]]["split"]

    def test_own_papers_are_not_drafts_of_a_past_paper(self):
        m = json.loads(build_manifest.OUT.read_text(encoding="utf-8"))
        for t in m["trials"]:
            if t["kind"] == "own":
                for p in m["writers"][t["writer"]]["past"]:
                    assert (
                        build_manifest.overlap(t["paper"], p) <= build_manifest.MAX_SHINGLE_OVERLAP
                    )

    @pytest.mark.parametrize(
        "mutate, match",
        [
            (lambda m: m["trials"][0].update(kind="mystery"), "unknown kind"),
            (lambda m: m["trials"][0].update(by="someone_else"), "does not match"),
            (lambda m: m["sha256"].pop(m["trials"][0]["paper"]), "without a sha256"),
        ],
    )
    def test_malformed_manifest_is_refused(self, tmp_path, mutate, match):
        m = json.loads(build_manifest.OUT.read_text(encoding="utf-8"))
        assert m["trials"][0]["kind"] == "own"
        mutate(m)
        p = tmp_path / "manifest.json"
        p.write_text(json.dumps(m))
        with pytest.raises(ValueError, match=match):
            calibration_gate._load_g9p_manifest(p)

    def test_changed_source_file_is_refused(self, tmp_path):
        m = json.loads(build_manifest.OUT.read_text(encoding="utf-8"))
        rel = next(iter(m["sha256"]))
        m["sha256"][rel] = "0" * 64
        p = tmp_path / "manifest.json"
        p.write_text(json.dumps(m))
        with pytest.raises(ValueError, match="changed"):
            calibration_gate._load_g9p_manifest(p)


class _Resp:
    def __init__(self, status, body=None):
        self.status_code = status
        self._body = body or {}

    def json(self):
        return self._body


class TestScoring:
    def _manifest(self):
        return {
            "corpus": "fixture",
            "student_writing": False,
            "writers": {
                "a": {"pool": "p", "split": "derivation", "past": ["README.md"] * 3},
                "b": {"pool": "p", "split": "holdout", "past": ["README.md"] * 3},
            },
            "trials": [
                {"writer": "a", "kind": "own", "paper": "README.md", "by": "a"},
                {"writer": "a", "kind": "other", "paper": "README.md", "by": "b"},
                {"writer": "b", "kind": "own", "paper": "README.md", "by": "b"},
            ],
        }

    def test_each_trial_gets_a_fresh_student_on_the_pilot_path(self, monkeypatch):
        seen = {"posts": [], "typicality": set(), "drift": set(), "rule_d": set()}

        class _Client:
            def post(self, url, json=None):
                seen["posts"].append(url)
                seen["typicality"].add(os.environ.get("TYPICALITY_SCORING"))
                seen["drift"].add(os.environ.get("DRIFT_GATE"))
                seen["rule_d"].add(os.environ.get("RULE_D_OBSERVATION"))
                if url.endswith("/score"):
                    return _Resp(
                        200, {"recommendation": {"action": "monitor"}, "authorship": {"deviation_score": 0.4}}
                    )
                return _Resp(200)

        monkeypatch.setenv("TYPICALITY_SCORING", "1")
        records, n_errors = calibration_gate._score_g9p_trials(_Client(), self._manifest())
        assert n_errors == 0 and len(records) == 3
        assert {r["deviation_score"] for r in records} == {0.4}
        assert seen["typicality"] == {"0"} and os.environ["TYPICALITY_SCORING"] == "1"
        assert seen["drift"] == {"advisory"} and seen["rule_d"] == {"off"}
        students = {u.split("/")[2] for u in seen["posts"]}
        assert len(students) == 3
        assert sum(u.endswith("/baseline") for u in seen["posts"]) == 9

    def test_split_filter(self):
        class _Client:
            def post(self, url, json=None):
                if url.endswith("/score"):
                    return _Resp(200, {"recommendation": {"action": "no_action"}})
                return _Resp(200)

        records, _ = calibration_gate._score_g9p_trials(
            _Client(), self._manifest(), split="holdout"
        )
        assert [r["writer"] for r in records] == ["b"]

    def test_proxy_writer_never_touches_band_rates(self, tmp_path):
        from original.evidence import BAND_RATES_PATH

        before = BAND_RATES_PATH.read_text(encoding="utf-8")
        r = evaluate_g9p_proxy_bands(_records(80, 0, 80, 60))
        out = calibration_gate.write_proxy_band_rates(r, [{"x": 1}], tmp_path / "proxy.json")
        payload = json.loads(out.read_text())
        assert payload["gate"] == "G9P" and payload["student_writing"] is False
        assert payload["records"] == [{"x": 1}]
        assert BAND_RATES_PATH.read_text(encoding="utf-8") == before
        # The teacher-facing file refuses any gate but G9, even when called directly.
        with pytest.raises(ValueError, match="G9 only"):
            calibration_gate.write_band_rates(r, tmp_path / "band_rates.json")
        assert not (tmp_path / "band_rates.json").exists()

    def test_gate_leg_is_registered(self):
        assert "G9P" in calibration_gate.GATE_LEGS
        assert calibration_gate._parse_only("g9p") == {"G9P"}


class TestG9Floor:
    """G9 scores a student from the pilot's own floor of approved papers (3)."""

    def _run(self, tmp_path, n_baselines, monkeypatch):
        (tmp_path / "s").mkdir()
        for i in range(n_baselines):
            (tmp_path / "s" / f"b{i}.txt").write_text(f"baseline {i}")
        (tmp_path / "s" / "p.txt").write_text("paper")
        (tmp_path / "manifest.json").write_text(
            json.dumps(
                {
                    "corpus": "fixture",
                    "kind": "student_pilot",
                    "students": {
                        "s": {
                            "baselines": [f"s/b{i}.txt" for i in range(n_baselines)],
                            "papers": ["s/p.txt"],
                        }
                    },
                }
            )
        )

        class _Client:
            def post(self, url, json=None):
                if url.endswith("/score"):
                    return _Resp(200, {"recommendation": {"action": "no_action"}})
                return _Resp(200)

        monkeypatch.delenv("MIN_BASELINE_SAMPLES", raising=False)
        return calibration_gate._compute_g9_band_data(client=_Client(), corpus_dir=tmp_path)

    def test_three_past_papers_are_scored(self, tmp_path, monkeypatch):
        assert self._run(tmp_path, 3, monkeypatch).detail["n_papers"] == 1

    def test_two_past_papers_are_skipped(self, tmp_path, monkeypatch):
        # Every student thin: nothing scored, which the leg treats as machinery.
        with pytest.raises(RuntimeError, match="zero successful"):
            self._run(tmp_path, 2, monkeypatch)
