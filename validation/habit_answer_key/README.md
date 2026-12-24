# Answer-key papers: does Original catch what a careful reader would?

The simplest check of the habit counts: two short made-up papers, each
marked by hand for every place a habit should be caught, then compared with
what Original marks on the same papers.

- `papers/grade5_narrative.txt`: a 5th-grade camping story, 231 words.
- `papers/grade10_argument.txt`: a 10th-grade essay for later school start
  times, 349 words.
- `papers/grade8_book_report.txt`: an 8th-grade book report on a made-up
  novel, 377 words. The **held-out** paper: written and marked on
  2026-12-23, after the first round of fixes, to check that the fixes were
  not just fitted to the first two papers.
- `answer_key.json`: for each paper and each of the 36 habits Original can
  point to in a text, every place that should count (`expected`) and the
  tempting places that should not (`not_expected`, the traps: "so much",
  "the first time", "well-known", the colon in 8:30, ...). It was written by
  hand from the teacher-facing definitions and the word lists, **before**
  Original was run on the papers. Where the key itself was wrong, or followed
  a description that has since been corrected, it was changed afterwards, and
  every such change is listed under `corrections` with its date and reason.
- `verdicts.json`: written after the comparison. For every disagreement,
  which side was right and why, in plain words.
- `run.py`: runs Original's own place-finder (`evidence.read_paper`, the
  same code behind the teacher's "Side by side" page) and writes
  `report.md` / `report.html`.

```bash
FEATURE_SET=3 .venv/bin/python -m validation.habit_answer_key.run
```

Reads no database and changes nothing. `tests/test_habit_answer_key.py`
fails whenever a difference appears that has no verdict, or a verdict no
longer matches a difference, so a rule change that adds a miss (or fixes
one) shows up here.

**What it does not cover.** The other habits of the 90 compared (word
variety, rhythm, and so on) belong to the whole paper, not to a place in it,
so there is nothing to mark by hand. Those are checked against independent
reference measures in `validation/habit_accuracy/whole_paper.py`.

**How this differs from `validation/habit_accuracy/`.** That check samples
places Original marked in published writing and asks labellers whether each
one is right, which shows how often a marked place is right. This one marks
whole papers, so it also shows what Original **missed**. Two papers are few:
read a miss here as a concrete example to fix, not as a rate.

First run (2026-12-22, `FEATURE_SET=3`): grade 5 agrees on 30 of 36 habits,
grade 10 on 25 of 36. Of the 19 differences, 8 are real misses, 3 are
over-counts, 3 are descriptions that no longer match their rule, 1 could go
either way, 2 were the key's mistakes and 2 are a harmless word-count
difference. See `report.md`.

Second round (2026-12-23, on that branch): 21 fixes in Original, listed under
`resolved` in `verdicts.json`, and 9 corrections to the key. The first two
papers now agree on 36 of 36 habits. The held-out paper agreed on **32 of
36** on its first run, before anything was changed for it. Two of its four
differences were fixed. The other two are real misses that come from the grammar
parser misreading a verb as a plural noun ("The lantern flickers, she knows
...", "waits and listens"), left as they are: today it agrees on 34 of 36.

Before this round was committed, every place in `validation/habit_accuracy/`'s
labelled answer key was checked again under the new rules
(`validation.habit_accuracy.recheck`), to make sure no place a person had judged
right was lost and no place judged wrong came back.

Merged counters (2026-12-24). The two rounds above were made on a branch that
started before pull requests 413 and 414. Those had repaired most of the same
habits another way, and they are the code kept. Run on these papers for the
first time, that code agreed on **36, 34 and 29 of 36** (grade 5, grade 10,
grade 8). Six differences were real mistakes and are fixed in counting rules 7:
8:30 counted as two words (it moved both sentence-length habits on two papers),
"which felt rushed" counted as passive, "might" missed after a sentence ending
in "that seems impossible", and "book I've" read as "Book I". Today the papers
agree on 36, 36 and 34 of 36; the two left are the parser misses described
above. `quote_rate` marks a whole quotation, so the check now asks whether a
place starts at the closing mark, not whether it covers it. After these
fixes none of the three papers is unread any more.
