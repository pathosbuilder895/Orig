# How a paper was made: real-writing check (2026-12-19)

`python -m validation.composition_modes.run` writes `report_2026-12-19.json`.

**Data.** The Riddell-Juola corpus (`validation/adversarial/corpus/riddell_juola/`, CC0): adult crowd workers, not students. Each writer has earlier writing; 4 pieces (first 4 by name) are their past papers. New pieces: `control` (no instruction, 21), `obfuscation` (told to hide their own style, 27), `imitation` (told to write like Cormac McCarthy, 17). Obfuscation and imitation stand in for "the same writer, but the paper was made differently on purpose". Other-writer trials: every control piece against every other writer's past papers (1,344). v1 measurement, no flags. Rules were fixed before the first run and nothing was tuned on the result.

**Result.**

| New piece | Median distance | AUC own vs other writer (95% interval) |
|---|---|---|
| Their own, plain (control) | 0.555 | 0.601 (0.473 to 0.725) |
| Their own, style hidden | 0.619 | 0.448 (0.325 to 0.586) |
| Their own, imitating another author | 0.602 | 0.406 (0.262 to 0.561) |
| Another writer's plain piece | 0.590 | |

- Even plain own pieces separate only weakly from other writers here (about 500-word new pieces against about 1,000-word past papers on other topics; the length gap is a known cause, see `LENGTH_MATCHED_BASELINE`).
- When the writer hid their style or imitated someone, their own piece read *further* from them than other writers' pieces did (AUC below 0.5). Original cannot tell these apart; a large distance on such a paper says nothing about who wrote it.
- No habit family stayed clearly closer to the writer than other writers did under hiding or imitation (share of habits outside the past range, per family, in the report). Sentence length moved most (0.54 plain, 0.61 hidden, 0.65 imitation, 0.51 other writers).

**Translation was not run**: no offline translation model could be downloaded in the build environment. The literature result stands in for it (`docs/research/2026-12-19-composition-modes.md`).

These results support the "Can't tell" reading for papers whose style was changed by how they were made, and add no score or threshold.
