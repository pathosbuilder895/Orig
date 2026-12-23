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
- Decisions of 2026-12-08 (Andrew accepted the recommended answers to the seven label
  questions; research basis in brackets):
  1. A rough-number word that loosens a quantity ("about fifty years", "almost all",
     "nearly a third") IS a softening word [Hyland 2005 lists approximators as hedges].
     "almost" before a verb of a reported event ("I almost agreed") is not.
  2. "generally", "often", "usually", "sometimes" soften only when they limit a general
     claim ("Protestants have generally maintained..."). Reporting how often something
     happened, in a question or an instruction, they are not softening words.
  3. "must" stating a requirement or precondition ("Thy grace must be there", "in order to
     die you must first have lived") is NOT a confidence word, like "must" of duty.
     "must" of logical conclusion ("this must be the highest good") still is [Coates 1983].
  4. A paragraph opening with a rhetorical question, an exclamation, an apostrophe or a
     prayer ("O memorable time!", "Who can recount...?") does NOT open with its topic
     sentence [Braddock 1974].
  5. Source integration keeps its strict meaning: a place counts only where the writer
     brings a source in AND then comments on it in their own words (explains, applies,
     agrees or disagrees). Reporting more of what the source says is not a comment. A
     sentence with no named or quoted source is not a place.
     Superseded by the decision of 2026-12-10 (below).
  6. A degree or manner adverb ("judge clearly", "shall be certainly known", "evidently
     preparing", "inevitably settle") is NOT a confidence word; it says how something is
     done, not how sure the writer is.
  7. Concessive "may" ("Though they may obstruct us...", "may be hard in many respects,
     but...") and wishing "may" ("may it never fail") are NOT softening words.

## Decision of 2026-12-10

Source integration (`source_integration_style`) is renamed "quotes and cites sources"
under FEATURE_SET=3 (Andrew, 2026-12-10). A place is one sentence. It is right ("yes")
when that sentence brings in a source by quoting it or naming it: a named person, work
or body whose words or views are given ("Aristotle observes", "according to Dr.
Pickering", a quotation with its speaker named, a scripture reference with the words
quoted or in parentheses, "cf." pointing to another author's work). It is "no" when
nothing outside the writer is brought in: the writer's own earlier chapter, unnamed or
imagined speakers ("some say", "the Englishman now says"), characters talking in a
story, or a name used only as the subject of the writer's own claim ("Napoleon lost the
war") with no words or views of theirs given. What the writer does with the source
afterwards does not matter.


## Decisions of 2026-12-23
- Words inside a quotation from a source, or in a character's speech, are not the student's habits for: hedges, commands, claim words. (Punctuation there still counts.) Mark such words "arguable" for other habits.
- "was born" is not a passive. "were gone" is not a passive.
- "am sure", "I am certain" are confident-statement words. "Clearly" opening a sentence is a confident-statement word, not a transition.
- "too" at the end of a clause (They came too.) is an add-on linking word.
- The writer's own paper ("this essay argues") is a claim, not a source.
- "for example", "for instance", "in fact" are transition phrases, not one of the four families of linking words. Leave them out of the linking-word habits.
- "before", "after", "until", "when", "while", "if" opening a clause are "arguable" for the linking-word and transition habits, never "expected".
- A Latin-looking ending counts whatever the word's history ("library", "ordinary" end in -ary; "silence" in -ence), except short everyday words and verbs like arrive, survive, give. Endings not on the list (-ion after another letter, -al, -ic, -ant, -ent) are "arguable".
- "In conclusion" is "arguable" for sequence words and "expected" for transition phrases and claim words.
- "told me that" with quoted words from a named real-life person is a source.
- A comma or bracket inside a citation such as (Smith, 2020) is "arguable".
