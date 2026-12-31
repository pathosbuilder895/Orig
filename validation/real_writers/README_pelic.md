# PELIC writing classes: rules fixed before any result

Written on 2026-12-26, before the first scored run. Nothing here was changed after
seeing a number.

**Data.** PELIC, the Pittsburgh English Language Institute Corpus (Juffs, Han and
Naismith, CC BY-NC-ND 4.0, github.com/ELI-Data-Mining-Group/PELIC-dataset).
University students learning English, intermediate to advanced, writing for real
classes. The files are kept outside the repository (`--pelic-dir`). Nothing in
the repository holds their text: only counts, rates and salted hashed ids.

**Texts.** Writing classes only (`class_id` w), first version of each answer,
300 words or more (whitespace words), one text per question per student (the
earliest). Each text is used whole up to its first 1,500 words. Near copies
(65% or more of the shorter text's three-word runs shared, the product's own
`original/near_copies.py`): within a student the later one is dropped; one shared
by two students is dropped from both. Candidate pairs come from three-word runs
found in at most 50 texts, then the full share is checked.

**Class.** One real class section (`course_id`). A student takes part when that
section holds 4 or more of their texts. Past papers: their first 3 by date. New
paper: their last by date. Ties by a salted hash of the answer id.

**Trials.** Own: the student's new paper against their 3 past papers. Other: one
classmate's text (classmate chosen by hash among the section's students with 2 or
more texts), against the same 3 past papers: their text on the same question as
the student's new paper when the chosen classmate has one (classmates with one are
preferred), else that classmate's last text. Each trial records which.

**Classmates for the class reading.** Every other student of the section with 2
or more texts, their first 5 by date, without the claimed student and the true
writer. No assignment is named, so the class reading never centres on an
assignment or holds a reading back.

**Split.** sha256("pelic-v1:" + section id) mod 2. Half 0 is open and scored.
Half 1 stays closed: counts only, no scoring. A student seen in half 0 is left out
of half 1.

**Settings.** The pilot path of `validation/real_writers/run.py` (`PILOT`: repaired
counting fs3, `NULL_MODEL` none, drift gate advisory, habit weights and pattern
distance in shadow), on the branch with main 54250482 (counting rules 11) merged
in. Nothing is tuned.

**Three readings, all from one scoring call per trial.**
1. Today's action. Flagged = schedule_conversation or escalate.
2. `CLASS_READING_ACTION=on` with the coded `verdict` rule: the product's
   `action_rule` and `move_action` applied to today's action when the class
   reading is ready (8 or more classmates and its other floors); otherwise
   today's action stands.
3. The class reading alone: reads like, can't tell, reads less like.

**Reported for each:** own papers not flagged, other writers' papers flagged, 95%
interval resampling students (2,000 resamples), trials, refusals, how many
trials had 8 or more classmates. Split by: same question or not, 8 or more
classmates or fewer, new paper under 500 words or longer, course level.

**Pass for the switch:** both rates 90% or more.

## Added after the first run (2026-12-26): the teacher's near-copy answer

The first run (`results/pelic_half0_2026-12-26.json`) had 82 of 186 trials
refused with 409: adding a past paper that shares 30% to 65% of another past
paper's three-word runs makes the product ask the teacher (`near_copy_gate`),
and the scorer gave no answer. PELIC students often reuse their own sentences
from one answer to the next. A second run, `--teacher-adds`
(`results/pelic_half0_teacher_adds_2026-12-26.json`), answers that question with
"add", as a teacher keeping both papers would. Every other rule above is
unchanged, and the first run stays the headline for "as the pilot is today".

## The rule chosen on the open half, and the closed half's single run

Written on 2026-12-26 before the closed half was opened.

**Rule chosen** (open half only, one section left out at a time, results in
`results/pelic_half0_rules_2026-12-26.json`): the class reading decides alone,
with no fitted number. With a ready reading (8 or more classmates and the other
floors), "reads less like" raises `no_action`/`monitor` to
`schedule_conversation`; "reads like" and "can't tell" lower
`schedule_conversation` to `monitor`. `escalate` and catastrophic drift never
move; below the floors nothing changes. This is `CLASS_READING_ACTION=on` as
coded (`original/class_reading.py`, `action_rule` with `ACTION_RULE="verdict"`).
On the open half, scored as implemented
(`results/pelic_half0_rule_a_2026-12-26.json`): own papers left alone 83.9% vs
81.7% today, other writers caught 76.3% vs 26.9% (all trials); 85.4% and 86.3%
with 8 or more classmates. No own paper was at `escalate`.

**Closed half, run once.** Half 1 sections, students seen in half 0 left out
entirely, 3 past papers, the rule as implemented, the same pilot settings, the
near-copy question answered "add" (`--teacher-adds --half 1`). Nothing is changed
after it runs, whatever comes out. Read with `pelic_compare.py`, on all trials
and on trials with 8 or more classmates:

- **Better than today** when other writers' papers caught rises with the 95%
  interval of the gain (paired, resampling students, 2,000 resamples) above 0,
  and own papers left alone falls by no more than 5 points.
- **The 90/90 goal** (both rates 90% or more under the switch) is reported
  separately, pass or fail.
- Also reported: today's flag and the switch with intervals, AUC of the class
  total and of today's deviation score, refusals, and the same split tables.
