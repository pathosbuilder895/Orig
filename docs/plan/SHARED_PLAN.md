# Original: the shared plan

**Status:** proposed by Claude, 1 January 2027. Not approved by Andrew yet, so no job here is authorised by this file alone.
**Wins over this file:** `docs/NORTH_STAR.md`.

## The idea

**Original is where a student's writing is made, understood and carried forward to the next paper.** It has two halves today. Collections is the place students write in class. Original shows a teacher how a new paper compares with that student's own past writing.

The plan is to build a loop, not a shop. A one-stop shop wins by having the most tools, and large companies can always add more. A loop wins because each step makes the next one better: writing in class gives trusted past papers, trusted past papers give a fairer reading, and a fair reading leads to a better conversation.

The loop has a gap. Nothing carries what the teacher said into the student's next paper. Closing that gap is the main new work in this plan.

This plan is a proposal by Claude for Andrew to approve. Where it disagrees with `docs/NORTH_STAR.md` in the code repository, that file wins.

## The missing part: Next time

**A teacher's comment should become one small goal that the student meets again at the start of the next paper.** Today a comment is saved with the old paper, and the student has to go back and find it. The working name for this part is "Next time".

1. While marking, the teacher writes one thing for next time.
2. The student sees it just before starting the next paper.
3. After handing in, the student taps the sentence where they tried it. They can skip this.
4. The teacher sees the goal beside the new paper and picks "Yes, it's there", "Partly" or "Not yet".
5. Over a year this becomes a plain list of what the student worked on.

Design pictures, with a made-up student: [teacher page](../design/2027-01-next-time/teacher.jpg), [student page](../design/2027-01-next-time/student.jpg).

**Why this one.** In a [review of studies in grades 1 to 8](https://acuresearchbank.acu.edu.au/item/86vq0/formative-assessment-and-writing-a-meta-analysis), feedback from adults improved writing more (0.87) than feedback from computers (0.38). Teachers only keeping track of progress made no real difference. So the comment matters, and a growth chart alone does not.

**What is not proven.** We found only weak evidence that carrying a comment into a different assignment helps. In a [pilot at Canterbury Christ Church University](https://blogs.canterbury.ac.uk/prism/empowering-students-to-respond-to-coursework-feedback-to-increase-their-learning-gain/), about 8 in 10 students raised their next mark after saying how they used earlier feedback, but no comparison group was reported. Job N5 tests it fairly.

**How it helps Original.** A student who follows advice will write differently. If the teacher linked the goal to a habit, the page can say "You asked for this change" beside it. That could prevent some unfair doubts. It is an idea to test, and it must never change a score.

**What it must not do.** No AI writes the goal or judges it. There is no growth score, no chart and no ranking. It works with Original switched off.

## The loop at a glance

```
1 Write (Collections, built)
  > 2 Understand (Original, in testing)
  > 3 Talk (partly built)
  > 4 Comment (Collections, built)
  > 5 NEXT TIME: one goal from the comment (missing)
  > 6 Begin again: the student sees the goal, then writes
  > back to 1
Underneath every step: the record (papers, comments, goals, teacher's decisions).
```

## Where things stand

Most of the loop is built, and no outside teacher has used it yet, according to the project's status file (22 December 2026).

| Step | What exists on 1 January 2027 | What is missing |
| --- | --- | --- |
| Write | Collections: timed writing in class, sealed papers, marks, comments, export | A full test on the live site, email, final legal pages |
| Understand | Original: habits with examples, side-by-side papers, the class reading, five signs of a false flag (the signs are not on the live site) | Any measurement on real student papers from schools |
| Talk | A printable conversation page. A 15-minute in-class follow-up is in draft ([#437](https://github.com/pathosbuilder895/Orig/pull/437)) | A trial with teachers and students |
| Mark | Marks and comments on screen. Marking on a tablet is in draft ([#438](https://github.com/pathosbuilder895/Orig/pull/438)) | A test on a real tablet |
| Carry forward | The teacher's last comment beside the next paper, in draft ([#437](https://github.com/pathosbuilder895/Orig/pull/437)) | Everything else in "Next time" |
| Keep | Papers and comments are stored for each student | A copy the student can take with them |

**Accuracy, stated plainly.** Results so far come from adult writers and published work, not from school papers. The project's gate for real student writing (called G9) has 0 papers in it. Until it passes, no accuracy figure may be shown to teachers or used in marketing.

## What is hard to copy

**Comparing a paper with past writing, and quoting the evidence, is no longer unusual.** PaperTrail does both. What we did not find is a product that carries a teacher's comment from one assignment to the next and lets the student answer it.

| Product | What its pages say it does | What those pages don't mention |
| --- | --- | --- |
| PaperTrail | [Timed writing in class](https://www.papertrailacademic.com/write/), with home writing checked against it. [Quotes what matches and what differs](https://www.papertrailacademic.com/stylematch/) from both papers | Comments carried to the next paper, published error rates |
| Turnitin Clarity | [A writing space with an AI helper](https://guides.turnitin.com/hc/en-us/articles/36917894295693-Creating-a-Clarity-assignment). Since August 2026, [linked parts of one assignment](https://guides.turnitin.com/hc/en-us/articles/29645383597965-Turnitin-product-updates) show whether earlier feedback was addressed | The same across separate assignments or a year |
| WriteTrack | [AI-drafted comments the teacher approves, and a growth page](https://writetrackapp.com/) | Whether the student used the last comment, writing in class |
| Mark My Words | [AI-drafted feedback and growth charts](https://markmywords.com/) over many skills | Whether the student used the last comment |

These are readings of web pages on 1 January 2027. No product was tried by hand, so do not claim "nobody does this".

Four things would take a rival years, not weeks:

- **The record.** Writing done in class, the teacher's comments, and what the student did next, kept together over several years.
- **Honest numbers.** Error rates from real student papers, split by length, grade and English learners. We found no rival that publishes these.
- **Trust.** No typing recorded, no student writing sent to outside services, and "can't tell" as a normal answer.
- **The look.** A product a teacher recognises from across the room.

## The look is the brand

The brand rules and exact values are in [`docs/design/BRAND.md`](../design/BRAND.md). Every screen follows them.

## Jobs anyone can pick up

Each job is small enough for one person or one AI tool, and says where to start and when it is finished. Take one job at a time and put its code in the branch name and the pull request title.

### Open the door

| Job | What to do | Start here | Finished when |
| --- | --- | --- | --- |
| D1 | Finish what blocks the first teacher: hosting budget, email, encrypted backups, legal pages, a support contact. Andrew's, with help | `docs/STATUS.md`, Blockers | Each item is ticked with a date |
| D2 | Test the whole journey on the live site, on a laptop and a phone | `docs/BLUEBOOK_LAUNCH_CHECKLIST.md` | A restart, a restore and a rollback have all worked |
| D3 | Decide each waiting draft: merge, hold or close | Pull requests 416, 421, 422, 428, 430, 433, 436, 437, 438 | None is waiting without a decision |
| D4 | Invite one to three teachers | `scripts/invite_professor.py` | One teacher completes a class without our help |

### One look

| Job | What to do | Start here | Finished when |
| --- | --- | --- | --- |
| B1 | Put the exact values above into the shared style file, and remove page-by-page exceptions | `demo/assets/tokens.css` | Both apps read their colours, corners and fonts from it |
| B2 | Replace the pictures that have no recorded rights | `demo/original/assets/CREDITS.md` | Every picture has a source and a licence |
| B3 | Add an automatic check that compares each page with an approved picture of it | `demo/bluebook/e2e/` | A wrong colour or font fails the check |

### Next time

| Job | What to do | Start here | Finished when |
| --- | --- | --- | --- |
| N1 | Save one goal per marked paper, and show it beside the next one. Build on draft 437 | `original/last_comment.py` on that branch, `demo/bluebook/Teacher.jsx` | It works with Original off, and no other workspace can see it |
| N2 | Show the goal before the student starts | `demo/bluebook/Exam.jsx`, "Before you begin" | It appears only after results are released |
| N3 | Let the student tap a sentence after handing in, and the teacher answer | `original/routers/bluebook.py` | The sealed paper never changes, and skipping is always allowed |
| N4 | Let the teacher link a goal to a habit, and show "You asked for this change" | `demo/original/evidence.html` | Scores are identical with and without it |
| N5 | Test it: half a class sees the goal before the next paper, the other half before the one after | `docs/alpha/` | A reader who doesn't know the groups judges whether each goal was met |

### Prove it

| Job | What to do | Start here | Finished when |
| --- | --- | --- | --- |
| P1 | Collect student papers with permission, each confirmed as the student's own | `docs/alpha/consent_notice.md` | At least 30 papers from 5 students, the gate's minimum |
| P2 | Run the gate for real student writing | `validation/calibration_gate.py`, gate G9 | It gives a pass or a fail in strict mode |
| P3 | Check whether following advice makes a paper read as more different. The score is raised 15% when a paper moves against a student's past trend | `original/quantum/scoring.py`, "regressive" | We know how often this happens to honest papers |
| P4 | Publish the error rates, good or bad | `validation/band_rates.json` | A page gives rates with sample sizes and dates |

### Grow

| Job | What to do | Start here | Finished when |
| --- | --- | --- | --- |
| G1 | Check whether a whole class changed on one assignment. Built, switched off | `original/classmates.py` | Tested on student papers |
| G2 | Tell slow growth from a sudden jump. Built, switched off | `original/quantum/longitudinal.py` | Tested on student papers |
| G3 | Give each student a copy of their own writing and goals to keep | `demo/original/my-work.html` | A student can download it and a teacher can delete it |
| G4 | Ask twelve schools what they would pay for | The school tiers proposal | Signed letters or payments, not compliments |

## The order

| Stage | Jobs | Gate that opens the next stage |
| --- | --- | --- |
| 1. Open the door | D1 to D4, with B2 alongside | One teacher runs a whole class without our help |
| 2. Close the loop | N1 to N3, B1, B3. Begin P1 here | 2 of 3 teachers want to keep it, and it adds under a minute to each paper |
| 3. Prove it | P1 to P4, N4, N5 | Gate G9 passes on real student papers, and the error rates are published |
| 4. Grow | G1 to G4, then new ideas | A school pays and renews |

The gates for stages 2 and 4 are suggestions, not measured limits. If a gate is missed, fix or drop that part before starting the next stage. There are no dates: stage 1 depends on budget, email and legal pages.

## Room for ideas nobody has had yet

**Keep four simple records steady, and let every new idea be a small addition that reads them.** The four are the paper, the comment, the goal and the teacher's decision. A new idea should never need to change them.

A new idea gets built when all five answers are yes:

1. Does it help a teacher teach or a student write, on an ordinary day when nobody is in doubt?
2. Can it be explained in one sentence to a parent?
3. Does it work from the four records, without collecting anything new about students?
4. Can it start switched off and be removed without harm?
5. Do we know what result would make us stop?

Three first candidates, all guesses until a teacher asks for them:

- **Tomorrow's lesson.** "12 of 24 students are still working on evidence", so the teacher knows what to teach next.
- **A letter to myself.** In June, a student answers the paper they wrote in September, in class.
- **The family page.** One page for a parent meeting, showing what the student worked on in their own words.

## Working together

**Read in this order:** `AGENTS.md`, `docs/NORTH_STAR.md`, `docs/STATUS.md`, `docs/ARCHITECTURE.md`, then the job in this plan.

| Kind of work | Suggested tool or person | Hands over |
| --- | --- | --- |
| Screens and pictures | Claude Design or a designer | A picture at laptop and phone width, using the exact values |
| Code | Claude Code, Codex or an engineer | A tested draft pull request |
| Research | Perplexity or a researcher | A dated file in `docs/research/` with sources |
| Checking | A different tool from the one that built it | A list of faults, each with where it is |
| Decisions | Andrew | A yes or no written in the thread |

**Rules that never bend**

- One job, one branch, one pull request. Say in `docs/STATUS.md` which job you have taken.
- Show a picture with every change to a screen, and label made-up students as made up.
- Ask Andrew before merging anything that changes a score, what teachers see, or the live site.
- No typing is recorded, and student writing never leaves the deployment.
- No AI writes or corrects a student's work.
- Any new record about a student is added to the delete, export and backup steps in the same pull request.
- If a test fails, say so. A result that says "no" is worth keeping.

**Brief to paste into any AI tool**

```
You are working on Original, a writing tool for teachers.
Read AGENTS.md, docs/NORTH_STAR.md, docs/STATUS.md and
docs/plan/SHARED_PLAN.md. NORTH_STAR wins if they disagree.
Take job [CODE] only. Restate its "Finished when" first.
Follow docs/design/BRAND.md for anything a person sees.
Work on a new branch and open a draft pull request.
Do not merge, deploy, turn on a switch or change a score.
Finish with: what you changed, what you tested, what failed,
and a picture if a screen changed.
```

## Decisions for Andrew

- [ ] Is "Next time" the next thing to build? Suggested: yes, after the first teacher is invited.
- [ ] Does the sharper look of the 1 January prototype become the one look? Suggested: yes.
- [ ] Can the eight pictures without recorded rights be replaced? Suggested: yes, before any school sees the product.
- [ ] Will a trademark lawyer check the names Original and Collections? Suggested: yes, before spending on marketing.
- [ ] How young are the first students? The draft privacy page says 13 and over, and younger children bring extra legal duties.

## Sources

Every outside claim links to the page it came from, read on 1 January 2027. Facts about the product come from the code at commit `57bf3c4`, the open pull requests and the project's own notes. The Turnitin launch pages could not be opened, so its row relies on Turnitin's help pages.

## Technical notes for jobs N1 to N4

A suggested starting shape. Check it against the code before building.

- **One new table, `writing_goals`:** `id`, `tenant_id`, `student_id`, `source_submission_id`, `goal_text`, `set_by`, `set_at`, `habit_code` (empty unless the teacher links one), `answered_submission_id`, `quote_start`, `quote_end`, `teacher_answer` (`yes`, `partly`, `not_yet`, empty), `answered_at`.
- **Both backends:** SQLite (`original/store.py`) and Postgres (`original/postgres_repository.py`), with an Alembic migration applied before the code is deployed.
- **Offsets point into the sealed text.** They are stored beside it. Nothing writes to the sealed submission.
- **The student sees a goal only after** the source exam's `results_released_at`. During a locked session it is hidden unless the teacher allows it.
- **Erasure, export, backup:** add the table to `delete_student` in both backends, `docs/data_inventory.md`, the export and the off-box backup, in the same pull request.
- **Isolation tests:** another workspace, another student and a signed-out visitor each get nothing.
- **N4 is display only.** It reads `habit_code`. A test must show `deviation_score` and the action are identical with and without a goal. Wording is "You asked for this change", never "this explains it": a goal does not rule out borrowed text.
- **NORTH_STAR limits:** "My Voice" longitudinal graphics are deferred, so the year is a list of words, with no chart or score.
