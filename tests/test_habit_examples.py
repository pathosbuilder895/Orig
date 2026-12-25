"""Every habit a teacher sees has an example (original/habit_examples.py).

Owner's rule, 2026-12-25: every displayed habit needs an example and an
explanation, also one that is combined with another, and a habit that reads the
whole paper shows passages from the parts it reads. Pinned here: no habit is
left without one, every passage is the stored text character for character, the
marks are what the counter counted, and an example that cannot be given says so
or is left out, never made up.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from original import evidence as ev
from original import habit_examples as hx
from original.features import feature_flags as ff
from original.features.baseline_scope import NOT_COMPUTED_FOR_BASELINES
from original.features.opportunity import SET_ASIDE_V3

ROOT = Path(__file__).resolve().parents[1]
KEY = sorted((ROOT / "validation/habit_answer_key").rglob("*.txt"))
PLAIN = (
    "The dog ran to the lake, and it swam. My brother laughed because the dog was wet. "
    "It was cold; we went home early. Why did we go at all? The lake is far from the house. "
    "The house is warm.\n\n"
    "Still, the lake is a good place. We may go again when the sun is out. "
    "The dog will want to swim, but my brother will not. He likes the house, which is warm. "
    "In the end, we all like the lake (most of the time).\n\n"
    "Grace and faith matter to my mother. She said that the church by the lake is old. "
    "I think it is lovely! The windows are blue and the door is red. What will we do next?"
)
SOURCES = (
    "Rivera argues that sleep matters (12). Chen suggests that schools start too early (40). "
    "Teens need more rest (Rivera 15). Rivera shows that naps help (18). "
    'Lopez writes, "Sleep is the best medicine for a tired class" (Lopez 9). '
    "Some readers may disagree (Smith, 2019).\n\n"
    "The longest passage in the book is worth reading in full:\n\n"
    "    Sleep is not a gift that the school gives to the child. It is a need, like bread and "
    "water, and a school that forgets it will spend the day teaching tired children who cannot "
    "hear a word that is said to them, however good the lesson may be.\n\n"
    "Rivera would agree with every word of it, and so would any teacher of a first class "
    "(Rivera 20). "
    "The teacher sees the tired class first. The class sees the clock."
    "\n\nA school that starts later gives its students time to eat "
    "and to wake before the first class."
)
NOTES = (
    "Grace is free, as Smith argues.1 It holds for everyone.2 The church has always said so.3\n\n"
    "Notes\n1. John Smith, Grace (London: SPCK, 1999), 45.\n2. Ibid., 46.\n3. Ibid., 47."
)
SHORT = "We went home."
ONE_LINE = "It rained all day and we stayed in the house and read our books until the sun was gone."
SAME = "Go now. Go now. Go now. Go now. Go now. Go now. Go now. Go now. Go now."
LISTED = "Milk\nBread\nEggs"
MADE = {
    "plain": PLAIN, "sources": SOURCES, "notes": NOTES, "short": SHORT, "one_line": ONE_LINE,
    "same": SAME, "listed": LISTED, "long": "\n\n".join([PLAIN, SOURCES, PLAIN]),
    "one_block": " ".join(PLAIN.split()), "long_sentence": "We walked and " * 90 + "stopped.",
}  # fmt: skip


def _texts():
    return [*MADE.items(), *((p.stem, p.read_text(encoding="utf-8")) for p in KEY[:4])]


@pytest.fixture(params=_texts(), ids=lambda t: t[0])
def sides(request):
    text = request.param[1]
    with ff.measuring("fs3"):
        return text, {code: hx.example_side(code, text, "p") for code in hx.EXAMPLES}


def test_every_habit_a_teacher_sees_is_quoted_or_has_an_example():
    from original.constants import ALL_FEATURE_CODES
    from original.evidence_features import feature_info

    off = {c for c in ALL_FEATURE_CODES if c.startswith("_")} | {
        c for c, i in feature_info().items() if i.get("kind") == "off"
    }
    with ff.measuring("fs3"):
        listed = {
            f["code"] for f in ev.build_all_features(PLAIN, [("past paper 1", PLAIN)])
            if f["kind"] in {"located", "whole_text"}
        }  # fmt: skip
    needed = listed - off - set(SET_ASIDE_V3) - set(NOT_COMPUTED_FOR_BASELINES)
    assert needed - set(ev.LOCATABLE) <= set(hx.EXAMPLES)
    assert not set(hx.EXAMPLES) & set(ev.LOCATABLE)
    assert len(hx.EXAMPLES) == 45


def test_every_passage_is_the_stored_text(sides):
    text, by_code = sides
    for code, side in by_code.items():
        for x in (side or {}).get("passages", []):
            joined = "".join(q.get("t", "") for q in x["parts"])
            assert joined == ev._shown(text, x["start"], x["end"]), code
            assert 0 <= x["start"] < x["end"] <= len(text), code


def test_an_example_or_the_reason_there_is_none(sides):
    _, by_code = sides
    for code, side in by_code.items():
        if side is None:
            continue
        assert side["passages"] or side["none"], code
        assert not (side["passages"] and "none" in side), code
        words = side.get("reading", "") + side.get("none", "") + hx.EXAMPLES[code].what
        assert "\u2014" not in words and "\u2013" not in words
        for x in side["passages"]:
            assert all(q.get("k") in (None, 1, 2) for q in x["parts"]), code
            assert all(q.get("t") or q.get("n") for q in x["parts"]), code


@pytest.mark.parametrize("name", ["plain", "sources", "long"])
def test_an_ordinary_paper_gets_a_passage_for_almost_every_habit(name):
    with ff.measuring("fs3"):
        sides = {c: hx.example_side(c, MADE[name], "p") for c in hx.EXAMPLES}
    assert None not in sides.values()
    without = {c for c, s in sides.items() if not s["passages"]}
    sourced = {
        "signal_verb_entropy", "signal_verb_assertiveness", "source_loyalty_index",
        "block_quote_rate", "ibid_usage_rate", "citation_position_pref", "paraphrase_density",
        "citation_style_consistency",
    }  # fmt: skip
    # The sources text is too short for the one that needs 100 words.
    allowed = {"ibid_usage_rate", "theological_register_score", "vocabulary_introduction_rate"} | (
        sourced if name == "plain" else set()
    )
    assert without <= allowed


def _side(code, text):
    with ff.measuring("fs3"):
        return hx.example_side(code, text, "p")


def _marked(side, kind=1):
    return [q["t"] for x in side["passages"] for q in x["parts"] if q.get("k") == kind]


def test_a_whole_paper_habit_shows_the_start_the_middle_and_the_end():
    side = _side("adverb_rate", MADE["long"])
    leads = [x.get("lead") for x in side["passages"]]
    assert leads == ["From the start", "From the middle", "From the end"]
    at = [x["start"] for x in side["passages"]]
    assert at == sorted(at) and at[-1] > len(MADE["long"]) / 2


def test_sentence_starters_come_from_three_paragraphs():
    side = _side("sentence_opener_variety", PLAIN)
    leads = [x["lead"] for x in side["passages"] if x.get("lead")]
    assert leads == ["Paragraph 1", "Paragraph 2", "Paragraph 3"]
    assert _marked(side)[:3] == ["The", "My", "It"]
    assert "\u201cthe\u201d (" in side["reading"]


def test_paragraph_length_shows_how_each_paragraph_starts():
    side = _side("avg_paragraph_length", PLAIN)
    assert [x["lead"] for x in side["passages"]] == ["Paragraph 1", "Paragraph 2", "Paragraph 3"]
    assert [x["parts"][-1]["n"] for x in side["passages"]] == [
        "6 sentences",
        "5 sentences",
        "5 sentences",
    ]
    assert side["reading"] == "3 paragraphs, 5.3 sentences each on average."


def test_the_marks_are_what_the_line_under_them_counts():
    for code, word in (("adjective_rate", "adjective"), ("stop_word_ratio", "very common word")):
        side = _side(code, PLAIN)
        assert side["reading"].startswith(f"{len(_marked(side))} of these ")
        assert word in side["reading"]
    side = _side("noun_verb_ratio", PLAIN)
    n, v = len(_marked(side)), len(_marked(side, 2))
    assert side["reading"] == f"{n} nouns and {v} verbs in these words."


def test_sources_are_marked_where_they_are_named():
    side = _side("citation_position_pref", SOURCES)
    named, bracket = side["passages"]
    assert named["lead"] == "Named in the sentence"
    assert [q["t"] for q in named["parts"] if "k" in q] == ["Rivera"]
    assert bracket["lead"] == "Only in the bracket or note"
    assert _marked(_side("ibid_usage_rate", NOTES)) == ["Ibid.", "Ibid."]
    assert "set-off quotation" in _side("block_quote_rate", SOURCES)["reading"]


def test_a_paper_without_the_habit_says_so():
    assert _side("source_loyalty_index", PLAIN)["none"].startswith("No formal citation")
    assert _side("transition_predictability", ONE_LINE)["passages"] == []
    assert _side("theological_register_score", ONE_LINE)["none"]


def test_the_lines_about_sources_read_right_for_one_and_for_none():
    named = "Rivera shows that naps help every tired class in the school (18)."
    assert _side("citation_position_pref", named)["reading"] == (
        "Its only citation names the source this way."
    )
    bracket = "Teens need more rest in every tired class in the school (Rivera 15)."
    side = _side("citation_position_pref", bracket)
    assert side["reading"] == "Its only citation does not name the source this way."
    assert _side("paraphrase_density", named)["reading"] == (
        "Its only sentence that credits a source does not quote it."
    )
    notes = (
        "Grace is free, as Smith argues.1\n\nNotes\n1. John Smith, Grace (London: SPCK, 1999), 45."
    )
    assert "says ibid." in _side("ibid_usage_rate", notes)["none"]


def test_no_example_when_the_sources_cannot_be_placed(monkeypatch):
    monkeypatch.setattr(hx.Paper, "citations", None)
    fresh = SOURCES + " It is late."  # papers already read are kept
    assert _side("source_loyalty_index", fresh) is None
    assert _side("stop_word_ratio", fresh)["passages"]


def test_paragraphs_with_nothing_in_common_say_so():
    text = (
        "The river cuts a deep valley through the old mountains every single spring.\n\n"
        "Bakers mix flour, yeast and salt before dawn while children sleep upstairs."
    )
    assert "share a key word" in _side("transition_predictability", text)["none"]


def test_nothing_under_the_counting_it_does_not_describe():
    with ff.measuring("v1"):
        assert all(hx.example_side(c, PLAIN, "p") is None for c in hx.EXAMPLES)
        assert not ev.can_show("adverb_rate")
        assert hx.illustrate("adverb_rate", PLAIN, [("past paper 1", PLAIN)], [0.5]) is None
        rows = ev.build_all_features(PLAIN, [("past paper 1", PLAIN)])
    assert not any("illustration" in f for f in rows)


def test_a_failure_leaves_the_example_out_and_nothing_else(monkeypatch):
    def broken(_):
        raise ValueError("no")

    monkeypatch.setitem(hx.EXAMPLES, "adverb_rate", hx.Example("x", broken))
    assert _side("adverb_rate", PLAIN) is None
    assert _side("not_a_habit", PLAIN) is None
    assert _side("adverb_rate", "") is None


def test_the_past_paper_shown_is_the_most_typical_one():
    past = [("past paper 1", SHORT), ("past paper 2", PLAIN), ("past paper 3", SOURCES)]
    with ff.measuring("fs3"):
        out = hx.illustrate("adverb_rate", PLAIN, past, [0.1, 0.5, 0.8])
        assert out["past_paper"]["paper"] == "past paper 2"
        none = hx.illustrate("adverb_rate", PLAIN, past, [None] * 3)
        assert none["past_paper"] is None and none["this_paper"]["passages"]
        few = hx.illustrate("adverb_rate", PLAIN, [], [], too_few=True)
        assert few["this_paper"]["reading"].endswith(hx.TOO_FEW)
    assert hx._closest_paper([0.4, 0.4]) == 1  # the newest of equals


def test_the_evidence_carries_it_with_a_note_that_fits():
    with ff.measuring("fs3"):
        rows = {
            f["code"]: f
            for f in ev.build_all_features(
                PLAIN, [("past paper 1", SOURCES), ("past paper 2", PLAIN)]
            )
        }
        alone = {f["code"]: f for f in ev.build_all_features(PLAIN, [])}
    shown = rows["adverb_rate"]
    assert shown["illustration"]["this_paper"]["paper"] == "this paper"
    assert shown["note"] == ev.SHOWN_BY_EXAMPLE_NOTE
    assert "No single sentence" not in rows["type_token_ratio"]["note"]
    assert rows["noun_verb_ratio"]["illustration"]["legend"] == ["noun", "verb"]
    assert alone["adverb_rate"]["illustration"]["past_paper"] is None
    assert "illustration" not in rows["comma_rate"]


def test_past_papers_alone_show_a_whole_paper_habit():
    with ff.measuring("fs3"):
        assert ev.can_show("noun_verb_ratio") and ev.can_show("comma_rate")
        assert not ev.can_show("typing_speed_cv")
        out = ev.build_past_paper_examples("noun_verb_ratio", [("past paper 1", PLAIN)])
        plain = ev.build_past_paper_examples("adverb_rate", [("past paper 1", PLAIN)])
    (f,) = out["features"]
    assert out["habit"] == "noun_verb_ratio" and f["legend"] == ["noun", "verb"]
    assert f["per_paper"][0]["example"]["passages"]
    assert "legend" not in plain["features"][0]


def test_the_marks_follow_counting_rules_10():
    """Examples and counters read the same word classes, the same paragraphs and
    the same argument steps (rules 10, docs/research/2026-12-25-seven-counting-slips.md)."""
    from original.features import tier5
    from original.features.tier1 import TextDoc

    text = MADE["one_line"]
    with ff.measuring("fs3"):
        nouns, verbs = tier5.noun_verb_counts_v3(TextDoc(text))
    side = _side("noun_verb_ratio", text)
    assert (len(_marked(side)), len(_marked(side, 2))) == (nouns, verbs)

    one_return = PLAIN.replace("\n\n", "\n")
    size = _side("avg_paragraph_length", one_return)
    assert size["reading"] == "3 paragraphs, 5.3 sentences each on average."
    assert _side("transition_predictability", one_return)["passages"]
    alone = _side("avg_paragraph_length", ONE_LINE)
    assert alone["none"] == "This paper has too few paragraphs to show an average."

    told = 'She said, "But we should stay." We sat by the lake. It was warm.'
    # Quoting is a step (evidence); the "but" inside it is not the writer's contrast.
    steps = _side("structural_centrist_penalty", told)["reading"]
    assert "evidence (1)" in steps and "contrast" not in steps
    assert "speaks" not in _marked(_side("perplexity_proxy", "He speaks to us often. " * 4))
