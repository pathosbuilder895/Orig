# Every habit checked, and what each one can be trusted for (2026-12-24)

This covers the repaired counting (`FEATURE_SET=3`, "fs3", counting rules 8). It
is **off by default**. Today's live counting (v1) and its scores do not change.

## The short answer

Original compares 90 habits. Under the repaired counting:

| | Habits |
|---|---|
| Match a hand-marked key, place by place | 32 |
| Match a second count written separately, without seeing ours | 32 |
| Close, but short of that bar, or read zero on many papers because they truly have none | 5 |
| Citing habits: right on most marked papers, still miss some citations | 8 |
| Count what their name says, but no agreed right answer exists to check | 2 |
| Cannot be made reliable, so no longer compared | 11 |

**None of this shows that Original tells writers apart better.** On the
calibration writers the measure of that (AUC) went from 0.830 to 0.828. What the
repairs buy is that the reasons a teacher reads are true. Everything here was
tested on published writing, adult essays and made-up student papers, not on real
student work.

## Habits checked place by place (32)

People marked every place in short papers before Original was run. On the two
garden papers and the three student-style papers the repaired counting finds every
marked place but two (a grammar parser misreads "flickers" and "waits" as nouns).
On twelve more papers marked the same way it now finds 1,487 places, with 29 missed and
15 wrong; those papers have been used for repairs, so that is not a fresh score.
Before any repair on them it missed 106 and got 34 wrong, against 341 and 315 for
today's counting.

use of passive voice, modal verbs (can, may, might, must, should, would), linking words (therefore, also), add-on words (also, moreover), contrast words (but, however), cause-and-effect words (because, so), sequence words (first, then), transition phrases (for example, in fact), certainty versus hedging, use of hedging words, certainty words (clearly, obviously), quotes and cites sources, sentences that concede or contrast, claim words (therefore, this shows), use of questions, direct commands (consider, note), share of I and we, phrases that lean on a source, semicolon and colon usage, use of parentheses, use of dashes, use of quotation marks, use of contractions (don't, it's), sentences opening with and/but, comma splice frequency, and-chains vs. comma lists, words with Latin endings (-ous, -ive), abstract nouns (-tion, -ness), typical sentence length, comma usage, "that" or "which" to describe a noun, abbreviation usage.

**Correction (later on 2026-12-24): three of these 32 count too little.** The papers
above are short and simple, and hid it.

- **Certainty words** and **certainty versus hedging** skip about 4 in 10 of the
  certainty words marked by hand in an older, larger set of papers, mostly "must"
  and "certainly". That is on purpose: the rules were cut back to unmistakable wording,
  and what they mark is right 99% of the time.
- **Quotes and cites sources** misses most citing sentences. In 46 school-style
  papers marked sentence by sentence it found 150 of 370. It read only
  some citation formats, although the citing habits below already find the rest.
  The repair is kept apart from this change.

## Habits of the whole paper that agree with a separate count (32)

There is no place to mark for these. A second person was given only the
definition and wrote their own count. The two are compared over 104 papers: the
number is rank agreement (1 is perfect; the bar is 0.90, with no more than 1 in 10
papers stuck on one value). 20 habits met the bar before this round.

| Habit | Code | Agreement |
|---|---|---|
| vocabulary range | `type_token_ratio` | 0.99 |
| words used only once | `hapax_legomena_rate` | 0.99 |
| small everyday words (the, of) | `function_word_ratio` | 0.98 |
| very common words (a, is, at) | `stop_word_ratio` | 0.91 |
| average word length | `avg_word_length` | 0.99 |
| pronouns like it and this | `pronoun_reference_density` | 0.99 |
| word overlap between neighbouring sentences | `lexical_chain_density` | 0.95 |
| average paragraph length | `avg_paragraph_length` | 0.98 |
| variety in sentence starters | `sentence_opener_variety` | 0.97 |
| words tying the text together | `cohesion_device_ratio` | 0.94 |
| variety of letter combinations | `char_trigram_entropy` | 0.95 |
| punctuation variety | `punctuation_diversity` | 0.98 |
| variety of grammar patterns | `pos_bigram_entropy` | 0.95 |
| variety of longer grammar patterns | `pos_trigram_entropy` | 0.95 |
| noun-to-verb balance | `noun_verb_ratio` | 0.99 |
| adjective frequency | `adjective_rate` | 0.96 |
| adverb frequency | `adverb_rate` | 0.95 |
| subordinate clauses per 100 words | `subordination_ratio` | 0.95 |
| depth of sentence structure | `clause_depth_mean` | 0.96 |
| mix of short and long sentences | `burstiness` | 0.94 |
| words outside the 3,000 most common | `perplexity_proxy` | 1.00 |
| how bunched-up repeated words are | `repetition_gap_entropy` | 0.91 |
| word overlap between neighbouring paragraphs | `transition_predictability` | 0.96 |
| how early new words appear | `vocabulary_introduction_rate` | 0.99 |
| balance of stressed syllables | `stress_entropy_unigram` | 0.95 |
| variety in syllable rhythm | `stress_entropy_bigram` | 0.92 |
| sentences ending on a beat | `clausulae_consistency` | 0.96 |
| same kind of word at sentence ends | `clausula_type_consistency` | 0.94 |
| even spacing between pauses | `breath_group_regularity` | 0.95 |
| share of long vowel sounds | `vowel_sonority_ratio` | 0.99 |
| shorter sentences toward the end | `arc_resolution_score` | 0.94 |
| how often the same main nouns come back | `semantic_field_concentration` | 0.99 |

Two of these are counted correctly but say little about who wrote a paper: **how
early new words appear**, and **same kind of word at sentence ends** (a paper's two
halves agree only 0.23). Whether to keep the second is an open question for the owner.

## Close (5)

| Habit | Where it stands |
|---|---|
| paragraphs that end open (`catastrophe_index`) | Agreement 0.96. Misses the bar only because 64% of papers truly have none. |
| theology words per 100 words (`theological_register_score`) | Agreement 0.98. 20% of papers truly have none. It follows the assignment's topic. |
| light or heavy sentence endings (`clausula_shape_preference`) | Agreement 0.89, just short. The two counts differ on which longer small words carry a beat. |
| share of sentences that signal an argument step (`structural_centrist_penalty`) | Agreement 0.77 with the separate count, but judged by two blind readers: right on 96 of 110 unseen sentences (87%). |
| building on the previous sentence (`thematic_progression_score`) | Agreement 0.76 with the separate count, but judged by two blind readers: right on 109 of 115 unseen sentence pairs (95%). |

## Citing habits (8)

Share of citations in one format, variety of citing verbs, strength of citing verbs,
returning to the same authors, use of block quotes, use of ibid. and op. cit.,
naming sources in the sentence, credited ideas not in quotation marks.

They all rest on finding the citations. The first look at each set of papers,
before any repair on it:

| Papers | Citations marked | Found | Missed | Wrongly added |
|---|---|---|---|---|
| Set 1 (10 papers, chosen to be hard) | 89 | 66 | 23 | 14 |
| Set 2 (10 papers, chosen to be hard) | 104 | 67 | 37 | 10 |
| Set 3 (12 ordinary papers) | 78 | 69 | 9 | 7 |

So on ordinary papers expect about 9 in 10 found. After repair the third set is 75
of 78 with 2 added, which is not a fresh score. On 65 modern essay writers about 1
in 10 of the citations it found was not one. Interviews, "Smith also said" and
scripture beside a second scripture are still missed at times. The citing-verb
habits need five such verbs, so most school papers are not measured on them.

## No agreed right answer (2)

- pronouns with more than one possible earlier noun (`pronoun_ambiguity_rate`)
- paragraphs that open with their densest sentence (`paragraph_topic_position`)

Both count what their name says. Neither shows an unclear pronoun or a weak topic
sentence: careful readers do not agree on those.

## Cannot be made reliable: no longer compared (11)

The last column is what a teacher reads. The first seven were set aside earlier or
on 2026-12-23. **Four are new**: how the conclusion is built, softening words piled
together, where comma splices fall, and likely missing a, an, the.

| Habit | Code | Why |
|---|---|---|
| variation in sentence length | `sentence_length_variance` | the spread of sentence length mostly grows with how long the sentences are, and the rest of it is already measured by “Mix of short and long sentences”, so comparing both would count one habit twice. |
| how the conclusion is built | `conclusion_strategy_score` | a paper has only one ending, which is too little to show a habit. |
| list style (numbers, bullets) | `list_marker_preference` | the assignment decides whether a paper has a list, so most papers have too few to show a habit. |
| softening words piled together | `filler_hedge_cluster_rate` | most papers have too few softening words to show whether the writer piles them together. |
| variation in syllables per sentence | `breath_group_variance` | how much the syllables per sentence vary is nearly the same thing as “Mix of short and long sentences”, so comparing both would count one habit twice. |
| spread of words across sentences | `semantic_field_dispersion` | it is meant to show how far sentences spread over different words, but it did not agree well enough with a separate count of that. |
| rhythm evenness across paragraphs | `metric_flatness_score` | how much the rhythm changes from one paragraph to the next is mostly chance in a paper of ordinary length, so it says little about the writer. |
| where comma splices fall | `error_topology_consistency` | almost no paper has enough comma splices to show where in a paragraph they fall. |
| likely missing a, an, the | `article_omission_rate` | missing a, an or the cannot be counted reliably, and it mostly shows who is still learning English, not who wrote the paper. |
| mirrored sentence patterns (A-B-B-A) | `chiasmus_rate` | turning two words around, as in “eat to live, not live to eat”, is so rare that almost every paper has none. |
| bunching of citations | `citation_density_cv` | most papers have so few citations that whether they come in bunches is mostly chance. |

The research behind these, in short:

- **Missing a, an, the**: the best published tools are right 94% of the time but find
  only 42% of the missing words, and what they find mostly marks English learners.
- **Rhythm between paragraphs, bunching of rare things, mirrored sentences, spread of
  ideas**: no published measure is steady at 300 to 1,000 words.
- **How the conclusion is built**: one paper has one ending. An untested idea for
  later: how many of the opening's key words come back at the end.

## Choices made along the way

- "Sentences ending on a beat" is now the plain share of sentences that do.
- "Naming sources in the sentence" now reads higher when sources are named more.
- "The last quarter" of a paper is the nearest true quarter of its sentences.
- "Variety of citing verbs" is how many different verbs turn up in five drawn at random.
- "She argues" counts as a citing verb once the source is known.
- "(p. 63)" in a paper that uses author and year counts with that style.
- Three habits no longer count as an "AI signal" in the plain-English report.
- Beats and vowel sounds come from the CMU Pronouncing Dictionary. Uncommon words are
  those outside a fixed list of about 3,000 (wordfreq, licence CC BY-SA 4.0).

## A fault on the teacher's page, found and fixed

When a past paper had too few citations to measure, the side-by-side page showed the
average of the others as if it were that paper's own number ("100% of citations").
Habits the score had left out were also still counted as "well outside" in the
reading: on the example used, 22 habits instead of 18. Now such a paper has no
number, the habit says "not enough to compare", and the reading leaves it out.
The same label now also shows under today's counting, where such a habit used to say
"above range" or "below range"; today's scores and reading do not change.

## Effect on the other studies

- Cut points: 0.467 / 0.694 / 0.850 (were 0.467 / 0.679 / 0.834), calibration writers
  only; the hold-out was not opened (`validation/fs3_thresholds/README.md`).
- `HABIT_WEIGHTS` under fs3: was PASS, now **NO_HARM_NO_GAIN**. Its gain at telling
  writers apart (0.884 to 0.892) is no longer clearly above zero (-0.002 to +0.018).

## Run it again

```bash
.venv/bin/python -m validation.answer_key.run --page out.html
.venv/bin/python -m validation.answer_key.unread.run --details
FEATURE_SET=3 .venv/bin/python -m validation.habit_answer_key.run
.venv/bin/python -m validation.habit_answer_key.cited_blind3.run
FEATURE_SET=3 .venv/bin/python -m validation.habit_accuracy.whole_paper
```
