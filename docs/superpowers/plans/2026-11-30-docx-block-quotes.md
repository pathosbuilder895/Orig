# Block Quotes in Word Files, and a Quotation Harness: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Measure how much quotations move readings in every input type (PR A), then let the matter splitter keep a .docx block quote out of the measured prose and count it toward the block-quote habit, with a guard against comparisons that mix papers that can and cannot show such a quote (PR B).

**Architecture:** PR A extends the `validation/diagnostics/document_parts_v2` harness with quotation variants, a `quotation` label and a fresh-author split, and adds tests (one `xfail(strict=True)`). PR B makes the .docx reader write invisible "fact lines" (built from U+001F) before indented or quotation-styled paragraphs plus a tag at the end; every reader drops them exactly as it drops page markers. Under `MATTER_SPLITTER_ENABLED`, a new module decides from those facts which paragraphs are block quotes, the measured body rewrites each into the indented-paste shape so the existing citation cleaner counts and strips it, and the score route leaves `block_quote_rate` out of a comparison when the guard says so.

**Tech Stack:** Python 3.11, python-docx, pypdf, numpy, pytest; LibreOffice (headless) for the harness's PDF cases only.

**Spec:** `docs/superpowers/specs/2026-11-30-docx-block-quotes-design.md` (approved by Andrew, 2026-11-30). Background: `docs/research/2026-11-30-measurement-exclusion-gap-map.md`.

## Global Constraints

- Python: `.venv/bin/python` at the checkout root. This worktree has none; create it (`python3.11 -m venv .venv` and install per README) or use `/Users/andrew/Code/Orig/.venv/bin/python`, which lacks torch (about 41 byte-identity and zero-shot tests fail there and pass in CI; do not read them as regressions).
- No U+2014 or U+2015 dash characters anywhere: code, comments, READMEs, commits, PR bodies.
- `MATTER_SPLITTER_ENABLED` stays default off. Switch-off output is byte-identical: every `v1` measurement, score, stored hash and response (`tests/config/test_flag_byte_identity.py` green).
- B changes scores only with the splitter on. Run the `score-integrity-reviewer` agent on every PR B diff that touches `original/features/`, `original/quantum/`, `original/routers/students_scoring.py` or `original/evidence.py`, before committing it.
- `matter.RULES_VERSION` goes from 1 to 2 in PR B (Task B3) and nowhere else.
- NORTH_STAR rule 7: public-domain text only (corpus authors; Bible text from the King James Version or the World English Bible). No student papers. Nothing leaves the machine.
- The v2 hold-out (`summary_holdout*.json`) is never re-run. The new `fresh` split runs once, after B, with the same refusal guard.
- Commits: one focused change each, `Add ...` / `Fix ...` style, ending `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Nothing is pushed or opened as a PR without Andrew's OK.
- Plain language and no em dashes in every README and doc change.
- The full suite outruns a 600 s tool timeout: run it in the background (`.venv/bin/python -m pytest tests/ validation/test_tier10_optional.py -m "not blocker and not certification" -q`).

## Review Focus

1. **A teacher edits the Writing State box** and deletes the paragraph after a fact line, or text before it: an orphan fact line (followed by a blank line or the end) sets nothing aside and is still dropped from measurement. Test: `test_orphan_fact_line_sets_nothing_aside` (Task B3).
2. **A whole paper indented by its style** (every paragraph at 0.5 inch): the usual indent is 0.5 inch, so no paragraph gets a fact line. Test: `test_a_paper_indented_throughout_records_no_facts` (Task B2).
3. **An indented paragraph inside the list of sources or on the title page** (an annotated bibliography's annotation): it is already set aside with that part and is never a separate block-quote part. Test: `test_quote_inside_list_of_sources_is_not_a_separate_part` (Task B3).
4. **A block quote with line breaks inside it** (a hymn or poem, `w:br` inside one paragraph): the whole paragraph, every line, is kept out. Test: `test_block_quote_with_line_breaks_is_kept_out_whole` (Task B4).
5. **A .docx with no indented paragraph, splitter on**: only the tag is new, so the matter parts and the measured prose equal those of the same text without the tag. Test: `test_docx_without_quotes_measures_as_before_with_the_splitter_on` (Task B4).

---

## PR A: harness and tests (no score change)

Branch: `claude/quotes-harness`, created from `claude/measurement-exclusion-gap-map` (which holds the gap map and the design).

### Task A1: Quotation variants and fresh authors in the case builder

**Files:**
- Modify: `validation/diagnostics/document_parts_v2/content.py` (quotation texts, negative-control texts, `META` for the fresh authors, `SPLIT["fresh"]`)
- Modify: `validation/diagnostics/document_parts_v2/make_cases.py` (variants, `Para` styles, rendering, `--quotes`, `--no-pdf`, fresh-author files)
- Test: `tests/test_document_parts_v2_quotes.py` (new)

**Interfaces:**
- Produces: `make_cases.QUOTE_VARIANTS: list[str]` = `["block_quote", "block_quote_manual", "block_quote_note", "block_quotes_many", "scripture_short", "scripture_block", "turabian_discursive_notes", "neg_indented_own"]`, plus the control `"prose_indented_own"`; `CONTROL_OF` maps each quote variant to `"prose"` except `neg_indented_own` to `"prose_indented_own"`.
- Produces: `Para.style` gains `"quote"` (Word's Quote style in .docx) and `"quote_manual"` (left indent 0.5 inch, first-line indent 0, no style). `Para` gains `note_ref: bool = False` (a real footnote reference at the paragraph's end in .docx; a superscript number in pastes).
- Produces: `render_paste(d: Doc, sep: str, indent_quotes: bool) -> tuple[str, list[str]]`: with `indent_quotes`, a `quote`/`quote_manual` paragraph is written as `"\n".join("    " + ln for ln in textwrap.wrap(text, width=70, break_long_words=False, break_on_hyphens=False))`. The `paste` input passes `True`, `paste_word` passes `False`.
- Produces: true-part label `"quotation"` for quoted text; negative-control text keeps `"prose"`.
- Produces: `make_cases.py --quotes` writes `cases_quotes.jsonl.xz` (meta with baselines, records for `QUOTE_VARIANTS` and their controls, all splits); `--no-pdf` skips the `pdf` input and records `"libreoffice": null`. Existing `cases*.jsonl.xz` files are never rewritten by `--quotes`.
- Produces: `content.SPLIT["fresh"] = ["emerson", "thoreau", "franklin"]`. Emerson and Thoreau read from `validation/public_authors/corpus/<author>/*.txt` (5 essays each); Franklin from `validation/genre_2026-08/corpus/franklin/` (first 5 files in sorted order). Past papers are files 1 to 4, the paper is file 5, cut as the existing authors are.

- [ ] **Step 1: Write the failing tests** in `tests/test_document_parts_v2_quotes.py`, loading `make_cases.py` the way `tests/test_document_parts_v2_labels.py` loads the harness:

```python
@pytest.mark.parametrize("mode", ["paste", "paste_word", "docx"])
def test_block_quote_is_labelled_quotation(mode): ...
    # build("edwards", "block_quote", ...) rendered in `mode`; every character of
    # the quote text carries "quotation"; no "quotation" label outside it.

def test_paste_indents_the_quote_and_word_paste_does_not():
    # paste: every quote line starts with four spaces and there are >= 2 lines;
    # paste_word: the quote is one unindented paragraph.

def test_docx_quote_styles():
    # block_quote -> paragraph style "Quote"; block_quote_manual -> style Normal,
    # left_indent == Inches(0.5), first_line_indent in (None, 0);
    # block_quote_note -> its paragraph holds a w:footnoteReference.

def test_negative_controls_are_prose_and_indented_by_hand():
    # neg_indented_own (docx): prayer, poem, outline and letter paragraphs have
    # left_indent == Inches(0.5) and label "prose".

def test_scripture_short_quotes_are_under_40_words(): ...
def test_scripture_block_is_at_least_60_words(): ...
def test_block_quote_is_about_110_words():  # 100 <= words <= 120
    ...

def test_fresh_authors_have_five_files_never_in_parts_work():
    # SPLIT["fresh"] == ["emerson", "thoreau", "franklin"]; each resolves to 5 files;
    # none appears in SPLIT["dev"] or SPLIT["holdout"].
```

- [ ] **Step 2: Run them and confirm they fail**

Run: `.venv/bin/python -m pytest tests/test_document_parts_v2_quotes.py -q`
Expected: FAIL (no `QUOTE_VARIANTS`, no `"quote"` style).

- [ ] **Step 3: Add the content.** In `content.py`: `BLOCK_QUOTES` (public-domain quotes of 100-120 words, taken from a different corpus author than the paper's, chosen deterministically from the author list), `SCRIPTURE_SHORT` (3 KJV/WEB verses, each under 40 words, with references like `(Rom. 8:28)`), `SCRIPTURE_BLOCK` (one KJV/WEB passage of 60 or more words), `DISCURSIVE_NOTES` (Turabian notes mixing a citation with one sentence of the author's own), `OWN_INDENTED` (the existing `PRAYER_LINES`, a 6-line poem, a 4-point outline and the existing letter lines), and `META` entries for the three fresh authors.

- [ ] **Step 4: Build the variants in `make_cases.build`.** `block_quote`: insert after paragraph 3 an introducing sentence of the author's own ending in a colon (label `prose`, appended to paragraph 3), then the quote paragraph (style `quote`) ending with a bracketed citation (label `quotation`). `block_quote_manual`: same, style `quote_manual`. `block_quote_note`: as manual with `note_ref=True` and no bracketed citation. `block_quotes_many`: three quotes after paragraphs 2, 4 and 6. `scripture_short`: the three short quotes in double quotation marks inside paragraphs 2, 3 and 5 (label `quotation` for the quoted words and marks). `scripture_block`: the passage as a `quote_manual` block. `turabian_discursive_notes`: the Turabian build with `DISCURSIVE_NOTES` as its notes. `neg_indented_own`: MLA wrapper, the `OWN_INDENTED` blocks as `quote_manual` paragraphs labelled `prose`. Render `quote`/`quote_manual` in `render_docx` as the interface says.

- [ ] **Step 5: Add `--quotes`, `--no-pdf` and the fresh-author file mapping** to `make_cases.main` and `author_files`.

- [ ] **Step 6: Run the tests and confirm they pass**

Run: `.venv/bin/python -m pytest tests/test_document_parts_v2_quotes.py tests/test_document_parts_v2_labels.py -q`
Expected: PASS.

- [ ] **Step 7: Commit** (`Add quotation variants and fresh authors to the parts harness`).

### Task A2: Report quotations kept out, write the criteria, run "before"

**Files:**
- Modify: `validation/diagnostics/document_parts_v2/run.py`
- Modify: `validation/diagnostics/document_parts_v2/README.md` (new section "Quotations")
- Create (generated): `validation/diagnostics/document_parts_v2/cases_quotes.jsonl.xz`, `summary_dev_quotes.json`, `rows_dev_quotes.json`, `tables_dev_quotes.md`
- Test: `tests/test_document_parts_v2_quotes.py`

**Interfaces:**
- Consumes: `cases_quotes.jsonl.xz` (Task A1); `original.evidence.engine_view`, `original.evidence._kept_cached(text) -> bytes`.
- Produces: `run.segment(rec, flag)` rows gain `"measured_out": dict[str, int]`: non-whitespace characters of each true kind that the engine did not measure (`_kept_cached` is 0), so the citation cleaner's removals count. Existing keys and tables are unchanged.
- Produces: `PART_KINDS` gains `"quotation"`.
- Produces: with `--cases quotes`, segment rows also carry `"vector_sha256": str`, the SHA-256 of `feature_vector(text)` as float64 bytes, measured under `ff.measuring(MEASUREMENT[flag])`. Criterion 2 compares these before and after B.
- Produces: `run.py --cases quotes` reads `cases_quotes.jsonl.xz` and writes `*_quotes` files; `--split fresh` writes `summary_fresh_quotes_after.json` and refuses to run when that file exists (same pattern as the hold-out guard at `run.py:648-653`); `--hashes-only` writes only `hashes_<split>_quotes_before.json` (record id, flag, `vector_sha256`; no readings, nothing printed but a count), so the fresh authors' "before" can be pinned without anyone seeing a number; `--no-guard` (used in Task B6) sets `original.features.block_quotes.GUARD = False` in each worker.

- [ ] **Step 1: Write the failing test**

```python
def test_measured_out_counts_what_the_cleaner_removes():
    # A tiny hand-built record: prose + an indented 2-line quote (label
    # "quotation"), input "paste". segment(rec, "off")["measured_out"]["quotation"]
    # equals the quote's non-whitespace character count, and
    # segment(rec, "off")["set_aside"].get("quotation", 0) == 0 (body_segments
    # does not cut it).

def test_fresh_split_refuses_a_second_run(tmp_path, monkeypatch): ...
```

- [ ] **Step 2: Run it and confirm it fails.** `.venv/bin/python -m pytest tests/test_document_parts_v2_quotes.py -q` → FAIL (`measured_out` missing).

- [ ] **Step 3: Implement** `measured_out`, `vector_sha256`, `--cases`, `--split fresh`, `--hashes-only`, `--no-guard` (no-op until Task B3 creates `block_quotes`; guard the import), and a `quotes_table(summary) -> str` that renders, per variant and input, share of `quotation` measured out (off / on), share of `prose` measured out (off / on), and the mean reading change against the control (off / on).

- [ ] **Step 4: Run the tests and confirm they pass.**

- [ ] **Step 5: Write the criteria into the README** before anything is run on the fresh authors, word for word from the spec's "Criteria for the fresh-author run": (1) no character of a negative control set aside, in any input type; (2) no input other than .docx measures differently from before B (all 109 measurements, every variant); (3) reported with no bar: share of quotation characters kept out of a .docx, and the reading change. Add the consequence: if (1) fails, no tuning on those authors; B ships with indent-only signals moved to "possible", or does not ship, and the finding is written up. Commit this README change on its own (`Add pre-registered criteria for the quotation fresh-author run`) so its timestamp precedes Task B6.

- [ ] **Step 6: Ask Andrew to approve installing LibreOffice** (`brew install --cask libreoffice`, a large download). If he declines, use `--no-pdf` everywhere and say in the README that PDF numbers are missing.

- [ ] **Step 7: Build and run "before" on dev**

Run: `.venv/bin/python validation/diagnostics/document_parts_v2/make_cases.py --quotes` then `.venv/bin/python -I validation/diagnostics/document_parts_v2/run.py --cases quotes`
Expected: `summary_dev_quotes.json` with `determinism.main_run_matches_fresh: true`; the `block_quote` .docx row shows quotation measured out near 0% both settings and the `paste` row near 100% (the cleaner). Then pin the fresh authors without looking: `.venv/bin/python -I validation/diagnostics/document_parts_v2/run.py --cases quotes --split fresh --hashes-only` → `hashes_fresh_quotes_before.json` only.

- [ ] **Step 8: What real pastes carry.** Microsoft Word and Pages are installed on this Mac. Ask Andrew either to paste the `block_quote` sample .docx's quote from Word and from Pages into a plain text box and say whether leading spaces survive, or to grant computer-use access to Word and Pages so it can be checked with `pbpaste`. Record the answer (or "not checked") in the README.

- [ ] **Step 9: Write the "before" results into the README** (tables from `tables_dev_quotes.md`, n = 6 caveat, "diagnostic, not validation").

- [ ] **Step 10: Commit** (`Measure quotations across input types in the parts harness`).

### Task A3: Tests that hold the result

**Files:**
- Modify: `tests/test_matter_parts_regression.py:72` (fixture params)
- Create: `tests/test_docx_block_quotes.py`

**Interfaces:**
- Produces: `tests/test_docx_block_quotes.py::_docx_with(paragraphs: list[tuple[str, str]]) -> bytes`, a helper building a .docx from `(text, kind)` pairs where kind is `"body"`, `"quote_style"`, `"quote_manual"`, `"own_indented"`, `"hanging"`, `"list"`, `"heading"`; and `_indented(q: str) -> str` with exactly the `textwrap` call from Task A1's interface. Task B4 reuses both.

- [ ] **Step 1: Grow the regression test** to `params=["mill", "edwards", "newman"]` and run it: `.venv/bin/python -m pytest tests/test_matter_parts_regression.py -q` → PASS (if an author fails, stop and report: that is a finding, not a test to loosen).

- [ ] **Step 2: Write the format test, marked as a known fault**

```python
@pytest.mark.xfail(strict=True, reason="a .docx block quote is measured as prose until B")
def test_docx_block_quote_measures_as_the_indented_paste(monkeypatch):
    monkeypatch.setenv("MATTER_SPLITTER_ENABLED", "1")
    # paper = mill's first 9,000 characters split into paragraphs; quote = a
    # 108-word KJV passage (Romans 8:35-39) inserted after paragraph 3.
    docx_text = extract_text_from_bytes(_docx_with(paras_with_quote_style), "p.docx")
    paste_text = "\n\n".join(paras[:3] + [_indented(quote)] + paras[3:])
    assert np.array_equal(feature_vector(docx_text), feature_vector(paste_text))
```

- [ ] **Step 3: Write the negative-control tests** (they pass today and must keep passing):

```python
@pytest.mark.parametrize("own", ["prayer", "poem", "outline", "letter"])
def test_own_indented_writing_measures_as_unindented(own, monkeypatch):
    monkeypatch.setenv("MATTER_SPLITTER_ENABLED", "1")
    # the same paper with the `own` block as "own_indented" vs as "body":
    assert np.array_equal(feature_vector(text_indented), feature_vector(text_plain))
```

- [ ] **Step 4: Run them.** `.venv/bin/python -m pytest tests/test_docx_block_quotes.py tests/test_matter_parts_regression.py -q` → the format test XFAIL, the rest PASS.

- [ ] **Step 5: Commit** (`Add block-quote format and negative-control tests`), then run the full suite in the background and confirm 0 failed. Ask Andrew before pushing and opening PR A.

---

## PR B: read Word styles and indents (behind the splitter)

Branch: `claude/docx-block-quotes`, created from `claude/quotes-harness`.

### Task B1: Fact lines and the .docx tag, dropped everywhere

**Files:**
- Create: `original/features/docx_facts.py`
- Modify: `original/features/matter.py:165` (`LONE_PAGE_MARK`)
- Modify: `original/upload_utils.py:119-131` (`strip_upload`)
- Test: `tests/test_docx_facts.py` (new)

**Interfaces:**
- Produces, in `original/features/docx_facts.py`:
  - `FACT_PREFIX = "\x1f" * 4`, `ZERO = "\x1f"`, `ONE = " "`, `N_BITS = 10`
  - `DOCX_TAG = "\n" + "\x1f" * 5` (tag version 1)
  - `@dataclass(frozen=True) class ParagraphFacts: quote_style: bool; extra_left_tenths: int; right_indent: bool; tight_spacing: bool; footnote_ref: bool; list_item: bool; heading_style: bool` (`extra_left_tenths` in 0..15, four bits; the other six one bit each)
  - `encode(f: ParagraphFacts) -> str` (exactly `FACT_PREFIX` + 10 characters, each `ZERO` or `ONE`), `decode(line: str) -> ParagraphFacts | None`
  - `FACT_LINE = re.compile(r"^\x1f{4}[\x1f ]{10}\n", re.MULTILINE)`
  - `is_docx_read(text: str) -> bool` (`text.endswith(DOCX_TAG)`)
  - `facts_by_paragraph(text: str) -> list[tuple[int, int, int, ParagraphFacts]]`: `(fact_line_start, para_start, para_end, facts)` in stored-text offsets; the paragraph runs from the line after the fact line to just before the next line that is blank, a page mark or a fact line (or the end, the tag excluded); a fact line followed by no paragraph yields nothing.
- Produces: `matter.LONE_PAGE_MARK` also matches `^\x1f{4}[\x1f ]{10}\n` and `\n\x1f{5}\Z`, so `without_page_breaks`, `evidence.engine_view` and every raw-text expert drop them.
- Produces: `upload_utils.strip_upload` keeps `DOCX_TAG` as it keeps `PDF_TAG`.

- [ ] **Step 1: Write the failing tests**

```python
def test_encode_decode_round_trip(): ...  # every bit, extra_left_tenths 0..15
def test_fact_line_is_whitespace_not_a_word_not_a_line_break():
    line = encode(F)
    assert line.isspace() and len(line) == 14 and len(line.splitlines()) == 1
def test_dropping_facts_and_tag_restores_the_old_text():
    old = "Intro paragraph.\n\nQuote paragraph.\n\x1f\nNext page."
    new = "Intro paragraph.\n\n" + encode(F) + "\nQuote paragraph.\n\x1f\nNext page." + DOCX_TAG
    assert without_page_breaks(new) == old
def test_fact_line_at_the_start_and_after_a_page_break(): ...  # both drop to the old text
def test_page_marks_and_pdf_tag_are_still_read_as_before(): ...  # is_pdf_text, _is_mark_line unchanged
def test_digest_ignores_facts_and_tag():
    assert text_digest(new) == text_digest(old)
def test_strip_upload_keeps_the_docx_tag(): ...
def test_facts_by_paragraph_spans_and_orphans(): ...
```

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_docx_facts.py -q` → FAIL (module missing).

- [ ] **Step 3: Implement** the module, the `LONE_PAGE_MARK` alternation and `strip_upload`. Grep `PAGE_MARK`, `LONE_PAGE_MARK`, `without_page_breaks` and `\\u001f` across `original/` and `demo/`; every reader must reach the new alternation through one of them (Writing State's and the baseline page's `countWords` already blank U+001F, and JavaScript's `\s` matches U+2007).

- [ ] **Step 4: Run** `tests/test_docx_facts.py tests/test_upload_structure.py tests/test_matter.py` → PASS.

- [ ] **Step 5: score-integrity-reviewer, then commit** (`Add .docx fact lines and tag, dropped wherever page marks are`).

### Task B2: The .docx reader records facts

**Files:**
- Modify: `original/upload_utils.py:16-23` (docstring), `:183-207` (`_docx_text`)
- Test: `tests/test_upload_structure.py`, `tests/test_docx_facts.py`

**Interfaces:**
- Consumes: `docx_facts.ParagraphFacts`, `encode`, `DOCX_TAG` (Task B1); `_docx_with` from `tests/test_docx_block_quotes.py` (Task A3).
- Produces: `_docx_text(doc) -> str` writes `encode(facts) + "\n"` immediately before the text of each paragraph that has `quote_style`, or `extra_left_tenths >= 1` with an effective first-line indent >= 0; appends `DOCX_TAG` when the text is non-empty. Effective values resolve direct formatting, then the style chain (at most 20 steps, as `_style_breaks_before` does), else 0. The body's usual left indent and line spacing are the most common effective values among paragraphs of at least 25 words. `quote_style`: style name (through base styles) is "Quote", "Intense Quote", "Block Text", or contains "quote" (case-insensitive). `extra_left_tenths = min(15, max(0, floor((left - usual) / Inches(0.1))))`. `right_indent`: effective right indent > 0. `tight_spacing`: effective line spacing below the body's (unknown is False). `footnote_ref`: the paragraph holds `w:footnoteReference`. `list_item`: `w:numPr` directly or through the style. `heading_style`: name starts with "Heading", or is "Title" or "Subtitle".

- [ ] **Step 1: Write the failing tests**

```python
def test_quote_style_paragraph_gets_facts(): ...       # decode(...).quote_style is True
def test_manual_indent_records_tenths(): ...           # left 0.5 inch -> extra_left_tenths == 5
def test_hanging_indent_gets_no_fact_line(): ...       # a bibliography entry
def test_list_and_heading_bits(): ...
def test_footnote_reference_bit(): ...
def test_a_paper_indented_throughout_records_no_facts(): ...   # Review Focus 2
def test_every_docx_ends_with_the_tag_and_empty_stays_empty(): ...
```

and extend `test_switch_off_extraction_is_the_old_text_once_page_breaks_are_dropped` (`tests/test_upload_structure.py:122`) with .docx fixtures holding a Quote-style and a manually indented paragraph.

- [ ] **Step 2: Run** them → FAIL.

- [ ] **Step 3: Implement** in `_docx_text` and update the module docstring (".docx" paragraph) to describe fact lines and the tag.

- [ ] **Step 4: Run** `tests/test_docx_facts.py tests/test_upload_structure.py tests/test_upload_utils_coverage.py tests/config/test_flag_byte_identity.py -q` → PASS.

- [ ] **Step 5: score-integrity-reviewer, then commit** (`Record paragraph indent and style facts when reading a .docx`).

### Task B3: Decide block quotes; a new matter part kind

**Files:**
- Create: `original/features/block_quotes.py`
- Modify: `original/features/matter.py` (`Parts`, `find_parts`, module docstring, `RULES_VERSION = 2`)
- Modify: `original/features/part_overrides.py:199-237` (`validate` accepts block-quote parts for include)
- Test: `tests/test_block_quotes.py` (new), `tests/test_matter.py`, `tests/test_matter_rules_version.py`

**Interfaces:**
- Consumes: `docx_facts.facts_by_paragraph`, `ParagraphFacts` (Task B1).
- Produces, in `original/features/block_quotes.py`:
  - `MIN_EXTRA_TENTHS = 4`
  - `GUARD = True` (module switch; only the harness's `--no-guard` arm sets it False)
  - `@dataclass(frozen=True) class QuoteParts: verified: list[tuple[int, int]]; possible: list[tuple[int, int]]` (stored-text ranges of the paragraph lines, fact line excluded)
  - `find(text: str) -> QuoteParts`. Never a list item or a heading style. Verified: `quote_style`, or `extra_left_tenths >= MIN_EXTRA_TENTHS` and at least one of `right_indent`, `tight_spacing`, `footnote_ref`, the previous non-blank paragraph's text ending in `:`, or the paragraph ending in a bracketed citation (`re.compile(r"\([^()\n]{1,80}\)[.!?]?[\"”’]?\s*$")`). Possible: `extra_left_tenths >= MIN_EXTRA_TENTHS` otherwise.
- Produces: `matter.Parts` gains `quotes: list[MatterRange] = field(default_factory=list)` (kind `"block_quote"`). `find_parts` fills it from `block_quotes.find`, dropping any range that overlaps a set-aside part; possible block quotes join `possible` with kind `"block_quote"`. `find_matter` / `kept_ranges` do NOT cut `quotes` (they stay in the body for Task B4).
- Produces: `part_overrides.validate` accepts an include range equal to a `quotes` range.

- [ ] **Step 1: Write the failing tests**

```python
def test_quote_style_is_verified(): ...
def test_indent_with_colon_before_is_verified(): ...
def test_indent_with_citation_at_end_is_verified(): ...
def test_indent_with_footnote_reference_is_verified(): ...
def test_indent_alone_is_possible(): ...
def test_indent_below_four_tenths_is_nothing(): ...
def test_list_items_and_headings_are_never_quotes(): ...
def test_orphan_fact_line_sets_nothing_aside(): ...                    # Review Focus 1
def test_quote_inside_list_of_sources_is_not_a_separate_part(): ...    # Review Focus 3
def test_other_parts_unchanged_by_fact_lines():
    # for every .docx record in cases_quotes.jsonl.xz (skip if absent): the
    # set_aside and possible parts' (kind, text) of the stored text equal those
    # of the same text with fact lines and tag removed, block_quote parts aside.
def test_rules_version_is_2(): ...   # in tests/test_matter_rules_version.py
```

- [ ] **Step 2: Run** `tests/test_block_quotes.py` → FAIL.

- [ ] **Step 3: Implement** `block_quotes.find`, the `Parts.quotes` field, the `find_parts` wiring, the `validate` change, the matter docstring entry for `block_quote` and `RULES_VERSION = 2` (update every test that pins version 1).

- [ ] **Step 4: Run** `tests/test_block_quotes.py tests/test_matter.py tests/test_matter_rules_version.py tests/test_part_overrides.py tests/test_parts_route_edges.py -q` → PASS.

- [ ] **Step 5: score-integrity-reviewer, then commit** (`Find block quotes from .docx facts as a matter part`).

### Task B4: Measure them: indented shape in the body, mirrored everywhere

**Files:**
- Modify: `original/features/block_quotes.py` (`indented`, `counted_ranges`, `body_ops`)
- Modify: `original/features/preprocess.py:96-114` (`_body`)
- Modify: `original/evidence.py:438-460` (`engine_view`)
- Modify: `original/features/part_overrides.py:382-395` (`apply`)
- Modify: `original/paper_profile.py` (`PART_LABELS`, `paper_parts`, `quotes.block_quote_words`)
- Test: `tests/test_docx_block_quotes.py`, `tests/test_block_quotes.py`, `tests/test_evidence.py`, `tests/test_paper_profile.py`

**Interfaces:**
- Consumes: `QuoteParts`, `find` (Task B3); `_docx_with`, `_indented` (Task A3).
- Produces, in `block_quotes.py`:
  - `indented(paragraph: str) -> str`: `"\n".join("    " + ln for ln in lines)` with `lines = textwrap.wrap(paragraph, width=70, break_long_words=False, break_on_hyphens=False)`; when that gives one line, split it at the space nearest its middle; with no space, return `paragraph` unchanged (then it stays prose).
  - `counted_ranges(text: str) -> list[tuple[int, int]]`: with the splitter on, `find(text).verified` minus ranges the paper's choice includes, plus `possible` ranges the choice excludes exactly (`part_overrides.for_text`); `[]` with the splitter off.
  - `body_ops(text: str, segments: list[tuple[int, int]]) -> list[tuple[int, int, str]]`: in body coordinates (the concatenation of `segments`), one op per counted range lying wholly inside a segment, replacing the fact line and the paragraph with `indented(paragraph)`.
- Produces: `preprocess._body` applies `_reflow.apply_ops(body, block_quotes.body_ops(text, segments))` right after joining the segments, when the splitter is on; `engine_view` applies the same ops to its `Mapped` with `_apply_ops` at the same point.
- Produces: `part_overrides.apply` does not subtract an exclude range that equals a block-quote part (verified or possible); every other exclude is removed as today.
- Produces: `paper_profile.PART_LABELS["block_quote"] = "Block quote"`; `paper_parts` lists `found.quotes` as set aside by the rules (status follows the choice); `quotes.block_quote_words` adds the words of `counted_ranges(text)`.

- [ ] **Step 1: Remove the `xfail` mark** from `test_docx_block_quote_measures_as_the_indented_paste` and add:

```python
def test_indented_matches_the_test_helper(): assert indented(Q) == _indented(Q)
def test_teacher_can_measure_a_verified_quote_as_prose(monkeypatch): ...
    # both switches on; include_ranges = [the quote part] -> vector equals the
    # .docx with the quote measured as prose (the pre-B extraction).
def test_teacher_setting_aside_a_possible_quote_counts_it(monkeypatch): ...
    # exclude_ranges = [the possible part] -> block_quote_rate equals the
    # verified-quote case.
def test_block_quote_with_line_breaks_is_kept_out_whole(monkeypatch): ...   # Review Focus 4
def test_docx_without_quotes_measures_as_before_with_the_splitter_on(monkeypatch): ...  # Review Focus 5
def test_engine_view_matches_preprocess_on_docx_quotes(): ...   # engine_view(text) is not None
def test_paper_profile_lists_block_quotes(monkeypatch): ...
```

- [ ] **Step 2: Run** `tests/test_docx_block_quotes.py tests/test_block_quotes.py` → FAIL (the format test, no longer marked xfail, fails until Step 3).

- [ ] **Step 3: Implement** the three functions, the `_body` and `engine_view` hooks, `apply` and the profile changes.

- [ ] **Step 4: Run** `tests/test_docx_block_quotes.py tests/test_block_quotes.py tests/test_preprocess.py tests/test_preprocess_quote_block.py tests/test_evidence*.py tests/test_paper_profile.py tests/test_part_overrides.py tests/config/test_flag_byte_identity.py -q` → PASS, the four negative-control tests included.

- [ ] **Step 5: score-integrity-reviewer, then commit** (`Keep .docx block quotes out of the measured prose and count the habit`).

### Task B5: The transition guard

**Files:**
- Modify: `original/features/block_quotes.py` (`guard_needed`, `guard_mask`)
- Modify: `original/quantum/scoring.py:1142` (`score(..., leave_out=None)`), `:1261-1310`, `:1344-1350`, `:1503`, `:1611`, `:1737`, `:1834`, `:2027-2033`; `Layer7Output` (new field)
- Modify: `original/routers/students_scoring.py:450-495` (compute and pass the mask), `:756-764` (conformal write), the response model; `original/voice.py:348` (`STAFF_ONLY_KEYS`)
- Test: `tests/test_block_quote_guard.py` (new), `tests/test_opportunity_mask_wiring.py`

**Interfaces:**
- Consumes: `counted_ranges` (Task B4), `docx_facts.is_docx_read` (Task B1).
- Produces:
  - `block_quotes.guard_needed(new_text: str, past_texts: Sequence[str]) -> bool`: False when `GUARD` is False or the splitter is off; otherwise True when any of the texts has `counted_ranges` and not all of them satisfy `is_docx_read`.
  - `block_quotes.guard_mask() -> np.ndarray`: boolean, shape `(FEATURE_DIM,)`, True only at `ALL_FEATURE_CODES.index("block_quote_rate")`.
  - `score(..., leave_out: np.ndarray | None = None)`: when it marks a feature that is active and carries weight, that feature is handled exactly as `OPPORTUNITY_MASK=on` handles an unmeasured one (past-paper mean stands in, left out of `active`), whatever `OPPORTUNITY_MASK` says; with both, the union. Every place that withholds something when `_opportunity_applied` is true also withholds it when `leave_out` applied. Internal `score()` calls that forward `unmeasured_mask` forward `leave_out`. `leave_out=None` is the existing path, unchanged.
  - `Layer7Output.quote_guard_applied: bool = False`; `unmeasured_features` lists the union. The response carries `quote_guard_applied` only when true (excluded otherwise, so default responses are byte-identical); it is in `voice.STAFF_ONLY_KEYS`.
  - Route: after `plan_for`, `leave_out = guard_mask() if guard_needed(_text, [_po.text_of(s) for s in state.samples]) else None`, passed to `score()`; the conformal-calibration write at `students_scoring.py:756-764` is skipped when `result.quote_guard_applied`.

- [ ] **Step 1: Write the failing tests**

```python
def test_guard_needed_cases():
    # all tagged .docx with quotes -> False; tagged .docx quote + one paste -> True;
    # tagged .docx quote + one untagged .docx -> True; no counted quote anywhere -> False;
    # splitter off -> False; GUARD False -> False.
def test_leave_out_equals_the_opportunity_on_path():
    # same state and vector: score(leave_out=m) with OPPORTUNITY_MASK off has the
    # same deviation_score and recommendation as score(unmeasured_mask=m) under
    # OPPORTUNITY_MASK=on; result.quote_guard_applied is True;
    # result.unmeasured_features == ["block_quote_rate"].
def test_leave_out_none_is_byte_identical(): ...
def test_route_applies_the_guard_and_hides_it_from_students(): ...
    # POST /students/{id}/score with the splitter on, past papers pasted, new
    # paper a tagged .docx with a Quote-style block quote -> staff response has
    # quote_guard_applied true; /me/work projection has no such key.
def test_no_guard_without_a_docx_quote(): ...   # response has no quote_guard_applied key
```

- [ ] **Step 2: Run** `tests/test_block_quote_guard.py` → FAIL.

- [ ] **Step 3: Implement** as the interfaces say.

- [ ] **Step 4: Run** `tests/test_block_quote_guard.py tests/test_opportunity_mask_wiring.py tests/test_opportunity_counts.py tests/config/test_flag_byte_identity.py tests/test_flag_matrix.py -q` → PASS.

- [ ] **Step 5: score-integrity-reviewer, then commit** (`Leave the block-quote habit out of comparisons that mix .docx readings`).

### Task B6: After-run, fresh authors, docs, full verification

**Files:**
- Modify: `validation/diagnostics/document_parts_v2/make_cases.py` (transition scenario), `run.py`
- Modify: `validation/diagnostics/document_parts_v2/README.md`
- Modify: `CLAUDE.md` (`MATTER_SPLITTER_ENABLED` row)
- Create (generated): `cases_quotes_after.jsonl.xz`, `summary_dev_quotes_after.json`, `rows_dev_quotes_after.json`, `summary_fresh_quotes_after.json`, `rows_fresh_quotes_after.json`, `summary_dev_transition.json`

**Interfaces:**
- Consumes: everything above; `run.py --cases quotes --after`, `--split fresh`, `--no-guard` (Task A2).
- Produces: `make_cases.py --quotes --reextract` writes `cases_quotes_after.jsonl.xz` (each .docx/.pdf record re-read by today's extractor); `run.py --transition` scores, per dev author, the `block_quote` .docx (read by B) against past papers that each carry a different KJV/WEB block quote as a plain paragraph with no fact lines (the pre-B shape), guard on and guard off (`--no-guard`), writing `summary_dev_transition.json`.

- [ ] **Step 1: Re-extract and run "after" on dev.** `make_cases.py --quotes --reextract`, then `run.py --cases quotes --after`. Expected: `block_quote*` .docx rows show quotation measured out near 100% with the splitter on; every non-.docx record's `vector_sha256` equals the "before" run's, both settings (criterion 2); negative controls 0% set aside (criterion 1).

- [ ] **Step 2: Run the transition scenario** (`run.py --transition`). Record the reading change guard on vs off.

- [ ] **Step 3: Run the fresh authors once.** `run.py --cases quotes --split fresh --after`. Apply the pre-registered criteria (criterion 2 against `hashes_fresh_quotes_before.json`); if criterion 1 fails, follow the written consequence (no tuning on these authors) and tell Andrew before going further.

- [ ] **Step 4: Write the README section "After B"** (dev, transition, fresh), every count labelled with its n and "diagnostic, not validation; published prose, not student writing".

- [ ] **Step 5: Update the `MATTER_SPLITTER_ENABLED` row in `CLAUDE.md`:** block quotes in .docx (fact lines, tag, verified/possible, habit counting, the guard), rules version 2, the upload-date limit, and that pastes, PDFs and Collections are unchanged.

- [ ] **Step 6: Full verification.** Run the CI command in the background and confirm 0 failed (expected shared-venv torch failures excepted, if that venv is used); `make test-postgres` if Docker is available (B touches no persistence layer, so this is a spot check); run the `score-integrity-reviewer` agent on the whole PR B diff.

- [ ] **Step 7: Commit** (`Measure .docx block quotes after the splitter change`), then ask Andrew before pushing and opening PR B.
