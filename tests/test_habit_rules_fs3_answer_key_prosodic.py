"""FEATURE_SET=3: faults the answer key (validation/answer_key) found in
comma_splice_rate, polysyndeton_ratio, latinate_ratio, nominalization_density
and article_omission_rate. The sentences are invented here, not taken from the
key's papers: places that must count and look-alikes that must not."""

import importlib.util

import pytest

from original.features import feature_flags as ff
from original.features import prosodic
from original.features.tier1 import TextDoc

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("en_core_web_sm") is None, reason="needs the spaCy model"
)


def _found(spans, text: str) -> list[str]:
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        return [doc.clean[a:b] for a, b in spans(doc)]


# ── Comma splices ────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text",
    [
        # a report with its own "that" clause, then a second statement
        "My parents say the bus is safe, I still walk.",
        "The mayor claims the road is fixed, it still has holes.",
        "I think homework helps, it teaches discipline.",
        "Doctors say sugar is bad for teeth, kids eat it anyway.",
        # a short adverbial of time or place in front of the first statement
        "Two hours later the storm ended, we ran outside.",
        "Last night it rained, the field was wet.",
        "A week later my cousin arrived, he brought his dog.",
        "Ten seconds later the engine started, it made a horrible noise.",
        "In the morning the lake was calm, we swam for an hour.",
        "Then the lights went out, my sister screamed.",
    ],
)
def test_comma_splice_counted(text):
    assert _found(prosodic.comma_splice_spans, text) == [text]


@pytest.mark.parametrize(
    "text",
    [
        "Some people say the garden costs too much, but they still like it.",
        "She thinks the plan is good, which surprised me.",
        "The game was over, he said.",
        "The garden costs too much, some people say.",
        "He said the game was over, the crowd went home, and the lights went out.",
        "Ten minutes later, the tent was up.",
        "By noon the hall was full, bands were playing, crowds were gathering, and flags "
        "were flying.",
        "If the tent was up, it looked like a bubble.",
        "Had he known the answer, he would have spoken.",
        "Ere she could hear the news, the fatal business might be done.",
        "In case the point is not clear, an example may illustrate it.",
        # a noun with an article can carry the clause ("the last time [that] we camped")
        "The last time we camped, it rained for hours.",
        "Every moment they spend in my school, they are under this rule.",
        "On the particular night I have in mind, we were waiting for the light.",
        "The year my brother was born, we moved to Ohio.",
        "By the time the bus came, we were cold.",
    ],
)
def test_not_a_comma_splice(text):
    assert _found(prosodic.comma_splice_spans, text) == []


# School-style splices (2026-12-23): a relative clause in the first subject, an
# "as" or "before" that marks no clause, an earlier clause joined by "but", a
# conjunct between two commas, "that is" after a number.
@pytest.mark.parametrize(
    "text",
    [
        "The dog barked all night, nobody in my house could sleep.",
        "My brother is allergic to nuts, he always reads the label.",
        "We got there before the bell, the gym was already full.",
        "I wanted to go home, however, my mom made me stay.",
        "The bus was late again, therefore, we missed first period.",
        "We finished our homework, then we went to the park.",
        "She plays the drums as well as I do, she just never brags.",
        "Recess was cancelled because it rained, everyone was mad.",
        "School starts too early, kids are tired all day.",
        "I don't like math, that's why I failed the test.",
        "He never listens, that is the problem.",
        "The team practiced for weeks and the coach was proud, we still lost.",
        "Our town has one library, but it closes at five, most kids can't get there.",
        "Some people think zoos are cruel, others say they protect animals.",
        "The kids' lunches were cold, we ate them anyway.",
        "If it rains, we stay inside, it gets really loud.",
        "My dog is big, he is scary to little kids.",
        "My dog is old, it is slow.",
        "There are too many tests, students get stressed.",
        "The book that we read in class was sad, I cried at the end.",
        "I like cats, dogs, and birds, they are all cute.",
        'We read "Hatchet" in class, it was really good.',
        "Uniforms cost a lot of money, my family can't afford them.",
        "I didn't know, nobody told me.",
        "The water was freezing, I jumped in anyway.",
        "It's not fair, the older kids get longer lunches.",
        "Everyone was laughing, I felt embarrassed.",
        "You can't just quit, your team needs you.",
        "My grandma makes the best soup, she puts dill in it.",
        "Phones are not bad, they are just distracting.",
        "My teacher gives us homework every single night, it takes me two hours.",
        "The cafeteria food is gross, nobody eats the green beans.",
        "I dropped my phone in the lake, luckily it still worked.",
        "We could walk to school, but there are no sidewalks, cars drive really fast.",
        "Basketball is my favorite sport, I play it every day after school.",
        "The movie was good, the book was better.",
        "Since we moved, my room is smaller, I have to share it with my brother.",
        "Mars has two moons, they are called Phobos and Deimos.",
        "The scientists who study volcanoes wear special suits, the heat would kill them.",
        "My dad works nights, that means I make dinner.",
        "He was late, that's typical.",
        "The plan failed, nevertheless, we learned a lot.",
        "Romeo kills himself when he sees her body, Juliet wakes up a minute later.",
    ],
)
def test_school_style_splice_counted(text):
    assert _found(prosodic.comma_splice_spans, text) == [text]


@pytest.mark.parametrize(
    "text",
    [
        "The bell rang, the doors opened, and the kids ran out.",
        "It was a long day, I think.",
        "You finished your homework, didn't you?",
        "The more I practice, the better I get.",
        "When the bell rang, we ran outside.",
        "Because the bus was late, we missed first period.",
        '"I hate this," she said.',
        "My sister, who is ten, plays the drums.",
        "The coach, however, was not happy.",
        "On most days, however, the bus is on time.",
        "When it rains, however, the field floods.",
        "I was so tired, I fell asleep in class.",
        "If my legs hurt and my back aches, I go home.",
        "Once the show ended, we clapped.",
        "Now that I am older, I understand.",
        "The moment the bell rings, everybody runs.",
        "After my mom left and the house got quiet, I read a book.",
        "He ran home, his backpack bouncing behind him.",
        "The food was cold, which made everyone mad.",
        "I was happy, but my brother was sad.",
        "We won the game, so we got pizza.",
        "We won the game, and when we got home, we had pizza.",
        "Our school, I believe, needs a new gym.",
        "He told me that if I tried hard, I would pass.",
        "As my teacher says, practice makes perfect.",
        "To be honest, I was scared.",
        "The dog barked, wagged its tail, and ran.",
        "Whoever wins the race, I will be happy.",
        "The way I see it, homework is useless.",
        "No matter how hard I try, I lose.",
        "What we break, we must fix.",
        "However hard he tried, he lost.",
        "The first time I rode a bike, I fell.",
        "In my opinion, kids need more sleep.",
        "I came, I saw, I conquered.",
        "Every time I see him, he waves.",
        "The storm, it is true, did little damage.",
        "Unlike my brother, I like school.",
        "Like I said before, dogs are loyal.",
        "Since I was little, I have loved trains.",
        "The reason is, we need more time.",
        "The truth is, nobody cares.",
        "All I know is, it was loud.",
        "The boy who won, the one with red hair, is my cousin.",
        "Even though it was cold, my dad, who hates coats, wore shorts.",
        "We need three things, that is, time, money, and help.",
        "Had I known the answer, I would have raised my hand.",
        "The point is that when kids are hungry, they cannot learn.",
        "He is taller than I am, isn't he?",
        "A dog, he was told, needs walks.",
        "My teacher, Mrs. Hall, gives us homework.",
        "After the game ended, the fans left.",
        "If you ask me, the book was better.",
        "The movie, I thought, was too long.",
        "On Saturday, my dad and I went fishing.",
        "She is smart, funny, and kind.",
        "Mars, the red planet, has two moons.",
        "When you study, turn off your phone, and sit up straight.",
        "Some students walk, others bike, and a few drive.",
        "Tired and hungry, we walked home.",
        "I said, we need to leave now.",
        "Although he was late, he still got a seat, which was lucky.",
        "He waited, hoping the rain would stop.",
        "By the time we arrived, the movie had started.",
        "He is a good friend, isn't he?",
        "Either you clean your room, or you stay home.",
        "Not only was it late, it was dark.",
        "To win the game, we need to practice.",
        "In the story, the boy who finds the ring loses it, and his brother finds it.",
        "As soon as I woke up, I knew.",
        "Slowly, the door opened, and a cat walked in.",
        "Whenever it snows, school closes.",
        "My mom says, if you study, you will do well.",
        "What I mean is, the rule is unfair.",
        "The harder he pushed, the more it stuck.",
        "Many crashes involve tired teens, so fewer early drivers would mean fewer crashes.",
        "She had sent her letters home, but, on her birthday, Ana had written to me directly.",
        "I knew a lot about the tower, but today, he surprised me with a few things.",
        "They had the room to themselves, and seated on the couch, they were watching the show.",
        "That is it, I am afraid.",
        "The trouble is that, not being ready, we missed the start.",
        "It seems fair that if he works on both days, he should be paid for both.",
        "Sam argued in his calm way, his dark eyes fixed on the door.",
        "He was the captain, he was the coach, he was the owner of the team.",
        "But, Dana argued in surprise, Marcus had been sitting on the bench.",
        "Things big, small, old, new, all are welcome here.",
    ],
)
def test_school_style_look_alike_is_no_splice(text):
    assert _found(prosodic.comma_splice_spans, text) == []


# ── Lists ────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text,series",
    [
        ("Rain and wind and snow all make the drive harder.", "Rain and wind and snow"),
        ("My uncles and aunts and cousins all came.", "My uncles and aunts and cousins"),
        (
            "When it snows, cars and trucks and buses all slow down.",
            "cars and trucks and buses",
        ),
        # comparatives the tagger reads as nouns, names or adverbs
        ("They would be happier and nicer and calmer.", "happier and nicer and calmer"),
        ("The hike made us colder and wetter and hungrier.", "us colder and wetter and hungrier"),
        (
            "My brother is louder and messier and lazier than me.",
            "louder and messier and lazier than me",
        ),
    ],
)
def test_all_after_the_list_is_not_part_of_it(text, series):
    assert _found(prosodic.polysyndeton_spans, text) == [series]


@pytest.mark.parametrize(
    "text",
    [
        "Cars and trucks all slow down.",
        "Cars, trucks, and buses all slow down.",
        "Cars and trucks all slow down and stop.",
    ],
)
def test_not_an_and_chain(text):
    assert _found(prosodic.polysyndeton_spans, text) == []


@pytest.mark.parametrize(
    "text,n",
    [
        ("Good sleep brings sharper minds, calmer moods, happier homes.", 1),
        ("Reading builds longer sentences, richer words, clearer ideas.", 1),
        ("She could bring a book, a blanket, a hat.", 1),
        ("We went past the church, past the store, past the field.", 1),
        ("I remembered everything: clutch, brake, neutral.", 1),
        ("An otter likes crabs, clams, urchins, snails.", 1),
        ("I had three jobs: sweep, mop, dust.", 1),
        ("She ran through the gate, through the yard, through the door.", 1),
        ("I met my uncle, the mayor, a kind man.", 0),
        ("We looked under the bed, under the couch, and under the rug.", 0),
        ("I live in Ohio, in a small town, near a lake.", 0),
        ("We need two things: time and money.", 0),
        ("The rule is simple: if you break it, you pay, always.", 0),
        ("My dog, a beagle, is old.", 0),
        ("She was born on Monday, March 3, 2008.", 0),
        ("She met her uncle, the mayor of the town.", 0),
        ("Good sleep brings sharper minds, calmer moods, and happier homes.", 0),
    ],
)
def test_bare_comma_list_is_on_the_other_side_of_the_share(text, n):
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        assert prosodic._polysyndeton_counts(doc) == (0, n)


# ── Latinate words ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "word",
    # an inflected verb in -eat, -oat; compounds and prefixed words; names
    ["repeated", "defeated", "floated", "cheated", "classmates", "roommate", "checklist"]
    + ["updated", "outlived", "undersized", "enlisted", "beehive", "sixpence"]
    + ["January", "February", "Florence", "Gregory"],
)
def test_not_a_latinate_word(word):
    assert _found(prosodic.latinate_spans, f"We saw {word} again.") == []


@pytest.mark.parametrize(
    "word",
    ["related", "created", "celebrated", "mentioned", "organized", "codified", "commented"]
    + ["animate", "automate", "intimate", "climate", "mandate", "idealist", "novelist"]
    + ["archive", "candidate", "generate", "Constitution", "Parliament"],
)
def test_latinate_word_still_counts(word):
    assert _found(prosodic.latinate_spans, f"We saw the {word} again.") == [word]


# ── Nominalizations ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "word",
    # institutions, places and objects; words borrowed whole
    ["university", "universities", "corporation", "municipality", "fraternity", "plantation"]
    + ["basement", "charity", "comment", "version", "quantity", "caution"],
)
def test_not_a_nominalization(word):
    assert _found(prosodic.nominalization_spans, f"They spoke of the {word} today.") == []


@pytest.mark.parametrize(
    "word",
    ["ability", "equality", "eternity", "integrity", "reality", "morality", "curiosity"]
    + ["movement", "decision", "kindness", "attendance", "improvement"],
)
def test_nominalization_still_counts(word):
    assert _found(prosodic.nominalization_spans, f"They spoke of the {word} today.") == [word]


# ── Missing articles ─────────────────────────────────────────────────────────


def _bare(text: str) -> list[str]:
    return _found(lambda doc: prosodic.article_noun_sites(doc)[0], text)


@pytest.mark.parametrize(
    "text,nouns",
    [
        ("He bought car last week.", ["car"]),
        ("My brother is doctor.", ["doctor"]),
        ("We saw movie about shark.", ["movie", "shark"]),
        ("Teacher told us to open window.", ["Teacher", "window"]),
        ("I left phone on table.", ["phone", "table"]),
        ("The boy climbed tree near river.", ["tree", "river"]),
        ("She wrote letter to editor.", ["letter", "editor"]),
        ("Dog chased cat across yard.", ["cat", "yard"]),
        ("I need new pencil for test.", ["pencil", "test"]),
        ("He opened door slowly.", ["door"]),
    ],
)
def test_missing_article_is_counted(text, nouns):
    assert _bare(text) == nouns


@pytest.mark.parametrize(
    "text",
    [
        "We walked to school at night and nobody spoke.",
        "Mom packed soup, bread, and cheese for lunch.",
        "The argument about cost makes sense to everyone.",
        "Students need sleep, exercise, and good food.",
        "By next fall the board will vote on Chapter three.",
        "Turn to page 4 and read with pencil and paper.",
        "Everybody in class took part in recess.",
        "He plays soccer on Monday and watches television at night.",
        "More space would help, and less noise would too.",
        "Half of them arrive at school by bus.",
        "Pollution harms health, and pain follows.",
        "She studied biology in second period.",
        "On top of that, the engine ran out of gas.",
    ],
)
def test_no_article_is_missing(text):
    assert _bare(text) == []


# ── Pronouns with more than one possible earlier noun ────────────────────────


@pytest.mark.parametrize(
    "text,pronouns",
    [
        # a being can be he, she or it; a name opening the sentence is a name
        ("The giant chased the boy until he fell.", ["he"]),
        ("The wolf met a stranger and he ran.", ["he"]),
        ("My dog chased a ball and it rolled away.", ["it"]),
        ("My mom called my aunt because she was late.", ["she"]),
        ("The coach yelled at the principal and he left.", ["he"]),
        ("The inventor told the pilot that he was wrong.", ["he"]),
        ("The box hit the lamp and it broke.", ["it"]),
        ("The robot saw the ghost and he waved.", ["he"]),
        # one candidate only
        ("The coach left and he did not wave.", []),
        ("The table broke when the giant sat, and he laughed.", []),
        ("My mom told my dad that she was tired.", []),
        ("My grandpa washed the truck and he smiled.", []),
        # "it" of time and weather points to nothing
        ("The bus and the train had left, and it was time.", []),
        ("After the test and the game it was almost midnight.", []),
        ("The car and the house were quiet because it was Sunday.", []),
        ("The tent and the boat were wet because it was raining.", []),
        ("The dance and the game were over, and it was July.", []),
        # a thing described with a time word may still be meant
        ("The trip followed the storm, but it was a good day.", ["it"]),
        # a month is no person
        ("It was July, and my grandpa said he was ready.", []),
    ],
)
def test_pronoun_with_several_possible_nouns(text, pronouns):
    assert _found(prosodic.pronoun_ambiguity_spans, text) == pronouns
