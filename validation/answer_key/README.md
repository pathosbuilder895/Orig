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
| `run.py`, `school/run.py`, `page.html` | The comparison and its page. |

## Results, 2026-12-22 (main at f6c885b2)

| | Right | Wrong | Set aside | Not judged |
|---|---|---|---|---|
| Today's counting (`v1`) | 39 | 41 | 0 | 10 |
| Repaired counting (`fs3`, off by default) | 56 | 20 | 4 | 10 |

In the 29 habits with marked places: today's counting found 182, missed 32 and
wrongly caught 23. Repaired found 201, missed 13 and wrongly caught 3.

School papers, 36 habits, counting a habit wrong only when the program is at fault:

| | Right | Wrong | Not judged |
|---|---|---|---|
| Today's counting (`v1`) | 12 | 23 | 1 |
| Repaired counting (`fs3`) | 26 | 10 | 0 |

As marked, before review, the repaired counting agrees on 30 of 36 habits in the
story and 25 of 36 in the essay. The 19 disagreements: 8 missed, 3 counted too
much, 3 where the rule is fine but the teacher-facing description is out of date,
2 mistakes in the key, 2 harmless word-count differences, 1 arguable. That key
was written from the repaired definitions, and only the repaired counting's
disagreements were reviewed, so read the `v1` row as rough.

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

## Faults still in the repaired counting

For whoever repairs the counters. Nothing here is fixed yet.

| Fault | Example | Habit code |
|---|---|---|
| Contractions of I and we are not first-person words | "the best trip we've ever taken" | `first_person_ratio` |
| An expert is missed when a description follows the name | "Dr. Lena Ortiz, a sleep researcher at a state university, explains" (caught without the description) | `appeal_to_authority_density` |
| Past-tense citing verb missed | "Chen argued" | `appeal_to_authority_density` |
| A feeling is counted as passive | "was really excited" | `passive_voice_ratio` |
| Real passives missed | "were found", "was not measured" | `passive_voice_ratio` |
| Comma splices missed | "the tent was up, it looked like a big green bubble"; "Some people say the garden costs too much, they want more parking" | `comma_splice_rate` |
| "so fewer" read like "so few" | ", so fewer early drivers would mean fewer crashes" | `causal_ratio`, `discourse_marker_density`, `transition_density` |
| Lists missed | "attention and memory and mood"; "better focus, better health, better grades" | `polysyndeton_ratio` |
| The colon in a time is counted | "8:30" | `semicolon_colon_rate` |
| The comma in a number is counted | "1,200" | `comma_rate` |
| "university" counted as an abstract noun | | `nominalization_density` |

Descriptions teachers see that no longer match the rule: `counter_argument_ratio`
("first six words"), and `that_which_ratio` ("which" after a comma is not counted).
Run the checker for the full list.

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

A second marker, a Claude given only the papers and the habit descriptions,
agreed on nearly every place before the key was changed.
