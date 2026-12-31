# Accuracy check before merging

A change to how habits are counted is not merged if the results get worse
(Andrew, 2026-12-30). This folder is that check. It measures main and the
change on the same papers and fails when the change does worse.

```bash
python -m validation.merge_check.run                    # this checkout against origin/main
python -m validation.merge_check.run --essays FOLDER    # with the marked student essays too
```

It runs by itself on every pull request that touches `original/` or the pinned
packages (`.github/workflows/accuracy-check.yml`). The result is in the job's
summary: what got worse, the totals, and every place that changed.

## What it reads

| Papers | What is asked | On GitHub |
|---|---|---|
| Answer key: 15 made-up school papers, and citing papers marked blind | Which marked places are missed, and which are caught wrongly, for each habit | Yes |
| The same 12 unread papers under the standard counting (`v1`) | The same | Yes |
| 1,504 places in published and study writing that people judged right or wrong (at least 40 for each habit) | Are the right ones still marked and the wrong ones still not? | Yes |
| Whole-paper habits (word length, rhythm and so on) | Do papers still rank as an independent count ranks them? | Yes |
| 39 writers with three past papers each | How often is an own paper flagged, how often another writer's or an AI paper, and how well do the readings tell them apart? | Yes |
| 48 real student essays, grades 6 to 12, marked by hand | The same as the answer key | **No, only with `--essays`** |

The student essays are the closest thing here to what teachers will hand in.
Their text may be used for testing but must never be put in this public
repository, so whoever changes a counter runs the second command themselves and
puts the result in the pull request. The folder is `school-papers/study` in the
project's shared files.

## What counts as worse

The limits are at the top of `run.py`:

- more mistakes in all, in any group of papers (2 more are let through on the
  1,504 places and 5 on the student essays, whose marks are single opinions);
- 3 or more extra mistakes on one habit, however much the others gained;
- a whole-paper habit's agreement with the independent count falls by more
  than 0.03;
- the readings slip by more than 1 point in telling writers or AI papers
  apart, 2 points in own papers wrongly flagged, or 3 points in other writers'
  papers caught. A second set of limits, one slip below the 2026-12-30 results,
  stops small slips from adding up.

A paper the program stops on with an error counts as a mistake on that habit,
so a new crash shows up here too.

Main's own answer keys, papers and limits are always the ones used, so a pull
request cannot pass by editing them. Corrections to a key take effect once they
are on main.

## When it fails

Fix the change and push again. If it cannot be fixed, or the habit now means
something else on purpose, do not merge: show Andrew what got worse and ask.

## Tried on the last changes, 2026-12-30

| Change | Result |
|---|---|
| PR 429 (count the way students write) | Passes. Mistakes on the student essays 1,457 to 1,068 |
| PR 427 (seven counting slips) | Fails on one habit only, "signals an argument step": agreement 0.71 to 0.66. That change redefined the habit on purpose, which is a case to ask about |
| Two counters broken on purpose (see below) | Fails and names both. Softening words: 3 mistakes to 11. Average word length: agreement 1.00 to 0.51 |

The limits were chosen with the results for PRs 427 and 429 in view, so those
two rows show that the check is usable, not that it is independent proof. The
broken version dropped "might" from the softening words and added noise to
average word length.

## How far to trust it

- It shows that a change did no harm **on these papers**. All of them have been
  used for repairs, so it says nothing about how good the counting is on new
  writing. That needs papers nobody has read.
- Only the writers set aside for building are used. The locked writers of
  `validation/proxy_bands/` stay locked.
- Most writers are adults in a study or published authors, not students.
- The class reading, which looks at a whole class at once, is not part of this
  check. `tests/test_evidence_class_reading_holds.py` guards it.
- Main and the change are both measured with the pull request's packages, so a
  new version of a package is not compared with the old one. The pinned
  snapshots in `tests/config/` catch that.
