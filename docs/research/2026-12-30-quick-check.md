# The 30-second check: what a quick look can and can't settle

| | |
|---|---|
| **Tool** | Claude Code |
| **Date** | 2026-12-30 |
| **Question** | When a paper is flagged, can a teacher see in 30 seconds that the student wrote it? |
| **Decision it informs** | The quick check on Writing State (`demo/original/js/quick-check.js`) |

## Answer

A teacher can make the check in about 30 seconds. The check can't prove who wrote
the paper. Counting the easy-to-see habits that match clears many papers by other
people too, so the check shows what changed as well as what stayed, says that
other writers can share these habits, and leaves "Still not sure" open.

## What was measured

140 adult writers from 12 everyday Stack Exchange sites (the project's casual
set, not student writing). Each has three past papers and one new paper, all cut
to about 600 words, counted with the repaired counting the pilot uses
(`FEATURE_SET=3`). Each writer's own new paper was compared with their past
papers, and so were two new papers by other people, from the same site when it had others: 140
own papers and 280 by others. One run, nothing tuned on it except the order of
the seven habits.

Seven habits a teacher can see without help: sentence length, commas,
parentheses, dashes, contractions, questions, and colons with semicolons.

| Habits (of 7) inside the past papers' range | Own papers | Someone else's |
|---|---|---|
| 3 or more | 94% | 69% |
| 4 or more | 74% | 42% |
| 5 or more | 43% | 18% |
| 6 or more | 19% | 5% |

Ranking papers by that count tells own from other 72 times in 100 (AUC 0.716).
On the papers that read furthest from the past papers, where a check would be
used, it is about the same (0.713; 42 own, 189 other). Today's distance gets
0.769 on all of them and 0.709 on that group.

One habit at a time, best first: sentence length 0.69, commas 0.66, parentheses
0.64, dashes 0.64, contractions 0.60, questions 0.57, colons and semicolons 0.55.
That is the order the check lists them in. "I and we", softening words and
linking words were near a coin toss (0.52 to 0.53), so they are left out.

## What follows from it

- No tally such as "5 of 7 match", and no word that clears the paper.
- The passages are the first words of each paper, never picked because they
  match: picked passages would make any paper look like the student's.
- Writing done in class comes first, because someone watched it being written.
- The class reading is repeated in one line when there is one. It tells writers
  apart better than these habits do (`validation/class_reading/README.md`).

## The 30 seconds

Everything shown before a button is pressed is at most 119 words, which is 30
seconds at 238 words a minute, the average for adults reading silently
(Brysbaert 2019, *Journal of Memory and Language* 109). A test holds that limit.
It is a reading-time estimate: no teacher has been timed.

## Limits

Adult writers, not students. The person's own judgement of the two passages was
not tested. How often a teacher using the check decides rightly is unknown until
teachers try it.
