"""The PELIC loader, near-copy filter and trial rules, on invented texts only."""

import csv
import random

from validation.real_writers import pelic

WORDS = (
    "river stone garden window lantern harbor meadow pencil thunder orchard "
    "blanket compass ladder violin marble pepper canyon velvet anchor biscuit "
    "falcon tunnel saddle jungle kettle mirror nickel oyster parrot quiver"
).split()


def essay(seed, n=320):
    rng = random.Random(seed)
    return " ".join(rng.choice(WORDS) + str(rng.randrange(1000)) for _ in range(n))


def write(tmp, answers, courses):
    def put(name, header, rows):
        with open(tmp / f"{name}.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(header)
            w.writerows(rows)

    put("course", ["course_id", "class_id", "level_id", "semester", "section"], courses)
    put(
        "answer",
        ["answer_id", "question_id", "anon_id", "course_id", "version", "created_date", "text"],
        answers,
    )


def test_loader_keeps_writing_class_first_versions_of_300_words(tmp_path):
    write(
        tmp_path,
        [
            ("1", "q1", "s1", "c1", "1", "2006-01-01", essay(1)),
            ("2", "q1", "s1", "c1", "1", "2006-01-05", essay(2)),  # same question, later
            ("3", "q2", "s1", "c1", "2", "2006-01-02", essay(3)),  # second version
            ("4", "q3", "s1", "c1", "1", "2006-01-03", essay(4, 299)),  # too short
            ("5", "q4", "s1", "c2", "1", "2006-01-04", essay(5)),  # speaking class
            ("6", "q5", "s1", "c1", "1", "2006-01-06", essay(6, 1600)),  # cut to 1,500
        ],
        [("c1", "w", "4", "1", "A"), ("c2", "s", "4", "1", "A")],
    )
    texts, counts = pelic.load_texts(tmp_path)
    assert [t.answer_id for t in texts] == ["1", "6"]
    assert len(texts[1].text.split()) == 1500 and texts[1].words == 1600
    assert counts["cut_to_1500"] == 1


def _t(aid, student, text, date, q="q", sec="c1"):
    return pelic.Text(aid, student, q, sec, "4", date, len(text.split()), text)


def test_near_copies_within_and_across_students():
    a, b = essay(10), essay(11)
    texts = [
        _t("1", "s1", a, "2006-01-01"),
        _t("2", "s1", a, "2006-01-02"),  # copy of the student's own earlier text
        _t("3", "s2", b, "2006-01-03"),
        _t("4", "s3", b, "2006-01-04"),  # shared by two students
        _t("5", "s4", essay(12), "2006-01-05"),
    ]
    kept, counts = pelic.drop_near_copies(texts)
    assert [t.answer_id for t in kept] == ["1", "5"]
    assert counts == {"pairs_same_student": 1, "pairs_two_students": 1, "dropped": 3}


def _section_open():
    return next(s for s in (f"c{i}" for i in range(100)) if pelic.half_of(s) == 0)


def test_trials_use_first_three_and_last_and_prefer_the_same_question():
    sec = _section_open()
    texts = []
    for k, w in enumerate(("a", "b", "c")):
        for j in range(4):
            texts.append(_t(f"{w}{j}", w, essay(100 * k + j), f"2006-01-0{j + 1}", f"q{j}", sec))
    trials, counts = pelic.build_trials(texts)
    own = next(t for t in trials if t.claimed == "a" and t.kind == "own")
    other = next(t for t in trials if t.claimed == "a" and t.kind == "other")
    assert own.past == ("a0", "a1", "a2") and own.new == "a3"
    assert other.past == own.past and other.same_question
    assert other.new == f"{other.true_writer}3"  # the classmate's text on q3
    assert all(len(m) <= pelic.MATE_MAX for m in own.mates)
    assert len(own.mates) == 2 and len(other.mates) == 1
    assert counts["students_half0"] == 3 and len(trials) == 6


def test_closed_half_is_counted_never_trialled_and_drops_students_seen_open():
    s0 = _section_open()
    s1 = next(s for s in (f"c{i}" for i in range(100)) if pelic.half_of(s) == 1)
    texts = []
    for sec, writers in ((s0, ("a", "b")), (s1, ("a", "c", "d"))):
        for w in writers:
            for j in range(4):
                text = essay(f"{sec}{w}{j}")
                texts.append(_t(f"{sec}{w}{j}", w, text, f"2006-0{j + 1}-01", f"{sec}q{j}", sec))
    trials, counts = pelic.build_trials(texts)
    assert {t.section for t in trials} == {s0}
    assert counts["students_half1_closed"] == 2  # a was seen in the open half


def test_opening_the_closed_half_leaves_out_students_seen_open():
    s0 = _section_open()
    s1 = next(s for s in (f"c{i}" for i in range(100)) if pelic.half_of(s) == 1)
    texts = []
    for sec, writers in ((s0, ("a", "b")), (s1, ("a", "c", "d"))):
        for w in writers:
            for j in range(4):
                text = essay(f"{sec}{w}{j}")
                texts.append(_t(f"{sec}{w}{j}", w, text, f"2006-0{j + 1}-01", f"{sec}q{j}", sec))
    trials, _ = pelic.build_trials(texts, half=1)
    assert {t.section for t in trials} == {s1}
    everyone = {t.claimed for t in trials} | {t.true_writer for t in trials}
    assert "a" not in everyone and all(len(m) == 4 for t in trials for m in t.mates)
    assert {t.claimed for t in trials} == {"c", "d"}
