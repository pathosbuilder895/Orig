# Counting habits the way school students write (2026-12-25)

The habit rules were built on published prose, public-domain books and a few made-up papers.
School essays look different: missing apostrophes, words joined or misspelled, no space after
a full stop, a question without its question mark. So readers (AI helpers, one per essay and
habit group) marked every place by hand in real student essays from grades 6 to 12, without
seeing what the program found. The places were then compared. All repairs are in the repaired
counting (`FEATURE_SET=3`), now counting rules 11. The standard counts (`v1`, `fs2`) do not
change.

The essays come from public research collections of student writing. They were used only for
checking and are not in this repository; only single words and short phrases of the kind they
showed are quoted here and in the tests.

## Result

| Essays | Marked places found, before | After | Read as |
|---|---|---|---|
| 12 essays the rules were developed on | 72% | 86% | Not a test |
| 12 unseen essays, checked once | 79% | 83% | A fair check, at that point |
| 12 more unseen essays, checked once | 77% | 84% | A fair check, at that point |
| 12 more unseen essays, after round 2, checked once | 86% | 91% | A fair check, at that point |

"Found" counts places whose key word was spelled right. With misspelled ones included, the
third set went from 72% to 81%, and the fourth from 82% to 88%. Between 95 and 98 of 100 places the program marks were also
marked by the reader or called arguable, leaving out "possible unclear pronoun", where the
program and the readers mean different things.

After the last check, more places it had shown were repaired ("could of been", "I also think",
"participating", "there is the science too because"). Those essays now read 87%, but that
number is not a test, because the rules have seen them. In 300 other student essays, all 18
newly counted places outside "Latinate words" were read, and 17 were right.

One reader marked each habit in each essay, so the marks are careful single opinions.

## Main repairs

- Contractions without their apostrophe ("dont", "thats", "im").
- Sentences that end without a space, or go on with a small letter, or ask without "?".
- Linking and stance words as typed ("becuase", "definetly", "aswell", "al so").
- The article, passage or author a school essay is about, however it is named, and misspelled
  forms of "according to".
- Comma splices, found from the grammar of the two halves.
- Quotation marks typed without their space.
- "could of been", "their can be", "I also think", "I would agree".
- Latinate words with -ing or -ly added ("creating", "technically").

An independent review of the change found eight faults. Six were counting faults and are fixed
(`tests/test_student_essay_review_fs3.py`).

## Round 2

The three weakest groups were repaired side by side, each with its own review.

| Habit, fourth set of unseen essays | Marked places found, before | After |
|---|---|---|
| Comma splices | 3 of 19 | 8 of 19 |
| Sentences that use a source | 2 of 12 | 8 of 12 |
| Leaning on an authority | 2 of 9 | 6 of 9 |
| Contractions ("its" for "it's" among them) | 41 of 49 | 46 of 49 |

- A friend, a relative or a classmate is never counted as an authority. A teacher named by
  the student ("My teacher Mrs. Alvarez says") is.
- "its" and "to" are read as "it's" and "too" only where nothing else fits.
- The round also removed a crash the first round had brought in ("so, when we ..."), which
  was never merged.

After that check, "Overall" and "In that case" opening a sentence and "indisputably" were
added. The percentages above were not measured again.

## Still missed

- Comma splices: more than half of the marked ones. The rule is strict, since a wrong one
  tells a teacher about a mistake the student did not make.
- "because of" and "due to" before a noun ("because of the rain"). The readers marked them;
  the program leaves them out on purpose, since they do not join two clauses.
- "possible unclear pronoun" marked 127 places in the fourth set and the reader marked none.
  The program counts every "he", "she", "it" or "they" with two or more nouns before it that
  could fit; a reader only marks one that is really unclear.
- Very broken sentences.
- "To sum up" stays a time step, so the four shares of linking words need not add up to 1.

The scales, cut points and habit reference were rebuilt on rules 11. The repaired counting
tells writers apart as well as before, not better. Papers measured on older rules read as
stale, and scores fall back to the standard counts for those students, until
`scripts/backfill_measurements.py --measurement fs3` runs.
