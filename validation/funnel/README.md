# The funnel: from "how far?" to "whose?"

**Not student writing.** Adult study participants, published authors and fan
fiction. Everything above the results line was written and committed before any
score in this study was computed.

## The question

A teacher asks "did this student write this?". Original answers "how far is
this paper from the student's past papers?". Those are different questions. Any
distance from past papers mixes at least five things:

    distance = writer + theme + length + kind of writing + counting noise

One number cannot separate them. A comparison that holds the unwanted parts
still can:

* **Compare the same paper with every classmate's past papers.** The paper's
  theme, length and counting noise are the same in each comparison, so they
  mostly cancel. (Speaker recognition calls this test normalisation; Koppel and
  Winter's impostors method and rule D in `original/rule_d/` rest on it.)
* **Compare the student's past papers with every classmate's new paper.** Some
  students' past papers sit close to everything. That cancels here.
  Doing both is the class grid (symmetric normalisation).

Andrew's suspicion: papers are missed because of loose measuring rather than
because the past papers were on another theme. Both are tested here.

What was already known when this was written: `validation/topic_mask/` (rule D
beats today's distance on same and other theme, AUC 0.979 and 0.894 against
0.844 and 0.724, but flagged 26% of honest other-theme papers) and
`validation/scholarly/ablation.py` (letter patterns and the comparison with
other authors carry most of the gain, at 1,200-word past papers). New here:
500-word papers with 3 past papers, the class grid, the self-check, the
agreement rule and cut points for a three-way answer.

## Writers

| set | writers | theme cells | used for |
|---|---|---|---|
| **build** | 35 Riddell-Juola writers with an even sha256 id (G9P derivation) | near and far | every choice and cut point |
| **check** | 30 Riddell-Juola writers with an odd sha256 id (G9P hold-out) | near and far | the verdict, run once |
| **fandom** | 12 PAN 2020 fan-fiction writers | same or other fandom | repeat, cut points from build |
| **works** | 6 published authors, 4 works each | same or other work | repeat, cut points from build |
| **prompt** | 21 Riddell-Juola writers' "describe your neighbourhood" essays | past papers are academic | repeat, cut points from build |

The check writers have been opened by earlier studies (G9P, steady habits,
scoring variants, rule D adversarial), so this is not a clean hold-out. No
choice in this study is made on them. The vectorizer behind the letter
patterns was frozen in 2026-11 on scholarly papers and saw none of these writers.

**Papers.** Riddell-Juola files of 300 words or more, as they are (about 525
words). Fandom and works: the first 500 words of each text.

**Theme cells (Riddell-Juola).** For each new paper the 3 past papers are the
claimed writer's 3 files *most* like it in content words (near) or *least* like
it (far). Theme likeness is the cosine of TF-IDF over words that are not among
rule D's 166 function words. Files are consecutive cuts of longer pieces, so
near papers can come from the same piece as the new one: near flatters.
**Far is the main cell.** Fandom and works use the labels in their manifests,
with 2 past papers for fandom and 3 for works.

## Trials

* **own**: up to 6 new papers per writer, against that writer's past papers.
* **other**: for each claimed writer, 6 new papers by 6 different other writers
  (5 for works, which has 6 writers).
* **Class**: up to 24 other writers of the same set, picked by hash, each with 3
  past papers picked by hash (2 for fandom). The real author of an other-writer
  paper is **left out of the class** ("outsider", the harder and main reading).
  The same trials with the author in the class are reported beside it.

## Evidence channels

Each gives a likeness between a paper and a set of past papers.

| channel | what it reads |
|---|---|
| letters | rule D's character 3-5-gram profile: mean of centroid and nearest-paper cosine |
| shapes | rule D's topic-masked 3-6-gram profile: same |
| small words | rates of rule D's 166 function words, z-scored on build writers, cosine |
| habits | the 90 compared habits, z-scored with `pattern_distance_v1.json`, product tier weights times steadiness, cosine |
| surface, discourse, rhetoric | the same as habits, over each family alone (families from `demo/original/js/feature-data.js`) |

Each channel is read three ways: **raw** (likeness alone), **class** (z against
the class's likeness to the same paper) and **grid** (mean of that z and the
z of the claimed past papers' likeness to this paper against their likeness to
one new paper of each classmate).

Reference arms, scored by the product's own `score()`: **today**
(`deviation_score`) and **pattern** (`PATTERN_DISTANCE`; it needs 3 past
papers, so it is absent for fandom).

## The funnel

1. **Enough to read?** 300 words, 3 past papers, 5 classmates. Else can't tell.
2. **Does the ruler work on this student?** Each past paper is scored against the
   other past papers and the class, exactly like a new paper. If the mean is
   below a floor, the student is not recognisable from what is on file:
   can't tell.
3. **Whose is it closest to?** Unweighted mean of the chosen channels.
4. **Do separate kinds of evidence agree?** The pattern side (letters, shapes,
   small words) and the habit side are read apart. "Reads differently" needs
   the total under its cut and both sides below their own build own-paper
   mean. Otherwise can't tell.
5. **Show why.** The habits that moved, with quotes (existing pages). Not scored here.

Answers: *reads like this student*, *can't tell*, *reads differently*.
Between the two cuts of step 3 the answer is can't tell.

## Choices, all made on build, far cell, outsider reading

* The reading (raw, class, grid) and the channel set (letters+shapes+habits; that
  plus small words; letters+shapes; letters+shapes+small words) with the highest AUC.
* Step 2 floor: none, or the build 10th or 20th percentile of the own-trial
  self-check value, whichever catches most at the cut below.
* **Different cut**: likeness below it for at most 5% of build own papers, over
  all own papers after steps 2 and 4 are applied.
* **Like cut**: at most 10% of build other-writer papers sit above it.

## Pass rules (check writers, far cell, outsider reading)

1. At most **5%** of own papers read "differently" (point value; interval reported).
2. At least **50%** of other writers' papers read "differently".
3. The total's AUC beats **pattern**'s, 95% writer-bootstrap interval above 0.
4. Near cell: rules 1 and 2 hold as well.

All four make a pass. Anything else is a fail, with the leg that failed.

**The theme question** is answered on build and check by two differences with
the same bootstrap: near minus far AUC inside one method (what theme costs), and
funnel minus today inside the far cell (what the measuring costs).

Bootstrap: claimed writers resampled, 2,000 draws, seed 20261222.

## Added after the build run, before the check run

Nothing above changed, no choice or cut point changed, and none of this enters the verdict.

* **What build chose** (`choices.json`): letters + shapes + small words + habits, the
  grid reading, and no self-check floor (each floor caught less: 64.7% without,
  58.8% and 58.3% with). Step 2 therefore dropped out of the funnel.
* **A fifth cell, "hard"**: the student's own paper on another theme against another
  writer's paper on the *same* theme as the past papers. Own papers share more
  content words with past papers than other writers' do, even in the far cell, so this
  shows how much of the result leans on theme.
* **Formatting clues ruled out on build**: with curly quotes, dashes, accents and spacing
  all made the same, the far AUC was 0.916 against 0.918.
* **Class size on build**, far AUC: 24 classmates 0.918, 10 classmates 0.915, 5 classmates 0.905.
* **Tried on build and not used**: shifting the bar by how alike the themes are. Far
  AUC fell from 0.918 to 0.873.
* `works` has only 6 writers, so its outsider class has 4, one under the step 1 floor. It is
  reported for the AUC, not as something the funnel would answer.

---

# Results (check run 2026-12-22, once)

**Verdict: FAIL.** Three of the four pass rules held; rule 4 (near cell) did not. `report.json`.

| check writers (29, adults) | own read "differently" | other writers read "differently" | AUC funnel | AUC pattern | AUC today |
|---|---|---|---|---|---|
| far: past papers on another theme (main) | 8 of 173, 4.6% (2.4-8.9) | 104 of 174, 59.8% (52.4-66.8) | 0.911 | 0.836 | 0.730 |
| near: past papers on the same theme | 0 of 173 (0-2.2) | 47 of 174, 27.0% (21.0-34.1) | 0.987 | 0.935 | 0.853 |
| hard: own off theme, other writer on theme | 4.6% | 27.0% | 0.764 | 0.793 | 0.703 |

Gain over `pattern`, far: +0.075 (0.035 to 0.120). Over today: +0.181 (0.116 to 0.249).

| repeat, theme changed | writers | own | other | AUC funnel | AUC today |
|---|---|---|---|---|---|
| fandom | 12 | 8 of 72, 11.1% | 30 of 72, 41.7% | 0.852 | 0.716 |
| works | 6 | 4 of 36, 11.1% | 15 of 30, 50.0% | 0.868 | 0.769 |
| prompt | 21 | 2 of 21, 9.5% | 175 of 420, 41.7% | 0.742 | 0.623 |

## What it means

* **Theme matters, and the way of measuring matters more.** On check, a change of theme costs
  today's score 0.123 AUC (0.071 to 0.176). Changing the measuring from today's to
  the funnel gains 0.181 on another theme and 0.133 on the same theme.
* **The order is much better; the fixed line is not settled.** The near cell separates best
  (0.987) but catches least, because one cut point was used for both cells. A same-theme
  own paper sits far higher, so the line is too low there. Build's own near line does
  not travel either: 12.1% of check own papers and 40.3% of fandom own papers fall
  below it (looked at after the check run).
* **The letters channel reads theme.** In the hard cell it is at chance (0.513), while habits
  (0.820) and shapes (0.796) hold. Without letters the hard cell reads 0.829, and 0.849 with only
  shapes and habits, for about 0.01 less in the other cells. Seen after the check run:
  a lead for the next pre-registered test, not a result.
* **By family, alone, far cell:** surface habits 0.860, rhetoric 0.720, discourse 0.709. Rhetoric
  and discourse help a teacher see a difference; alone they do not decide whose paper it is.

## Independent audit (2026-12-22, a second reader with its own code)

* Every check number was reproduced from `papers.pkl`; no paper sits in its own past set, no
  real author in an outsider class, no check writer in any choice.
* **Far flatters catching.** Picking the 3 *least* similar files pushes other writers' papers
  further off theme (0.019) than own ones (0.052). With 3 past papers picked at random: own 0 of 173,
  other 68 of 174 (39.1%), AUC 0.956. With pairs matched on theme: own 5.0%, other
  40.9%, AUC 0.809. Both looked at after the check run.
* "Hard" is misnamed: theme likeness there is about *equal* for own and other papers, so it is
  closer to a theme-matched test than to a worst case.
* The 5% leg held by one paper (9 of 173 would be 5.2%).
* Shared text is not the cause: dropping papers that share an 8-word run leaves far at
  0.911 and near at 0.985.
* 13 of the 21 prompt writers are build writers, so prompt is not independent of build.
* Step 1 is not coded: fandom (2 past papers) and works (4 classmates) are below its floor.
* Writers with fewer than 5 files are left out (34 of 35 build, 29 of 30 check used).

Nothing here is wired into the product, and nothing here is a rate a teacher may be shown
(NORTH_STAR rule 2). Next: name one channel set without letters, and test it on real student essays.

## Beside the repaired-counters test (2026-12-22)

Another study the same day (`fs3-and-pattern.md`, project files) ran the repaired counters
(`FEATURE_SET=3`) with the pattern method on the 71 writers of `validation/proxy_bands/manifest.json`:
AUC 0.810 with live counters, 0.819 repaired (+0.009, -0.015 to +0.033), so it cannot tell whether
repair helps. Pattern instead of adding up gained +0.061 (+0.017 to +0.108). It points the same way as this study:
how papers are compared moves the result, repair has not been shown to.

* **Overlap.** Those 71 writers include all 34 build and all 29 check writers used here, so the two
  studies are not independent confirmation. The check run here was finished before that result was known,
  and no rule or cut point was changed because of it.
* The student essays proposed for the next test (Uppsala Student English) are in neither study.
