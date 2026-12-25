# Final blind test, third set: citation papers (Group C, sources and lists)

Twelve student-style papers (grades 5 to 12) with a hand-marked key, for a
never-seen test of the counters.

**Who made it.** Claude (an AI agent), writer and marker in one. These are not
real student papers. The critics, studies, websites, books of criticism and the
family are invented. Romeo and Juliet, The Giver, Hatchet, Frankenstein and the
1911 Triangle fire are real, but quotations, line and page numbers and details
were written from memory or made up and were not checked. The footnoted history
sources are invented.

**Blind.** Read: `definitions.md`, and only the README, `key.json` and
`check_key.py` of `final_blind/`, for the format and its reading rules. Not
opened: any other file in the project or in `habits/`, any counter, test or
report. No counter was run. The marker did have the project's general
instructions (`CLAUDE.md`) in context, which describe some habits in outline.
Keep this folder away from anyone repairing the counters.

**Files.** Papers `01` to `12` (`.txt`), `key.json`, `check_key.py`.
`python3 check_key.py` confirms that every mark stands in its paper and that the
values follow from the marks. It cannot tell whether a mark is right. The
`marks_*.py`, `unsure.json` and `build.py` files are how the key was written:
each sentence split and each citation, verb and list item marked by hand; the
script only assembles the files and does the arithmetic.

**Mix.** 01-07 MLA or APA essays; 08 book report with page numbers; 09 history
with footnotes; 10 persuasive with websites; 11 short science report; 12 no
citations, many names and brackets.

After marking, every paper was read again from the text files. That pass changed:
characters no longer counted as sources (03, 07), bare mentions of an author or
title dropped as citations (07, 08), "Our textbook says" made a verb only (11).
Paper 07's block quotation was lengthened and the sentence after it moved to the
next paragraph so that the paragraph count is not in doubt.

## Choices

The reading rules of `final_blind/README.md` are kept (one credit is one
citation; a pronoun, "the website" or "the author" names no source; a page alone
is author-page; act.scene.line is play; op. cit. counts with ibid.). Verb levels
beyond the definitions: 1 admit, note, observe, remind; 0.5 write, report,
describe, explain, call, state, contend, caution, remember; 0 suggest, believe,
think.

## Close calls

Each paper's `unsure` list in `key.json` has them all. Those that move a value
most:

- 02: "(p. 63)" read as author-date would make the style value 1, not 6/7.
- 02, 09: "the evidence suggests" and "Rose Adler remembered" are marked verbs.
- 03, 07: what a character says or explains is not a source's verb.
- 08: the opening sentence naming the book is not counted as a citation.
- 11: "Our textbook says" is not counted as a citation.

## First look (2026-12-24, counters as they stood, before any repair)

78 citations marked. The counter found 76: 69 the key has (9 missed) and 7 it
does not. The papers, the key and the marks have not been changed since.

| Habit | Right, of 12 papers | Right where the key has a value |
|---|---|---|
| signal_verb_entropy | 10 | 5 of 7 |
| signal_verb_assertiveness | 7 | 2 of 7 |
| source_loyalty_index | 10 | 8 of 10 |
| citation_position_pref | 9 | 7 of 10 |
| paraphrase_density | 9 | 7 of 10 |
| citation_style_consistency | 9 | 6 of 9 |
| ibid_usage_rate | 12 | 1 of 1 |
| citation_density_cv | 9 | 8 of 11 |
| list_marker_preference | 11 | 1 of 2 |

## After the repair (same day)

These papers were used to find the faults, so this says the faults are gone,
not how the counters do on a new paper. 78 marked, 77 found: 1 truly missed; the
comparison also lists the two of paper 11 as missed and added, because it puts
them one paragraph later (below). No reporting verb is missed or added. Run
`PYTHONPATH=. .venv/bin/python -m validation.habit_answer_key.cited_blind3.run`.

| Habit | Right, of 12 papers | Right where the key has a value |
|---|---|---|
| signal_verb_entropy | 12 | 7 of 7 |
| signal_verb_assertiveness | 10 | 5 of 7 |
| source_loyalty_index | 11 | 9 of 10 |
| citation_position_pref | 11 | 9 of 10 |
| paraphrase_density | 11 | 9 of 10 |
| citation_style_consistency | 10 | 7 of 9 |
| ibid_usage_rate | 12 | 1 of 1 |
| citation_density_cv | 10 | 9 of 11 |
| list_marker_preference | 11 | 1 of 2 |

Left alone, because this key and an earlier one disagree:

- **01 and 02, signal_verb_assertiveness.** "Note" is 1 here and 0.5 in the
  definitions of `../cited/README.md`.
- **02 and 04, citation_style_consistency.** "(p. 63)" in a paper that cites by
  date is author-page here. `../cited` marks the same thing, "Pruitt acknowledges
  ... (p. 118)", as author-date, and so does the rule approved on 2026-12-18. The
  short definition ("author-page includes page only") supports this key. Taking
  this key's side makes a reading of `cited`, `cited_blind` or `cited_blind2`
  wrong, so the counter keeps the older rule until someone decides.
- **03, four readings.** "In the book The Giver by Lois Lowry, everything is calm"
  has no reporting verb. It is a citation here and a mention in `../cited`
  ("In the novel Finding Ida by Ruth Calloway, the people ...").

Left alone for other reasons:

- **05 list_marker_preference.** "First of all" is not read by the list counter
  in tier 6.
- **11 citation_density_cv.** The key works it out from two citations; the counter
  needs three. The title and the two writers' names, on lines of their own, are
  also counted as a paragraph.
