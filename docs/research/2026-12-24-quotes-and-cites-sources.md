# Repairing "quotes and cites sources" (2026-12-24)

This changes the repaired counting only (`FEATURE_SET=3`, counting rules 9), which is
off by default. Today's live counting gives the same numbers as before.

## What was wrong

The habit is the share of sentences that quote or name a source. It had passed its
check because that check only looked at places the program had already marked, so it
could not show what was missed. Marking whole papers sentence by sentence did show it.

| Papers | Sentences that bring in a source | Found before | Found after | Wrong marks, before and after |
|---|---|---|---|---|
| 47 school-style papers used for the repair | 370 | 150 | 354 | 5, 0 |
| 20 new papers, first look | 95 | 30 | 74 | 1, 2 |
| 22 more new papers, first look after a second repair | 77 | 23 | 63 | 0, 3 |

So on papers it has not seen, expect it to find about 8 in 10, up from about 3 in 10.
The new papers' own mistakes were then used for a last repair. They now read 86 of 95
and 66 of 77 with 1 wrong mark, which is not a fresh score.

On 150 essays by adult study writers it now makes 114 marks instead of 70. Two readers
agreed on all but one of them: 85 right, 5 wrong and 23 open to argument (mostly "she
says" where the source was named a sentence earlier).

## What changed

- The habit now uses the same citation finder as the citing habits. Before, it saw
  only some formats, because brackets and note numbers are taken out of the text before
  it is measured. "(Moreno, Patel, & Singh, 2018)", "(52)" and "[3]" now mark their sentence.
- "Councilman Dombrowski told residents that “...”", "a website called Wild Explorers and
  it said", "our textbook says" and older Bible references ("Rom. v. 3") are read too.
- "The evidence suggests", "critics believe", a note printed at the foot of the page, and
  people talking in a short story are not sources.
- A quotation that is taken out of the measured text no longer marks the next sentence.

- The 0 to 1 scale for this habit now comes from the 48 marked school papers: 1.0 means
  every second sentence brings in a source. The usual calibration papers are mostly novels
  and sermons that rarely cite, and would have read nearly every citing school paper as 1.0.

## What it still misses or gets wrong

- Plain retelling with no citation ("Mrs. Lind said that Tuesday is open"): it looks the
  same as a story.
- "She argues that ..." with nothing cited in that sentence. The definition does not
  settle these, so they are not scored.
- A character's words quoted from a book with no page are left out on purpose.
- A few plot descriptions of a comic or memoir are marked when they should not be.

## Limits

The papers and the readers' marks were made by Claude agents who had not seen the
rules. The adult essays are real, but no real school papers were available.

## Effect on other habits

Reading "Rom. v. 3" as a Bible reference also changes the citing habits on papers that
print verses that way (citation style and where citations sit). No other habit moved on
the 56 papers compared before and after.

After the scale, cut points and habit reference were rebuilt, one more small fix went in
(a one-word quote with nothing else, "Smith writes: “Home.”", does not count). Checked on
1,946 papers, it moved one ordinary study paper, by 0.005, so they were not rebuilt again.
