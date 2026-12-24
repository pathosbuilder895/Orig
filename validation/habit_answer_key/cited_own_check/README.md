# Own check: six papers in styles no other set has

Six short student-style papers with invented sources: a lab report with numbered
references, a history essay in Chicago author-date, an interview paper, a film
essay with time stamps, a debate case ("Tran '18") and a comparison of Bible and
Qur'an.

**Weaker than the blind sets.** The same agent (Claude) repaired the counter,
wrote these papers and marked them. The key was written and committed before the
counter was run on them, and it marks citations and reporting verbs only.

Run: `PYTHONPATH=. .venv/bin/python -m validation.habit_answer_key.cited_own_check.run`

## First look (2026-12-24, one run, before any change because of these papers)

42 marked: **24 found with the right source, 18 missed, 12 added**. Of the 18, 11
were found in the right place but with no source or another one (7 numbered
references without their author; 3 Bible books and 1 Qur'an verse credited to
"bible"), so 35 of 42 places were found and 1 false one was added (Whitlow, who is
quoted in Dunmore). The counter as it was before the `cited_blind2` repair gets 22
of the 42 on the same papers, so that repair moved these new styles very little.

## After the repair

36 with the right source, 6 missed, 5 added; 41 of 42 places found. Repaired:
numbered references whose list puts initials first ("T. Okonjo"), "[1, 4]" and
"[2, p. 14]", time stamps in a paper about a film, "(personal interview, ...)" and
bare verses after the Qur'an. Left:

- Job, James and Romans are credited to "bible", as in the older keys (3).
- "Dunmore disagrees." with no bracket is not counted: two-way.
- The uncle who is interviewed: his bracket is found without his name, and "He
  also said" is not counted. The verb of a person known only by the bracket at the
  end of the sentence is not counted either.
- Whitlow, quoted in Dunmore, is counted besides Dunmore: two-way.
