# Papers with an answer key

Short made-up school papers, a hand-made list of what each habit should catch
in them, and a runner that compares that list with what the program caught.

- **Garden papers** (this folder): one chatty, one formal, all 90 compared habits.
- **School papers** (`school/`): a grade 5 camping story (231 words) and a grade 10
  essay on later start times (349 words), the 36 habits that can be pointed to in
  the text. Moved here from PR 415.

```
.venv/bin/python -m validation.answer_key.run                  # results in the terminal
.venv/bin/python -m validation.answer_key.run --page out.html  # one page to read and click
```

| File | What it is |
|------|------------|
| `paper_a.txt`, `paper_b.txt` | The papers. A is chatty (279 words). B is formal and cites made-up sources (290 words). |
| `paper_a.lines`, `paper_b.lines` | The same papers, one sentence per line. The runner reads these. |
| `key.py` | The answer key. |
| `school/answer_key.json` | The key for the school papers. Written before the program ran, never edited. |
| `school/verdicts.json` | For each disagreement with the repaired counting: who was right and why. |
| `unread/` | Three sets of four papers, scored once before their details were opened. |
| `run.py`, `school/run.py`, `page.html` | The comparison and its page. |

## Results on papers the repairs were built on, 2026-12-23

Garden papers, 90 habits:

| | Right | Wrong | Set aside | Not judged | Places found | Missed | Wrongly caught |
|---|---|---|---|---|---|---|---|
| Today's counting (`v1`) | 40 | 40 | 0 | 10 | 182 | 32 | 23 |
| Repaired counting (`fs3`, off by default), before the repairs | 56 | 20 | 4 | 10 | 201 | 13 | 3 |
| Repaired counting now (rules version 5) | 76 | 0 | 4 | 10 | 214 | 0 | 0 |

School papers, 36 habits:

| | Right | Wrong | Not judged | Places found | Missed | Wrongly caught |
|---|---|---|---|---|---|---|
| Today's counting (`v1`) | 12 | 23 | 1 | 289 | 21 | 38 |
| Repaired counting, before the repairs | 26 | 10 | 0 | | | |
| Repaired counting now | 36 | 0 | 0 | 312 | 0 | 0 |

These papers are where the faults were found, so a clean result here is expected
and proves little. The next table is the fair one.

## Results on papers it had not seen

Three sets of four new made-up school papers (grades 4 to 12, 33 habits that can
be pointed to), each with a key written before the program ran. Each set was
scored once, the numbers were written down, and only then were the details opened
and the faults repaired. `unread/` holds the papers and keys;
`python -m validation.answer_key.unread.run --details` shows what is left.

First score, before anyone saw the details:

| Set | Counting | Places found | Missed | Wrongly caught | Habits with no mistake |
|---|---|---|---|---|---|
| 1 | today's (`v1`) | 424 | 135 | 104 | 4 of 33 |
| 1 | repaired (`fs3`) | 509 | 50 | 7 | 12 of 33 |
| 2 | today's (`v1`) | 411 | 136 | 109 | 5 of 33 |
| 2 | repaired (`fs3`) | 514 | 33 | 21 | 16 of 33 |
| 3 | today's (`v1`) | 340 | 74 | 102 | 6 of 33 |
| 3 | repaired (`fs3`) | 387 | 27 | 6 | 16 of 33 |

So on new writing expect the repaired counting to miss about 6 places in 100 and
to make a few wrong marks per paper set. "None wrong or missed" holds only on the
papers it was repaired on. After the repairs the sets read 13 / 15 / 8 missed and
1 / 11 / 3 wrong. `tests/test_answer_key.py` stops that from getting worse.

Limits: Claude wrote the papers and the keys, with this project's instructions
loaded, so the sets are not perfectly blind. Before set 3 was scored, its key was given seven
clarifications of the definitions, taken from what set 1 and 2 had argued about
(its `decisions.md`, last section). None of this is student writing.

Against the older hand-labelled places (1,529 in published and study writing), the
repairs lost one right place ("survive" as a Latin-based word, dropped on purpose), gained 14 passives and 2 confident
statements, and added one wrong source.

"Set aside" means the repaired counting found too little to measure. "Not
judged" means no fair answer exists, mostly because the two papers are too alike.

## How far to trust it

- This is a diagnostic, not a gate. These papers can show that a habit is broken.
  They cannot show that it works on student writing. The papers are invented.
- The kinds of check differ in strength. Marked places are strongest. "Which
  paper reads higher" is weak: a coin toss passes half. Where its direction comes
  from `validation/habit_accuracy/`, it tests agreement with that calculation.
- Do not tune a rule until these papers pass and call it fixed. Check it on
  papers the rule has not seen (`validation/habit_accuracy/`).

## What is still wrong or missed

Of the 51 places left in the three sets, about a dozen are faults:

- Lists without "and" or with several ("clutch, brake, neutral", "black and white
  and a little messy", "puzzles or food or spooky places"), the weakest habit
  (`polysyndeton_ratio`). The sentence reader misjudges how the words group.
- A pronoun whose earlier nouns are misjudged (`pronoun_ambiguity_rate`), 3 places.
- "Perhaps that is why ..." read as a linking phrase (`transition_density`).
- "She argues that ..." with no quotation or page after it (`source_integration_style`).

The rest are choices of definition, where the program follows its stated rule and
the key reads the word another way: "before" and "until" as linking words, "library"
as a Latin-based word, commas and brackets that belong to a citation or to a
source's own words, and hedges or commands inside someone else's speech.

Also known: "in a box, " repeated 1,600 times takes about 100 seconds under `fs3`
(it did before these repairs too). Fix it before `fs3` is switched on. The `fs3`
0 to 1 scales, cut points and habit reference were built on rules version 2 and
must be rebuilt first as well (`tests/test_reference_rules_match.py`).

## Changes to the garden key after the first run

The garden key was written before the counters ran. These were changed afterwards, so
the results are not fully blind:

- Made arguable (not scored): "I think", "seem", "nutrition", "quality",
  "community", and "can" in sentence 19 of paper B.
- Paraphrases credited to sources: a range of 1 to 3 instead of one number.
- Paper B's short forms ("et al.") are not judged.
- Adjectives and adverbs: direction taken from the separate calculation.
- Citation mix, citation position and strength of citing verbs: numbers or
  ranges instead of a direction.
- Three habits the repaired counting reports in another unit: order only.
- Commas: marked places instead of a number. A comma inside a number is not one.
- A difference under 5% between the papers is not judged.
- 2026-12-23, seven answers that were mistakes in the key: source loyalty (0.5),
  citation position (a range), paraphrase (words measured, 288), sentence-ending
  rhythm (paper B), sentence-opener variety (paper A), argument signals (paper B)
  and sudden shifts (none in either paper).

A second marker, a Claude given only the papers and the habit descriptions,
agreed on nearly every place before the key was changed.
