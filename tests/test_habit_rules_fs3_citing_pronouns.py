"""FEATURE_SET=3: citing verbs after "he", "she", "they" or "it".

A citing verb is a reporting verb whose subject is a source
(``validation/habit_answer_key/cited/README.md``). A pronoun counts when it
clearly stands for a source already named in the same paragraph: the nearest
one, with no other person as a subject in between. It is never a citation.
The verbs beside each text were marked by reading it, not by running the code.
"""

from __future__ import annotations

import json

import pytest

from original.features import feature_flags as ff
from original.features import tier16
from original.features.preprocess import preprocess
from original.features.tier1 import TextDoc
from validation.habit_answer_key.cited import run

pytestmark = pytest.mark.skipif(
    TextDoc("x").spacy_doc is None, reason="spaCy en_core_web_sm not installed"
)

LIST = (
    "\n\nWorks Cited\nSmith, Ann. Cold Rivers. Elm Press, 2004.\nLee, Omar. Dry Land. Oak, 2010.\n"
)


def _read(text: str) -> tier16.CitationsV3:
    with ff.measuring("fs3"):
        cd = preprocess(text)[1]
        return tier16.citations_v3(cd.body, cd.full_text)


@pytest.mark.parametrize(
    "text, verbs",
    [
        ("A scientist named Mara Dunn studies ice. She thinks that it sings.", ["think"]),
        ("A writer may starve for years. He thinks that it is worth it.", []),
        ("Some critics hate the book. They say that it is slow.", []),
        ("The article is short. It argues that soil heals.", ["argue"]),
        ("Rivers freeze (Pruitt, 2020). He says that salt slows it.", ["say"]),
        ("Smith, Lee, and a friend met. They argue that rain helps.", ["argue"]),
        ("Tom agrees with Smith. He thinks that ice sings.", []),
        ("My aunt met Lee once. She said that he was shy.", []),
        ("Smith likes ice. She argues that rivers move.", ["argue"]),
        (
            "Smith spent years on farms. The work was slow. She later concluded that soil heals.",
            ["conclude"],
        ),
        ("Smith argues that ice moves, and she suggests that it sings.", ["argue", "suggest"]),
        ("Lee shows that soil dries. He does not prove that it dies.", ["show", "prove"]),
        (
            "Lee is careful. He describes two farms and argues that both failed.",
            ["describe", "argue"],
        ),
        ("As Lee found, soil dries. As he notes, rain is rare.", ["find", "note"]),
        ('Lee is unsure. "Nobody measured the rain that year," he writes.', ["write"]),
        ("The study was small. It found that soil dries.", ["find"]),
        ("Two studies looked at soil. They show that it dries.", ["show"]),
        ("Smith thinks that farmers waste water. They say that they have no choice.", ["think"]),
        ("Researchers tested the soil. They found that it was dry.", ["find"]),
        ("Lee grew up poor. My uncle did too. He says that rain is luck.", []),
        ("Smith is right. Maud never looks at the trees. She says that they are fine.", []),
        ("Smith argues that Lincoln was tired. He believed that the war would end.", ["argue"]),
        ("Lee says that he believes in rain.", ["say"]),
        ("My brother left. He says that school is dull.", []),
        ("Lee went home. He found a job and wrote letters.", []),
        ("Ice is strange. It shows that water is alive.", []),
        ("Smith's ideas are old.\n\nShe argues that rivers move.", []),
        ("The teacher read Smith to us. She said that it was hard.", []),
        ("Lee wrote one book. If he says that soil is dead, we should listen.", []),
        ("The river is old. It suggests a long history.", []),
        ("Romans 5:8 is short. It says that God loves sinners.", ["say"]),
        (
            "Smith has a theory about ice. Many people say that it is wrong. "
            "She replies that they never went north.",
            ["reply"],
        ),
        ("Dana Lopez was a nurse. She said that the ward was cold.", []),
    ],
)
def test_verbs_marked_by_hand(text, verbs):
    assert sorted(_read(text + LIST).signal_verbs) == sorted(verbs)


def test_a_pronoun_verb_is_no_citation():
    found = _read("Smith argues that ice moves (4). She suggests that it sings." + LIST)
    assert [(c.author, c.verb) for c in found.citations] == [("smith", "argue")]
    assert found.other_verbs == [("suggest", False)]
    assert found.verb_levels == [0.5, 0.0]


@pytest.mark.parametrize(
    "folder, name", [(run.HERE, n) for n in run.KEY] + [(run.HERE / "heldout", "g8_no_list")]
)
def test_marked_papers(folder, name):
    key = json.loads((folder / "key.json").read_text())
    assert run.measure(name, folder)["verbs"] == run.expected_verbs(name, key)
