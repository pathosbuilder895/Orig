# The class reading (`CLASS_READING`), 2026-12-24

**What it asks.** Is this paper closer to this student's past papers than classmates' papers
are, once what the whole class shares is taken out? See `original/class_reading.py`.

**What it learns from.** Only the class in front of it: 8 to 24 classmates with approved papers.
The letter and masked-shape vocabularies are rule D's, already in the repository. No model of
writers is shipped.

## The check on writers never used

Rules, code (by SHA-256) and lines were fixed before any of these writers was read, and it was
run once. 400 bloggers, 200 aged 13 to 17 and 200 adults, 5 past papers each, the first 500
words of every paper, 24 classmates of the same group. "Longer" joins two papers (up to 1,000
words). 95% intervals resample writers.

| | Papers | Reads like | Can't tell | Reads less like |
|---|---|---|---|---|
| Own paper | 1,066 | 79.3% | 14.6% | **6.1%** wrong (4.4 to 7.9) |
| Someone else's | 2,000 | **4.2%** wrong (3.3 to 5.1) | 17.3% | 78.5% |
| Own, longer | 311 | 86.2% | 10.0% | **3.9%** wrong (1.9 to 6.1) |
| Someone else's, longer | 1,555 | **2.8%** wrong (2.0 to 3.7) | 19.1% | 78.1% |

If it had to answer every time (one line at 2.70, also fixed beforehand): own papers cleared
88.8% (86.5 to 91.0) and others caught 89.8% (88.4 to 91.1) on one paper; 93.2% and 89.8% on a
longer one. AUC 0.953 and 0.972. Teenagers and adults came out alike.

## Build writers (used to choose the design and the lines, so flattering)

One line, average of own cleared and others caught, by class size:

| Group | 24 classmates | 12 | 8 |
|---|---|---|---|
| Teen bloggers (100) | 89.9% | 89.6% | 88.8% |
| Adult bloggers (100) | 85.8% | 84.4% | 84.0% |
| Journalists (40) | 90.7% | 90.7% | 90.9% |
| Adults in a writing study (62) | 90.3% | 91.3% | 89.7% |
| College students, about 230 words, 3 past papers (68) | 76.0% | 71.5% | 68.5% |
| Everyone writing on one new topic (21) | 62.5% | 61.9% | 65.6% |

## Where it does not work

- **Short papers.** College essays of about 230 words: 76%. That is why it says "can't tell yet"
  below 300 words.
- **A new topic the whole class shares, unlike their past papers:** about 63%, close to a coin
  toss, on only 21 writers. Other mixes of the three views did no better than noise.

### The check on the class

When 5 or more classmates have an approved paper on the same assignment, each of those is read
against its own writer's past papers. On ordinary papers about 6 in 100 read "less like" their own
writer; in the two weak groups above 32 and 38 in 100 did. So when more than 20 in 100 do,
"reads less like" is held back and the page says the assignment changed how the class writes.

| | Told "less like" without the check | With it |
|---|---|---|
| Own papers, college students (165) | 32% | 5% |
| Own papers, one shared new topic (21) | 43% | 0% |
| Someone else's, college students (70) | 83% | 20% |
| Someone else's, one shared new topic (113) | 82% | 0% |

It stops false alarms; it does not find the other writers, who are then told "can't tell".
Designed and measured on the same build writers, so it still needs new ones. Without 5
classmates on the assignment the case goes unnoticed.

### Not tested

- **No school papers were tested.** Blogs are typed quickly, unedited and about the writer's own
  life. Copied, translated or AI-written papers were not tested here either.
- Past papers and new papers were about the same length. Mixed lengths were not tested.

## Where the writing came from

- Blog Authorship Corpus (Schler, Koppel, Argamon and Pennebaker 2006), "may be freely used for
  non-commercial research purposes". Used to test and, with the two groups below, to place the
  six numbers in `LINES`. Lines placed without the blogs would be 2.38 and 3.86 at 24 classmates
  (own papers told "less like" 8.8% instead of 6.1% on the check writers).
- Reuters C50 journalists; the riddell_juola writers already in `validation/adversarial/`; the
  Arab College Corpus (MIT).
- No text from any of them is in this repository.

Rerun with `python -m validation.class_reading.run BLOGS_DIR` (about 5 minutes for 100 writers a
group on four cores). It covers the bloggers; its random order of classmates differs slightly
from the study's, so expect figures within the intervals, not identical ones. 495 of the
held-out bloggers have still never been opened.
