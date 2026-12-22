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
