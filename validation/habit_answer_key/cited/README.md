# Papers that cite sources and make lists

Nine short made-up school papers (300 to 360 words) and a hand-made key. The
development papers of `validation/habit_accuracy/` almost never cite or list,
so the ten source and list habits cannot be checked there. The sources are
invented; the one real quotation is Romans 8:38-39 (King James Version).

`key.json` was written from the definitions below **before any counter was run
on these papers** (see the git history: the key was committed first). Each
citation is marked by hand, and each value has its arithmetic beside it.

| Paper | What it tests |
|---|---|
| `mla_sleep` | MLA, pages alone after a source was named, a title as source, a bracket after the full stop |
| `apa_gardens`, `apa_homework` | APA, three authors, an organisation, "et al.", a denied claim |
| `notes_canal` | numbered notes with Ibid. and op. cit. |
| `novel_page_only` | one novel, pages alone, a character named in the book's title |
| `scripture_block` | Bible references in and out of brackets, one block quotation |
| `mixed_styles` | three citation formats in one paper |
| `lists_bike`, `lists_club` | "o", short-dash, round bullets, numbers, letters, lists in sentences |

## Definitions used for the key

- **Citation**: a signal phrase (a named source or a source noun such as "the
  study" with a reporting verb, or "according to"), a bracket or a note that
  points to a source. A source named in a sentence whose bracket or note points
  to it is one citation, not two. Only naming an author or a book is a mention.
  A pronoun ("she notes"), a character, and the writer's own paper are not sources.
- **Named in the sentence** (integral, Swales 1990): the author, work or Bible
  verse is part of the sentence, not only in the bracket or note.
- **Verb strength** (Thompson and Ye 1991; Hyland 2002): 1 the verb presents
  the claim as fact (show, find, prove, confirm, point out, acknowledge), 0.5 as
  the source's own statement (argue, claim, say, note), 0 as a guess (suggest,
  believe). A denied fact verb ("did not demonstrate") is 0.5.
- **Same source**: same first author; all of the Bible is one source. The value
  is the chance that two citations picked at random share a source (Simpson 1949).
- **Quotes its source**: three or more quoted words, or a block quotation.
- **Formats**: author-date, author-page (a page alone included), numbered note
  (Ibid. included), scripture. A signal phrase alone has no format.
- **List items**: lines set out with a marker, against "First, ... Second, ..."
  in sentences.
- `null` value: too few to measure (5 verbs; 3 of anything else).
