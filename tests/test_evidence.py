"""Located evidence passages and the preliminary score (ADR-013).

What these pin:
* every quote is a verbatim slice of the stored text at its recorded offsets;
* located places are exactly what the engine's own measurement counted;
* same input -> same evidence;
* evidence is on by default while testing, the preliminary score off; neither reaches a
  student session.
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

# Imported at collection, not inside a test: the import configures the root logger
# (configure_logging), which would drop caplog's handler mid-test.
from original import api as api_mod
from original import evidence as ev
from original.constants import ALL_FEATURE_CODES, FEATURE_DIM
from original.evidence_features import feature_info
from original.features import preprocess as pp
from original.features import tier3
from original.features.pipeline import extract_features
from original.features.tier1 import TextDoc

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "validation" / "public_authors" / "corpus"

EDGE = (
    "However, the market at night was loud; vendors shouted, and children ran between the stalls.  "
    "I think it's the best place in town -- perhaps the best in the state. Why do people go there?\n\n"
    "Because the food is cheap: noodles, dumplings (with chili oil), and \u201cfresh\u201d juice "
    "(Smith, 2020). Furthermore, the lights are beautiful \u2014 really.^3 Dr. Lee said \"yes\" once.\n"
    "    This indented line is a block quotation and is set aside by the engine before measuring.\n"
    "But the crowds can be overwhelming; therefore, I usually go early. It's clearly worth it, "
    "as Mill argues. And so it goes: the stalls were packed by the vendors who were tired.\n\n"
    "References\nSmith, J. (2020). Night markets. Press."
)
PLAIN = [
    "The town library is a quiet place. I go there every Saturday morning with my sister. We read for "
    "hours and then we walk home through the park; the librarians know us by name.",
    "My grandmother taught me to cook rice. She measured the water with her finger and never used a cup. "
    "The rice was always perfect, and the kitchen smelled of ginger and garlic.",
    "Last summer I worked at a hardware store. The work was hard but the owner was kind. I learned how "
    "to cut keys and mix paint for customers who came in every day: it was a good job.",
]
LONG_SENTENCE = ("But " + "the long road wound on past fields and farms and rivers, " * 20).strip() + " and ended here. Short one."
# A genuine long quotation (> 40 words) that preprocess sets aside.
LONG_QUOTE = '"' + "the words of another writer quoted at length here " * 12 + 'end."'
QUOTE_GAP = "He quoted it once. " + LONG_QUOTE + " Then he left."


def _corpus_texts(limit=6):
    files = sorted(CORPUS.glob("*/*part_01.txt"))[:limit]
    return [f.read_text(encoding="utf-8", errors="replace")[2000:9000] for f in files]


SHORT_LONG_QUOTE = ('She wrote "' + "extraordinarily " * 14 + 'extraordinarily" twice; it stayed. ' + PLAIN[0])

ALL_TEXTS = [EDGE, LONG_SENTENCE, QUOTE_GAP, SHORT_LONG_QUOTE, *PLAIN, *_corpus_texts()]


@pytest.mark.parametrize("index", range(len(ALL_TEXTS)))
def test_engine_view_rebuilds_the_engines_strings_exactly(index):
    text = ALL_TEXTS[index]
    view = ev.engine_view(text)
    assert view is not None
    assert view.prose.text == pp.preprocess(text)[0]
    assert view.clean.text == TextDoc(view.prose.text).clean
    for level in (view.prose, view.clean):
        assert len(level.origin) == len(level.text)
        real = [o for o in level.origin if o >= 0]
        assert real == sorted(real)
        # Every mapped non-space character is the same character in the stored text.
        for ch, o in zip(level.text, level.origin):
            if o >= 0 and not ch.isspace():
                assert text[o] == ch


@pytest.mark.parametrize("index", range(len(ALL_TEXTS)))
def test_every_locatable_habit_is_located_and_counts_match_the_engine(index):
    text = ALL_TEXTS[index]
    doc = TextDoc(pp.preprocess(text)[0])
    for code, spec in ev.LOCATABLE.items():
        reading = ev.read_paper(text, code)
        if code == "source_integration_style" and not tier3._source_integration_parts(doc)[0]:
            # No citing sentence: the extractor scores summary phrases instead, so numbers only.
            assert reading.places is None
            continue
        if code == "list_marker_preference":
            # Under v1 the habit is a category code with no places (fs3 locates it).
            assert reading.places is None and reading.unplaced == "list_category"
            continue
        assert reading.places is not None, code
        assert reading.value == spec.value(doc)
        if spec.sentence_length is None:
            assert spec.formula(len(reading.places), doc) == pytest.approx(reading.value, abs=1e-12)
        for place in reading.places:
            assert 0 <= place.sentence_start <= place.start < place.end <= len(text)
            assert place.sentence_start < place.sentence_end <= len(text)


def test_locatable_codes_are_real_active_features_in_engine_order():
    from original.constants import ALL_FEATURE_CODES, DISABLED_FEATURE_GROUPS, FEATURE_TIER

    order = [c for c in ALL_FEATURE_CODES if c in ev.LOCATABLE]
    assert list(ev.LOCATABLE) == order
    # Tiers 13 to 15 since 2026-11-26 (prosodic.py rules with no spaCy parse); never Tier 5.
    assert all(FEATURE_TIER[c] in (1, 2, 3, 4, 6, 13, 14, 15) for c in ev.LOCATABLE)
    assert DISABLED_FEATURE_GROUPS  # tiers 17/18 stay out of this list
    assert set(ev.LOCATABLE) <= set(extract_features(PLAIN[0]))


def _all_quotes(evidence):
    for feature in evidence["features"]:
        for side in ("this_paper", "past_papers"):
            for q in feature.get(side, {}).get("examples", []):
                yield q


def _feature(code, delta=0.3):
    return {"code": code, "submission_value": 0.7, "baseline_value": 0.4, "delta": delta}


def test_every_quote_is_a_verbatim_slice_at_its_offsets():
    baselines = [(f"past paper {i + 1}", t) for i, t in enumerate(PLAIN)]
    sources = {"this paper": EDGE, **dict(baselines)}
    feats = [_feature(c, 0.3 if i % 2 else -0.3) for i, c in enumerate(ev.LOCATABLE)]
    evidence = ev.build_evidence(feats, EDGE, baselines, top_n=len(feats))
    quotes = list(_all_quotes(evidence))
    assert len(quotes) > 30
    for q in quotes:
        source = sources[q["paper"]]
        assert q["passage"] == source[q["passage_start"]:q["passage_end"]]
        assert q["match"] == source[q["match_start"]:q["match_end"]]
        assert q["passage_start"] <= q["match_start"] <= q["match_end"] <= q["passage_end"]
        assert q["start"] <= q["match_start"] and q["match_end"] <= q["end"]
        assert len(q["passage"]) <= ev.MAX_QUOTE_CHARS + 40
    # Nothing the engine set aside is quoted as a counted place: the citation and back matter are gone.
    # (An in-sentence citation like "(Smith, 2020)" is part of a counted sentence; the reference entry is not.)
    assert not any("Smith, J." in q["match"] or "Night markets" in q["match"] for q in quotes)
    # Every quote that touches the inline citation still says it runs into set-aside text.
    assert any("Smith, 2020" in q["match"] for q in quotes)
    assert all(q["crosses_set_aside"] for q in quotes if "Smith, 2020" in q["match"])


def test_long_sentences_are_clipped_to_a_verbatim_window():
    evidence = ev.build_evidence([_feature("sentence_initial_conjunction_rate"), _feature("mean_sentence_length")],
                                 LONG_SENTENCE, [("past paper 1", LONG_SENTENCE)])
    quotes = list(_all_quotes(evidence))
    assert any(q["clipped_end"] for q in quotes)
    for q in quotes:
        assert q["passage"] == LONG_SENTENCE[q["passage_start"]:q["passage_end"]]
        assert len(q["passage"]) <= ev.MAX_QUOTE_CHARS
        assert not q["passage"].endswith(" ")


def test_short_matches_inside_long_sentences_get_a_window_around_them():
    text = "First words here " + ", ".join(["one thing"] * 80) + "; then the end."
    evidence = ev.build_evidence([_feature("semicolon_colon_rate")], text, [("past paper 1", PLAIN[0])])
    (q,) = evidence["features"][0]["this_paper"]["examples"]
    assert q["match"] == ";" and q["clipped_start"] and not q["clipped_end"]
    assert q["passage"] == text[q["passage_start"]:q["passage_end"]]


def test_a_match_outside_every_sentence_is_quoted_as_it_stands():
    """A counted span the sentence split did not cover (text between two
    sentences) is quoted exactly, unclipped, rather than borrowing a sentence."""
    text = "One sentence. ; Another sentence."
    assert ev._passage(text, [(0, 13), (16, len(text))], 14, 15) == (14, 15, False, False)


def test_evidence_is_deterministic():
    baselines = [(f"past paper {i + 1}", t) for i, t in enumerate(PLAIN)]
    feats = [_feature("transition_density"), _feature("char_trigram_entropy"), _feature("comma_rate", -0.2)]
    first = json.dumps(ev.build_evidence(feats, EDGE, baselines), sort_keys=True)
    ev.engine_view.cache_clear()
    ev._kept_cached.cache_clear()
    second = json.dumps(ev.build_evidence(feats, EDGE, baselines), sort_keys=True)
    assert first == second
    assert ev.render_markdown("s", json.loads(first), None) == ev.render_markdown("s", json.loads(second), None)


def test_statistical_habits_are_numbers_only_and_labelled():
    evidence = ev.build_evidence([_feature("char_trigram_entropy"), _feature("perplexity_proxy")], EDGE,
                                 [("past paper 1", PLAIN[0])])
    for feature in evidence["features"]:
        assert feature["locatable"] is False
        # A whole-paper pattern says so in plain words (no single sentence shows it).
        assert feature["note"] == ev.whole_text_note(feature["code"]) == ev.WHOLE_PAPER[feature["code"]]
        assert "No single sentence shows it." in feature["note"]
        assert "this_paper" not in feature and "past_papers" not in feature
        assert feature["engine_scale"] == {"this_paper": 0.7, "past_papers_average": 0.4,
                                           "note": ev.ENGINE_SCALE_NOTE}
        assert feature["display"]["style"] == "compare"
    md = ev.render_markdown("s", evidence, None)
    assert ev.WHOLE_PAPER["char_trigram_entropy"] in md


def test_engine_order_is_kept_and_capped():
    feats = [_feature(c) for c in ("comma_rate", "char_trigram_entropy", "dash_rate", "hedging_density",
                                   "question_ratio", "quote_rate", "contraction_rate")]
    evidence = ev.build_evidence(feats, EDGE, [("past paper 1", PLAIN[0])])
    assert [f["code"] for f in evidence["features"]] == [f["code"] for f in feats[:5]]
    assert [f["rank"] for f in evidence["features"]] == [1, 2, 3, 4, 5]


def test_absent_habits_say_so():
    evidence = ev.build_evidence([_feature("contraction_rate"), _feature("question_ratio", -0.2)], PLAIN[0],
                                 [("past paper 1", PLAIN[1])])
    contraction, question = evidence["features"]
    assert contraction["this_paper"]["count"] == 0 and contraction["note"].startswith("No contraction")
    assert question["note"].startswith("No question")
    md = ev.render_markdown("s", evidence, None)
    assert "*(none in this paper)*" in md and "*(none in the past papers)*" in md
    one_sided = ev.build_evidence([_feature("contraction_rate")], EDGE, [("past paper 1", PLAIN[0])])
    assert one_sided["features"][0]["note"].startswith("No contraction (don't, it's, …) appears in the past papers")


def test_set_aside_text_is_reported_with_verbatim_previews():
    coverage = ev.measured_coverage(QUOTE_GAP)
    assert coverage["measured_words"] < coverage["stored_words"] / 4
    assert coverage["set_aside_count"] == 1
    (gap,) = coverage["set_aside"]
    assert gap["preview"] == QUOTE_GAP[gap["start"]:gap["preview_end"]]
    md = ev.render_markdown("s", ev.build_evidence([], QUOTE_GAP, [("past paper 1", PLAIN[0])]), None)
    assert "less than 80% of this paper's words were measured" in md
    assert "The score listed no habits" in md
    evidence = ev.build_evidence([_feature("sentence_initial_conjunction_rate")], LONG_SENTENCE + " " + QUOTE_GAP,
                                 [("past paper 1", PLAIN[0])])
    edge = ev.measured_coverage(EDGE)
    assert any("Night markets" in r["preview"] or "References" in r["preview"] for r in edge["set_aside"])
    assert evidence["measured"]["past_papers"][0]["paper"] == "past paper 1"


def test_sentences_that_run_across_set_aside_text_are_marked():
    text = "And she wrote " + LONG_QUOTE + " before she left the city. " + "This is my own sentence. " * 3
    evidence = ev.build_evidence([_feature("sentence_initial_conjunction_rate")], text, [("past paper 1", PLAIN[0])])
    quote = evidence["features"][0]["this_paper"]["examples"][0]
    assert quote["crosses_set_aside"] is True
    assert "runs across text it set aside" in ev.render_markdown("s", evidence, None)


def test_fail_closed_when_the_rebuild_or_count_disagrees(monkeypatch):
    real = pp.preprocess
    ev.engine_view.cache_clear()
    monkeypatch.setattr(pp, "preprocess", lambda text: (real(text)[0] + " extra", real(text)[1]))
    assert ev.engine_view(PLAIN[0]) is None
    reading = ev.read_paper(PLAIN[0], "comma_rate")
    assert reading.places is None
    coverage = ev.measured_coverage(PLAIN[0])
    assert coverage["set_aside"] is None
    feature = ev.build_evidence([_feature("comma_rate")], PLAIN[0], [("past paper 1", PLAIN[1])])["features"][0]
    assert feature["locatable"] is False and feature["note"] == ev.NOT_LOCATED_NOTE
    assert ev.NOT_LOCATED_NOTE in ev.render_markdown("s", {"features": [feature], "ordering": "o"}, None)
    monkeypatch.setattr(pp, "preprocess", real)
    ev.engine_view.cache_clear()
    ev.prepared.cache_clear()
    ev._kept_cached.cache_clear()

    # A count that disagrees with the measurement also fails closed.
    spec = ev.LOCATABLE["comma_rate"]
    monkeypatch.setitem(ev.LOCATABLE, "comma_rate", ev.Locatable(
        spec.code, spec.what, spec.unit, lambda view: ("prose", [(0, 1)]), spec.formula, spec.value))
    assert ev.read_paper(PLAIN[0], "comma_rate").places is None
    monkeypatch.setitem(ev.LOCATABLE, "comma_rate", ev.Locatable(
        spec.code, spec.what, spec.unit, lambda view: ("prose", None), spec.formula, spec.value))
    assert ev.read_paper(PLAIN[0], "comma_rate").places is None
    monkeypatch.setattr(ev, "_sentence_spans", lambda view: None)
    assert ev.read_paper(PLAIN[0], "question_ratio").places is None
    assert ev.read_paper(PLAIN[0], "not_a_feature") is None


def test_case_folding_that_changes_length_fails_closed():
    text = "\u0130stanbul is large; however, it is also old. " * 3
    reading = ev.read_paper(text, "transition_density")
    assert reading.places is None
    assert ev.read_paper(text, "adversative_ratio").places is None
    assert ev.read_paper(text, "semicolon_colon_rate").places is not None


NOT_RUN = {"verdict": "not run", "n_papers": None, "n_students": None, "corpus": None, "date": None, "bands": {}}


def test_preliminary_score_is_the_engines_numbers_with_its_label():
    p = ev.preliminary_score(0.6789, "schedule_conversation", inconclusive=False)
    assert p == {"label": "Preliminary · unvalidated · not a judgment", "score": 0.68,
                 "band": "schedule_conversation",
                 "band_words": "Reads differently in several habits; worth a conversation",
                 "note": ev.PRELIMINARY_NOTE, "habits_outside": None, "habits_compared": None,
                 "habits_used": None,
                 "band_rate": None, "band_rate_status": NOT_RUN,
                 "verdict": "inconclusive",
                 "verdict_words": "Can't tell from this paper",
                 "verdict_reason": ("Original could not compare this paper habit by habit with the "
                                    "past papers, so it does not call it either way."),
                 "far_habits": [],
                 "cant_tell": [{"code": "middle_zone",
                                "reason": ("Original could not compare this paper habit by habit with "
                                           "the past papers, so it does not call it either way."),
                                "help": ev.MIDDLE_HELP}]}
    for args in ((0.9, "escalate", True), (None, "monitor", False), (0.2, "error", False)):
        q = ev.preliminary_score(args[0], args[1], inconclusive=args[2], habits_outside=3, habits_compared=90)
        assert q["score"] is None and q["band_words"] == "Not enough writing on file to compare yet."
        assert q["habits_outside"] is None and q["band_rate"] is None and q["band_rate_status"] == NOT_RUN
    counted = ev.preliminary_score(0.2, "no_action", inconclusive=False, habits_outside=12, habits_compared=90)
    assert (counted["habits_outside"], counted["habits_compared"]) == (12, 90)
    banned = re.compile(r"\bAI\b|detect|cheat|authorship verification|accura|percent|%|authentic|misconduct",
                        re.IGNORECASE)
    for words in [ev.PRELIMINARY_LABEL, ev.PRELIMINARY_NOTE, *ev.BAND_WORDS.values(), ev.NUMBERS_ONLY_NOTE,
                  ev.NOT_POINTED_NOTE, ev.ENGINE_SCALE_NOTE, ev.PLAIN_UNREADABLE_NOTE, ev.OWN_SCORE_NOTE,
                  ev.NOTHING_TO_MEASURE_NOTE,
                  *set(ev.WHOLE_PAPER.values()),
                  ev.NOT_LOCATED_NOTE, ev.BAND_INNOCENT_CLAUSE, ev.BAND_RATE_NOT_MEASURED,
                  *ev.VERDICT_WORDS.values()]:
        assert not banned.search(words), words


def _rates(verdict="pass", **over):
    cell = {"in_band": 0.7, "at_or_beyond": 0.3, "ci_in_band": [0.6, 0.8], "ci_at_or_beyond": [0.2, 0.4]}
    data = {"schema": 1, "gate": "G9", "verdict": verdict, "corpus": "pilot 2027", "date": "2027-01-05",
            "n_papers": 80, "n_students": 9,
            "bands": {"no_action": dict(cell), "monitor": dict(cell), "schedule_conversation": dict(cell)}}
    data.update(over)
    return data


def test_band_rates_reach_the_teacher_only_after_a_pass(tmp_path):
    path = tmp_path / "band_rates.json"
    path.write_text(json.dumps(_rates()), encoding="utf-8")
    rates = ev.load_band_rates(path)
    assert rates is not None
    p = ev.preliminary_score(0.5, "monitor", inconclusive=False, band_rates=rates)
    assert p["band_rate"] == {"rate": 0.3, "kind": "at_or_beyond", "ci": [0.2, 0.4], "n": 80, "students": 9,
                              "corpus": "pilot 2027", "date": "2027-01-05"}
    assert p["band_rate_status"]["verdict"] == "pass" and set(p["band_rate_status"]["bands"]) == {
        "no_action", "monitor", "schedule_conversation"}
    # Below the first band the share quoted is the share that read like this.
    assert ev.preliminary_score(0.1, "no_action", inconclusive=False, band_rates=rates)["band_rate"]["kind"] == "in_band"
    # A band the run did not cover has no rate even after a pass.
    assert ev.preliminary_score(0.9, "escalate", inconclusive=False, band_rates=rates)["band_rate"] is None
    # Any other verdict keeps the status (for the staff page) and withholds the rate.
    for verdict in ("fail", "uninformative"):
        path.write_text(json.dumps(_rates(verdict)), encoding="utf-8")
        q = ev.preliminary_score(0.5, "monitor", inconclusive=False, band_rates=ev.load_band_rates(path))
        assert q["band_rate"] is None and q["band_rate_status"]["verdict"] == verdict
        assert q["band_rate_status"]["bands"]["monitor"]["at_or_beyond"] == 0.3


def test_band_rates_loader_fails_closed(tmp_path):
    path = tmp_path / "band_rates.json"
    assert ev.load_band_rates(path) is None  # missing
    bad = [
        "not json", json.dumps([]), json.dumps(_rates(schema=2)), json.dumps(_rates(gate="G1")),
        json.dumps(_rates("passed")), json.dumps(_rates(corpus="")), json.dumps(_rates(n_papers=-1)),
        json.dumps(_rates(n_papers=True)), json.dumps(_rates(bands="x")),
        json.dumps(_rates(bands={"verdict_band": {}})),
        json.dumps(_rates(bands={"monitor": {"in_band": 1.5, "at_or_beyond": 0.3, "ci_in_band": [0, 1], "ci_at_or_beyond": [0, 1]}})),
        json.dumps(_rates(bands={"monitor": {"in_band": 0.5, "at_or_beyond": 0.3, "ci_in_band": [0.9, 0.1], "ci_at_or_beyond": [0, 1]}})),
        json.dumps(_rates(bands={"monitor": {"in_band": 0.5, "at_or_beyond": 0.3, "ci_in_band": [0, 1]}})),
    ]
    for text in bad:
        path.write_text(text, encoding="utf-8")
        assert ev.load_band_rates(path) is None, text
    assert ev.band_rate_status(None) == NOT_RUN and ev.band_rate_for("monitor", None) is None


def test_committed_band_rates_file_is_valid_and_not_yet_a_pass():
    rates = ev.load_band_rates()
    assert rates is not None, "validation/band_rates.json must stay loadable"
    assert rates["verdict"] != "pass" or rates["n_papers"] > 0


def test_range_counts_match_the_side_by_side_summary():
    base = [[0.5] * FEATURE_DIM, [0.6] * FEATURE_DIM]
    this = [0.55] * FEATURE_DIM
    this[0] = 0.9  # outside, provided code 0 is a measured habit
    outside, compared = ev.range_counts(this, base)
    measured = [c for c in ALL_FEATURE_CODES if ev.feature_info()[c]["kind"] == "measured"]
    assert compared == len(measured) and 0 < compared < FEATURE_DIM
    assert outside == (1 if ALL_FEATURE_CODES[0] in measured else 0)
    assert ev.range_counts(this, []) == (None, None)
    # The same rule the full list applies.
    full = ev.build_all_features("One. Two.", [("a", "Three. Four."), ("b", "Five. Six.")],
                                 submission_vector=this, baseline_vectors=base)
    flags = [e["engine_scale"]["outside_past_range"] for e in full if e["kind"] in ("located", "whole_text")]
    assert (sum(flags), len(flags)) == (outside, compared)


def test_flags_default_on(monkeypatch):
    """Since 2026-11 both are on unless set to an off value: the text-by-text
    view must not depend on a deploy remembering a variable."""
    monkeypatch.delenv("EVIDENCE_PASSAGES_ENABLED", raising=False)
    monkeypatch.delenv("PRELIMINARY_SCORE_ENABLED", raising=False)
    assert ev.evidence_enabled() is True and ev.preliminary_enabled() is True
    for off in ("0", "off", "false", "no", " OFF "):
        monkeypatch.setenv("EVIDENCE_PASSAGES_ENABLED", off)
        monkeypatch.setenv("PRELIMINARY_SCORE_ENABLED", off)
        assert ev.evidence_enabled() is False and ev.preliminary_enabled() is False
    for on in ("1", "true", "on", "", "anything"):
        monkeypatch.setenv("EVIDENCE_PASSAGES_ENABLED", on)
        monkeypatch.setenv("PRELIMINARY_SCORE_ENABLED", on)
        assert ev.evidence_enabled() is True and ev.preliminary_enabled() is True


@pytest.mark.parametrize(
    ("evidence_flag", "preliminary_flag", "expected"),
    [
        (None, None, "staff_explainability evidence_passages=on preliminary_score=on"),
        ("1", "1", "staff_explainability evidence_passages=on preliminary_score=on"),
        ("1", "0", "staff_explainability evidence_passages=on preliminary_score=off"),
        ("0", " 1 ", "staff_explainability evidence_passages=off preliminary_score=on"),
        ("off", "false", "staff_explainability evidence_passages=off preliminary_score=off"),
    ],
)
def test_startup_logs_one_line_naming_both_staff_flags(monkeypatch, caplog, evidence_flag, preliminary_flag, expected):
    """Both are on by default; the boot log says which are on, by the same
    rule the score route uses."""
    class _NoSqliteRepo:  # the Postgres shape: no in-app backup task is started
        def db_path(self):
            raise NotImplementedError

    monkeypatch.setattr(api_mod, "_secret_key_pinned", True)
    monkeypatch.setattr(api_mod, "_repo", lambda: _NoSqliteRepo())
    monkeypatch.setattr(api_mod, "_GUARD_DESTRUCTIVE", False)
    monkeypatch.delenv("AI_LIKELIHOOD_ENABLED", raising=False)
    monkeypatch.delenv("AI_LIKELIHOOD_SHADOW", raising=False)
    for name, value in (("EVIDENCE_PASSAGES_ENABLED", evidence_flag), ("PRELIMINARY_SCORE_ENABLED", preliminary_flag)):
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    assert ev.staff_explainability_status() == expected
    with caplog.at_level(logging.INFO, logger="original.api"):
        with TestClient(api_mod.app):
            pass
    lines = [r for r in caplog.records if r.getMessage().startswith("staff_explainability ")]
    assert [r.getMessage() for r in lines] == [expected]
    assert lines[0].levelno == logging.INFO


def test_html_report_has_two_columns_and_escapes_text():
    text = "Tom said <b>hi</b>; then left. It's late."
    evidence = ev.build_evidence([_feature("semicolon_colon_rate"), _feature("mean_sentence_length"),
                                  _feature("contraction_rate"), _feature("char_trigram_entropy")],
                                 text, [("past <1>", PLAIN[0])])
    html_out = ev.render_html("sub<1>", evidence, ev.preliminary_score(0.5, "monitor", inconclusive=False))
    assert "<h3>This paper</h3>" in html_out and "<h3>Past papers</h3>" in html_out
    assert "&lt;b&gt;hi&lt;/b&gt;<mark>;</mark>" in html_out
    assert "<b>hi</b>" not in html_out and "sub&lt;1&gt;" in html_out and "past &lt;1&gt;" in html_out
    assert "Preliminary · unvalidated · not a judgment" in html_out
    # The report's headline is the reading, never the monitor band's words.
    assert "0.50 · Can&#x27;t tell from this paper" in html_out
    assert ev.BAND_WORDS["monitor"] not in html_out
    assert "What would help:" in html_out
    assert "None in the past papers." in html_out and ev.WHOLE_PAPER["char_trigram_entropy"] in html_out
    assert "words)</small>" in html_out
    whole = ev.render_html("s", ev.build_evidence([_feature("question_ratio")], "Why now? Fine.", [("p", "Who? Yes.")]), None)
    assert "<mark>" not in whole


def test_descriptions_come_from_the_suite_feature_data(monkeypatch):
    assert ev.describe("semicolon_colon_rate")[1].startswith("How often semicolons and colons appear")
    assert ev.describe("sentence_length_variance")[1] == "How much the writer's sentence lengths bounce around compared with staying even."
    ev._descriptions.cache_clear()
    monkeypatch.setattr(ev, "_FEATURE_DATA", Path("/nonexistent/feature-data.js"))
    assert ev.describe("comma_rate") == ("Comma usage", "")
    ev._descriptions.cache_clear()


def test_staff_explainability_never_reaches_students_or_in_process_callers(monkeypatch):
    from original.routers import students_scoring as ss

    monkeypatch.setenv("EVIDENCE_PASSAGES_ENABLED", "1")
    monkeypatch.setenv("PRELIMINARY_SCORE_ENABLED", "1")
    feature = SimpleNamespace(code="comma_rate", name="Comma Rate", tier=4, contribution=0.0, direction="destructive",
                              baseline_value=0.2, submission_value=0.6, delta=0.4)
    result = SimpleNamespace(
        baseline_confidence=SimpleNamespace(authenticated_count=5, effective_sample_count=3.2),
        authorship=SimpleNamespace(deviation_score=0.66),
        recommendation=SimpleNamespace(action="schedule_conversation"),
        interference=SimpleNamespace(destructive_features=[feature]),
        feature_vector={code: 0.5 for code in ALL_FEATURE_CODES},
    )
    from original.quantum.scoring import FeatureContribution

    result.interference.destructive_features = [FeatureContribution(**vars(feature))]
    flat = [0.5] * FEATURE_DIM
    state = SimpleNamespace(samples=[SimpleNamespace(text=t, auth_weight=1.0, vector=flat) for t in PLAIN]
                            + [SimpleNamespace(text="ignored", auth_weight=0.0, vector=flat)],
                            baseline_mean=flat)

    def fresh():
        return SimpleNamespace(evidence=None, preliminary=None)

    student = SimpleNamespace(state=SimpleNamespace(principal=SimpleNamespace(role="student")))
    teacher = SimpleNamespace(state=SimpleNamespace(principal=SimpleNamespace(role="professor")))
    for request in (None, student):
        response = fresh()
        ss._attach_staff_explainability(response, request, EDGE, state, result)
        assert response.evidence is None and response.preliminary is None
    response = fresh()
    # approved: the score route's own count of approved papers (rule B).
    ss._attach_staff_explainability(response, teacher, EDGE, state, result, approved=5)
    assert response.preliminary.score == 0.66 and response.preliminary.band_words == ev.BAND_WORDS["schedule_conversation"]
    assert response.preliminary.habits_compared is not None and response.preliminary.band_rate is None
    assert response.preliminary.band_rate_status.verdict in ("not run", "uninformative", "fail")
    assert [p["paper"] for p in response.evidence["measured"]["past_papers"]] == ["past paper 1", "past paper 2", "past paper 3"]
    assert response.evidence["features"][0]["this_paper"]["count"] == len(ev.read_paper(EDGE, "comma_rate").places) == 7
    # Where each past paper came from: only what the samples store.
    assert [p["paper"] for p in response.evidence["baseline_papers"]] == ["past paper 1", "past paper 2", "past paper 3"]
    assert response.evidence["baseline_papers"][0] == {
        "paper": "past paper 1", "assignment": None, "submitted_at": None, "provenance": None, "word_count": None}
    named = SimpleNamespace(samples=[SimpleNamespace(text=PLAIN[0], auth_weight=1.0, vector=flat, assignment="On Liberty",
                                                     submitted_at="2025-01-24", provenance="verified", word_count=40)],
                            baseline_mean=flat)
    response = fresh()
    ss._attach_staff_explainability(response, teacher, EDGE, named, result)
    assert response.evidence["baseline_papers"] == [{"paper": "past paper 1", "assignment": "On Liberty",
                                                     "submitted_at": "2025-01-24", "provenance": "verified", "word_count": 40}]
    # Every measurement, with the engine's own vectors passed through.
    assert len(response.evidence["all_features"]) == FEATURE_DIM
    # Comparison measurements are not compared (past papers have no value for
    # them): no difference at all rather than a difference against a stand-in.
    assert all(
        f["engine_scale"]["difference"] == 0
        if f["kind"] != "not_compared"
        else f["engine_scale"]["difference"] is None and f["engine_scale"]["this_paper"] == 0.5
        for f in response.evidence["all_features"]
    )
    # A contributing sample without stored text: the page cannot show it, so it
    # does not borrow the engine's mean either.
    gap = SimpleNamespace(samples=[*state.samples, SimpleNamespace(text="", auth_weight=1.0, vector=flat)],
                          baseline_mean=[0.9] * FEATURE_DIM)
    response = fresh()
    ss._attach_staff_explainability(response, teacher, EDGE, gap, result)
    compared = [f for f in response.evidence["all_features"] if f["kind"] != "not_compared"]
    assert compared[-1]["engine_scale"]["past_papers_average"] == 0.5
    assert response.evidence["all_features"][-1]["engine_scale"]["past_papers_average"] is None

    # Below the three-paper floor: no number. At it (the alpha's three papers): a number.
    # conftest lowers the floor to 1 for fixtures; pin the deployed default here.
    # The floor counts approved papers (rule B, the score route's own count), so
    # three papers on file of which two are approved is still below it.
    monkeypatch.setenv("MIN_BASELINE_SAMPLES", "3")
    thin =SimpleNamespace(**{**vars(result), "baseline_confidence": SimpleNamespace(authenticated_count=3, effective_sample_count=2.0)})
    response = fresh()
    ss._attach_staff_explainability(response, teacher, EDGE, state, thin, approved=2)
    assert response.preliminary.score is None
    three = SimpleNamespace(**{**vars(result), "baseline_confidence": SimpleNamespace(authenticated_count=3, effective_sample_count=2.4)})
    response = fresh()
    ss._attach_staff_explainability(response, teacher, EDGE, state, three, approved=3)
    assert response.preliminary.score == 0.66

    monkeypatch.setattr("original.evidence.build_evidence", lambda *a, **k: 1 / 0)
    response = fresh()
    ss._attach_staff_explainability(response, teacher, EDGE, state, result)
    assert response.evidence is None and response.preliminary is not None

    monkeypatch.setenv("PRELIMINARY_SCORE_ENABLED", "0")
    monkeypatch.setattr("original.evidence.build_evidence", lambda *a, **k: {"features": []})
    response = fresh()
    ss._attach_staff_explainability(response, teacher, EDGE, state, result)
    assert response.evidence["features"] == [] and response.preliminary is None
    assert len(response.evidence["baseline_papers"]) == 3

    monkeypatch.setenv("EVIDENCE_PASSAGES_ENABLED", "0")
    response = fresh()
    ss._attach_staff_explainability(response, teacher, EDGE, state, result)
    assert response.evidence is None and response.preliminary is None


def _post_baselines(client, sid):
    for text in _corpus_texts(3):
        r = client.post(f"/students/{sid}/baseline", json={"text": text, "provenance": "verified"})
        assert r.status_code == 200, r.text[:300]


def test_score_api_is_unchanged_with_flags_off_and_adds_evidence_when_on(live_client, store_reset, monkeypatch):
    monkeypatch.setenv("EVIDENCE_PASSAGES_ENABLED", "0")
    monkeypatch.setenv("PRELIMINARY_SCORE_ENABLED", "0")
    sid = "evidence_api_alice"
    _post_baselines(live_client, sid)
    text = _corpus_texts(4)[3]
    off = live_client.post(f"/students/{sid}/score", json={"text": text, "submission_id": "e1"}).json()
    assert off["evidence"] is None and off["preliminary"] is None
    monkeypatch.setenv("EVIDENCE_PASSAGES_ENABLED", "1")
    monkeypatch.setenv("PRELIMINARY_SCORE_ENABLED", "1")
    on = live_client.post(f"/students/{sid}/score", json={"text": text, "submission_id": "e2"}).json()
    assert on["authorship"]["deviation_score"] == off["authorship"]["deviation_score"]
    assert on["recommendation"] == off["recommendation"]
    assert [f["code"] for f in on["evidence"]["features"]] == [
        f["code"] for f in off["interference"]["destructive_features"]]
    assert on["preliminary"]["label"] == ev.PRELIMINARY_LABEL
    # Three approved papers is the score route's floor, so the reading is given
    # (the alpha's exact case); the number is the engine's own deviation.
    assert on["preliminary"]["score"] == round(on["authorship"]["deviation_score"], 2)
    for q in _all_quotes(on["evidence"]):
        if q["paper"] == "this paper":
            assert q["passage"] == text[q["passage_start"]:q["passage_end"]]


def test_text_the_engine_splits_differently_fails_closed_for_sentence_habits():
    text = "The <DOT> marker is odd. Is it? Yes."
    assert ev._sentence_spans(ev.engine_view(text)) is None
    assert ev.read_paper(text, "question_ratio").places is None
    assert ev.read_paper(text, "mean_sentence_length").places is None


def test_overview_and_full_markdown_render():
    baselines = [(f"past paper {i + 1}", t) for i, t in enumerate(PLAIN)]
    overview = ev.countable_overview(EDGE, baselines)
    assert [row["code"] for row in overview] == list(ev.LOCATABLE)
    semicolons = next(row for row in overview if row["code"] == "semicolon_colon_rate")
    assert semicolons["outside_past_range"] is True
    assert ev.countable_overview(EDGE, [])[0]["past_range"] is None
    evidence = ev.build_evidence([_feature("typing_speed_cv"), _feature("sentence_length_variance")], EDGE, baselines)
    # Descriptions come from the code-checked table, also for switched-off groups.
    assert evidence["features"][0]["description"] == feature_info()["typing_speed_cv"]["description"]
    md = ev.render_markdown("sub-1", evidence, ev.preliminary_score(None, None, inconclusive=True), overview)
    assert "Every countable habit (fixed order, not a ranking; numbers only)" in md
    assert "**Preliminary · unvalidated · not a judgment**: – · Can't tell yet: not enough past writing on file" in md
    assert "- What would help: Approve at least" in md
    assert "| This paper | Past papers |" in md
    html_out = ev.render_html("sub-1", {"features": evidence["features"]}, None)
    assert "Measured:" not in html_out


TYPICAL = ("The dog ran. We walked down to the river and sat there quietly. "
           "She said the old bridge had been closed for many years. "
           "The long road ran on and on past every field and farm and river and town "
           "until the light was gone and the night came down on all of us.")


def test_mean_sentence_length_quotes_each_papers_typical_sentences():
    r = ev.read_paper(TYPICAL, "mean_sentence_length")
    assert r.value == 13.5 and [p.words for p in r.places] == [3, 10, 11, 30]
    assert [p.words for p in ev._typical_pick(r.places, r.value, 3)] == [11, 10, 3]


def test_sentence_length_examples_do_not_depend_on_direction():
    past = [("past paper 1", PLAIN[0]), ("past paper 2", TYPICAL)]
    low = ev.build_feature_evidence(_feature("mean_sentence_length", -0.3), TYPICAL, past, rank=1)
    high = ev.build_feature_evidence(_feature("mean_sentence_length", 0.3), TYPICAL, past, rank=1)
    assert low["this_paper"] == high["this_paper"] and low["past_papers"] == high["past_papers"]
    assert [q["words"] for q in low["this_paper"]["examples"]] == [11, 10, 3]
    # Round-robin across papers, each paper's own typical sentence first.
    p1 = ev.read_paper(PLAIN[0], "mean_sentence_length")
    first = ev._typical_pick(p1.places, p1.value, 1)[0].words
    assert [(q["paper"], q["words"]) for q in low["past_papers"]["examples"]][:2] == [("past paper 1", first), ("past paper 2", 11)]


def test_sentence_spread_examples_do_not_repeat_a_sentence():
    places = ev.read_paper("Only one sentence here.", "sentence_length_variance").places
    assert len(ev._spread_pick(places, 3)) == 1
    many = ev.read_paper(PLAIN[0], "sentence_length_variance").places
    assert len(ev._spread_pick(many, 2)) == 2


def test_engine_view_mirrors_paragraph_style_indentation():
    text = "\tMy first paragraph, typed with a tab.\n\n\tMy second paragraph, also tabbed, goes on."
    view = ev.engine_view(text)
    assert view is not None and view.prose.text == pp.preprocess(text)[0]


def test_every_locatable_habit_is_in_exactly_one_family():
    assert list(ev.FAMILIES) == ["Sentence shape", "Linking ideas", "Voice", "Claims and confidence"]
    codes = [c for group in ev.FAMILIES.values() for c in group]
    assert len(codes) == len(set(codes))
    assert sorted(codes) == sorted(ev.LOCATABLE)
    assert ev.family_of("comma_rate") == "Sentence shape"
    assert ev.family_of("typing_speed_cv") is None


@pytest.mark.parametrize("code", list(ev.LOCATABLE))
def test_past_paper_examples_return_the_whole_family_in_order(code):
    out = ev.build_past_paper_examples(code, [("past paper 1", PLAIN[0])])
    assert out["habit"] == code
    assert out["family"] == ev.family_of(code)
    assert [f["code"] for f in out["features"]] == list(ev.FAMILIES[out["family"]])
    assert out["features"][0]["name"] == ev._name_and_description(out["features"][0]["code"])[0]
    assert out["families"][0] == {"name": "Sentence shape", "habits": list(ev.FAMILIES["Sentence shape"])}


@pytest.mark.parametrize("habit", ["discourse_marker_density", "mean_sentence_length"])
def test_past_paper_examples_label_papers_in_order_and_quote_verbatim(habit):
    baselines = [(f"past paper {i + 1}", t) for i, t in enumerate(PLAIN)]
    texts = dict(baselines)
    out = ev.build_past_paper_examples(habit, baselines)
    for feature in out["features"]:
        assert [p["paper"] for p in feature["per_paper"]] == ["past paper 1", "past paper 2", "past paper 3"]
        for paper in feature["per_paper"]:
            text = texts[paper["paper"]]
            assert len(paper["examples"]) <= 3
            for example in paper["examples"]:
                q = example["quote"]
                assert q["passage"] == text[q["passage_start"]:q["passage_end"]]
                if feature["code"] not in ("mean_sentence_length", "sentence_length_variance"):
                    assert example["role"] is None


def test_sentence_length_is_typical_and_variation_is_longest_and_shortest():
    out = ev.build_past_paper_examples("mean_sentence_length", [("past paper 1", TYPICAL)])
    by_code = {f["code"]: f for f in out["features"]}
    mean = by_code["mean_sentence_length"]["per_paper"][0]["examples"]
    assert [(e["role"], e["quote"]["words"]) for e in mean] == [("typical", 11), ("typical", 10), ("typical", 3)]
    var = by_code["sentence_length_variance"]["per_paper"][0]["examples"]
    assert [(e["role"], e["quote"]["words"]) for e in var] == [("longest", 30), ("shortest", 3)]


def test_a_single_sentence_paper_gets_one_variation_quote_without_a_role():
    out = ev.build_past_paper_examples("mean_sentence_length", [("past paper 1", "Only one sentence here.")])
    var = next(f for f in out["features"] if f["code"] == "sentence_length_variance")
    assert [(e["role"], e["quote"]["words"]) for e in var["per_paper"][0]["examples"]] == [(None, 4)]


def test_sentences_of_one_length_are_neither_longest_nor_shortest():
    text = "The cat sat on the mat today. The dog ran in the park now."
    out = ev.build_past_paper_examples("sentence_length_variance", [("past paper 1", text)])
    var = next(f for f in out["features"] if f["code"] == "sentence_length_variance")
    examples = var["per_paper"][0]["examples"]
    assert [(e["role"], e["quote"]["words"]) for e in examples] == [(None, 7), (None, 7)]
    assert [e["quote"]["passage"] for e in examples] == ["The cat sat on the mat today.", "The dog ran in the park now."]


def test_past_paper_examples_rebuild_each_paper_once_however_many_papers():
    # More papers than engine_view's cache holds: each is still rebuilt once, not once per habit.
    baselines = [(f"past paper {i + 1}", f"Paper {i} starts here. " + PLAIN[i % 3]) for i in range(70)]
    ev.engine_view.cache_clear()
    ev.build_past_paper_examples("comma_rate", baselines)
    assert ev.engine_view.cache_info().misses == 70


@pytest.mark.parametrize("text", ["References\nSmith, J. (2020). Night markets. Press.", "   \n  "])
def test_a_past_paper_with_no_measured_sentence_reads_count_zero(text):
    # Back matter only, or whitespace only: the engine measures no sentence at all.
    out = ev.build_past_paper_examples("sentence_length_variance", [("past paper 1", text)])
    var = next(f for f in out["features"] if f["code"] == "sentence_length_variance")
    (paper,) = var["per_paper"]
    assert paper["count"] == 0
    assert paper["examples"] == []


def test_a_paper_that_cannot_be_located_has_no_examples_and_says_so(monkeypatch):
    monkeypatch.setattr(ev, "_original_sentences", lambda view: None)
    out = ev.build_past_paper_examples("comma_rate", [("past paper 1", PLAIN[0])])
    for feature in out["features"]:
        assert feature["note"] == ev.NOT_LOCATED_NOTE
        for paper in feature["per_paper"]:
            assert paper["examples"] == [] and paper["count"] is None
            assert isinstance(paper["value"], float)


def test_no_past_papers_gives_empty_lists():
    out = ev.build_past_paper_examples("comma_rate", [])
    assert len(out["features"]) == len(ev.FAMILIES["Sentence shape"]) == 9
    for feature in out["features"]:
        assert feature["per_paper"] == [] and "note" not in feature


def test_unknown_habit_is_refused():
    for habit in ("typing_speed_cv", "nope"):
        with pytest.raises(ValueError):
            ev.build_past_paper_examples(habit, [])


def test_a_failed_range_count_leaves_the_preliminary_reading_without_it(monkeypatch, caplog):
    from original.routers import students_scoring as ss

    monkeypatch.setenv("EVIDENCE_PASSAGES_ENABLED", "0")
    monkeypatch.setenv("PRELIMINARY_SCORE_ENABLED", "1")

    def broken(*_a, **_k):
        raise ValueError("vectors of different lengths")

    monkeypatch.setattr(ev, "range_detail", broken)
    flat = [0.5] * FEATURE_DIM
    result = SimpleNamespace(
        baseline_confidence=SimpleNamespace(authenticated_count=5, effective_sample_count=3.2),
        authorship=SimpleNamespace(deviation_score=0.66),
        recommendation=SimpleNamespace(action="schedule_conversation"),
        interference=SimpleNamespace(destructive_features=[]),
        feature_vector={code: 0.5 for code in ALL_FEATURE_CODES},
    )
    state = SimpleNamespace(
        samples=[SimpleNamespace(text=t, auth_weight=1.0, vector=flat) for t in PLAIN],
        baseline_mean=flat,
    )
    response = SimpleNamespace(evidence=None, preliminary=None)
    teacher = SimpleNamespace(state=SimpleNamespace(principal=SimpleNamespace(role="professor")))
    with caplog.at_level(logging.ERROR):
        ss._attach_staff_explainability(response, teacher, EDGE, state, result, approved=5)
    assert response.preliminary.score == 0.66
    prelim = response.preliminary
    assert prelim.habits_outside is None and prelim.habits_compared is None
    assert "range counts failed; omitted" in caplog.text


def test_report_headline_falls_back_for_a_stored_preliminary_without_a_reading():
    """A preliminary stored before the reading existed: the middle band's words
    are never the headline; other bands keep their words."""
    assert ev._headline({"band": "monitor", "band_words": ev.BAND_WORDS["monitor"]}) == ev.CANT_TELL_WORDS
    assert ev._headline({"band": "escalate", "band_words": ev.BAND_WORDS["escalate"]}) == ev.BAND_WORDS["escalate"]
    assert ev._headline({"band": None, "band_words": None}) == ev.CANT_TELL_WORDS
