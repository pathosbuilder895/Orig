# AI that copies a student's voice

| | |
|---|---|
| **Tool** | Claude Code |
| **Date** | 2026-12-31 |
| **Question** | Original missed every AI paper written from a student's own past papers. Can that be fixed? |
| **Decision it informs** | The limit shown beside "reads like them" and the in-class follow-up (`/bluebook/#followup`) |

## Answer

Not from the paper alone. Five ways of spotting a copy were tried and none was both
useful and fair to honest writers, so none was built. What was built instead: the
page says what "reads like them" can't rule out, and offers a short piece of
writing in class about the paper.

## What was tested

110 copies by three AI models, each given three past papers by one adult volunteer
(public CC0 text, no students) and asked to write on something new. The rules for
passing were written down before the copies were read. The writers had been used in
earlier tests, so nothing here is an accuracy figure for schools.

| Test | Result |
|---|---|
| Did new topics expose the copies? | No. On one new task they read "like" the writer 45% to 70% of the time, by model. The writers' own papers on that task: 2 of 19 |
| Marking papers that move the way copies move | Failed. Caught 95% to 100% of copies, but marked 5 to 7 of 19 honest papers (1 allowed) |
| Marking papers too close to the past ones, or reusing their phrases | Failed. Caught almost none |
| Comparing with past papers the AI never saw | Helped a little: "like" fell from 54% to 34% of 103 copies (drop of 20 points, 95% interval 8 to 33). Own papers 78% to 76% |
| The gap between papers seen and not seen | Failed. Barely better than a coin toss (AUC 0.58) |
| Asking for "like" on both sets | Not built. Copies 28%, but own papers fell to 64% |

Why copies pass: a copy keeps the manner of the old papers even on a new task. A real
writer changes with the task.

Honest papers on a new topic: with classmates' papers on the same assignment, 11 of 19
still read "less like". That is over the class reading's 20% limit, so the shipped
safeguard should show "can't tell" instead. This was worked out from the rule, not
run from end to end. With fewer than five classmates' papers it does not apply.

## What others have found

- How often a checker accepts an AI copy ranges from almost never to almost always,
  depending on the model and checker (arXiv 2611.05771, 2509.24930, 2505.08828). We found
  no published method that tells a person, another person and a machine copying the
  person apart.
- Asking students about their own paper is not proof either: 14% to 40% of honest
  writers failed a quiz on text they had just written (Budhiraja 2026, 71 students).
  So the follow-up has no score, goes to the whole class, and lets students see
  their paper.

## Limits

Adult writers, three AI models from one company, about 500 words, three past papers.
The follow-up's three questions have not been tried with students.
