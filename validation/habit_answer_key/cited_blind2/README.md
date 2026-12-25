# Final blind test: citation papers (Group C, sources and lists)

Ten student-style papers (grades 6 to 12) with a hand-marked key, for one last
check of counters that nobody has tuned on them.

**Who made it.** Claude (an AI agent), writer and marker in one. These are not
real student papers, and one hand may have made them tidier than real ones. The
sources are invented, except The Rime of the Ancient Mariner, the US
Constitution, three Supreme Court cases and the facts about the Endurance.

**Blind.** Read: Group C of `definitions.md`, and the README, `key.json` and
`check_key.py` of the earlier cited_blind set, for the format and its reading
rules. Not opened: any counter, test, other answer key or report. No counter was
run on these papers. The marker did have the project's general instructions
(`CLAUDE.md`), which describe some habits in outline. Keep this folder away from
anyone repairing the counters; once a counter is changed because of it, it is no
longer a blind test.

**Files.** Papers `01` to `10` (`.txt`), `key.json`, `check_key.py`.
`python3 check_key.py` confirms that every mark stands in its paper and that the
values follow from the marks. It cannot tell whether a mark is right. The
arithmetic is the earlier set's, unchanged; only text handling was extended
(curly quotation marks, notes written `[1] ...`, op. cit. notes, the title list).

After marking, each paper was read again from the text files against its marks.
No mark changed. Paper 08 was given back about two thirds of its full stops,
because without any it was messier than a real paper; its values did not move.

## Choices

The earlier set's reading rules are kept: one credit is one citation, a pronoun
or "the website" names no source, a page alone is author-page, draws are without
putting back, a set-out list is a paragraph, a block quotation belongs to the
paragraph before it. Added here:

- **Verbs not in the definitions.** 0.5: conclude, rule, state, insist,
  complain, besides the earlier write, tell, report, describe, explain, warn and
  call. 1: admit.
- **Line numbers of a poem** use the `play` format, a numbered place in a text.
- **A constitution section** uses the `scripture` format for the same reason.
- **A court case with its year** is author-date, with the case as the author.
- **op. cit.** counts with ibid.
- **"On page 62"** in the sentence counts as a page-only marker.

## Close calls

Each paper's `unsure` list in `key.json` has them all. Those that move a value
most:

- 01: line numbers read as pages would make the style value 1 instead of 0.6.
- 02: without op. cit. the ibid. share is 4/13, not 5/13.
- 04: both block quotations are single pasted lines without quotation marks, one
  with no indent at all. "There the joke fails:" credits its source only after
  the block.
- 06: the Constitution as author-date would make the style value 1, not 12/13.
  "The justices ruled" is marked as a source's verb, but names no source.
- 07: the reporter and the newspaper article are one source.
- 08: bare names in brackets, "(asnn.example)" and "(Ferrante-Diaz)", are put
  with author-page. Eight sentences have no full stop.
- 10: only four reporting verbs, so the two verb habits have no reading.
- 01, 04, 10: a first mention that names the work and says what it is about is
  one signal phrase citation.

## First look (2026-12-24, counters as they stood, before any repair)

104 citations marked. The counter found 77 citations: 67 the key has (37 missed)
and 10 it does not (most of them in the right place, credited to nobody or to the
wrong source). The papers, the key and the marks have not been changed since.

| Habit | Right, of 10 papers | Right where the key has a value |
|---|---|---|
| signal_verb_entropy | 3 | 1 of 8 |
| signal_verb_assertiveness | 4 | 2 of 8 |
| source_loyalty_index | 2 | 1 of 9 |
| citation_position_pref | 5 | 4 of 9 |
| paraphrase_density | 4 | 3 of 9 |
| citation_style_consistency | 8 | 5 of 7 |
| ibid_usage_rate | 10 | 1 of 1 |
| citation_density_cv | 2 | 1 of 9 |
| list_marker_preference | 9 | 1 of 2 |

## After the repair (same day)

These papers were used to find the faults, so this says the faults are gone,
not how the counters do on a new paper (see `../cited_own_check` for that).
104 marked, 104 found: 0 missed, 0 added. Run
`PYTHONPATH=. .venv/bin/python -m validation.habit_answer_key.cited_blind2.run`.

| Habit | Right, of 10 papers | Right where the key has a value |
|---|---|---|
| signal_verb_entropy | 10 | 8 of 8 |
| signal_verb_assertiveness | 10 | 8 of 8 |
| source_loyalty_index | 9 | 8 of 9 |
| citation_position_pref | 10 | 9 of 9 |
| paraphrase_density | 9 | 8 of 9 |
| citation_style_consistency | 10 | 7 of 7 |
| ibid_usage_rate | 10 | 1 of 1 |
| citation_density_cv | 8 | 7 of 9 |
| list_marker_preference | 9 | 1 of 2 |

What the misses had in common: a name the parser cannot read (hyphens, accents,
web addresses, long organisations, court cases); a full stop inside a name read
as the end of a sentence; line numbers of a poem; unusual bracket shapes; a page
given in the sentence; a work introduced by what it is about; reporting verbs
not on the list; "Asante writes," between commas; a misspelled sources heading.

Left alone, because key and definition can be read two ways or the cause is
elsewhere:

- **03 source_loyalty_index.** This key takes Falk (2016) and Falk and Adeyinka
  (2021) as two sources; the older keys know a source by its first author.
- **07 and 08 citation_density_cv.** Pasted without blank lines, so each is one
  paragraph unless `PARAGRAPH_BREAKS_ENABLED` is on.
- **08.** Two sentences without a full stop run together, and two list openers
  ("First of all there is") are not read by the list counter in tier 6.
- **A work and its author with no verb.** "In Teller's novel The Salt Road, Isla
  promises" is a citation in the blind keys and a mention in the oldest one. The
  counter counts it only when the work is said to be about something.

The comparison (`cited_blind/run.py`) was changed too: it now matches a key's
source by either half of a hyphenated name, by initials and by a web address. The
first-look counts above were worked out again with that matching; before it, a
found "Quintao-Hale" was listed as missed and added.
`check_key.py` had one long line wrapped.
