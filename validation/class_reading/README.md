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

## Research papers and essays by real authors (2026-12-24)

Open-access papers by people never used to build anything, several papers each. Same module and
lines, rules written first, run once. 5 past papers, 24 authors of the same field as the class,
the first 1,000 words of every paper. One line at 2.70. 95% intervals resample authors.

| Writers | Own cleared | Others caught | AUC |
|---|---|---|---|
| **Research papers, full class of 24 (183 authors, 460 own, 775 other): main result** | 95.4% (93.4 to 97.3) | 86.3% (83.7 to 88.9) | 0.977 |
| Social science and business (237) | 95.6% | 86.5% | 0.974 |
| Science and mathematics (72) | 97.5% | 88.9% | 0.988 |
| Essays, Project Gutenberg (140) | 95.0% | 88.3% | 0.977 |
| Global Voices articles (54) | 82.0% | 88.1% | 0.921 |

Three answers, main group: own papers told "less like" 3.0%, others told "reads like" 5.5%.
**The goal of 90 and 90 was met on own papers and missed on others.** The line was set on
500-word papers and sits low for 1,000 words: a line set on half of these authors (about 3.45)
gave 93% and 93% on the other half. That was tried after seeing the first result, so it is not a
check, and the shipped lines are unchanged.

By length, full class of 24, same line:

| Words read | Own cleared | Others caught | AUC |
|---|---|---|---|
| 500 | 93.7% | 87.1% | 0.968 |
| 1,000 | 95.4% | 86.3% | 0.977 |
| 2,000 (117 authors) | 96.5% | 85.8% | 0.983 |
| up to 4,000 | 97.8% | 85.5% | 0.988 |

Longer papers separate better, but the fixed line turned all of that into fewer false alarms.

### The line that rises with length, checked on new authors

On openly licensed papers only (new, past and classmates; 169 of the authors above), own cleared
equalled others caught at 2.72 for 500 words, 3.12 for 1,000, 3.43 for 2,000 and 3.81 for up to
4,000. So the lower line now rises 0.36 each time the length doubles (`LINE_RISE`), where the
length is the shorter of the new paper and the middle past paper. The upper line did not need to move.

Rules written before the authors were collected, run once: 222 new authors (law, education,
politics, economics), none in the first set, class of 24. One line at 2.70 plus the rise:

| Words read | Authors | Own cleared | Others caught | With the old fixed line | AUC |
|---|---|---|---|---|---|
| 500 | 208 | 94.9% (92.7 to 97.0) | 89.0% (87.1 to 91.0) | the same | 0.976 |
| **1,000 (main)** | 208 | **95.1%** (92.9 to 97.2) | **90.6%** (88.8 to 92.2) | 97.1% and 87.5% | 0.983 |
| 2,000 | 169 | 95.7% (93.3 to 98.0) | 93.4% (91.6 to 95.0) | 97.4% and 87.1% | 0.984 |
| up to 4,000 | 208 | 96.8% (95.1 to 98.3) | 93.4% (91.8 to 94.8) | 98.3% and 86.2% | 0.989 |

Three answers at 1,000 words: own papers told "less like" 2.0%, can't tell 5.4%; others told
"reads like" 5.3%, can't tell 13.8%. By field, others caught: education 93.0%, law 92.7%,
politics 88.6%, economics 86.7%. The first set tried the most published authors first, so this
one leans towards authors with fewer open papers.

These are adults whose papers were mostly edited by others. Paper text is not in this repository.

### Authors who all wrote on one topic

12 narrow topics (such as "Education during COVID-19 pandemic") on which at least 9 of these
authors have a paper. New papers on the topic, past papers (3 to 5) off it, the other topic authors in the
class with their own paper on it, the class filled to 24 from the same field. Rules written
first, run once, 1,000 words, line 2.70, 114 authors.

| | Own cleared | Others caught |
|---|---|---|
| One paper on the topic (132 own, 660 other) | 90.9% (85.2 to 95.4) | 90.5% (88.3 to 92.4) |
| Two averaged, where both people have two (42 own, 204 other) | 95.2% (88.1 to 100) | 89.7% (85.4 to 93.8) |

Three answers: own told "less like" 3.8%, others told "reads like" 3.6%. The check on the class
never fired. A shared topic is milder than one school assignment: each author chose their own
question, and their other papers are in the same field.

## Several short essays read together (2026-12-24)

The last 398 unopened bloggers with 8 papers, essays cut to 230 words, 5 past essays, run once,
line 2.70. The new essays are joined into one text; the module is unchanged.

| New essays | Own cleared | Others caught |
|---|---|---|
| One | 78.1% (74.1 to 82.4) | 90.4% (89.1 to 91.8) |
| Two joined | 82.9% (78.9 to 86.4) | 91.5% (90.0 to 92.9) |
| Three joined | 88.7% (85.7 to 91.7) | 91.2% (89.6 to 92.5) |

On build writers, with everyone on one topic, more papers also help: 73% with one new paper and
5 past ones, 77% with 8 past, 83% with two new, 87% with three new and 7 past (270 writers whose
assignment was imitated by picking the nearest papers in topic, not a real assignment).

## Information theory: how surprising is the paper? (2026-12-24, not in the module)

A letter-sequence model and a small-word model that fall back on the class, adapted to each
person's past papers, added to the reading. 323 of the research and essay authors above, papers
cut to 230 words, rules written first, run once. AUC gain: one paper +1.6 (+0.7 to +2.4), two
+1.1 (+0.4 to +1.8), three +0.8 (+0.3 to +1.4). Average of own cleared and others caught: one
paper 83.3% to 85.7% (+0.6 to +4.3), three 91.6% to 92.2% (-1.0 to +2.4). On build writers with
everyone on one topic it added nothing. It helps one short paper; once three are read together
the gain is too small to matter, so it was not built.

A count of new words against a Good-Toulmin forecast added nothing in either case (build writers).

## What keeps these results in place

- `tests/test_evidence_class_reading_holds.py` runs in every pull request. It measures 26 real
  people's texts from this repository with the real code and compares 286 readings with saved
  ones (`guard_totals.json`). It fails if own papers cleared fall below 90%, others caught below
  82%, or the readings drift by more than 0.10 on average, and it fails, as it should, when the
  names are mixed up. Today: 94.9% and 87.7% (500 words). Those people were used to build the
  reading, so this is an alarm and not evidence.
- The same test turns check F's saved totals (`check_f_1000.csv`, numbers only) back into 95.1%
  and 90.6% through the module's lines.
- `python -m validation.class_reading.authors PAPERS.jsonl.gz` reruns check F from the papers
  themselves (rerun 2026-12-24: 95.1% and 90.6%, the same). The papers are not in this repository.
- When the score uses the repaired habit counts (`FEATURE_SET=3`), this reading still uses the
  standard counts it was checked on.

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
from the study's, so expect figures within the intervals, not identical ones. Every
held-out blogger with 8 or more papers has now been opened, so a further check needs new writers.
