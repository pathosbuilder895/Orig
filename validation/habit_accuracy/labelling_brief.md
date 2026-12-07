# Labelling brief: does each marked place really show the habit?

A writing-consistency tool shows teachers "habits" in a student's writing and quotes
places in the paper as examples. We need an answer key: for each quoted place, is the
marked text a real example of the habit as a teacher would understand it?

Your chunk file is JSON Lines. A line with "meaning" introduces a habit:
- "meaning": what the habit means to a teacher.
- "one_place_should_be": what one marked place is supposed to be.
The lines after it are items for that habit: "id", "marked" (the marked words), and
"passage" (the sentence, with the marked words in [[double brackets]]).

For every item decide:
- "yes": the marked words are a genuine example of the habit (e.g. for hedging, "perhaps"
  used to soften a claim; for passive voice, a real passive construction; for a sentence
  habit, the marked text is one whole, correctly split sentence).
- "no": it is not (wrong word sense, wrong part of speech, a name, a number, a heading,
  a split in the wrong place, a piece of a word, the habit is elsewhere in the passage but
  not in the marked words, etc.).
- "unsure": only if you genuinely cannot tell from the passage.

Judge by the habit's meaning, using ordinary grammar and usage, not by guessing how a
program might count it. Be strict and consistent: a teacher would be misled by a "no".
Old spelling and 18th-19th century style are fine; judge the construction.

Write one JSON line per item to your output file, in this exact form:
{"id": "<id>", "label": "yes"|"no"|"unsure", "by": "<your labeller name>", "why": "<under 15 words>"}
Every item in the chunk must get exactly one line. Use Python to write the file
(read the chunk, then write your labels), but make every judgement yourself by reading
each passage; do not label with a keyword rule or script logic.
Finish by reporting: items labelled, count of yes/no/unsure per habit, and the 3 most
common reasons for "no" per habit. Do not edit any file other than your output file.

## Decisions already made (apply them)
- "must" of duty or instruction ("we must pray") is NOT a confidence word; epistemic "must"
  ("must have been", "there must be sin somewhere") is.
- "absolutely" as a degree word ("absolutely false") is not a confidence word.
- An inflected Latinate word ("related", "codified") counts as Latinate vocabulary.
- Punctuation inside a quotation in the paper still counts as punctuation in the paper.
- Linking words count only where they link clauses or sentences, not inside a phrase
  ("not X but Y" inside a noun phrase is not a link).
