"""Classes and readings for the rule D adversarial study (design section 3).

For each victim, builds the class of classmates whose approved papers rule D
compares against, under each reading of whose work the impostor handed in.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass

from validation.adversarial.profiles import VictimProfile
from validation.adversarial.report import _digest, _rj_order

RJ_CLASS_SIZE = 20
FLOOR_CLASS_SIZE = 3
READINGS = ("classmate_essay", "outside_writer", "floor")


@dataclass(frozen=True)
class Classmate:
    writer_id: str
    papers: tuple[str, ...]


@dataclass(frozen=True)
class ReadingPlan:
    reading: str
    genuine_class: tuple[Classmate, ...]
    impostor_classes: tuple[tuple[Classmate, ...], ...]


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def public_author_plans(
    victim: VictimProfile, others: list[VictimProfile]
) -> list[ReadingPlan]:
    # Each classmate keeps their baselines except the first, which is the
    # paper the impostor documents are drawn from.
    cls = tuple(Classmate(o.victim_id, tuple(o.baselines[1:])) for o in others)
    first_to_writer = {sha(o.baselines[0]): o.victim_id for o in others}
    outside = []
    for doc in victim.impostor_docs:
        source = first_to_writer.get(sha(doc))
        outside.append(tuple(m for m in cls if m.writer_id != source))
    return [
        ReadingPlan("classmate_essay", cls, tuple(cls for _ in victim.impostor_docs)),
        ReadingPlan("outside_writer", cls, tuple(outside)),
    ]


def rj_plans(
    victim_id: str,
    impostor_docs: list[str],
    control_essays: dict[str, str],
    chunks_by_pid: dict[str, list[str]],
    n: int,
    seed: int,
    *,
    self_attack: bool = False,
) -> list[ReadingPlan]:
    eligible = {p for p, chunks in chunks_by_pid.items() if len(chunks) >= n}

    def classmate(p: str) -> Classmate:
        return Classmate(p, tuple(_rj_order(chunks_by_pid[p])[:n]))

    def draw(exclude: set[str]) -> list[str]:
        order = sorted(
            eligible - exclude - {victim_id},
            key=lambda p: _digest(f"{seed}:rj-class:{victim_id}:{p}"),
        )
        return order[:RJ_CLASS_SIZE]

    if self_attack:
        cls = tuple(classmate(p) for p in draw(set()))
        return [
            ReadingPlan("outside_writer", cls, tuple(cls for _ in impostor_docs))
        ]

    by_sha = {sha(text): pid for pid, text in control_essays.items()}
    sources: list[str] = []
    for doc in impostor_docs:
        pid = by_sha.get(sha(doc))
        if pid is None:
            raise ValueError("impostor document matches no control essay")
        sources.append(pid)
    drawn = draw(set(sources))
    outside = tuple(classmate(p) for p in drawn)
    seen = set(drawn)
    extra = []
    for pid in sources:
        if pid in eligible and pid != victim_id and pid not in seen:
            seen.add(pid)
            extra.append(pid)
    with_sources = outside + tuple(classmate(p) for p in extra)
    floor = tuple(classmate(p) for p in drawn[:FLOOR_CLASS_SIZE])
    n_docs = len(impostor_docs)
    return [
        ReadingPlan("classmate_essay", with_sources, tuple(with_sources for _ in range(n_docs))),
        ReadingPlan("outside_writer", outside, tuple(outside for _ in range(n_docs))),
        ReadingPlan("floor", floor, tuple(floor for _ in range(n_docs))),
    ]
