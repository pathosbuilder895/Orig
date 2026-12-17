# Measuring the pilot without changing it (shadow soak)

2026-12-17. The last step of the false-flag plan. Every number so far comes from
published, crowd-sourced adult, synthetic or AI-written prose. The only way to
learn how real students' papers behave is to let the pilot write down what
each new check *would* have said, while teachers keep seeing exactly what they
see today. That is what `shadow` does.

## What to set on the pilot (Render, web service, Environment)

| Switch | Set to | What it records | Cost |
|---|---|---|---|
| `LENGTH_MATCHED_BASELINE` | `shadow` | what the reading would be if short papers were compared with equal-length pieces of the past papers | about 6 s more per analysis, also on exam seals |
| `GENRE_RESOLVER_V2` | `shadow` | the kind of writing (essay, story, exegesis) or "unknown" | small |
| `HABIT_WEIGHTS` | `shadow` | the reading with habits weighted by how well they tell writers apart | one extra scoring pass |
| `PATTERN_DISTANCE` | `shadow` | the reading by the pattern of habits, steady habits counting more | one extra scoring pass |

None of these changes a score, an action, a page or anything a student sees in
`shadow`. Each logs one line per analysis, with no student names or ids.

Deploy the current `main` first (PRs 409 and the earlier ones), with the
database migration step from the deploy checklist.

## How long

Until about 100 analyses have been run (most of a term for 1 to 3 teachers).
Fewer than that and the counts are too small to read.

## How to read it

```bash
render logs --tail 100000 | .venv/bin/python -m validation.length_match_thresholds.read_shadow_log
render logs --tail 100000 | .venv/bin/python validation/genre_2026-08/read_shadow_log.py
render logs --tail 100000 | .venv/bin/python -m validation.pilot_shadow.read_shadow_log
```

Each reader says "never on" when a switch was not set, so a missing switch is
not mistaken for one that changed nothing.

## What to look for

- **Length match:** how often it fires (`pieces` above 0). If almost never,
  pilot papers are not much shorter than their past papers and the switch
  does not matter there.
- **Genre:** how often it says "unknown", and whether sermons get a confident
  wrong label (a known gap). This decides whether the "change of genre"
  reason for "Can't tell" can be turned on.
- **Habit weights and pattern distance:** how often each would change the
  action and in which direction. A switch that would move many papers *up*
  needs a teacher check before it goes on.
- **Gate G9:** teachers' "Looks fine" and "Have a conversation" choices are
  saved with the school account (PR 407). Once a teacher has confirmed who
  wrote a set of papers, those become G9's first real student papers.

## Turning it off

Set each switch back to `off` (or delete it) and redeploy. Turn
`LENGTH_MATCHED_BASELINE` off before an exam sitting if seals feel slow.
