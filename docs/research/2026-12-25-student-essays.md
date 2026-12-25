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

"Found" counts places whose key word was spelled right. With misspelled ones included, the
last set went from 72% to 81%. Between 95 and 98 of 100 places the program marks were also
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

## Still missed

- Comma splices: fewer than half of the marked ones. The rule is strict, since a wrong one
  tells a teacher about a mistake the student did not make.
- Sources named loosely ("It says" with the source misspelled, "Rosenthal states" once).
- "that" opening a clause after a word the grammar model misreads.
- "its" for "it's", and "to" for "too".
- Very broken sentences.
- "To sum up" stays a time step, so the four shares of linking words need not add up to 1.

The scales, cut points and habit reference were rebuilt on rules 11. The repaired counting
tells writers apart as well as before, not better. Papers measured on older rules read as
stale, and scores fall back to the standard counts for those students, until
`scripts/backfill_measurements.py --measurement fs3` runs.
