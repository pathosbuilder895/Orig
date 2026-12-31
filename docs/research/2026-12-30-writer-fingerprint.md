# A writer fingerprint beside the class reading (2026-12-30)

`WRITER_FINGERPRINT`, **off by default**. Report-only and staff-only. It never changes
the score, the recommended action or the class reading's own answer.

## In plain words

The class reading already asks whether a paper sits closer to a student's past papers
than classmates' papers do, using spelling, sentence shape and habits. A small language
model can ask the same question in its own way. It was trained by its authors on a very
large number of online posts to put two texts by one person close together, and it turns
a paper into 512 numbers.

It tells writers apart better than the three views we have. The price: nobody can say
what any of the 512 numbers means. Original shows teachers reasons, so the model's
opinion is kept on its own line and says that it does not count.

## What was measured

Everyday writers and authors of published papers, all adults. About 500 words, 3 past
papers, 24 classmates. Weights and one line per setting were fixed on setup writers
(`casual`, `papers`), then run once on two other groups. "Own" is the share of a
person's own papers left alone; "others" is the share of other people's papers caught.

| Group | New papers read together | Today: own / others | With the fingerprint: own / others |
|---|---|---|---|
| Everyday writers (412) | 1 | 83.0 / 88.6 | 91.0 / 93.1 |
| | 2 | 89.6 / 91.8 | 93.2 / 96.9 |
| | 3 | 93.7 / 93.6 | 95.9 / 97.7 |
| Published authors (208 to 217) | 1 | 91.3 / 86.9 | 92.4 / 91.2 |
| | 2 | 97.2 / 91.0 | 95.8 / 95.4 |
| | 3 | 97.1 / 93.7 | 97.1 / 96.8 |

The code in this repo reads **one** new paper. Reading several together is separate
work (draft PR 430). "Today" here is today's three views with one line set the same way,
not the product's own two lines (those are compared below).

**The 8-bit copy.** 82 MB instead of 330, about 140 MB of memory instead of 430, about
0.1 seconds for a 500-word paper on one processor thread. On the same two groups it
gives 91.5 / 92.9 and 92.4 / 91.1 for one new paper, so shrinking it costs nothing
measurable.

**Three answers.** The product says "like", "can't tell" or "less like". The lines
for that (`original/data/writer_fingerprint_v1.json`) were set on the setup writers so
that a clear answer is wrong for at most about 5 papers in 100 in the worse of the two
setup groups, at 8, 12 and 24 classmates.

One new paper, 24 classmates, 8-bit copy, on the same two groups:

| Group | Reading | Own: less like / can't tell / like | Others: like / can't tell / less like |
|---|---|---|---|
| Everyday writers | today, as shipped | 7.9 / 25.7 / 66.3 | 2.7 / 21.7 / 75.7 |
| | with the fingerprint | 2.0 / 13.3 / 84.7 | 2.7 / 19.6 / 77.7 |
| Published authors | today, as shipped | 4.4 / 13.4 / 82.2 | 4.6 / 18.2 / 77.2 |
| | with the fingerprint | 3.4 / 8.4 / 88.1 | 4.8 / 15.9 / 79.3 |

So the main gain is fewer own papers doubted and fewer "can't tell" answers.

## Old student writing: much weaker (2026-12-31)

1,189 signed prose pieces by students in three college magazines (Smith, Trinity, Wake
Forest, printed 1893 to 1930, out of copyright). 82 students, 3 past pieces, the first 500
words, 24 classmates of the same magazine and years, weights and lines unchanged.

| New papers | Own left alone, today | with fingerprint | Others caught, today | with fingerprint |
|---|---|---|---|---|
| 1 (142 own, 410 other) | 56.3 (49 to 64) | 51.4 (43 to 60) | 85.1 | 92.0 |
| 2 together (40, 200) | 65.0 | 62.5 | 88.0 | 96.5 |
| 3 together (20, 100) | 65.0 | 70.0 | 90.0 | 97.0 |

Best single line for one paper: 68.4 today, 73.3 with the fingerprint (flattering: chosen on
the same papers). With three answers, 32% of own papers read "less like" today and 26% with
the fingerprint; other writers' 72% and 73%. So the 91 to 93 above does not carry over to
mixed school-magazine work, and the fingerprint does not repair that.

Read with care. Most pieces are stories; when none of the three past pieces had a similar
amount of dialogue, 25% of own papers were left alone against about 55% otherwise (16
papers, looked at afterwards). Classmates often had 2 pieces, not 3. The pieces were chosen
and probably edited, and scanned. Two faults in crediting pieces to students were found and
fixed after results had been seen (names printed above the piece in later Smith volumes;
poems running into the next story), so this was not a sealed test. No setting was changed.

## Limits

* **No student writing.** Adults only. All four groups have now been used for this
  design, so a claim about schools needs new student papers.
* **Topic.** A hard test: the student's own paper is off their usual topic and the
  others' are on it. At the lines fixed beforehand (own / others): everyday writers
  74.3 / 57.7 today and 82.8 / 65.7 with the fingerprint; published authors 83.4 / 37.2
  today and 83.4 / 33.9 with it, slightly worse. Two in three on-topic papers by other
  published authors are missed either way. Part of the gain above is topic.
* **Equal subjects.** People keep to their own subjects, which helps every method; a
  class writing one assignment does not. Counting own and other papers only where the
  subject match is equally strong (one best line picked afterwards, own and others about
  equal, same settings, the two check groups):

  | Group | New papers | Today | With the fingerprint |
  |---|---|---|---|
  | Everyday writers | 1 | 80.4 | 88.8 |
  | | 3 together | 89.9 | 94.8 |
  | Published authors | 1 | 69.3 | 70.8 |
  | | 3 together | 76.1 | 81.0 |

  So the published-author figures at the top owe much to subject. Subtracting the
  subject match from the score was tried and cost 2 to 10 points on ordinary papers for
  0 to 2 points here. Reading several papers together helped most.
* **Papers over 500 words** use the 500-word lines. Longer papers were not measured.
* **More than 3 past papers**: not measured with the 8-bit copy.
* **When the class shares an assignment**, "less like" is held back by the same rule as
  the class reading (more than 1 in 5 classmates' own papers reading unlike them), read
  with the four views. Not measured.
* **Memory.** The pilot server has 512 MB and already uses about 420 MB on short
  papers. The model does not fit beside that; it needs a bigger server.
* **First use.** One request reads at most 24 past papers that have no numbers yet
  (seconds for short papers, longer for long ones); until every paper compared has them
  there is no second opinion. After that they are kept with each past paper.
* A model that failed to load is tried again only after a restart.

## The model's license

A summary of what the pages say, not legal advice.

* The model (`rrivera1849/LUAR-MUD`) and its code carry the Apache 2.0 license, which
  allows commercial use. So does the base model it started from.
* It was trained on Reddit posts. Reddit's current terms forbid training a model on
  users' posts without the rights holders' permission, and commercial use of its data
  needs a separate agreement. The model's own authors share only post ids for that
  reason. Whether any of that reaches a finished model, or someone who downloads it, is
  not settled by anything we found.
* The cleanest alternative we found, StyleDistance trained only on made-up text (MIT
  license, text written by GPT-4), was tested the same way on setup writers with 12
  classmates: 70.8% right on its own against 90.4% for this model and 83.4% for
  today's reading, and at best +1.3 points on top of today's reading. It is no
  substitute.

So: fine to test with. Ask a lawyer before a product that is sold depends on it.
The same training recipe on text we have the rights to would remove the question.

Pages read 2026-12-30: the model cards on huggingface.co, github.com/LLNL/LUAR,
redditinc.com/policies (Data API Terms, Developer Terms, User Agreement),
aclanthology.org/2021.naacl-main.415, arxiv.org/abs/2410.12757.

## How to try it

1. On a workstation: `python scripts/build_writer_fingerprint.py OUT_DIR`.
2. `pip install -r requirements-fingerprint.txt` where the app runs.
3. Set `WRITER_FINGERPRINT_DIR=OUT_DIR` and `WRITER_FINGERPRINT=shadow`.

`shadow` writes one log line per reading and shows nothing. `on` adds the line to the
staff page. The app checks the model against a recorded sentence before using it, and
leaves everything as it is today if the folder, the packages or the check fail.

## Open, for the owner

Whether a model that can't explain itself may ever count toward a reading; whether to
pay for a bigger server; turning it on.
