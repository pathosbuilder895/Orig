"""What Writing State says about which habits were looked at and which were used."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from original import evidence as ev
from original.constants import ALL_FEATURE_CODES

ROOT = Path(__file__).resolve().parents[1]
SUITE = ROOT / "demo" / "original"
WRITER = ROOT / "validation" / "adversarial" / "corpus" / "riddell_juola" / "baselines" / "00b941"
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def _texts() -> list[str]:
    """Four different papers by one study volunteer, 600 words or more each."""
    return [
        (WRITER / f"00b941_{n}.txt").read_text(encoding="utf-8") for n in ("01", "02", "04", "07")
    ]


@pytest.fixture
def scored(live_client, store_reset):
    texts = _texts()
    for text in texts[:3]:
        r = live_client.post(
            "/students/habits_used/baseline", json={"text": text, "provenance": "verified"}
        )
        assert r.status_code == 200, r.text[:300]
    r = live_client.post("/students/habits_used/score", json={"text": texts[3]})
    assert r.status_code == 200, r.text[:300]
    return r.json(), store_reset.get("habits_used")


def test_the_full_list_stands_in_the_scores_order_and_names_unused_habits(scored):
    body, state = scored
    full = body["evidence"]["all_features"]
    used = [f["code"] for f in full if f["used_in_score"]]
    active = [c for c, on in zip(ALL_FEATURE_CODES, state.active_feature_mask, strict=True) if on]
    assert sorted(used) == sorted(active)
    assert len(used) < 90
    # Used habits first, comparison habits last, and the top list is the front of it
    # (the front also holds habits within one spread only after those outside it).
    assert [f["used_in_score"] for f in full[: len(used)]] == [True] * len(used)
    top = [f["code"] for f in body["interference"]["destructive_features"]]
    assert top and [c for c in used if c in top] == top
    assert body["evidence"]["all_features_ordering"] == ev.SCORE_ORDERING


@needs_node
def test_a_habit_the_score_did_not_use_never_fills_a_place_on_the_list():
    script = """
      const HF=require(process.argv[1]);
      const e=(code,used)=>({code,used_in_score:used});
      const out=HF.group([e('gone',true)],[e('unused',false),e('next',true),e('gone',true)],
        f=>f.code!=='gone',()=>true);
      process.stdout.write(JSON.stringify(out.map(r=>r.f.code)));
    """
    out = subprocess.run(
        ["node", "-e", script, str(SUITE / "js" / "habit-families.js")],
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    assert json.loads(out.stdout) == ["next"]


def test_the_pages_say_the_listed_habits_moved_the_reading_most():
    state = (SUITE / "writing-state.html").read_text(encoding="utf-8")
    assert "These habits moved the reading most: " in state
    assert "No single habit stands out in this paper." in state
    for name in ("writing-state.html", "evidence.html", "packet.html"):
        page = (SUITE / name).read_text(encoding="utf-8")
        assert re.search(
            r"A habit is left out when all of the student\\u2019s past papers "
            r"gave the same number for it\.",
            page,
        ), name
