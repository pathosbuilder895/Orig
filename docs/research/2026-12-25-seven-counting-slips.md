# Seven counting slips, fixed (2026-12-25)

Marking the exact words each habit counted (PR 426) made seven slips visible. All are in the
repaired counting (`FEATURE_SET=3`), now counting rules 10. The standard counts (`v1`, `fs2`)
do not change. Each fix was judged on papers it was not written for, by one reader (an AI
helper), so read the rates as a careful single opinion.

| Slip | What it does now | On unseen papers |
|---|---|---|
| Adverbs: "as well as", "even though", "left alone" counted | Fixed joining phrases and words of another class are not adverbs | Words counted that are right: 87.6% before, 99.2% after; a second new sample 92.1% to 96.3% |
| Adjectives: names and nouns counted ("bunkmate", "ritual") | Checked against the word lists inside the language model | 95.0% to 96.1%; second sample 97.4% to 98.3% |
| Nouns and verbs swapped ("This results in", "notebook") | The words around it decide, then the word lists | Nouns 97.7% to 98.4%, verbs 96.1% to 99.3%; second sample 93.7% to 97.5% and 96.1% to 98.8% |
| Sources: "The chorus states that", "as she mentions" missed | A part of the text, or "he" or "she" for a person already named as a source, counts when it says something | 11 new sentences in 399 papers, 10 right |
| Argument steps: "but" inside a quotation counted | Quoted words never signal the writer's own step | 49 sentences changed, about 43 right and 5 wrong; 3 wrong after a last narrowing |
| Paragraphs: habits split one paper differently | One paragraph finder (`text_rules.paragraph_spans`) for every habit | 44 papers read, no wrong split found |
| Uncommon words: "speaks", "woke", "forgotten" counted | Plain forms of common words are common (`word_forms.py`) | 626 words changed in 44 papers, about 5 doubtful |

The share of right words missed did not get worse (recall within 1 point everywhere).

## Still wrong

- "Ifemelu moves to America", "My bunkmate snored": the verb is read as a noun. So is
  "flickers" in "The lantern flickers, she knows". The grammar model misreads the sentence.
- "He argues that ..." is not a source when the paper never says who he is or cites him first.
  In about 110 such sentences roughly 30 should count. It is strict so that a character in a
  story is never read as a source.
- "argues", "strangers", "cousins" and British spellings ("colours") are still uncommon words:
  their plain form is not on the 3,000-word list.
- "sings as well as he does" loses its "well".
- Numbered prose paragraphs ("3. Jesus Christ was ...") are still left out of paragraph length.
  A paper made only of them, or with one paragraph, is marked as not measured on that habit.

## What an independent review found

A second reader went through the change before it was offered for merging. The standard counts
were identical on 21 papers and all 2,716 quoted places it checked were exact. It found three
faults in the new code, all repaired (`tests/test_fs3_rules10_review.py`):

- A numbered heading typed right above its paragraph ("1. Section title") took the paragraph out
  of the paragraph length, and the habit then read the whole paper's sentence count.
- Measuring a paper took about 35% longer, because long word lists were searched one by one.
- After a failed start of the language model, common words could stay miscounted until a restart.

Tests: `tests/test_word_class_v3.py`, `test_carried_sources_fs3.py`,
`test_steps_in_quotations_fs3.py`, `test_habit_rules_fs3_one_paragraph_finder.py`.

The scales, cut points and habit reference were rebuilt on rules 10. Papers measured on rules 9
read as stale, and scores fall back to the standard counts for those students, until
`scripts/backfill_measurements.py --measurement fs3` runs.
