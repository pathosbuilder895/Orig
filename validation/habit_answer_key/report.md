# Answer-key check: does Original catch what a careful reader would?

Made-up papers were marked by hand, habit by habit, before Original was run on them.
Then Original marked the same papers. This page lists where the two agree and where
they don't.
Measurement setting: FEATURE_SET=3.
Only the habits Original can point to in the text are checked (36 of them); the
others are properties of the whole paper with no single place to mark.

## Held-out paper

`grade8_book_report` was written 2026-12-23, after the first round of fixes, by a separate writer who read the definitions and word lists but never ran Original or saw its results. On its first run it agreed on 32 of 36 habits; the rules were not changed for it before that run. Its differences then:

- passive_voice_ratio: "which felt rushed" counted (fixed: the helper must be a form of be or get)
- hedging_density: "Some readers might say" missed (fixed: the words it checks before "might" now stop at the end of the sentence before)
- comma_splice_rate: "The lantern flickers, she knows ..." missed (the parser reads "flickers" as a plural noun; left as is)
- polysyndeton_ratio: "hides ... and waits and listens" missed (the parser reads "waits" and "listens" as plural nouns; left as is)

## What the differences mean

- **grade5 narrative:** agrees on 36 of 36 habits as marked, 36 of 36 once the key's own mistakes and harmless counting differences are set aside.
- **grade10 argument:** agrees on 36 of 36 habits as marked, 36 of 36 once the key's own mistakes and harmless counting differences are set aside.
- **grade8 book report:** agrees on 34 of 36 habits as marked, 34 of 36 once the key's own mistakes and harmless counting differences are set aside.

### Original missed it (2)

- *grade8 book report, `comma_splice_rate`:* A real comma splice that Original misses: the grammar parser reads "The lantern flickers" as a noun phrase ("flickers" as a plural noun), so it sees no first clause. Left as is: guessing past the parser would mark places elsewhere that are not splices.
- *grade8 book report, `polysyndeton_ratio`:* A real and-chain that Original misses: the grammar parser reads "waits" and "listens" as plural nouns joined to "sacks", so it sees no chain of three verbs. Left as is, for the same reason as the comma splice above.

## Resolved (19 differences, 2026-12-23)

The first run (2026-12-22) found these differences. Each was fixed in Original or
was the hand key's own mistake, corrected and listed under `corrections` in
`answer_key.json`.

- *grade5 narrative, `passive_voice_ratio`, “was really excited”:* Fixed in Original: under FEATURE_SET=3 passives come from the sentence's grammar (a passive helper verb), not the was + -ed pattern.
- *grade5 narrative, `counter_argument_ratio`, “Dad read the directions, but he couldn't find the…”:* Description corrected to say what the rule counts; the key entry was corrected with it.
- *grade5 narrative, `first_person_ratio`, “we've”:* Fixed in Original: a pronoun with a verb joined to it (I'm, we've, let's) counts as that pronoun.
- *grade5 narrative, `pronoun_ambiguity_rate`, “it”:* Fixed in Original: everyday family and school words (mom, dad, grandpa, classmate, coach) are now person words, so "it" can no longer point back to Mom. Original was wrong, not borderline.
- *grade5 narrative, `comma_splice_rate`, “Ten minutes later the tent was up, it looked like…”:* Fixed in Original: a short time phrase may open the first clause ("Ten minutes later"), and a clause the parse calls dependent with nothing making it so counts as a main clause.
- *grade5 narrative, `polysyndeton_ratio`, “hot dogs, marshmallows, and bug spray”:* Key corrected: an ordinary "X, Y, and Z" list is neither kind.
- *grade10 argument, `mean_sentence_length`, “*”:* Partly fixed in Original: a number with an inner comma, point or colon (8:30, 20,000, 3.5) is now one word. Hyphenated words still count as two, and the key now uses that convention.
- *grade10 argument, `sentence_length_variance`, “*”:* Same as typical sentence length.
- *grade10 argument, `discourse_marker_density`, “so”:* Fixed in Original: "so" before a comparative (so fewer, so more) is a link, not a degree word.
- *grade10 argument, `causal_ratio`, “so”:* Same "so fewer" fix.
- *grade10 argument, `transition_density`, “so”:* Same "so fewer" fix.
- *grade10 argument, `counter_argument_ratio`, “Parents and coaches may complain at first, but th…”:* Description corrected; the key entry was corrected with it.
- *grade10 argument, `appeal_to_authority_density`, “explains”:* Fixed in Original. The cause was not the description between the name and the verb, as first written: it was "explains the problem simply: \"...\"". A reporting verb followed by a few words, a colon and a quotation now counts.
- *grade10 argument, `semicolon_colon_rate`, “:”:* Fixed in Original: a colon inside a number (8:30, 3:16) or a web address is not counted.
- *grade10 argument, `that_which_ratio`, “which”:* Description corrected; the key entry was corrected with it.
- *grade10 argument, `polysyndeton_ratio`, “attention and memory and mood”:* Fixed in Original: a floating "all" after the last item no longer breaks up the first item.
- *grade10 argument, `polysyndeton_ratio`, “better focus, better health, better grades”:* Key corrected: the habit marks only and-chains; a bare comma list is counted against them, not marked. It is counted (and was before).
- *grade10 argument, `polysyndeton_ratio`, “sports practices, bus routes, and after-school jo…”:* Key corrected: an ordinary "X, Y, and Z" list is neither kind.
- *grade10 argument, `nominalization_density`, “university”:* Fixed in Original: "university" joined the words that only look derived.

## grade5 narrative (231 words)

**Agrees on 36 of 36 habits.**

| Habit | Hand key | Original | Missed | Extra | Counted a trap |
|---|---:|---:|---:|---:|---:|
| ✓ Typical sentence length | 22 | 22 | 0 | 0 | 0 |
| ✓ Variation in sentence length | 22 | 22 | 0 | 0 | 0 |
| ✓ Use of passive voice | 0 | 0 | 0 | 0 | 0 |
| ✓ Modal verbs (can, may, might, must, should, would) | 2 | 2 | 0 | 0 | 0 |
| ✓ Linking words (therefore, also) | 8 | 8 | 0 | 0 | 0 |
| ✓ Add-on words (also, moreover) | 0 | 0 | 0 | 0 | 0 |
| ✓ Contrast words (but, however) | 1 | 1 | 0 | 0 | 0 |
| ✓ Cause-and-effect words (because, so) | 3 | 3 | 0 | 0 | 0 |
| ✓ Sequence words (first, then) | 4 | 4 | 0 | 0 | 0 |
| ✓ Paragraphs that open with their densest sentence | 0 | 0 | 0 | 0 | 0 |
| ✓ Transition phrases (for example, in fact) | 8 | 8 | 0 | 0 | 0 |
| ✓ Certainty versus hedging | 0 | 0 | 0 | 0 | 0 |
| ✓ Use of hedging words | 1 | 1 | 0 | 0 | 0 |
| ✓ Certainty words (clearly, obviously) | 0 | 0 | 0 | 0 | 0 |
| ✓ Quotes and cites sources | 0 | 0 | 0 | 0 | 0 |
| ✓ Sentences that concede or contrast | 0 | 0 | 0 | 0 | 0 |
| ✓ Claim words (therefore, this shows) | 0 | 0 | 0 | 0 | 0 |
| ✓ Use of questions | 1 | 1 | 0 | 0 | 0 |
| ✓ Direct commands (consider, note) | 0 | 0 | 0 | 0 | 0 |
| ✓ Share of I and we | 20 | 20 | 0 | 0 | 0 |
| ✓ Phrases that lean on a source | 0 | 0 | 0 | 0 | 0 |
| ✓ Comma usage | 10 | 10 | 0 | 0 | 0 |
| ✓ Semicolon and colon usage | 0 | 0 | 0 | 0 | 0 |
| ✓ Use of parentheses | 0 | 0 | 0 | 0 | 0 |
| ✓ Use of dashes | 0 | 0 | 0 | 0 | 0 |
| ✓ Use of quotation marks | 1 | 1 | 0 | 0 | 0 |
| ✓ Use of contractions (don't, it's) | 7 | 7 | 0 | 0 | 0 |
| ✓ Sentences opening with and/but | 0 | 0 | 0 | 0 | 0 |
| ✓ "That" or "which" to describe a noun | 0 | 0 | 0 | 0 | 0 |
| ✓ List style (numbers, bullets) | 0 | 0 | 0 | 0 | 0 |
| ✓ Abbreviation usage | 0 | 0 | 0 | 0 | 0 |
| ✓ Pronouns with more than one possible earlier noun | 2 | 2 | 0 | 0 | 0 |
| ✓ Comma splice frequency | 1 | 1 | 0 | 0 | 0 |
| ✓ And-chains vs. comma lists | 0 | 0 | 0 | 0 | 0 |
| ✓ Words with Latin endings (-ous, -ive) | 1 | 1 | 0 | 0 | 0 |
| ✓ Abstract nouns (-tion, -ness) | 1 | 1 | 0 | 0 | 0 |

## grade10 argument (350 words)

**Agrees on 36 of 36 habits.**

| Habit | Hand key | Original | Missed | Extra | Counted a trap |
|---|---:|---:|---:|---:|---:|
| ✓ Typical sentence length | 27 | 27 | 0 | 0 | 0 |
| ✓ Variation in sentence length | 27 | 27 | 0 | 0 | 0 |
| ✓ Use of passive voice | 4 | 4 | 0 | 0 | 0 |
| ✓ Modal verbs (can, may, might, must, should, would) | 14 | 14 | 0 | 0 | 0 |
| ✓ Linking words (therefore, also) | 13 | 13 | 0 | 0 | 0 |
| ✓ Add-on words (also, moreover) | 2 | 2 | 0 | 0 | 0 |
| ✓ Contrast words (but, however) | 5 | 5 | 0 | 0 | 0 |
| ✓ Cause-and-effect words (because, so) | 3 | 3 | 0 | 0 | 0 |
| ✓ Sequence words (first, then) | 3 | 3 | 0 | 0 | 0 |
| ✓ Paragraphs that open with their densest sentence | 3 | 3 | 0 | 0 | 0 |
| ✓ Transition phrases (for example, in fact) | 14 | 14 | 0 | 0 | 0 |
| ✓ Certainty versus hedging | 2 | 2 | 0 | 0 | 0 |
| ✓ Use of hedging words | 6 | 6 | 0 | 0 | 0 |
| ✓ Certainty words (clearly, obviously) | 2 | 2 | 0 | 0 | 0 |
| ✓ Quotes and cites sources | 2 | 2 | 0 | 0 | 0 |
| ✓ Sentences that concede or contrast | 4 | 4 | 0 | 0 | 0 |
| ✓ Claim words (therefore, this shows) | 2 | 2 | 0 | 0 | 0 |
| ✓ Use of questions | 0 | 0 | 0 | 0 | 0 |
| ✓ Direct commands (consider, note) | 1 | 1 | 0 | 0 | 0 |
| ✓ Share of I and we | 6 | 6 | 0 | 0 | 0 |
| ✓ Phrases that lean on a source | 2 | 2 | 0 | 0 | 0 |
| ✓ Comma usage | 27 | 27 | 0 | 0 | 0 |
| ✓ Semicolon and colon usage | 2 | 2 | 0 | 0 | 0 |
| ✓ Use of parentheses | 1 | 1 | 0 | 0 | 0 |
| ✓ Use of dashes | 1 | 1 | 0 | 0 | 0 |
| ✓ Use of quotation marks | 1 | 1 | 0 | 0 | 0 |
| ✓ Use of contractions (don't, it's) | 0 | 0 | 0 | 0 | 0 |
| ✓ Sentences opening with and/but | 1 | 1 | 0 | 0 | 0 |
| ✓ "That" or "which" to describe a noun | 2 | 2 | 0 | 0 | 0 |
| ✓ List style (numbers, bullets) | 3 | 3 | 0 | 0 | 0 |
| ✓ Abbreviation usage | 0 | 0 | 0 | 0 | 0 |
| ✓ Pronouns with more than one possible earlier noun | 1 | 1 | 0 | 0 | 0 |
| ✓ Comma splice frequency | 1 | 1 | 0 | 0 | 0 |
| ✓ And-chains vs. comma lists | 1 | 1 | 0 | 0 | 0 |
| ✓ Words with Latin endings (-ous, -ive) | 9 | 9 | 0 | 0 | 0 |
| ✓ Abstract nouns (-tion, -ness) | 6 | 6 | 0 | 0 | 0 |

## grade8 book report (377 words)

**Agrees on 34 of 36 habits.**

| Habit | Hand key | Original | Missed | Extra | Counted a trap |
|---|---:|---:|---:|---:|---:|
| ✓ Typical sentence length | 29 | 29 | 0 | 0 | 0 |
| ✓ Variation in sentence length | 29 | 29 | 0 | 0 | 0 |
| ✓ Use of passive voice | 1 | 1 | 0 | 0 | 0 |
| ✓ Modal verbs (can, may, might, must, should, would) | 4 | 4 | 0 | 0 | 0 |
| ✓ Linking words (therefore, also) | 10 | 10 | 0 | 0 | 0 |
| ✓ Add-on words (also, moreover) | 1 | 1 | 0 | 0 | 0 |
| ✓ Contrast words (but, however) | 5 | 5 | 0 | 0 | 0 |
| ✓ Cause-and-effect words (because, so) | 1 | 1 | 0 | 0 | 0 |
| ✓ Sequence words (first, then) | 3 | 3 | 0 | 0 | 0 |
| ✓ Paragraphs that open with their densest sentence | 2 | 2 | 0 | 0 | 0 |
| ✓ Transition phrases (for example, in fact) | 11 | 11 | 0 | 0 | 0 |
| ✓ Certainty versus hedging | 1 | 1 | 0 | 0 | 0 |
| ✓ Use of hedging words | 6 | 6 | 0 | 0 | 0 |
| ✓ Certainty words (clearly, obviously) | 1 | 1 | 0 | 0 | 0 |
| ✓ Quotes and cites sources | 1 | 1 | 0 | 0 | 0 |
| ✓ Sentences that concede or contrast | 3 | 3 | 0 | 0 | 0 |
| ✓ Claim words (therefore, this shows) | 1 | 1 | 0 | 0 | 0 |
| ✓ Use of questions | 1 | 1 | 0 | 0 | 0 |
| ✓ Direct commands (consider, note) | 1 | 1 | 0 | 0 | 0 |
| ✓ Share of I and we | 17 | 17 | 0 | 0 | 0 |
| ✓ Phrases that lean on a source | 1 | 1 | 0 | 0 | 0 |
| ✓ Comma usage | 19 | 19 | 0 | 0 | 0 |
| ✓ Semicolon and colon usage | 2 | 2 | 0 | 0 | 0 |
| ✓ Use of parentheses | 1 | 1 | 0 | 0 | 0 |
| ✓ Use of dashes | 1 | 1 | 0 | 0 | 0 |
| ✓ Use of quotation marks | 2 | 2 | 0 | 0 | 0 |
| ✓ Use of contractions (don't, it's) | 5 | 5 | 0 | 0 | 0 |
| ✓ Sentences opening with and/but | 1 | 1 | 0 | 0 | 0 |
| ✓ "That" or "which" to describe a noun | 3 | 3 | 0 | 0 | 0 |
| ✓ List style (numbers, bullets) | 2 | 2 | 0 | 0 | 0 |
| ✓ Abbreviation usage | 0 | 0 | 0 | 0 | 0 |
| ✓ Pronouns with more than one possible earlier noun | 1 | 1 | 0 | 0 | 0 |
| ✗ Comma splice frequency | 1 | 0 | 1 | 0 | 0 |
| ✗ And-chains vs. comma lists | 1 | 0 | 1 | 0 | 0 |
| ✓ Words with Latin endings (-ous, -ive) | 4 | 4 | 0 | 0 | 0 |
| ✓ Abstract nouns (-tion, -ness) | 4 | 4 | 0 | 0 | 0 |

### Comma splice frequency (`comma_splice_rate`)

Marks: likely comma splice.

- **Missed:** “The lantern flickers, she knows someone is coming.”. Key's reason: two full clauses joined by a bare comma before the pronoun subject 'she'
- **Verdict (Original missed it):** A real comma splice that Original misses: the grammar parser reads "The lantern flickers" as a noun phrase ("flickers" as a plural noun), so it sees no first clause. Left as is: guessing past the parser would mark places elsewhere that are not splices.
- Key's note: 1 of 29 sentences.

### And-chains vs. comma lists (`polysyndeton_ratio`)

Marks: list joined with repeated and/or/but, counted against bare comma lists.

- **Missed:** “hides behind some flour sacks and waits and listens”. Key's reason: and-chain: X and Y and Z
- **Verdict (Original missed it):** A real and-chain that Original misses: the grammar parser reads "waits" and "listens" as plural nouns joined to "sacks", so it sees no chain of three verbs. Left as is, for the same reason as the comma splice above.
- Key's note: 1 and-chain, 0 bare 'X, Y, Z' lists: 1.0.

