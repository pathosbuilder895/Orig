# Habit weights under the newer measurement (fs3)

2026-12-17. Study: `validation/habit_weights/` (README "fs3 study" and "fs3
results", `study_fs3.py`, `report_fs3.json`). Data:
`original/data/habit_reference_fs3_v1.json`, read by
`original/quantum/habit_weights.py`.

**None of this is student writing.** The writers are crowd-sourced modern
adults, published authors, public-domain preachers and synthetic seminary
writers, with Claude-written papers as the AI group.

## The question

`HABIT_WEIGHTS` lets the habits that tell writers apart count more, and the
habits on which one writer's own papers vary a lot count less. Until now it
only worked with the default measurement (v1). Under the newer measurement
(`FEATURE_SET=3`, the corrected text handling and reworked habit rules) it
switched itself off, because its numbers had been measured on v1 habits,
and several habits count differently under fs3.

So: measured on the same writers under fs3, do the weights still help?
And do they still help when long quotations are left out
(`QUOTE_STRIP_ENABLED`, the `+quote` measurements)?

## What was done

1. Every paper of the 66 writers in the v1 study was measured again under
   fs3, keeping a list of the habits each paper gave nothing to measure (a
   paper with no quotations has no quotation habit to measure; the stored
   value is a placeholder). Those placeholders are left out of the fit, as
   the score already leaves them out of a student's past papers.
2. The rules for judging the result were written in the README and
   committed before the first run.
3. Same test as the v1 study: writers split in two halves by a hash of
   their name; weights fitted on one half, tested on the other, then
   swapped. Each test writer had 3 past papers. Every paper was scored the
   way the product scores an fs3 paper today (unmeasured habits left out,
   sentence-length family counted once, action read against the fs3 cut
   points), once with the weights off and once on.

## What we found

Under fs3 the weights pass all three rules:

| | off | on |
|---|---|---|
| Telling a classmate-like other writer from the student (AUC) | 0.867 | 0.880 (gain +0.001 to +0.025) |
| Telling an AI paper from the student (AUC) | 0.941 | 0.953 (gain +0.005 to +0.019) |
| Honest papers at "have a conversation" or higher | 8.8% | 7.1% |
| Honest papers at "monitor" or higher | 79.1% | 73.6% |
| Other writers caught at "have a conversation" or higher | 59.4% | 57.3% |

(182 honest papers, 192 by other writers of the same source, 195 AI
papers. Ranges are 95% intervals from resampling writers.)

With quotations left out (`fs3+quote`), the fs3 weights pass the same
rules (0.860 to 0.874, gain +0.003 to +0.025). Weights fitted on the
quote-stripped measurements did no better (difference -0.003 to +0.001),
so one fs3 reference serves both.

## What changed in the product

`HABIT_WEIGHTS` now picks its reference by the measurement's feature set:
the v1 reference for `v1` and its variants, the new fs3 reference for
`fs3` and its variants (`+matter`, `+para`, `+quote`). Measurement
version 2 has no reference and the flag still does nothing there. The flag
stays `off` by default; with it off nothing changes.

## How much to trust it

* The gain is small and the same size as under v1. It is a steady
  improvement in ranking, not a new way of catching anything.
* At the fs3 cut points the weights lower flags on every kind of paper:
  fewer honest papers are flagged, and slightly fewer other writers are
  caught. The cut points were set without the weights.
* The theology writers alone (8 writers, 4 of them synthetic, 20 honest
  papers) are too few to read; their AUC moved from 0.907 to 0.900.
* `+matter` and `+para` were not tested: these texts have no title pages,
  page markers or Word pastes for those rules to act on. They use the fs3
  weights on the reasoning that they change which words are measured, not
  what a habit counts, which held for `+quote`. The same reasoning sends
  the v1 variants (`matter`, `para`, `quote`) to the v1 weights; those were
  not tested either.
* Some writers here are also among the writers the fs3 cut points were
  chosen on.
* The AI group is one generator (Claude).
* Not validated on student writing. Run `shadow` first.
