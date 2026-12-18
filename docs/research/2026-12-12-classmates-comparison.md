# Compared with classmates on the same assignment

| | |
|---|---|
| **Tool** | Claude Code (Claude Opus 5.5) |
| **Date** | 2026-12-12 |
| **Question** | Does setting a paper beside classmates who wrote the same assignment tell a teacher which differences come from the assignment itself? |
| **Decision it informs** | Whether `CLASSMATE_COMPARISON` (report-only, staff-only, off by default) is worth showing teachers as a secondary tool; NORTH_STAR rules 2, 3 and 4 |

**Not student writing.** Every number here comes from adult study
participants (the Riddell-Juola corpus). Nothing in it is a rate a teacher may
be shown (NORTH_STAR rule 2).

## Why

Original compares a new paper with the student's own past papers. When the
assignment itself changes how everyone writes (a new kind of writing, a new
topic, a different length), an honest student's paper differs from their past
papers for a reason that has nothing to do with who wrote it. Research on
false flags (Koppel and Winter's impostors method; rule D in
`original/rule_d/`) points the same way: judging a paper against other writers
on the same task is fairer than one fixed line. This feature asks two plain
questions a teacher can use:

1. **Did the whole class change here?** For each habit where this paper moved
   away from the student's own past papers, how many classmates who wrote the
   same assignment moved the same way from *their* own past papers. If most
   did, the habit is marked "the class moved here too, likely the assignment".
   The rest are listed as "moved for this student only, worth a closer look".
2. **How much did this paper change, next to the class?** The paper's place
   among the class by how far each paper sits from its own writer's past
   papers: "3rd closest of 6". A place, never a percentage.

It never compares one student's paper with another student's writing, never
names a classmate, and never says a classmate wrote anything. A "closest
classmate" check (which classmate's writing this paper most resembles) was
considered and **not built**: it would point at another student. If it is
ever wanted, it needs its own design review against NORTH_STAR rule 1.

## How it works

`original/classmates.py`, wired into `POST /students/{id}/score`
(`original/routers/students_scoring.py:_attach_classmates`), shown on the
side-by-side page (`demo/original/evidence.html`, `js/classmates.js`).

- **Grouping key.** The assignment name the teacher typed with the analysis
  (`ScoreSubmissionRequest.assignment`), trimmed, inner spaces collapsed, case
  ignored. A classmate's paper on that assignment is one of their **approved**
  past papers (rule B, `approved_papers.py`) stored under the same name. A
  Collections exam a teacher approves as reference writing is stored under the
  exam's title (`routers/bluebook_baselines.py`), so a class's sealed exam
  groups by its title. Only the same workspace's students count (the score
  route's tenant-scoped states, checked again as rule D does); the student is
  never their own classmate, and a paper whose text is the paper being
  analysed is skipped.
- **Floors** (NORTH_STAR rule 3): at least 3 classmates, each with an approved
  paper on the assignment and 3 other approved past papers; the student needs
  3 approved past papers besides any on this assignment. Below either the
  section says "Can't tell yet" and why.
- **"Moved".** A habit moved when the paper sits more than one step of the
  writer's own spread from their own past-paper average, with the spread and
  the habits compared taken exactly as the score takes them
  (`StudentState.baseline_std`, with its `0.15/sqrt(n)` floor, and
  `active_feature_mask`). The same rule is used for the student and for every
  classmate, each against their own past papers.
- **"The class moved here too"**: more than half of the classmates the habit
  could be compared for moved the same way, and at least 3 were compared.
- **Place in the class**: each writer's distance is the root mean square of
  their steps over the habits compared, each step capped at 4. The paper's
  place is 1 + the number of classmates closer to their own past papers.
- **Cost**: stored vectors only, no feature extraction. It reads the
  workspace's states (already read on every staff scoring call while rule D is
  on) and one approval lookup per classmate who has a paper with that name.

## What the teacher sees

Section title: **Compared with classmates on the same assignment** (each paper
against its own writer's past papers).

> An assignment can change how everyone writes: a new kind of writing, a new
> topic, a different length. Original looked at 4 classmates who also wrote
> "Essay 3" and have their own past papers on file. For each habit where this
> paper moved away from this student's past papers, it counts how many of
> them moved the same way from their own past papers.
>
> Of the 12 habits where this paper moved away from the student's past
> papers, **5** moved the same way for most of the class, so the assignment
> likely explains them. **7** moved for this student only.
>
> *Moved for this student only (worth a closer look)*
> - **Average sentence length**: higher than this student's past papers. 1 of 4 classmates moved the same way.
>
> *The class moved here too (likely the assignment)*
> - ...
>
> **Change from their own past papers:** this paper is 3rd closest of 5
> papers on "Essay 3". Each paper was measured only against its own writer's
> past papers; the closest is the one that changed least.
>
> *Testing phase: not validated on student writing. Each paper is compared
> only with its own writer's past papers; classmates are counted, never named,
> and no paper is compared with another student's writing.*

Each list shows its 8 furthest habits; the rest fold under "Show N more
habits". Below the floors: "**Can't tell yet.** Not enough classmates yet.
This needs at least 3 classmates with an approved paper named "Essay 3" and 3
other approved past papers each (found 1)."

## Validation

`HF_HUB_OFFLINE=1 .venv/bin/python -m validation.classmates.run` (seed
20261212; report `validation/classmates/report_2026-12-12.json`, vectors
`validation/classmates/vectors_v1.json`, default measurement, TF-IDF tier 10).

**Corpus.** `validation/adversarial/corpus/riddell_juola` (CC0). In each
study condition every participant answered the **same prompt**, and each also
has their own earlier writing. So a condition is one "assignment", its
participants are the "class", and their earlier writing is their "past
papers":

- `control`: 21 writers, "describe your neighbourhood", no special instruction (the main test);
- `imitation`: 17 writers told to write like Cormac McCarthy;
- `obfuscation`: 27 writers told to hide their own style;
- **no-shift check**: each control writer's next own earlier piece stands in
  for the assignment paper, so nothing about the task changed.

**Trials.** Honest: writer A's own assignment paper against A's past papers,
the class being every other writer in the condition (or a random class of 5).
Other writer: writer B's assignment paper read as if A wrote it, against A's
past papers, the class being everyone but A and B (3 per writer). The rules
(1 step, more than half, the floors) were written into
`original/classmates.py` before the script first ran and were not changed
after. 95% intervals resample the claimed writers (1,000 draws).

### (A) Does it find the assignment's own shift?

| Assignment | Past papers | Class | Honest habits moved | Share marked "class moved too" | 95% interval |
|---|---|---|---|---|---|
| control | 3 | 20 others | 27.7 | **31%** | 27% to 34% |
| control | 3 | 5 | 27.7 | 30% | 24% to 36% |
| no shift (next own piece) | 3 | 20 others | 23.4 | **1%** | 0.5% to 2% |
| no shift (next own piece) | 3 | 5 | 23.4 | 7% | 5% to 8% |
| imitation | 3 | 16 others | 31.1 | 44% | 40% to 48% |
| obfuscation | 3 | 26 others | 29.6 | 34% | 30% to 37% |
| control | 5 | 20 others | 28.5 | 30% | 27% to 33% |
| no shift (next own piece) | 5 | 18 others | 25.0 | 0% | 0% to 0% |

Yes. On a real shared prompt about a third of an honest paper's differences
are ones most of the class shares; when nothing about the task changed it
marks almost none (1% with a full class; 7% with a class of 5, where 3 of 5
can line up by chance). The more an assignment pushes everyone one way, the
more it marks (imitation 44%). After setting those aside, an honest paper on
the new prompt had 19.0 "only this student" habits, fewer than the 23.1 an
honest paper had with no change of task at all.

### Does "only this student" still pick out another writer's paper?

Here the other writer's paper is on the **same** assignment, so it shares the
class's shift too, and the feature discounts it just as much (31% marked, the
same as honest papers). AUC is the chance an other-writer trial reads further
than an honest one (0.5 = no better than a coin).

| Assignment | Past papers | Class | Every moved habit | Only-this-student habits | Gain, 95% interval | Place in class |
|---|---|---|---|---|---|---|
| control | 3 | 20 others | 0.563 | 0.581 | -0.051 to +0.090 | 0.659 |
| control | 3 | 5 | 0.536 | 0.593 | -0.025 to +0.156 | 0.604 |
| control | 5 | 20 others | 0.635 | 0.647 | -0.042 to +0.067 | 0.631 |
| control | 5 | 5 | 0.590 | 0.659 | +0.009 to +0.134 | 0.610 |
| no shift | 3 | 20 others | 0.811 | 0.811 | -0.011 to +0.010 | 0.818 |
| imitation | 3 | 16 others | 0.472 | 0.482 | -0.078 to +0.111 | 0.480 |
| obfuscation | 3 | 26 others | 0.567 | 0.533 | -0.119 to +0.036 | 0.578 |

Setting the class-wide habits aside does not lose other writers: counting only
the "only this student" habits separates them at least as well as counting
every moved habit, and slightly better in 3 of 4 control cells, but only one
cell's interval excludes zero, so this is **not a detection gain** and must
not be described as one. On a shared prompt both measures are weak (AUC
0.54 to 0.66 against 0.81 with no change of task): when everyone writes the
same new kind of paper, every writer's paper moves a lot from their own past
papers, and no rule built from one writer's past papers separates writers
well. The place in the class separated other writers a little better than the
habit counts with 3 past papers (0.659), and an other writer's paper came
last in the class no more often than an honest one there (3% vs 5%); with no
change of task it was last 24% of the time vs 5%. Under the disguise
instructions (imitation, obfuscation) nothing separated writers, as expected.

### What this supports

- Showing the section as an aid to **discount** differences the whole class
  shares, labelled testing phase. On this corpus that is what it does, and it
  barely fires when the task did not change.
- **Not** claiming it catches anything, and not using its counts or place to
  move a score or an action.

## Caveats

- **Not student writing.** Adult volunteers, one prompt per condition, past
  papers that are earlier writing of mixed kinds rather than a class's past
  assignments. Real classes write with shared instruction, shared sources and
  shared teacher feedback, which may make them move together more.
- One corpus, 17 to 27 writers per condition, about 500-word papers. The
  intervals are wide.
- "Moved" with 3 past papers is generous: an honest paper moves on about 23 to
  28 habits by this rule whether or not the task changed, which is why each
  list on the page is cut to its 8 furthest habits.
- The grouping key is an exact name. "Essay 3" and "Essay 3: The Crucible"
  are different assignments; two classes in one workspace that both use
  "Essay 1" are one. Classmates' papers count only once a teacher has approved
  them as past papers; sealed Collections exams that were not approved are
  not read (they carry no stored vector, and measuring them on every request
  would cost a feature extraction each).
- A classmate's paper on the assignment that is also in their past papers is
  left out of their past papers for this comparison only; the student's own
  past papers with the same name are left out the same way. Their scores are
  untouched.
- Under a measurement other than v1 (ADR-014) the classmates are those whose
  every past paper has that measurement (`measurement.states_measured_as`).
- Not tested with `LENGTH_MATCHED_BASELINE`, `FEATURE_SET=3` or real pilot
  traffic.

## Reproduce

```bash
HF_HUB_OFFLINE=1 .venv/bin/python -m validation.classmates.run
.venv/bin/python -m pytest tests/test_classmates.py -q
```
