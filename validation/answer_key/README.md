# Two papers with an answer key

Two short school papers, a hand-made list of what each of the 90 compared
habits should catch in them, and a runner that compares the two.

```
.venv/bin/python -m validation.answer_key.run                  # results in the terminal
.venv/bin/python -m validation.answer_key.run --page out.html  # one page to read and click
```

| File | What it is |
|------|------------|
| `paper_a.txt`, `paper_b.txt` | The papers. A is chatty (279 words). B is formal and cites made-up sources (290 words). |
| `paper_a.lines`, `paper_b.lines` | The same papers, one sentence per line. The runner reads these. |
| `key.py` | The answer key. |
| `run.py`, `page.html` | The comparison and its page. |

## Results, 2026-12-22 (main at f6c885b2)

| | Right | Wrong | Set aside | Not judged |
|---|---|---|---|---|
| Today's counting (`v1`) | 39 | 41 | 0 | 10 |
| Repaired counting (`fs3`, off by default) | 56 | 20 | 4 | 10 |

In the 29 habits with marked places: today's counting found 182, missed 32 and
wrongly caught 23. Repaired found 201, missed 13 and wrongly caught 3.

"Set aside" means the repaired counting found too little to measure. "Not
judged" means no fair answer exists, mostly because the two papers are too alike.

## How far to trust it

- This is a diagnostic, not a gate. Two papers can show that a habit is broken.
  They cannot show that it works on student writing. The papers are invented.
- The kinds of check differ in strength. Marked places are strongest. "Which
  paper reads higher" is weak: a coin toss passes half. Where its direction comes
  from `validation/habit_accuracy/`, it tests agreement with that calculation.
- Do not tune a rule until these two papers pass and call it fixed. Check it on
  papers the rule has not seen (`validation/habit_accuracy/`).

## Changes to the key after the first run

The key was written before the counters ran. These were changed afterwards, so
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

A second marker, a Claude given only the papers and the habit descriptions,
agreed on nearly every place before the key was changed.
