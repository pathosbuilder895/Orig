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
        _rec("own", "schedule_conversation" if i < own_flagged else "no_action", f"w{i % writers}", 0.3)
        for i in range(n_own)
    ]
    out += [
        _rec("other", "schedule_conversation" if i < other_flagged else "no_action", f"w{i % writers}", 0.7)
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
        seen = {"posts": [], "typicality": set()}

        class _Client:
            def post(self, url, json=None):
                seen["posts"].append(url)
                seen["typicality"].add(os.environ.get("TYPICALITY_SCORING"))
                if url.endswith("/score"):
                    return _Resp(200, {"recommendation": {"action": "monitor"}, "deviation_score": 0.4})
                return _Resp(200)

        monkeypatch.setenv("TYPICALITY_SCORING", "1")
        records, n_errors = calibration_gate._score_g9p_trials(_Client(), self._manifest())
        assert n_errors == 0 and len(records) == 3
        assert seen["typicality"] == {"0"} and os.environ["TYPICALITY_SCORING"] == "1"
        students = {u.split("/")[2] for u in seen["posts"]}
        assert len(students) == 3
        assert sum(u.endswith("/baseline") for u in seen["posts"]) == 9

    def test_split_filter(self):
        class _Client:
            def post(self, url, json=None):
                if url.endswith("/score"):
                    return _Resp(200, {"recommendation": {"action": "no_action"}})
                return _Resp(200)

        records, _ = calibration_gate._score_g9p_trials(_Client(), self._manifest(), split="holdout")
        assert [r["writer"] for r in records] == ["b"]

    def test_proxy_writer_never_touches_band_rates(self, tmp_path):
        from original.evidence import BAND_RATES_PATH

        before = BAND_RATES_PATH.read_text(encoding="utf-8")
        r = evaluate_g9p_proxy_bands(_records(80, 0, 80, 60))
        r.detail["_records"] = [{"x": 1}]
        out = calibration_gate.write_proxy_band_rates(r, [{"x": 1}], tmp_path / "proxy.json")
        payload = json.loads(out.read_text())
        assert payload["gate"] == "G9P" and payload["student_writing"] is False
        assert "_records" not in payload["detail"] and payload["records"] == [{"x": 1}]
        assert BAND_RATES_PATH.read_text(encoding="utf-8") == before

    def test_gate_leg_is_registered(self):
        assert "G9P" in calibration_gate.GATE_LEGS
        assert calibration_gate._parse_only("g9p") == {"G9P"}
