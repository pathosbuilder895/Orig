# Keeping title pages, bibliographies, footnotes and quotations out of measurement: the brief against the code

| | |
|---|---|
| **Tool** | Claude Code (Claude Opus 5.5), reading the repository; two small probes run for this note |
| **Date** | 2026-11-30 |
| **Question** | The brief "Original: Excluding Title Pages, Bibliographies, and Quotes from Measurement" (30 Nov 2026) was written without looking at the repository. Which of its steps already exist, which are partly there, and what should be built next for its steps 2, 3 and 6? |
| **Decision it informs** | The next piece of document-parts work after ADR-015 (`docs/adr/015-document-parts-and-pilot-readiness.md`, W1 item 4 and W2). Nothing here changes a score or a flag. |
| **Sources** | Code at `main` `7ada859d` (file:line below); ADR-014 and ADR-015; `validation/diagnostics/document_parts_2026-11-18/README.md`; `validation/diagnostics/document_parts_v2/README.md`; PR #359 and its commits; the probes in the appendix |

## In short

- **Most of the brief already exists, behind switches that are off by default.**
  The tolerant heading list (step 3), the teacher's view of what was set aside
  and how many words were measured (step 5), a citation-style guess (the
  classifier section), the teacher's own "set this part aside" control, and an
  invariance test (step 6, narrower than the brief's) are all in `main`.
  Measured on published prose with fabricated parts, the splitter keeps
  title pages, abstracts, lists of sources and notes out of the reading
  (within 0.0024 of the prose alone on 6 dev authors; worst case +0.131 on
  the 3 hold-out authors).
- **The one large gap is step 2 for Word files.** The .docx reader keeps
  paragraph text and page breaks and throws away the paragraph styles and
  indents the brief wants to use. So an indented block quote in a .docx is
  measured as the student's own prose, with the splitter on or off, while the
  same quote pasted with an indent is set aside. On one test paper a single
  108-word block quote arriving the .docx way moved 61 of 109 measurements
  (probe 2). The same paper therefore measures differently depending on how
  it arrived.
- **Footnotes in .docx are already kept out.** The reader never opens
  `footnotes.xml`, so footnote text and footnote numbers never reach
  measurement. Reading that file would keep nothing more out; it would only
  let the teacher's view count the notes.
- **GROBID does not fit now.** NORTH_STAR rule 7 means it could only run inside
  the deployment, as a separate Java service, while the pilot runs on a
  roughly 512 MB instance and the hosting plan is still open. The PDF path
  already sets aside 94-100% of most parts on the dev authors with plain rules.
- **Recommendation.** First extend the existing document-parts harness and
  test with block-quote, Scripture-quotation and footnote variants in every
  input type (step 6; changes no score). That measures how much the .docx gap
  matters. If it does, read .docx paragraph styles and indents to mark block
  quotes, behind the splitter switch (step 2, Word files only). Do not build
  the per-line citation score (step 3) or GROBID now.

## How text reaches measurement today

| Where the text comes from | How it is captured | What structure survives |
|---|---|---|
| .docx upload | python-docx paragraph text, a blank line between paragraphs, a page marker where the file breaks a page or a section (`original/upload_utils.py:183-207`) | Paragraphs and page breaks. Lost: styles, indents, italics, centring, headers, footers, footnotes and their numbers (`upload_utils.py:16-23`; measured 100% lost in `document_parts_v2/README.md:138-142`) |
| .pdf upload | pypdf page text, two page marks between pages, a PDF tag at the end (`upload_utils.py:86-98`) | Page boundaries. Running heads, page numbers and footnotes arrive inside the flow; every line is hard-wrapped |
| .txt upload | Decoded unchanged (`upload_utils.py:83-84`) | Whatever the file holds |
| Paste (Writing State, baseline paste, `/me/work`, a shared past paper) | One raw string | Only the optional `exclude_ranges` / `include_ranges` of a teacher's choice (`original/schemas.py:104`) |
| Collections | One plain `<textarea>` per question (`demo/bluebook/Exam.jsx:1519`); a multi-question exam is joined with "Question N." lines (`Exam.jsx:759-761`) | Nothing: no indent, italics, footnote or separate field |

From the stored text to the measured prose (`original/features/preprocess.py`):

1. **The body** (`_body`, `:96-114`). Switch off: everything before the first
   line that is exactly one of about a dozen back-matter headings
   (`:49-72`, `:85-86`). Switch on (`MATTER_SPLITTER_ENABLED`): the text
   outside `features/matter.py`'s ranges, with a teacher's choice applied
   (`:87`); a PDF is reflowed into paragraphs (`features/pdf_reflow.py`).
   Page markers are dropped either way. With `PARAGRAPH_BREAKS_ENABLED`, a
   Word-style paste's single line breaks become paragraph breaks.
2. **Citation and quotation cleaning** (`_clean_prose`, `:446-475`, the same
   with the switch on or off): indented blocks of two or more lines (`:457`),
   double-quoted runs over 40 words (`:460-464`), author-year brackets and
   Scripture-reference brackets (`:467-468`) and footnote numbers (`:471`) are
   removed. Before that, `_extract_citation_data` counts them as the
   student's citation habits (Tier 16).

Readers that skip both steps: rule D, the fused score, style authorship, the
tension arc and the genre resolver read the raw stored text, and none of them
uses the splitter's ranges or a teacher's choice
(`original/routers/students_scoring.py:606,668,698,819,856`). This is already
recorded as a known limit in CLAUDE.md (`PAPER_PROFILE_ENABLED` row). None of
them moves the score or the action.

## The brief, step by step

Legend: **exists**, **partly**, **missing**. "Splitter" means
`MATTER_SPLITTER_ENABLED=1` (default off).

### Step 1. Separate fields in Collections (heading, body, footnotes, bibliography)

**Missing.** Collections is one plain text box per question
(`Exam.jsx:1519`), stored as `answers` and a joined `text`
(`original/routers/bluebook.py:676-677`). Splitting it is a change to the exam
editor and what students see, so it is a product decision outside steps 2, 3
and 6.

One related inconsistency exists today: when Original is on for an exam, the
seal scores the joined text, which carries the "Question N." lines
(`Exam.jsx:759-761`, posted at `:1017`), but a teacher-approved exam enters the
baseline without them (`original/routers/bluebook_baselines.py:56-62`). So the
scored paper carries short heading lines its past papers never have. Switch
off, they are measured; switch on, the heading rule may set them aside. Not
measured.

### Step 2. Use the file's own structure

| The brief asks for | Status | Evidence |
|---|---|---|
| .docx `footnotes.xml` | **Exists, by leaving it out.** Footnote text and numbers never enter measurement. **Missing:** they are not counted either, so a .docx paper's footnote habits (Tier 16) read zero while the same paper pasted or as a PDF counts them. Listed as open in ADR-015 W2 ("docx footnotes"). | `upload_utils.py:22-23`; `document_parts_v2/README.md:138-142` |
| Page and section breaks after the title page | **Exists.** Stored as page markers; the splitter's title-page rule uses them. APA and Turabian title pages 100% set aside in .docx on dev | `upload_utils.py:145-207`; `matter.py:586` (`_title_page`); `document_parts_v2/README.md:453-470` |
| A "Bibliography" style or hanging indents | **Missing** (styles and indents are not read). But the text rules already set aside Works Cited, References and Bibliography lists in .docx at 100% on dev. Misses that a style could fix: a list with no heading (hold-out author kempis, +0.131) and headings outside the list ("Sources", "Select Bibliography") | `matter.py:198-204`, `:522-565`; `document_parts_v2/README.md:841-851` |
| Indented block quotes | **Missing for .docx and PDF.** The indent rule needs leading spaces or tabs in the text, which a .docx paragraph and a pypdf line do not carry. Probe 1: a Quote-style, indented .docx paragraph reaches the measured prose with the splitter off and on | `preprocess.py:185-207`; appendix, probe 1 |
| GROBID for PDFs | **Missing, not recommended now** (see the recommendation). No GROBID, AnyStyle or citeproc anywhere in the repository. The PDF path uses page markers plus `pdf_reflow`: on dev, Turabian PDF notes 94% set aside, APA PDF title page 100%; on the hold-out, 50% and 84% | `document_parts_v2/README.md:453-470`, `:841-851` |

### Step 3. Fallback heading list and per-line citation-likeness score

**Heading list: exists** in the splitter (`matter.py:198-204`, decoration and
tail at `:229-232`). Checked on 2026-11-30: "Bibliography:", "## References",
"7. References", "**Works Cited**" and "IV. Bibliography" are recognised;
"Bibliography:-", "Bibliography.", "Sources", "Select Bibliography" and
"1.0 References" are not. With the switch off only exact forms with no colon
are recognised (`preprocess.py:49-65`). The 2026-11-18 experiment measured the
three main headings ("Works Cited", "Works Cited:", "## References") at 0.000
change on all 9 authors with the splitter on, against +0.106 and +0.095 with it
off (`document_parts_2026-11-18/README.md:29-39`, `:89-113`).

**Per-line citation score: partly**, as pass/fail checks rather than a graded
score: an entry must start like one and carry a year, a URL, a DOI or "n.d."
(`matter.py:211-226`, `:424-436`); a list with no heading needs at least 5
entries, mostly alphabetical, after half the paper (`:522-565`); footnote lines
have their own shapes (`:282-298`). Italic titles and short centred lines
cannot be used: extraction drops formatting for every input type.

**Why not a broader scorer.** PR #359 tried automatic cover-letter
detection, year-less notes and related rules. Three score-integrity reviews
kept finding real student writing that the rules set aside: letter
assignments, a sermon's closing prayer, "Dear Reader,", numbered points citing
Scripture, and prose after a bibliography. The rules were tightened and still
failed, and all three were removed on Andrew's decision (commit `c3532b2cc`);
each case is now a guard test (`tests/test_matter.py:292,363,380,403,417,434,459,469,728`).
The lesson for any new line-scoring rule: the cost of a mistake is setting a
student's own prose aside, which no reading of the score shows, and the
teacher's control (ADR-015 W1 item 4) is how the remaining cases are handled.

### Step 4. Strip quotations, block quotes and Scripture quotations

**Partly.** Long quotations are removed in every measurement, not only
counted: double-quoted runs over 40 words and indented multi-line blocks
(`preprocess.py:446-475`). They are also counted as a habit
(`block_quote_rate`, `original/features/tier16.py:111-119`). Short quotations
stay in the prose and are counted (`short_quote_count`). Scripture references
in brackets are removed (`preprocess.py:141-143`, `:468`) and counted as a
habit (`tier6.py:75`); a quoted verse under 40 words stays prose, and nothing
recognises Bible text as such. Gaps:

- the .docx and PDF block quote (step 2 above);
- the v1 footnote-number pattern deletes verse numbers ("John 3:16 says"
  becomes "John 3: says"; ADR-015 finding, W2 still open);
- recognising quoted Bible text would need the text itself. The ESV and NIV
  are under copyright, so only public-domain translations could ship without
  a licence.

Removing every short quotation is not proposed: how a student works quotations
into a sentence is one of the habits Tier 16 measures on purpose.

### Step 5. Show the teacher what was excluded; return "insufficient text"

**Showing it: exists.** `measured_coverage` gives stored words, measured words
and each set-aside stretch with a preview (`original/evidence.py:1196-1240`),
and the evidence page warns when less than 80% of a paper was measured
(`evidence.py:2299-2303`). With the paper profile and the splitter on, each
part is listed with a "Set this part aside" / "Measure this part" button
(`original/paper_profile.py:240`, `features/part_overrides.py`).

**"Insufficient text": partly.** The score route has no text-length floor; its
only 422 is for fewer than 3 approved past papers
(`students_scoring.py:125-150`). Most floors count the raw stored words, not
the measured prose:

| Floor | Words | Counted on |
|---|---|---|
| Short-text caveat in the narrative (action unchanged) | 300 | raw (`students_scoring.py:281`, `quantum/scoring.py:79`) |
| Rule D inconclusive | 250 | raw (`original/rule_d/core.py:50`, `:223`) |
| Fused score, style authorship | 300 | raw (`original/fusion/peers.py:34`, `style_authorship.py:41`) |
| Length match abstains | 100 | the measured body (`original/quantum/length_match.py:44`, `:179`) |

So a 600-word upload carrying a 350-word bibliography is treated as a 600-word
paper everywhere except the length match. Counting measured words instead is
itself a score change: the same raw count feeds the length buckets of the
length-adaptive weights and the amplitude encoding (`quantum/scoring.py:130-152`, `:1010`).

### Step 6. Invariance test

**Exists, narrower than the brief.**

- Automated: `tests/test_matter_parts_regression.py:58-103`. With the
  splitter on, adding a heading block or a list of sources under five heading
  forms must move **none** of the 109 measurements (exact equality). One
  author (mill, the first 9,000 characters), pasted text only. A witness test
  shows the fault with the switch off.
- By hand: the 2026-11-18 experiment (9 authors, change in the reading) and
  `document_parts_v2` (21 variants, each as a blank-line paste, a Word paste,
  a .docx and a PDF; every character labelled with its true part; measures the
  share of each part set aside, the share of the student's prose set aside,
  and the change in the reading). After the current rules: dev within 0.0024
  of the prose alone, 0 prose characters set aside; hold-out (run once,
  2026-11-21) +0.131 for kempis's unheaded list and +0.095 on five APA PDF
  variants, 0 prose set aside.

**Missing:** no variant has a block quote, a Scripture quotation or
discursive footnotes; the automated test covers no .docx or PDF and only one
author; the hold-out has been used, so it can no longer test new rules
(`document_parts_v2/README.md:853`). These are 19th-century published texts
with fabricated parts, not student writing; how often each part appears in
real papers is what no corpus here can supply.

### Citation-style classifier

**A rule-based guess exists.** `paper_profile._style`
(`paper_profile.py:308-373`) scores MLA, APA, Chicago notes and Chicago
author-date from the list heading, entry shapes, in-text citation shapes and
footnote markers; it says "unclear" when the lead is small and always carries
the caveat "a best guess from the formatting, not a check of the citations".
It is staff-only and descriptive, and nothing in scoring reads it.

The brief is right that style matters mainly for cleaning in-text citations.
What is weak there is the style-free patterns, not the lack of a classifier:
ADR-015 found that the author-year pattern misses "et al.", "McGrath" and
"2001a", that the Scripture pattern also takes "(Chapter 3)" and MLA
"(Smith 45)", and that the footnote pattern eats verse numbers
(`preprocess.py:119-143`). Those fixes are ADR-015 W2 and are still open (no
commit since 2026-11-18 touches them). Training a classifier on references
rendered through CSL styles would not conflict with rule 7 (no student text),
but it adds a training pipeline and a model file for a field that today is
only shown to teachers. Not recommended before W2.

## The brief's claims, checked against the repository

| The brief says | The repository shows |
|---|---|
| "a 505-case test suite" | 7,513 tests collected on 2026-11-30 (`pytest --collect-only -q tests/`). `docs/STATUS.md:224` records "Full suite 5056 passed" on 2026-10-11, so 505 is probably that figure cut short |
| about 90 style habits are measured | Right: 109 features, 97 active, at most 90 enter a score (CLAUDE.md, "Feature dimensionality") |
| works-cited lists, title pages and quoted material "currently feed" the habits | Partly. Switch off: title pages and heading blocks are measured; lists under about a dozen exact headings are cut, others are measured; long and indented quotations are removed from pastes but not from .docx or PDF; .docx footnotes never enter. Switch on: title pages, abstracts, lists, notes and headings are set aside (figures above) |
| the fix is to keep the material from ever entering the measured text | That is the existing design: the stored text stays whole and the measured body is cut from it (`preprocess._body`), so the cut can change without losing the paper |
| Turnitin ignores "Bibliography:-" | Original's splitter behaves the same on that case: a colon is accepted, ":-" is not (checked) |
| Turnitin's and GROBID's behaviour | Not checked here; the brief itself marks both unverified |
| "the Original codebase has not been reviewed yet" | This note is that review, for this topic |

## Recommendation for steps 2, 3 and 6

### A. Measure first: extend the harness and the test (step 6). Recommended first.

- Add variants to `validation/diagnostics/document_parts_v2/make_cases.py`:
  a block quote (an indented paragraph in Word's Quote style in .docx, four
  spaces in a paste, as LibreOffice prints it in a PDF); short and long
  Scripture quotations from a public-domain translation; a Turabian paper with
  discursive footnotes (the student's own words in a note). Label a new
  "quotation" part, and report the share set aside, the prose set aside and
  the change in the reading for each input type.
- Grow `tests/test_matter_parts_regression.py` past one author and add a .docx
  block-quote case marked as a known fault (`xfail(strict=True)`), so the gap
  is written down and the test turns red when it is fixed.
- The dev split was tuned on and the hold-out is used. For a fair check of any
  new rule, draw fresh public-domain authors (the genre work fetched eight,
  `validation/genre_2026-08/fetch_authors.py`) and hold them out before
  looking.
- Changes no score, needs no flag. Cost: a day or two; PDF cases need
  LibreOffice, as `make_cases.py` already does.
- Answers the question that decides B: does a .docx block quote change the
  reading enough to matter, and in which direction?

### B. Read .docx styles and indents to mark block quotes (step 2, Word files only). Recommended second, if A shows it matters.

- In `upload_utils._docx_text`, read each paragraph's style (and its base
  styles) and its left indent; mark paragraphs styled as a quotation, or
  indented clearly beyond the body and not a hanging-indent list entry, with
  an in-band marker, the way page breaks are stored today. The stored text
  then differs only by markers that every measurement and duplicate hash
  drops, which is the pattern that already passed review for page markers.
- Under the splitter, set those paragraphs aside as a new matter kind and
  count them toward `block_quote_rate`, so a Word file and a paste of the same
  paper measure the same way. Bump `matter.RULES_VERSION`. Switch off stays
  byte-identical (`tests/config/test_flag_byte_identity.py`); goes through the
  score-integrity reviewer.
- The same reader could use a "Bibliography" style or hanging indents as extra
  evidence for the list check (the unheaded-list miss), and could count
  `footnotes.xml` notes for the teacher's profile. Both are smaller and can
  wait.
- Limits: past papers uploaded before the change carry no markers and their
  file bytes are not kept, the same upload-date risk page markers carry
  (`document_parts_v2/README.md:363-370`). It does nothing for pastes, PDFs or
  Collections.

### C. Graded per-line citation score (step 3). Not now.

Lists of sources are already found at 100% in pasted text and .docx on dev.
The remaining misses are a few shapes (no heading, an unknown heading, a
short paper with a long list) that targeted rules can be tested against in
A. A broader scorer is the kind of rule #359 had to remove, and the formatting
cues the brief lists (italics, centring) are not in the text. A one-line
tolerance for "Bibliography:-" or "Bibliography." could ride with B's version
bump once A tests it.

### D. GROBID for PDFs. Not now.

It would have to run inside the deployment (rule 7) as a separate Java
service beside a roughly 512 MB instance, with the hosting plan and budget
still open (NORTH_STAR, "Current phase"). The PDF rules already reach 94-100%
on most parts on dev, and the brief notes there is no GROBID benchmark on
Turabian papers. Revisit only if A shows PDF failures the rules cannot fix.

| Option | Changes scores? | Size | What it fixes | Main risk |
|---|---|---|---|---|
| A. Harness and test | No | Small | Nothing directly; says whether B is worth it and guards it | Published prose, not student writing |
| B. .docx styles and indents | Yes, behind the splitter | Medium | Block quotes in Word files; same paper, same measurement across .docx and paste | Old uploads cannot be re-read; Word files only |
| C. Per-line citation score | Yes | Medium | Little beyond what rules already find | Sets student prose aside (#359) |
| D. GROBID | Yes | Large, plus hosting | PDFs, maybe | Hosting, memory, rule 7, untested on Turabian |

## Noticed in passing (not part of this work)

- `upload_utils.py:90` tells the operator to install `pypdf>=4.0,<5.0`, while
  `requirements-demo.txt:54` pins `pypdf>=6.21.4`.
- The Collections "Question N." asymmetry under step 1.

## Appendix: probes run for this note

Both use only published or synthetic text, run locally, and changed nothing
in the repository.

**Probe 1. Does a .docx block quote reach the measured prose?** A synthetic
.docx built with python-docx: a two-line heading block ("Jordan Reyes",
"THEO 501"), a paragraph of prose, a 54-word Bible quotation in Word's Quote style
with a one-inch left indent, and a closing paragraph. Run through
`extract_text_from_bytes` and `preprocess`.

| | Switch off | Switch on |
|---|---|---|
| Quotation in the measured prose | yes | yes |
| Counted as a block quote (`block_quote_word_count`) | 0 | 0 |
| Heading lines in the measured prose | yes | no |

**Probe 2. How far does a block quote move the measurements?** The text of
`tests/test_matter_parts_regression.py` (mill, the first 9,000 characters,
1,504 words), switch off, with a 108-word quotation (Romans 8:35-39, King
James Version, public domain) inserted after the third paragraph. Raw feature
vectors, not a reading; one paper and one quotation, so this shows direction
and rough size only.

| Added to the paper | Measurements moved (of 109) | Distance (L2) | Largest moves |
|---|---|---|---|
| The quotation as a plain paragraph (what a .docx gives) | 61 | 0.252 | arc_resolution_score +0.134, first_person_ratio +0.085, thematic_progression_score -0.079 |
| The quotation indented four spaces (what a paste can give) | 1 | 0.359 | block_quote_rate +0.359 (the habit, measured on purpose) |
| A four-entry "Works Cited:" list (not recognised with the switch off) | 59 | 0.827 | arc_resolution_score +0.619, conclusion_strategy_score -0.333, burstiness +0.202 |

Read: one block quote arriving the .docx way spreads across about as many
measurements as an unrecognised bibliography, at about a third of its
distance, and the block-quote habit is not seen at all. The same paper pasted
with an indent moves only that habit. A seminary paper often carries several
block quotes, and how much any of this moves a reading is what option A
measures.
