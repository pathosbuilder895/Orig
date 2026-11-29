import pytest

from validation.adversarial import report
from validation.adversarial import rule_d_classes as rc
from validation.adversarial.profiles import VictimProfile


def _victim(name, impostors=()):
    return VictimProfile(
        victim_id=name,
        baselines=[f"{name}0", f"{name}1", f"{name}2"],
        genuine_holdout=[f"{name}-h"],
        impostor_docs=list(impostors),
    )


def _plans(victim, others):
    return {p.reading: p for p in rc.public_author_plans(victim, others)}


def test_public_author_classmates_drop_their_first_paper():
    a, b, c = _victim("a", ["b0", "c0"]), _victim("b"), _victim("c")
    plan = _plans(a, [b, c])["classmate_essay"]
    assert {m.writer_id: m.papers for m in plan.genuine_class} == {
        "b": ("b1", "b2"),
        "c": ("c1", "c2"),
    }


def test_public_author_outside_writer_removes_the_source():
    a, b, c = _victim("a", ["b0", "c0"]), _victim("b"), _victim("c")
    plan = _plans(a, [b, c])["outside_writer"]
    assert {m.writer_id for m in plan.impostor_classes[0]} == {"c"}
    assert {m.writer_id for m in plan.impostor_classes[1]} == {"b"}
    assert {m.writer_id for m in plan.genuine_class} == {"b", "c"}


def test_public_author_classmate_essay_uses_one_class_for_every_document():
    a, b, c = _victim("a", ["b0", "c0"]), _victim("b"), _victim("c")
    plan = _plans(a, [b, c])["classmate_essay"]
    assert len(plan.impostor_classes) == 2
    assert all(cls == plan.genuine_class for cls in plan.impostor_classes)


def _rj_inputs(n_writers=30, n=3, n_sources=5):
    chunks = {f"w{i:02d}": [f"w{i:02d}-c{j}" for j in range(n + 2)] for i in range(n_writers)}
    chunks["victim"] = [f"v-c{j}" for j in range(n + 2)]
    controls = {f"w{i:02d}": f"essay {i}" for i in range(n_sources)}
    docs = [controls[f"w{i:02d}"] for i in range(n_sources)]
    return chunks, controls, docs


def _rj(chunks, controls, docs, n=3, seed=7):
    return {
        p.reading: p
        for p in rc.rj_plans("victim", docs, controls, chunks, n, seed)
    }


def test_rj_sources_are_found_by_text():
    chunks, controls, _ = _rj_inputs()
    plans = _rj(chunks, controls, [controls["w01"], controls["w02"]])
    ids = {m.writer_id for m in plans["classmate_essay"].genuine_class}
    assert {"w01", "w02"} <= ids
    with pytest.raises(ValueError):
        rc.rj_plans("victim", ["no such essay"], controls, chunks, 3, 7)


def test_rj_draw_excludes_sources_and_is_seeded():
    chunks, controls, docs = _rj_inputs()
    plans = _rj(chunks, controls, docs)
    outside = [m.writer_id for m in plans["outside_writer"].genuine_class]
    sources = {f"w{i:02d}" for i in range(5)}
    assert len(outside) == 20
    assert not (set(outside) & sources) and "victim" not in outside
    assert outside == [m.writer_id for m in _rj(chunks, controls, docs)["outside_writer"].genuine_class]
    classmate = [m.writer_id for m in plans["classmate_essay"].genuine_class]
    assert classmate == outside + [f"w{i:02d}" for i in range(5)]
    assert [m.writer_id for m in plans["floor"].genuine_class] == outside[:3]
    assert all(cls == plans["outside_writer"].genuine_class for cls in plans["outside_writer"].impostor_classes)
    assert len(plans["outside_writer"].impostor_classes) == len(docs)


def test_rj_eligibility_and_papers():
    chunks, controls, docs = _rj_inputs(n_writers=25)
    chunks["short"] = ["s0", "s1"]
    plans = _rj(chunks, controls, docs)
    for plan in plans.values():
        assert "short" not in {m.writer_id for m in plan.genuine_class}
    m = plans["outside_writer"].genuine_class[0]
    assert m.papers == tuple(report._rj_order(chunks[m.writer_id])[:3])


def test_rj_takes_all_when_fewer_than_20_eligible():
    chunks, controls, docs = _rj_inputs(n_writers=13)
    plans = _rj(chunks, controls, docs)
    assert len(plans["outside_writer"].genuine_class) == 8


def test_rj_self_attack_has_no_sources():
    chunks, controls, _ = _rj_inputs()
    docs = ["own attack one", "own attack two"]
    plans = {
        p.reading: p
        for p in rc.rj_plans("victim", docs, controls, chunks, 3, 7, self_attack=True)
    }
    assert set(plans) == {"outside_writer"}
    plan = plans["outside_writer"]
    assert len(plan.impostor_classes) == len(docs)
    assert all(cls == plan.genuine_class for cls in plan.impostor_classes)
    assert len(plan.genuine_class) == rc.RJ_CLASS_SIZE
    assert "victim" not in {m.writer_id for m in plan.genuine_class}
