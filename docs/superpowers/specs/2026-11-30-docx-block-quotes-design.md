# Block quotes in Word files, and a harness that measures quotations: design

**Date:** 2026-11-30
**Status:** approved by Andrew on 2026-11-30 and amended during the build;
each amendment, with its reason, is listed in "Changes made during the build
(for Andrew's sign-off)" at the end, and the sections below describe the rule
as built. Andrew decided (2026-11-30) that a set-aside .docx block quote
counts toward the block-quote habit, "but first go back and adjust": this
design reads that as handling the jump in that habit for students whose past
papers could not show a block quote (see "Counting the habit, and the
transition guard").
**Background:** `docs/research/2026-11-30-measurement-exclusion-gap-map.md` (the
gap map this design follows from), ADR-014 (versioned measurements), ADR-015
(document parts), `validation/diagnostics/document_parts_v2/README.md`.

## Why

The brief of 30 Nov 2026 asks that material which is not the student's prose
never enter the measured text, and names quotations, especially Scripture. A
paper's quotations are someone else's writing.

Original already removes a long quotation when it can see one: a quoted run
over 40 words, or a paragraph indented with spaces or tabs
(`original/features/preprocess.py:446-475`). It cannot see one in a Word file.
The .docx reader keeps each paragraph's words and drops its style and indent
(`original/upload_utils.py:183-207`), so a block quote in a .docx arrives as an
ordinary paragraph and is measured as the student's own writing, with the
splitter on or off. On one published essay a single 108-word block quote
arriving that way moved 61 of the 109 measurements (gap map, appendix).
Seminary papers, Original's later audience, often carry several block quotes.

What B does not buy: it does not make every input type agree. Today a block
quote is measured as prose in a .docx, a paste from Word (which, as far as is
known, loses the indent) and a PDF, and set aside only in a paste that kept the
indent. After B a .docx joins the indented paste, so it moves away from the
Word paste and the PDF. The reason for B is the brief's, quotations out of the
student's prose, not consistency across input types.

Andrew chose (2026-11-30) to plan both parts of the gap map's recommendation
together: **A**, measure quotations across input types and guard the result
with tests; **B**, read Word styles and indents so a .docx block quote is set
aside.

## Goals

1. Know, per input type (blank-line paste, Word-style paste, .docx, PDF), how
   much a block quote, short Scripture quotations, a Scripture block quote and
   discursive footnotes move the reading, before and after B; and how much a
   new .docx read by B moves against past papers read before B.
2. With the splitter on, a block quote in a .docx is kept out of the measured
   prose and counted toward the block-quote habit, so the .docx measures
   exactly as the same paper pasted with the quote indented (all 109
   measurements). *As built:* this holds for a quote in a quotation style
   (Quote, Intense Quote, Block Text, a style name holding "quote"). A quote
   set in by hand is only listed for the teacher and measured as prose until
   the teacher sets it aside (Ruling 25 below). A quote carrying a real
   footnote reference differs from its paste by construction (the .docx's
   footnote against a pasted note number).
3. Counting the habit never makes a student's new paper jump only because
   their past papers were read in a way that could not show a block quote
   (the transition guard). *As built:* the guard asks whether each paper is a
   .docx read with facts (the tag), not whether it could show a counted
   quote; see "Known limits carried".
4. A student's own indented writing (a prayer, a poem they wrote, an outline,
   numbered points, a letter) is never set aside by the new rule. *As
   built:* nothing set in by hand is set aside, whatever its formatting; the
   writer's own words in a quotation style (her own epigraph, a callout) are
   verified and counted, and the teacher's "Measure this part" measures them
   as prose.
5. Automated tests hold 2, 3 and 4, and the existing parts test covers more
   than one author.

## Non-goals

- Block quotes in PDFs (pypdf gives no indent; the harness measures the size
  of this gap, nothing fixes it here).
- Separate fields in Collections (a change to the exam editor; out of scope).
- Removing short quotations or recognising Bible text. How a student works a
  quotation into a sentence is a habit Tier 16 measures on purpose, and the
  ESV and NIV are under copyright. The harness measures short Scripture
  quotations so a later decision has numbers.
- Reading `footnotes.xml` (notes are already kept out; counting them for the
  teacher's view can come later), a "Bibliography" style or hanging indents as
  list evidence, a per-line citation score, GROBID.
- Turning the splitter on anywhere, or any change to what `v1` (the default
  measurement) measures.
- Making rule D, the fused score, style authorship, the tension arc or the
  genre resolver follow the splitter's ranges (a known limit, unchanged).

## Anti-goals (a failure even if it works)

- Any change to switch-off output: every `v1` measurement, score, stored
  hash and response stays byte-identical.
- Setting aside a student's own prose. This is the failure PR #359 kept
  hitting with cover letters and year-less notes, and Andrew's rule from that
  work holds: when unsure, measure it as prose and list it for the teacher.
- Any change for an input that is not a .docx: pastes, PDFs, .txt and
  Collections answers measure exactly as before, splitter on or off. A
  comparison changes only when some paper in it is a .docx read by B with a
  block quote, and then only by the guard leaving the block-quote habit out.

## Constraints

- NORTH_STAR rule 7: everything runs locally; the harness uses public-domain
  published prose and public-domain Bible text (King James Version or World
  English Bible) only, never student papers.
- NORTH_STAR rule 4: B changes scores when the splitter is on, so it stays
  behind `MATTER_SPLITTER_ENABLED` (default off; not set on the pilot,
  `render.yaml`), keeps `tests/config/test_flag_byte_identity.py` green, and
  goes through the `score-integrity-reviewer` agent before merge.
- ADR-014: B changes what the `matter` measurement measures, so
  `matter.RULES_VERSION` goes from 1 to 2. Stored `matter` vectors then read
  as missing and scores fall back to `v1` until
  `scripts/backfill_measurements.py` re-measures them.
- The pilot instance has about 512 MB; B adds no dependency (python-docx is
  already used) and only reads properties the reader already loads.
- One need outside the repository, asked for when the plan runs: LibreOffice
  (to print the .docx cases to PDF; not installed on this machine). The three
  fresh authors need no download: Emerson and Thoreau
  (`validation/public_authors/corpus/`, five essays each) and Franklin
  (`validation/genre_2026-08/corpus/`) are committed and were never used in
  document-parts work (found while planning).

## Approaches considered (for B)

1. **Mark quotations in the stored text, as page breaks are marked today**
   (chosen). The reader writes an invisible marker beside each indented or
   quotation-styled paragraph; every measurement and every duplicate hash
   drops it first, as they drop page markers. It travels with the text
   through the Writing State box (which already carries .docx page markers,
   `routers/students.py:470-479`) and needs no change to how samples are
   stored.
2. Store block-quote ranges beside the text (a new field on each paper, like a
   teacher's part choice). Cleaner text, but a new paper analysed from the box
   goes upload, box, `/score` as a string, so the ranges would have to ride
   through the client and survive the teacher's edits. More moving parts.
3. Set a .docx block quote aside in `v1` as well. Simplest, but changes every
   default score. Ruled out by the anti-goals.

For the whole piece Andrew chose A and B together over A alone.

## Design

### Part A: harness and tests (no score change; its own PR, first)

**New variants in `validation/diagnostics/document_parts_v2/make_cases.py`**,
each built in all four input types like the existing ones:

| Variant | What is added to the prose |
|---|---|
| `block_quote` | One block quote of about 110 words after the third paragraph, introduced by the author's own sentence ending in a colon, followed by a short citation. Paste: indented four spaces per line. Word-style paste: no indent. .docx: Word's Quote style |
| `block_quote_manual` | The same quote in .docx with a 0.5-inch left indent set by hand and no Quote style (how many students indent) |
| `block_quote_note` | As `block_quote_manual`, ending with a real footnote reference (Turabian habit) |
| `block_quotes_many` | Three block quotes in one paper (a seminary-shaped paper) |
| `scripture_short` | Three short verse quotations in double quotation marks, each under 40 words, with references in brackets |
| `scripture_block` | One verse passage of 60 or more words as a block quote |
| `turabian_discursive_notes` | Turabian with notes that mix citations and the author's own sentences |
| `neg_indented_own` (negative controls) | The author's own text indented by hand in .docx: a closing prayer, a short poem, a numbered outline, and a letter block. True label: prose |

The quotes are public-domain text from another author or the KJV/WEB. A new
true-part label, `quotation`, joins the existing labels; negative-control
text keeps the label `prose`.

**What the harness reports** (new README section and summary JSON, same
format as the existing ones): share of `quotation` characters kept out of the
measured prose (by the splitter's ranges or by the citation cleaner), share of
true prose kept out, and the change in reading against the prose alone, per
variant and input type, splitter off and on. One added scenario, run once B
exists: past papers read as .docx before B (quotes measured as prose) against
a new .docx read by B, with the transition guard and without it, so the size
of the jump it prevents is on record.

**What real pastes carry.** If Word or Google Docs is at hand, paste an
indented block quote from each into a plain text box and record whether the
indent survives. Unknown otherwise, and said so.

**Authors.** The 6 dev authors as today. For B, 3 fresh public-domain authors
never used in any document-parts work are chosen and committed before B's
rules are tuned, and run once at the end (the current hold-out has been used,
`document_parts_v2/README.md:853`).

**Criteria for the fresh-author run**, written into the README in PR A,
before any B rule exists. It is a diagnostic report, not a validation gate:
1. no character of a negative control set aside, in any input type;
2. no input other than .docx measures differently from before B (all 109
   measurements, every variant);
3. reported, with no bar: the share of quotation characters kept out of a
   .docx, and the reading change.

If 1 fails on a fresh author, the rule is not tuned on that author: B ships
with the indent-based signals moved to "possible" (style-based quotes only
are set aside), or does not ship, and the finding is written up either way.

**Tests.**
- `tests/test_matter_parts_regression.py` grows from 1 author to 3 dev
  authors.
- A new test: with the splitter on, a .docx built in the test with a
  Quote-style block quote and the same text pasted with the quote indented
  give equal vectors (all 109, the block-quote habit included). Marked
  `xfail(strict=True)` in PR A (it records the gap and turns red when B fixes
  it); PR B removes the mark.
- In PR B, guard tests: a new .docx with a block quote scored against past
  papers that are pastes or untagged .docx leaves the habit out of that
  comparison and lists it; against past papers that are all tagged .docx, it
  counts.
- Negative-control tests: a .docx with the author's own prayer, poem, outline
  and letter indented by hand measures exactly as the same .docx unindented.
  They pass today and must keep passing after B.

### Part B: read Word styles and indents (score change behind the splitter; second PR, on A)

**Reading** (`upload_utils._docx_text`). For each paragraph, read facts only,
no decision: whether its style (through its base styles) is a quotation style
(Quote, Intense Quote, Block Text, or a name containing "quote"), its extra
left indent over the body's usual indent (the most common indent among long
paragraphs), a right indent, tighter line spacing than the body, a list item,
a heading style, a hanging indent (a negative first-line indent, which is a
bibliography entry) and a footnote reference. Write those facts into the
paragraph's marker. A paragraph set centred or right (a title, an epigraph)
is not body prose either: it gets a marker with no quote sign, and like list
items, headings, quotation styles and hanging entries it never sets the
body's usual indent. Two soft line breaks leave a blank line inside one
paragraph, so the marker is written again before each piece after one
(added 2026-11-30: without it, a long piece of a quotation or list item, or
a long centred epigraph, passed for the body and let the writer's own
indented lines verify). Every .docx read from B on also gets a short tag (like
the PDF tag), so later code can tell a .docx read with these facts from one
read before, which nothing else records (a stored paper keeps no file type).

**Storing.** The marker and the tag are built from the existing page-marker
character (U+001F, whitespace to Python and not a line break, `matter.py:149`)
in shapes that cannot be confused with a page break or the PDF tag. The exact
encoding is the builder's, within these requirements:

- with every marker and the tag dropped, the stored text equals today's
  extraction byte for byte (as `tests/test_upload_structure.py` pins for page
  markers);
- every place that drops page markers today drops these too: the
  measurement (`preprocess._body`), `evidence.engine_view`, the raw-text
  experts, the duplicate hash (`upload_utils.text_digest`) and the word counts
  in Writing State and the baseline page (`writing-state.html:1827`,
  `baseline.html:502`);
- it is not a word, does not split a line, and can sit beside a page break;
- the facts it records do not change once shipped; recording new facts is a
  new tag version.

**Deciding** (at measurement, in `features/matter.py`, splitter on only), so
`RULES_VERSION` and the backfill cover the decision and tuning only re-measures:

- **Verified block quote:** a paragraph in a quotation style (through its
  base styles), never a list item or a heading style. A hanging paragraph in
  a quotation style keeps its quote facts and is verified like any other.
- **Possible:** any other paragraph with an extra left indent of at least
  0.4 inch, whatever else it carries (a right indent, tighter spacing, a
  footnote reference, a citation in brackets at its end, a colon ending the
  paragraph before). Measured as prose and listed for the teacher, whose
  "Set this part aside" counts it.
- The approved draft also verified an extra left indent of at least 0.4 inch
  together with one more sign (a colon ending the paragraph before, a right
  indent, tighter spacing, a footnote reference, or a closing citation in
  brackets). The colon went first (Ruling 17), then the indent rule as a
  whole (Ruling 25): every one of those signs occurs in a student's own
  writing in ordinary formatting. Negative controls:
  `tests/test_docx_block_quotes.py::test_own_indented_text_with_a_sign_is_only_possible`
  and `::test_own_writing_after_a_colon_measures_as_unindented`, and
  `tests/test_block_quotes.py::test_own_points_and_a_letter_after_a_colon_are_only_possible`.

The reader still records every fact (the fact-line encoding is unchanged),
so a later rule can read them without a new tag version.

**Measuring.** A new part kind, `block_quote`: verified ones are set aside
(and counted, when the citation cleaner removes their rewritten block and
together they take at most 40% of the words the rules keep; see Rulings 20
and 24), possible ones listed. The teacher's "Set this part aside" /
"Measure this part" control and the paper profile's parts list pick it up like any other
part. Its words count toward the block-quote habit as an indented paste's
do; a teacher setting aside a possible block quote counts the same way when
the range is exactly that part (any other teacher range is plain removal, as
today). `RULES_VERSION` goes to 2.

**Unchanged:** switch-off measurement; pastes, PDFs and Collections
answers (no markers); past papers stored before B (no markers).

## Counting the habit, and the transition guard

**Decided (Andrew, 2026-11-30):** a .docx block quote that B sets aside counts
toward the block-quote habit (`block_quote_rate`), as an indented paste's
does, so the two measure alike.

**The problem the guard handles.** Past papers read before B, pastes from
Word and PDFs cannot show a .docx-style block quote, so they read close to
zero on that habit whatever the student wrote. Against them, a new .docx with
one block quote jumps on that one measurement (about +0.36 on the probe paper,
`docs/research/2026-11-30-measurement-exclusion-gap-map.md` appendix), enough
to reach the cap of 4 on a single measurement's z
(`original/quantum/scoring.py:409`). That reading would come from how the past
papers were read, not from the student.

**Going back to the stored papers cannot fix it.** Their original files are
not kept, so a backfill re-measures the same text without quote markers. The
adjustment has to be in the comparison.

**The guard** (splitter on only; my proposal for "first go back and adjust"):

- For each paper in a comparison, past or new, its stored text says whether
  its habit includes quotes that only B can see (it carries B's markers with
  a block quote that counts) and whether it could have shown them (it
  carries B's .docx tag).
- If any paper's habit includes B-only quotes, and any paper in the same
  comparison could not have shown them, the block-quote habit is left out of
  that comparison: it is listed as not compared, the way
  `OPPORTUNITY_MASK` lists a measurement it leaves out (the past-paper mean
  stands in for it and it leaves the active set; as built,
  `score(leave_out=...)` beside `unmeasured_mask`). The quote's words are
  still kept out of the prose either way.
- Otherwise the habit is compared as usual: when every paper is a .docx read
  by B, or when no paper has a B-only quote (then nothing differs from
  today).
- Leaving a measurement out carries the same side rules the opportunity mask
  has (for example, typicality withholding its band); the builder follows
  those, and the score-integrity review checks them.

So the habit counts from the first comparison in which every paper could
show a block quote, which for a student whose past papers are all .docx is
once each has been removed and uploaded again after B, and it never jumps
before that (but see "The guard reads the tag" under the known limits).
Pastes and PDFs never carry B's tag, so a student who mixes them with .docx
keeps the habit out whenever a .docx block quote is involved. The guard
changes nothing for a student who has no .docx block quote anywhere.

## Known limits carried

- **Upload date.** The original files are not kept, so past papers uploaded
  before B have no markers and their block quotes stay measured as prose,
  while a new upload's are set aside. Same kind of risk as page markers
  (`document_parts_v2/README.md:363-370`); the remedy is to remove the old
  past paper and then upload it again (a plain re-upload is skipped as a
  duplicate by the batch upload, or stored as a second copy by a single add,
  because the duplicate digest drops fact lines). The guard keeps this from moving the block-quote habit; the old
  papers' quotes still sit in their measured prose, and Part A measures how
  much that moves the reading.
- **Other input types.** B moves a .docx away from a paste from Word and a
  PDF of the same paper (see Why); as built, only for quotes in a quotation
  style.
- **The guard reads the tag, not what a paper could show.** A tagged past
  .docx whose quotes were set in by hand (only possible, so measured as
  prose) reads about 0 on the habit, yet counts as a paper that could show a
  block quote. A new tagged .docx with a Quote-style quote counted against
  such past papers is not guarded, so the habit can jump there. Found in the
  final review; not fixed.
- **Hand-indented quotes stay in the prose** unless the teacher sets them
  aside (Ruling 25), so for a writer who sets quotes in by hand, a .docx
  keeps them in the measured prose, as a Word paste and a PDF do.
- **Not validated on student writing.** All numbers come from published prose
  with built parts.

## Order of work

1. PR A: new variants and labels, the criteria, the "before" dev run, the
   three test changes. Reviewed and merged on its own.
2. PR B, on A: reader, markers and tag, matter kind, version bump, the
   transition guard; the dev run
   "after"; the fresh authors, once; README; byte-identity check;
   score-integrity review. If the "before" run shows block quotes barely move
   the reading, I say so before B is finished, since B would then change
   scores for little gain.

## Calls made in this design (not decided by Andrew)

- Markers in the stored text rather than ranges beside it (approach 1).
- The reader records facts; the decision is made at measurement.
- A tag on every .docx read from B on.
- Reading "first go back and adjust" as the transition guard: leave the
  block-quote habit out of any comparison that mixes papers that can and
  cannot show a .docx block quote. Old papers cannot be re-read, so the
  adjustment is in the comparison.
- B lives inside the splitter with a version bump, not behind a new switch.
- Indent alone is "possible", not "verified", following Andrew's #359 rule
  (as built: any indent, whatever its signs; Ruling 25).
- The fresh-author run is a report with criteria written first, not a gate;
  a failed negative control means narrowing B, never tuning on those authors.
- Two stacked PRs, A first.
- 3 dev authors in the regression test; 3 fresh authors as the new hold-out.
- KJV or WEB for Scripture text.

## Left to the builder

The exact marker and tag encoding (within the requirements above), the body's
usual indent computation, the final signal set (tuned on dev, checked on the
fresh authors), which three fresh authors (public domain, enough prose for 5
papers each), and test fixture details.

## Changes made during the build (for Andrew's sign-off)

Andrew approved this design on 2026-11-30. These changes were made while
building it, each by the controller's ruling (ledger:
`.superpowers/sdd/2026-11-30-docx-block-quotes/progress.md`); none is
signed off yet.

- **Ruling 17: a colon alone is not a sign.** The approved list counted a
  colon ending the paragraph before. A student's own points after "My points
  are these:" and a letter after "Dear Professor Hale:" verified, so the
  colon was dropped.
- **Ruling 18: the rules-version bump moved to the measuring task.** The plan
  bumped `matter.RULES_VERSION` in the task that only found quotes; a
  version-2 vector stored from that build would have been served as current
  after quotes started to count. The bump now sits in the commit that changes
  what is measured.
- **Rulings 19, 21 and 22: every paragraph or piece that is not body prose
  carries a fact line.** Every list item and heading carries one whatever its
  indent; a hanging or outdented paragraph, and one set centred or right,
  gets an all-zero fact line ("not body prose, no sign of a quote"); and the
  fact line is written again before each piece of a paragraph that two soft
  line breaks split. Why: the reviews kept finding a long paragraph with no
  fact line (a list item, a bibliography entry, a centred epigraph, a piece
  of a quote) passing for the body, which let the writer's own indented lines
  verify. (After Ruling 25 the body no longer decides anything for block
  quotes; these lines still keep the reader's usual indent right.)
- **Ruling 20: a 40% cap.** If the rules' verified quotes would take more than
  40% of the words the rules keep, none counts (each is listed as possible
  and measured), and a warning is logged. Why: typed text can carry forged
  fact lines and a tag, and a misread file should not set most of a paper
  aside. A teacher's exact exclude of a block quote counts whatever the
  share.
- **Ruling 23: an exclude equal to two possible parts is plain removal.** When
  a possible block quote has exactly the range of another possible part (a
  set-in paragraph alone on the first page is also a possible title page),
  setting it aside removes it without counting it. Why: the teacher's intent
  is ambiguous, and not counting adds no evidence.
- **Ruling 24: a quote counts only if the citation cleaner removes it.** The
  measurement rewrites a counted quote as an indented paste; on a paper whose
  paragraphs all start with a Tab (or a piece after a line holding only
  spaces), the cleaner reads indentation as the paragraph style and removes
  nothing. Such quotes are listed as possible and measured, so nothing claims
  a quote left the prose when it did not. An include stops a verified quote
  counting only when it is exactly that quote.
- **Ruling 25: only a quotation style verifies (the pre-registered
  fallback).** The final review found that each indent sign occurs in a
  student's own writing in ordinary formatting: her own prayer, poem or
  outline single-spaced in a double-spaced paper (64 of 109 measurements
  moved, `block_quote_rate` 0.093 against 0.0); a template whose Normal style
  has a 0.1-inch right indent; her own lines ending in any bracketed words or
  a verse reference ("(my notes).", "(Rom. 5:8)."); her own paragraph with a
  footnote reference. The built negative controls carried none of these, so
  criterion 1 never tested them. This design pre-registered the consequence
  of a criterion-1 failure (indent-based signals move to "possible"), so it
  was applied: every paragraph set in by hand is possible, whatever its
  signs. Cost: a hand-indented quotation is measured as prose unless the
  teacher sets it aside, which counts it. The fresh authors were already used
  once and cannot test the new rule; only the dev authors were re-run
  (`document_parts_v2/README.md`, "After B", addendum of 2026-12-01).
  `RULES_VERSION` stays 2 (PR B never shipped, so no version-2 vector is
  stored anywhere).
- **A quote-styled hanging paragraph keeps its quote facts.** The approved
  "Deciding" said a hanging indent never verifies. The reader records a
  quotation style whatever the first-line indent, so a hanging paragraph in a
  quotation style is verified like any other in that style; only a hanging
  paragraph in no quotation style gets the all-zero fact line.
