"""FEATURE_SET=3: a paper with too few cases of a habit is never shown a number.

Found on the side-by-side page (2026-12-24): four past papers with fewer than
three citations were each shown as "100% of citations", because the average that
stands in for them was sent as if they had been measured, and habits the score
had left out still counted as "well outside" in the reading. Today's counting
(v1) does count its stand-ins, so nothing changes there.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from pathlib import Path

import numpy as np
import pytest

from original import evidence as ev
from original.constants import ALL_FEATURE_CODES, FEATURE_DIM
from original.features import feature_flags as ff
from original.features.opportunity import SET_ASIDE_V3
from original.features.tier9 import _QUOTED_SOURCE

ROOT = Path(__file__).resolve().parents[1]
CODE = "citation_position_pref"
I = ALL_FEATURE_CODES.index(CODE)

NO_SOURCES = "We walked to the lake. The water was cold. My brother swam first. " * 5
CITED = (
    "Rivera says that sleep matters (12). Chen argues that schools start too early (40). "
    "Teens need more rest (Rivera 15). Rivera shows that naps help (18). "
) * 2


def _entry(past_texts, **kw):
    with ff.measuring("fs3"):
        full = ev.build_all_features(CITED, [(f"past paper {i}", t) for i, t in past_texts], **kw)
    return {f["code"]: f for f in full}[CODE]


def test_a_past_paper_without_enough_cases_has_no_value():
    e = _entry([(1, CITED), (2, NO_SOURCES), (3, CITED)])
    assert e["unmeasured"]["past_papers"] == [False, True, False]
    values = [p["value"] for p in e["engine_scale"]["past_papers"]]
    assert values[1] is None and None not in (values[0], values[2])
    assert e["engine_scale"]["past_range"] == [min(values[0], values[2]), max(values[0], values[2])]


def test_todays_counting_still_sends_what_its_score_counts():
    full = ev.build_all_features(CITED, [("past paper 1", CITED), ("past paper 2", NO_SOURCES)])
    e = {f["code"]: f for f in full}[CODE]
    assert e["unmeasured"]["past_papers"][1] is True
    assert None not in [p["value"] for p in e["engine_scale"]["past_papers"]]


def test_the_reading_leaves_out_what_the_score_left_out():
    this, past = [0.5] * FEATURE_DIM, [[0.5] * FEATURE_DIM for _ in range(3)]
    this[I] = 1.0  # far from the past papers, on a habit only one of them measured
    rows = np.zeros((3, FEATURE_DIM), dtype=bool)
    rows[:2, I] = True
    assert ev.too_few_cases(CITED, rows) == frozenset()  # v1: nothing is left out
    with ff.measuring("fs3"):
        left_out = ev.too_few_cases(CITED, rows)
        assert CODE in left_out
        rows[0, I] = False  # two past papers measured it: compared again
        assert CODE not in ev.too_few_cases(CITED, rows)
        assert CODE in ev.too_few_cases(NO_SOURCES, rows)
    assert ev.range_detail(this, past)["far"] == [CODE]
    assert ev.range_detail(this, past, left_out=left_out)["far"] == []
    assert ev.range_counts(this, past)[0] == 1
    assert ev.range_counts(this, past, left_out)[0] == 0


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_page_says_too_few_cases():
    def habit(flags, used):
        value = [None if f else 0.9 for f in flags]
        return {
            "code": CODE,
            "name": "Naming sources in the sentence",
            "kind": "whole_text",
            "display": {"style": "percent", "engine_is_raw": True, "of": "of citations"},
            "used_in_score": used,
            "unmeasured": {"this_paper": False, "past_papers": flags},
            "engine_scale": {
                "this_paper": 0.5,
                "past_papers": [
                    {"paper": f"past paper {i + 1}", "value": v} for i, v in enumerate(value)
                ],
                "past_range": [0.9, 0.9],
                "difference": -0.4,
                "outside_past_range": True,
            },
        }

    script = (
        "const EV=require(process.argv[1]);const f=JSON.parse(process.argv[2]);"
        "console.log(JSON.stringify(f.map(x=>[EV.isUnmeasured(x),EV.noteFor(x,[])])))"
    )
    habits = [
        habit([False, True, True], False),  # one paper measured it, not in the score
        habit([False, True, False], True),  # two measured it
        habit([False, True, True], True),  # today's counting: the score counts it
    ]
    out = subprocess.run(
        ["node", "-e", script, str(ROOT / "demo/original/js/evidence-view.js"), json.dumps(habits)],
        capture_output=True,
        text=True,
        check=True,
    )
    (one, one_note), (two, two_note), (v1, _) = json.loads(out.stdout)
    assert one is True and "plays no part in the score" in one_note
    assert two is False and "lowest of the 2 past papers" in two_note
    assert "1 past paper had too few cases to measure" in two_note
    assert v1 is False


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_a_habit_no_longer_compared_stays_switched_off_on_the_page():
    with ff.measuring("fs3"):
        full = ev.build_all_features(
            CITED, [("past paper 1", CITED), ("past paper 2", NO_SOURCES)], score_sizes={}
        )
    off = [f for f in full if f["code"] in SET_ASIDE_V3]
    assert len(off) == len(SET_ASIDE_V3) and {f["kind"] for f in off} == {"off"}
    script = (
        "const EV=require(process.argv[1]);const f=JSON.parse(process.argv[2]);"
        "console.log(JSON.stringify(f.filter(x=>EV.isListed(x)).map(x=>x.code)))"
    )
    out = subprocess.run(
        ["node", "-e", script, str(ROOT / "demo/original/js/evidence-view.js"), json.dumps(off)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(out.stdout) == []


def test_a_long_line_with_no_quotation_marks_is_read_quickly():
    """Reading forward from every letter took minutes on this line; now it is instant."""
    start = time.perf_counter()
    assert _QUOTED_SOURCE.search("a'" * 25_000) is None
    assert time.perf_counter() - start < 2


@pytest.mark.parametrize(
    "sentence,quoted",
    [
        ('"We were never asked about it," writes Lee.', True),
        ('The town "had no choice in the matter" (Lee 12).', True),
        ('He says, "The river took the whole farm."', True),
        ('The "rotten apple" theory describes this.', False),
        ('She wrote "yes" (twice).', False),
    ],
)
def test_the_quotation_rule_reads_as_before(sentence, quoted):
    assert bool(_QUOTED_SOURCE.search(sentence)) is quoted
