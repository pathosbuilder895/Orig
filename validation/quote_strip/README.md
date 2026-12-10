# Quoted words left out of the measured prose (`QUOTE_STRIP_ENABLED`)

Question from a teacher: is a quoted source measured as the student's writing?

## What happens today (switch off)

`features/preprocess.py` `_clean_prose`, always on, removes a double-quoted
quotation of more than 40 words and a whole indented paragraph (unless every
paragraph is indented). With `MATTER_SPLITTER_ENABLED=1`, a .docx paragraph in
a quotation style is removed too (`features/block_quotes.py`). Everything else
is measured as the student's writing.

Coverage, checked by measuring each shape (`python -m validation.quote_strip.coverage`;
pinned by `tests/test_quote_strip.py::test_coverage_table`). "left out" = the
quotation's words are not in the measured prose. Columns are measurement ids.

| Quote shape | v1 | matter | quote | matter+quote |
|---|---|---|---|---|
| Long quote (52 words), curly marks | left out | left out | left out | left out |
| Long quote (52 words), straight marks | left out | left out | left out | left out |
| Inline quote, 11 words, curly | measured | measured | left out | left out |
| Inline quote, 11 words, straight | measured | measured | left out | left out |
| Inline quote, 7 words, straight | measured | measured | measured | measured |
| Scare quote / term, 2 words | measured | measured | measured | measured |
| Scripture, 10 words, curly | measured | measured | left out | left out |
| Two short quotes: the prose between them | measured | measured | measured | measured |
| Single marks, 11 words, curly | measured | measured | measured | measured |
| Single marks, 11 words, straight | measured | measured | measured | measured |
| Indented paste, 52 words | left out | left out | left out | left out |
| Unindented paste block, no marks | measured | measured | measured | measured |
| Quote over two paragraphs (convention) | measured | measured | left out | left out |
| Hand-indented .docx (0.5 in) | measured | measured | measured | measured |
| Quotation-style .docx | measured | left out | measured | left out |
| PDF block quote (indent lost) | measured | measured | measured | measured |

"The prose between them" should read "measured" in every column: it is the
student's own text between two short quotations (the 2026-10-24 bug class).

## The switch

`QUOTE_STRIP_ENABLED=1` adds the `quote` bit to the measurement id (`quote`,
`matter+quote`, `fs3+matter+para+quote`, ...: every existing id has a
`+quote` twin; `features/feature_flags.py`). Like `para`, it is a versioned
measurement (ADR-014): stamped `q1` (`features/quotes.py` `RULES_VERSION`,
`features/rules_stamp.py`), a score uses it only when every past paper carries
it (`scripts/backfill_measurements.py --measurement quote`, or
`UPLOAD_ALSO_MEASURE=quote`), so the new paper and the past papers are always
measured with the same rule. Off, every existing id, cache key and stamp is
unchanged (`tests/config/test_flag_byte_identity.py`).

Rule (`features/quotes.py`): a double-quoted quotation of **8 words or more**
leaves the measured prose; same opening and closing rules as the long-quote
pattern; never across a blank line; never from one quotation's closing mark to
the next one's opening mark. A quotation over paragraphs is removed only in the
usual form (each paragraph opens with a mark, only the last closes).

* **Why 8 words**: below that a quotation mostly works as a phrase in the
  student's own sentence (a term, a title, a scare quote, "a light to the
  nations"); from about 8 words it is usually a clause or sentence someone else
  wrote ("I am the way, the truth, and the life", 10). Chosen before any run.
* **Single marks are not read**: the closing single mark is the apostrophe, so
  "the students' work ... the 'law'" would cut the writer's own words. A paper
  that quotes in single marks (British style) keeps its quotations.
* **What replaces a quotation**: nothing, with two repairs. A quotation that
  ended the student's sentence leaves a full stop, so the next sentence is not
  joined to it (a quoted question becomes a full stop: the question is not the
  student's). A comma or colon that only introduced the quotation goes when
  punctuation follows. So `As Paul writes, "...," which shows X.` becomes
  `As Paul writes, which shows X.` and `Paul writes, "... loved us." Then`
  becomes `Paul writes. Then`. A placeholder word was rejected: every word-level
  habit would count it, and it would be the same word in every paper.
* Citation counts (`CitationData`, read before cleaning) do not move.

Report-only: with `PAPER_PROFILE_ENABLED=1` (staff only, off by default) each
paper's profile carries `quotes.measured_words`, `quotes.quoted_measured_words`
and `quotes.quoted_measured_share`: how much of the prose measured under the
measurement in force is still inside double quotation marks.

## Measurement (2026-12-10)

`python -m validation.quote_strip.run --out validation/quote_strip/report_2026-12-10.json`.
Dev authors of `validation/corpus/` (the list in `validation/fs3_unmeasured/run.py`),
published prose and synthetic seminary papers, not student writing. Run without
sentence-transformers (no network), as the other corpus studies.

**Words removed per paper** (619 whole dev papers, `quote` vs `v1`): median 0,
max 430, mean 38.4; 283 of 619 papers lose some words; 4.1% of all measured
words. By author the share is 0.0% to 2.0% for most, seminary_06 14.5%
(scripture and hymn quotations), and **paine 16.1%: those files are mostly a
novel's dialogue**, which is the writer's own words in quotation marks (see
Limits).

**Separation** (4 past papers, every paper measured with the same rule;
AUC of `deviation_score`, honest vs other writer; flag = schedule_conversation
or higher; 95% interval of the AUC difference resamples authors):

| Cell (past / new words) | Authors | Trials (honest / other) | AUC v1 | AUC quote | Difference [95%] | Honest flagged v1 / quote | Other writers caught v1 / quote |
|---|---|---|---|---|---|---|---|
| 1200 / 600 | 8 | 60 / 168 | 0.733 | 0.721 | -0.012 [-0.028, +0.006] | 26.7% / 25.0% | 58.9% / 57.1% |
| 1200 / 600 without paine | 7 | 50 / 126 | 0.787 | 0.786 | -0.002 [-0.015, +0.011] | 18.0% / 16.0% | 61.9% / 61.1% |
| 600 / 600 | 9 | 81 / 216 | 0.805 | 0.798 | -0.007 [-0.022, +0.008] | 14.8% / 14.8% | 58.8% / 54.6% |
| 600 / 600 without paine | 8 | 71 / 168 | 0.863 | 0.853 | -0.009 [-0.027, +0.008] | 9.9% / 9.9% | 62.5% / 58.3% |

Mean change in an honest paper's `deviation_score`: 0.010 to 0.015.

**Reading**: it changes nothing material on this corpus. Every AUC difference
is small and its interval includes 0; honest flag rates move by at most 2
points, the catch rate drops by up to 4 points. Separation did not improve, so
this is a correctness repair (another writer's words are not measured as the
student's), not a detection gain. The corpus quotes little in the 8-to-40-word
range except the seminary papers and the fiction; slices are cut by words, so a
quotation cut at a slice edge is kept. Not validated on student writing; one
corpus, no held-out lock.

## Limits

* Dialogue is not told apart from a quoted source: a story's or narrative
  essay's dialogue is the writer's own and is left out too (paine above).
* Single-mark quotations, quotations with no marks (a PDF's block quote, a
  Word paste's lost indent, a hand-indented .docx paragraph) stay measured, as
  before. A teacher's "Set this part aside" (`PAPER_PROFILE_ENABLED` with the
  splitter) remains the way to handle those.
* The staff evidence page's verbatim sentences (`evidence.engine_view`) do not
  mirror this rule: on a paper where it removed a quotation the view fails
  closed, and that paper shows numbers without example sentences.
* `LENGTH_MATCHED_BASELINE` pieces: each piece is measured with the rule, but a
  quotation cut by a piece boundary has no closing mark and is kept;
  `length_match.body_word_count` still counts quoted words.
* The report-only raw-text experts (rule D, fused score, style authorship) read
  the stored text and do not follow the rule; none moves the score.
