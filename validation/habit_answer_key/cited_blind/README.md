# Citation papers marked blind

Ten student-style papers (grades 6 to 12) with a hand-marked key for the Group C
habits (sources and lists).

**Who made it.** Claude (an AI agent), working as a separate marker from the one
who repaired the citation counters. These are not real student papers. The
people, books, websites and studies are invented, except Macbeth, the King James
Bible and well-known names and events.

**Blind.** The marker read only the Group C definitions. The marker did not open
the counters, the tests, the other answer keys or the reports, and ran no
counter on these papers. The marker did have the project's general instructions
(`CLAUDE.md`), which describe some habits in outline. The writer and the marker
are the same agent, so the papers may be tidier to mark than real ones.

**Files.** The papers are `01` to `10` (`.txt`). `key.json` holds every mark and
the values. `python3 check_key.py` confirms that each marked piece of text
stands in its paper and that the values follow from the marks. It cannot tell
whether a mark is right.

The check script caught three wrong quotation marks (02 sentences 3 and 4, 10
sentence 21), none in a sentence with a citation, so no value moved. Each paper
was then read again from the start; that changed no mark and added notes on
close calls.

## How the definitions were read

The definitions leave these open. Each choice can move a value.

- **One credit, one citation.** A name in the sentence plus its bracket for the
  same source is one citation, with the bracket's format. Two sources in one
  bracket are two citations. A name alone is a citation when the sentence reports
  what the source says or is about; its format is `signal`.
- **"He says", "the site says"** name no source. The verb is marked, but the
  sentence is not a citation.
- **Drawing at random** is without putting back, for verbs and for citations.
- **Verb levels not in the definitions.** 1: note, admit. 0.5: write, tell,
  report, describe, explain, warn, call. "Explain" and "note" are the least sure.
- **Not sources:** characters, family, classmates, "some people", and a teacher
  who told the writer something.
- **Author and page style** also covers a page alone, a bare web name in brackets
  and a bracketed Ibid.
- **`ibid_usage_rate`** is given for paper 06 as a share of its bracketed
  citations. Papers with no Ibid. and no notes have no reading.
- **`citation_density_cv`** divides by the number of paragraphs (population SD).
  Headings and lists of sources are not paragraphs; a block quotation belongs to
  the paragraph before it; a set-out list is a paragraph. The definition gives no
  floor, so papers 07 (2 citations) and 10 (1) have a value that says little.
- **`block_quote_rate`** is per 1,000 words of body: sentences, list lines and
  block quotations, without headings, notes, sources or the block's own citation.
  A paper with no block quotation gets 0.
- **"Finally"** counts as a list item when it closes a First, Second series.
  "The first problem", "The second problem" count too.
- **A missing full stop** still ends a sentence when a new one plainly starts.

## Close calls

The `unsure` list of each paper in `key.json` has them all. Those that move a
value most:

- 04: two letters by one person count as one source.
- 05: "Teller is not saying that promises are bad" counts as a citation with no
  marker.
- 06: "(qtd. in Vandermeer 102)" is credited to Vandermeer, who is not named in
  the sentence. A bracketed Ibid. read as a note would make the style value 6/9.
- 07: materials and procedure count as paragraphs with no citations.
- 08: a teacher's remark to the writer is not a source.
- 09: the Bible is one source, not one per book. "James 2:17 says" is a scripture
  reference that is named in the sentence.

## First look, before any repair (2026-12-24)

`python -m validation.habit_answer_key.cited_blind.run` compares the counters
with the key. This is its first result, on the counters as they stood at
20d71312, before anyone changed them because of these papers. **It is the only
figure here that says anything about new papers**: the mistakes below were then
used to repair the counters.

89 citations marked, 80 found: 23 missed, 14 added (a citation credited to
the wrong source is one of each).

| Habit | Right, of 10 papers | Right where the key has a value |
|---|---|---|
| signal_verb_entropy | 5 | 2 of 7 |
| signal_verb_assertiveness | 5 | 2 of 7 |
| source_loyalty_index | 6 | 4 of 8 |
| citation_position_pref | 5 | 3 of 8 |
| paraphrase_density | 7 | 5 of 8 |
| citation_style_consistency | 8 | 5 of 7 |
| ibid_usage_rate | 9 | 1 of 2 |
| citation_density_cv | 3 | 3 of 10 |
| list_marker_preference | 8 | 2 of 4 |

Right means within 0.011. Block-quotation words were right on all ten papers
(paper 06 has two blocks, 69 + 64 = 133 words).

## After the repair (2026-12-24)

These papers were used to find the faults, so the figures below say the faults
are gone, not how the counters do on a new paper. 89 marked, 88 found: 1
missed, 0 added.

| Habit | Right, of 10 papers | Right where the key has a value |
|---|---|---|
| signal_verb_entropy | 6 | 3 of 7 |
| signal_verb_assertiveness | 6 | 3 of 7 |
| source_loyalty_index | 10 | 8 of 8 |
| citation_position_pref | 9 | 7 of 8 |
| paraphrase_density | 9 | 7 of 8 |
| citation_style_consistency | 10 | 7 of 7 |
| ibid_usage_rate | 10 | 2 of 2 |
| citation_density_cv | 6 | 6 of 10 |
| list_marker_preference | 10 | 4 of 4 |

What is left is where the key and the definitions, or this key and the older
one (`../cited`), can both be read two ways. The counter was left alone:

- **Pronouns** (settled later the same day). "She argues", "He also found": this
  key marks the verb; the older one did not, and was changed. The counter now
  counts a verb whose pronoun stands for a source named just before in the
  paragraph. The two verb habits then read right on 9 of 10 papers, 6 of the 7
  where the key has a value (they were 6 and 3 when the table above was made).
- **"Keane calls this ..."** and **"notes"**: "call" is a reporting verb here
  and not in the older key; "note" is 1 here and 0.5 there (09).
- **05, first sentence**: an author and title with no verb and no page is a
  citation here and a mention in the older key.
- **citation_density_cv**: 07 and 10 have fewer than the three citations the
  approved definition asks for. 08 was pasted without blank lines, so it is one
  paragraph unless `PARAGRAPH_BREAKS_ENABLED` is on.
