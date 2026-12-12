# Ignoring topic words before measuring (topic masking), 2026-12-12

**Pre-registration.** Everything above the "Results" heading was written and
committed before the first results run of `python -m validation.topic_mask.run`.
Nothing in it was changed after seeing a number.

## The question

When a writer changes subject or genre, Original reads their new paper as
further from their past papers than it should. The Lewis cross-genre study
(`validation/genre_crossgenre_2026-08/`) found raw `deviation_score` AUC 0.387
(below chance) and 42-50% of genuine papers at schedule_conversation or
higher. Stamatatos (2017, EACL, "Authorship attribution using text
distortion") replaced every word outside the most common English words with a
mask of the same length, keeping punctuation and the common words, and
recovered cross-genre attribution accuracy from 39.4% to 58.9% (character
n-gram methods). Does the same idea help Original's habits?

Most of Original's habits already read punctuation, small everyday words,
sentence and paragraph shape. A few read the content words themselves: which
words, how varied, how long, how rare, how they repeat. Masking cannot clean
those habits: a masked word has no identity left to measure. So the study
asks two things: does leaving those habits out help, and does measuring them
on masked text help.

## The mask (`original/features/topic_mask.py`)

`mask_topic_words(text)`: every word that is not one of rule D's function
words (`original/rule_d/textprofile.py` `FUNCTION_WORDS`, 166 words, the list
rule D's masked profile already uses), or a contraction of one ("don't",
"it's", "we'll"), has each letter replaced: a lowercase letter by `x`, a
capital by `X`. Digits become `0`. Punctuation, apostrophes, spaces, line
breaks and paragraph breaks are kept exactly, so the masked paper has the
same words, sentences and paragraphs, with the same lengths and the same
capitals, and only the content words' identity is gone. Stamatatos used `*`;
Original's word counter would not read `*****` as a word, so a letter is
used. Fixed before any run.

## Vocabulary habits (list V, fixed before any run)

The habits that read the content words themselves (16):

`type_token_ratio`, `hapax_legomena_rate`, `avg_word_length`,
`lexical_chain_density`, `thematic_progression_score`,
`paragraph_topic_position`, `theological_register_score`,
`char_trigram_entropy`, `perplexity_proxy`, `repetition_gap_entropy`,
`transition_predictability`, `vocabulary_introduction_rate`,
`semantic_field_dispersion`, `semantic_field_concentration`,
`latinate_ratio`, `nominalization_density`.

Not in V: the sound and rhythm habits (stress, vowel sounds, sentence-end
rhythm), which read every word's syllables but not its topic, and the grammar
habits (noun, adjective and adverb rates), which shift with genre but are not
about word choice. `semantic_centroid_proximity` is a comparison habit and is
never compared anyway.

## Variants (fixed before any run)

All arms use the v1 measurement and `ScoringConfig()` defaults (no peer
model), as the pilot scores. "Flagged" = schedule_conversation or escalate.

| Arm | What changes |
|---|---|
| **A** | Today. Every paper measured as it is. |
| **B** | The V habits are left out of every comparison (`score(leave_out=V)`, the device the block-quote guard uses: the past-paper mean stands in, the habit leaves `active`). |
| **Bg** | As B, but only when the new paper's topic distance from the past papers (`context.resolvers.resolve_topic`, the product's own measure) is above 0.25 (`TOPIC_NOVELTY_BOUNDS["low"]`, unchanged) and the resolver did not fail. Otherwise as A. |
| **C1** | Every paper, past and new, measured on masked text, every habit (the direct Stamatatos analogue). |
| **C2** | The V habits measured on masked text, past and new; every other habit measured on the text as written. |
| **D** | Rule D as it ships (`original/rule_d/core.observe`), the other writers of the same corpus as the class; flag = "reads less like" at rule D's own threshold for the nearest length setting. Report-only signal; reported for comparison, never a candidate for the action. |
| **Dm** | Rule D's masked n-gram term alone (`word_shape_profile`, sign turned so higher = less like). AUC only: it has no cut point. |

Rule D's zO term uses whole past papers here (not 300-word pieces), because
every new paper in this study is at least 500 words; it is computed exactly as
`observe` computes it for its 1200/1200 setting, which is the setting the
1,250-word cells map to. The shorter Riddell-Juola papers map to its other
settings and still use whole papers; this is said in the report.

## Corpora and cells (only what is on disk)

The Lewis/Chesterton corpus is not committed (copyright), so the study that
found the problem cannot be rerun here.

1. **cross_work** (`validation/public_authors/cross_work_corpus/`): 6
   published authors, 4 works each (2 "baseline" works, 2 "probe" works by the
   manifest's split). Papers are the first 1,250 words of a 2,500-word chunk,
   line breaks kept. Past papers: chunks 01 and 02 of each baseline work (4).
   **Same-topic cell:** new papers are chunks 05 and 07 of each baseline work
   (4 per author). **Cross-topic cell:** chunks 01 and 05 of each probe work
   (4 per author; Chesterton's probe *The Man Who Was Thursday* is a novel
   against essay past papers, so his is cross-genre). Other writers: in each
   cell, the first 2 new papers of that cell of every other author.
2. **pan20** (`validation/pan20_cross_fandom/`): 12 fan-fiction writers, 3
   stories in one fandom and 3 in another (PAN 2020). Papers are the halves of
   each 2,500-word story (1,250 words). Past: both halves of stories 0000 and
   0001 (4). **Same-topic:** both halves of story 0002 (2). **Cross-topic:**
   first halves of stories 0003-0005 (3, the other fandom). Other writers:
   the first 2 new papers of that cell of every other writer.
3. **rj** (`validation/adversarial/corpus/riddell_juola/baselines/`, modern
   adult writers' own papers, CC0): **derivation writers only** (the
   proxy-bands split: even sha256 parity of the bare id; the hold-out writers
   are not read). Past: files 01-03 (3, the pilot's floor). Candidates: files
   04 onwards with at least 250 words, dropping any that shares 30% or more
   of its 8-word runs with a past paper (a draft of it, the proxy-bands
   rule). Each candidate's topic distance from the past papers is measured
   with `resolve_topic`. **Same-topic:** the 2 nearest candidates.
   **Cross-topic:** the 2 farthest. A writer with fewer than 4 candidates is
   skipped. Other writers: in each cell, the first new paper of that cell of
   every other derivation writer.

Every arm scores the identical trials. None of this is student writing in a
class: published prose, fan fiction, and adult study participants.

## Criteria (fixed before any run)

Pooled over the three corpora; writer-bootstrap intervals resample claimed
writers within each corpus (1,000 draws, seed 20261212). AUC is of
`deviation_score` (rule D: its index), genuine against other writers.

A variant **passes** only if all of these hold:

1. **Cross-topic gain:** in the pooled cross-topic cells, AUC minus A's AUC
   has a 95% interval whose lower end is above 0.
2. **Cross-topic honest flags:** the pooled cross-topic honest flag rate is
   not above A's.
3. **Same-topic, do no harm:** in the pooled same-topic cells, the AUC
   difference from A is at least -0.01 with an interval lower end above
   -0.05; the honest flag rate is at most 2 points above A's; the catch rate
   is at most 5 points below A's.

Also reported, not criteria: each corpus separately, the honest flag rate
and catch rate with Wilson intervals, the change in mean deviation, and for
each habit how much masking moves it and how far genuine cross-topic papers
sit from their past papers (mean |z|) with and without masking.

Only B, Bg or C2 may be wired, and only if it passes: as a new switch,
default off, leaving every existing measurement id, cache key and stamp
unchanged when off. A failure is reported as a negative result and nothing is
wired. D and Dm are report-only by construction and are never wired here.

Several variants are tested on the same trials with no correction for
multiplicity; a lone narrow pass would be read with that in mind.
