"""FEATURE_SET=3, sixth round of source rules, from the modern-writer samples
(fresh3, fresh4) of source_integration_style and appeal_to_authority_density.

source_integration_style (labelling_brief.md decision 5) needs a named or
quoted source and then the writer's own comment on it. Earlier rounds took a
follow-up as a comment unless it looked like more reporting, and new papers
kept finding new ways to report more of the source. Round 6 turns that
round: a comment clause counts only with a plain sign of the writer (Hyland
2005, "Metadiscourse"): first person, an attitude, booster or hedge word, a
pointer back to the cited words ("this shows", "in other words", "meaning
that"), or a conclusion marker. A follow-up whose subject is the source, a
pronoun for it, or another named source is never a comment (Hyland 1999).

appeal_to_authority_density: a narrator, a character speaking in a scene of
the work analysed, and "as suggested by" + an event cite no outside source
(Hyland 1999; Genette 1980 on the narrator as a voice inside the work).
v1 and fs2 never reach these rules.
"""

from __future__ import annotations

import pytest

from original.features import feature_flags as ff
from original.features import sources_v3, tier3
from original.features.tier1 import TextDoc


def _places(text: str) -> list[tuple[int, int]]:
    with ff.measuring("fs3"):
        return tier3.source_integration_places_v3(TextDoc(text))


def _marked(text: str) -> list[str]:
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        return [doc.clean[a:b] for a, b in tier3.authority_spans(doc)]


# ── source_integration_style: a comment with a plain sign of the writer ─────


@pytest.mark.parametrize(
    "text",
    [
        # first person
        "Derrida remarks that “writing links you to the paternal belly of the State”. "
        "I believe that this suggests our thoughts are not truly our own creation.",
        # a stance word (Hyland 2005 attitude marker)
        "Louis P. Pojman claims that religion gives meaning to life in every single case. "
        "His reasoning here is unconvincing for many ordinary readers.",
        # a pointer back to the cited words
        "Shah asserts that “Q&A services are for the users who care about fast "
        "information”. This shows that collaboration matters between users and platforms.",
        # "in other words"
        "Nagel states that the best answer to absurdity is a sense of irony. In other "
        "words, ordinary life goes on without any final justification.",
        # a conclusion marker, the source not the subject
        "D’Andraia argues that today’s students prefer seeking information online. "
        "Therefore, fundraising groups must look for support elsewhere in the college.",
        # "should" when the source recommended nothing
        "Google writes “Chrome includes features to help protect you from malicious "
        "websites as you browse.” Applications should only be trusted ones, and current.",
        # a noun phrase renaming the quotation, opening the next sentence
        "Cato also says that “the first virtue is to restrain the tongue.” A message "
        "that Chanticleer intentionally ignores when he continues his diatribe.",
        # "Here" + the source + a verb that is not a reporting verb
        "Nietzsche continues when he states “people sacrificed the strongest instincts "
        "they had to their god”. Here he equates morality with sacrifice and cruelty.",
    ],
)
def test_comment_in_next_sentence_counted(text):
    assert _places(text) == [(0, 1)]


@pytest.mark.parametrize(
    "text",
    [
        # the source in a concessive clause, the writer's main clause answers it
        "Although, according to Fanon, violence is the key to decolonization, its true "
        "importance is questionable due to the damage done to both parties.",
        # the source set off by dashes, the writer's clause after them
        "His tendency to rely on his memory\u2014Ignazio notes that he memorized everything "
        "he read as a child\u2014make it difficult for him to admit that he might be wrong.",
        # "meaning that" after the quotation
        "Nagel states that the best way to deal with “absurdity” is “irony,” meaning that "
        "we should continue to live our lives the way we currently do.",
    ],
)
def test_comment_in_the_citing_sentence_counted(text):
    assert _places(text) == [(0, 0)]


@pytest.mark.parametrize(
    "text",
    [
        # more of the source, with a pronoun for what it describes
        "In The Hero Within, Carol Pearson explains that the warrior archetype drives "
        "us toward our own competence. It pushes us to earn our own living and stand "
        "our own ground.",
        # the source's own generic "we" carried on
        "Nagel states that humans are self-conscious creatures and our actions give us "
        "a starting point. Since we can reason about our actions, we take them seriously.",
        # more facts from the source, no sign of the writer
        "History.com states that one of the lesser-known roles women played was the "
        "Women’s Airforce Service Pilots. These women became the first women to fly "
        "American military aircraft.",
        "According to Hersey and Blanchard, leaders can take on four different "
        "approaches. Each of these approaches provides subordinates with a different "
        "level of control.",
        # another named source, even with a stance word
        "Glassar then explains that this meant a new Israel was being formed among the "
        "nations. York aptly offers a succinct missiological understanding of the "
        "mission of God.",
        # the follow-up still attributed to the source
        "Ray demonstrates how the ecological subject discriminates against ecological "
        "others. These kinds of defiant ideologies are clearly embodied by immigrants "
        "according to Ray.",
        # "should" carrying on the source's own recommendation
        "McCaughey suggests that a more effective healthcare reform needs to be more "
        "simple. A reform must also apply to Congress, and they should not be exempt.",
        # the source's own view in a relative clause: "which he considered"
        "According to Tim Worstall at Forbes, that is close: “your income is going to "
        "be the value of what can be produced”, the income which he considered to be "
        "amazing for a season.",
        # a reporting frame inside the clause: "he tells us"
        "“This pertains most of all to human nature,” he says, “for we are drawn to "
        "Knowledge.” After the duties of our existence, as they may be termed, follows, "
        "he tells us, the desire to know.",
    ],
)
def test_no_plain_writer_comment(text):
    assert _places(text) == []


def test_plain_writer_voice_helpers():
    v = sources_v3.plain_writer_voice
    assert v("I think this is wrong.", "Smith argues that X.")
    assert v("we must be careful here", "Smith argues that X.")
    assert not v("we take them seriously", "Nagel states that our actions matter.")
    assert v("This quote is striking", "x")
    assert v("These statistics show a gap", "x")
    assert v("Later botanists more than confirm his observations.", "x")
    assert v("Lang’s point here is that firearms matter.", "x")
    assert v("it is because he has not hate or love enough", "x")
    assert v("As will be shown in the case of Transnistria, the shift matters.", "x")
    assert not v("The company is making progress on a reactor.", "x")
    assert not v("the US has the second amendment", "x")
    assert v("Applications should be current.", "Google writes that Chrome is safe.")
    assert not v("they should not be exempt", "a reform needs to be simple")
    assert sources_v3.pronoun_for_the_source("It pushes us to earn a living")
    assert sources_v3.pronoun_for_the_source("He follows this response up")
    assert not sources_v3.pronoun_for_the_source("It is likely that Fink was unable")
    assert sources_v3.reading_here("Here he equates morality with sacrifice", frozenset())
    assert not sources_v3.reading_here("Here he says that it is so", frozenset({"says"}))


# ── appeal_to_authority_density ─────────────────────────────────────────────


@pytest.mark.parametrize(
    "text",
    [
        # the narrator of the poem analysed: a voice inside the work
        "Beyond that, the narrator says that Tristan and Iseult now share a passion most sharp.",
        # a character speaking in a scene of the work
        "There is a moment in The Stranger where Maria offers to marry Meursault and he "
        "explains, “that it had no importance really.”",
        # "as suggested by" + an event, not a person or a source
        "The wilderness is not a space where Connie can go, and as suggested by the "
        "creation of groups like the Camp Fire Girls, all interactions are monitored.",
    ],
)
def test_not_an_appeal(text):
    assert _marked(text) == []


@pytest.mark.parametrize(
    "text, phrase",
    [
        ("As noted by Stephens and Franklin, catering to the community diversifies "
         "the collection.", "As noted by"),
        ("As argued by the authors, the plan fails in practice.", "As argued by"),
        ("As noted by a Green Car Reports comparison, the Bolt is peppier.", "As noted by"),
        ("Thell suggests that the relationship may be extended to Cavendish herself.",
         "suggests"),
    ],
)  # fmt: skip
def test_still_an_appeal(text, phrase):
    assert phrase in _marked(text)


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_v1_and_fs2_never_reach_the_new_rules(monkeypatch, measurement):
    def boom(*_a, **_k):
        raise AssertionError("fs3-only rule reached")

    for name in ("plain_writer_voice", "pronoun_for_the_source", "reading_here",
                 "in_a_scene", "not_a_source_agent"):  # fmt: skip
        monkeypatch.setattr(sources_v3, name, boom)
    text = (
        "There is a moment in The Stranger where Maria offers to marry Meursault and he "
        "explains, \u201cthat it had no importance really.\u201d Beyond that, the narrator "
        "says that they share a passion. Nagel states that irony is best. I agree."
    )
    with ff.measuring(measurement):
        tier3.extract_tier3(TextDoc(text))
