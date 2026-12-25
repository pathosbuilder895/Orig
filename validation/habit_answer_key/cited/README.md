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
  A character and the writer's own paper are not sources. A pronoun ("she notes")
  is no citation, but see the next point.
- **Citing verbs** (the two verb habits): the reporting verbs whose subject is a
  source. "He", "she", "they" and "it" count when they clearly stand for a source
  already named in the same paragraph: the nearest one, with no other person as a
  subject in between. They add a verb, never a citation (`pronoun_verbs`).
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

## Changed on 2026-12-24: verbs after a pronoun

The key first left out every pronoun, for all habits. The definition asks for
verbs whose "subject is a source", and two people who marked other papers
independently both read "She argues" as one when "she" is a source just named.
The twelve papers were read again by hand for that one question, before the
counter was changed. Six verbs in four papers now count:

| Paper | Verb added | Stands for | Verb values |
|---|---|---|---|
| `apa_gardens` | "They do suggest" | the studies, one sentence before | from too few (4) to 5 verbs: 1.0 variety, 0.5 strength |
| `apa_homework` | "They thought" | Abel and Torres | 8 to 9 verbs: strength 0.625 to 0.5556 |
| `notes_canal` | "She notes" | Thorley | 3 verbs, still too few |
| `heldout/g8_no_list` | "It said", "She shows", "she suggests" | the Gazette, Farrow, Achterberg | from too few (4) to 7 verbs: 0.3571 strength |

Left out after reading: "she says that it must be a mistake" and "he tells his
son" (`g11_play`, characters), "He told the county" (`g12_chicago`, the
builder), "she says only" (`novel_page_only`, Ida), "He wrote the same ten
spelling words" (`apa_homework`, a brother). "She compares" and "He points to"
(`mla_sleep`) are not reporting verbs of the list. No citation, and no value of
another habit, changed.
