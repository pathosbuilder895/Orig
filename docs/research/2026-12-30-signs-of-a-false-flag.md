# Five signs of a false flag

| | |
|---|---|
| **Tool** | Claude Code |
| **Date** | 2026-12-30 |
| **Question** | When a paper is flagged, can a teacher look at a few markers and see the pattern of a false flag? |
| **Decision it informs** | The quick check on Writing State (`original/flag_signs.py`, `demo/original/js/quick-check.js`) |

## Answer

Yes, for about half of false flags. Five signs were tested. When a paper that reads
"different" is the student's own, three or more signs were lit 55 times in 100.
When it is someone else's, 2.5 times in 100. The rest of the time the page says it
is not enough to tell, or that no sign points to a false flag.

## The signs

Each is lit when the paper matches the student's own past papers clearly better
than it matches classmates' past papers.

1. **Small typing choices.** Either/or choices such as a comma before "but",
   "though" or "although", brackets, digits or words for small numbers (32 of them).
2. **Everyday phrases they reuse.** Runs of 2 to 4 everyday words, rarer in the class counting more.
3. **Habits that set them apart.** The five plain habits that separated the student
   from the class in their past papers, chosen without looking at this paper.
4. **Less common words they reuse.** Partly subject matter, so weaker when a student changes topic.
5. **Next to the class.** The class reading Original already had.

## How it was tested

Real posts by adults on 12 everyday Stack Exchange sites, about 500 words each, 3
past papers, 24 classmates from the same site, scored with the counting the pilot
uses. The "other" writer is from the same site and is left out of the class.

The signs, the lines and "three of five" were chosen on 496 writers. The rules
were then written down and run once on 412 other writers:

| 412 writers not used to choose | Papers | 3+ signs | No sign |
|---|---|---|---|
| Flagged, the writer's own (false flags) | 62 | 55% (43 to 66) | 8% |
| Flagged, someone else's (right flags) | 525 | 2.5% (1.1 to 4.1) | 65% |
| Wider group, own | 363 | 64% (59 to 69) | 6% |
| Wider group, someone else's | 1,375 | 4.5% (3.4 to 5.6) | 57% |

Flagged means "Have a conversation" or stronger. The wider group is every paper
at least as far off as the furthest 30% of people's own. Ranges are 95%,
resampling writers. The bar set beforehand was 50% or more and 5% or less: passed.

One sign at a time on the first 496 writers, telling own from other on the wider
group (AUC): class reading 0.91, typing choices 0.83, everyday phrases 0.78,
habits 0.77, less common words 0.76, today's distance 0.66. "Only a few habits
carry the distance" (0.67) was tried and left out.

Smaller classes, on the first 496 writers: three signs were lit on other people's
papers 6.7% of the time with 12 classmates and 10.7% with 8. So a class of
fewer than 12 needs four signs (2.0% with 8), which finds fewer false flags (41%).

## Limits

- Adults writing online, not students, and no school essays.
- The class reading alone does about as well (its line here: 60% and 5.7%). What the
  other four add is something a teacher can look at, and fewer mistakes.
- About 1 false flag in 12 shows no sign at all, so "0 of 5" is not proof either.
- A student who copies a classmate's or an AI's text over their own habits was not tested.
- Needs 8 classmates with 2 approved papers. Below that the page shows the
  side-by-side version (`2026-12-30-quick-check.md`).
- No teacher has been timed.

The everyday word list (`original/data/everyday_words_v1.json`) is 803 single
words that a quarter or more of the first 496 writers used. It holds no text.
