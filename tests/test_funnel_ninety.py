"""The 9 in 10 study: a writer never sets their own cut-off, and no paper judges itself."""

from __future__ import annotations

from collections import defaultdict
from types import SimpleNamespace

import numpy as np

from validation.funnel import books, ninety


def test_cut_comes_from_other_writers_only():
    own = [(w, float(v)) for w in "abcdef" for v in range(10)]
    base = ninety.rates(own, [("a", -5.0), ("b", 9.0)])
    assert base["catch"] == 0.5
    # one writer whose own papers all read very low is flagged: their papers do not move their cut
    odd = ninety.rates([(w, v - 100 if w == "a" else v) for w, v in own], [("a", -5.0)])
    assert odd["own"][0] >= 10
    assert odd["catch"] == 1.0


def _papers(works: list[str | None]):
    n = len(works)
    by = defaultdict(list)
    by["w"] = list(range(n))
    g = np.random.default_rng(0).random((n, n))
    return SimpleNamespace(by=by, work=works, G={"topic": (g + g.T) / 2})


def test_new_papers_are_never_past_papers_and_books_stay_apart():
    D = _papers(["one"] * 8 + ["two"] * 8)
    for rep in range(2):
        for cell in ("same", "different", "mixed"):
            past, new = ninety.pasts(D, "w", 5, cell, rep)
            assert len(past) == 5 and new and not set(past) & set(new)
        past, new = ninety.pasts(D, "w", 5, "different", rep)
        assert not {D.work[i] for i in past} & {D.work[i] for i in new}
        past, new = ninety.pasts(D, "w", 5, "same", rep)
        assert len({D.work[i] for i in past + new}) == 1
    assert ninety.pasts(_papers(["one"] * 8), "w", 5, "different", 0) is None


def test_plain_removes_an_editions_typing():
    a = books.plain("“It’s—well—a _very_ long line of plain words,” he said.[12]")
    b = books.plain('"It\'s -- well -- a very long line of plain words," he said.')
    assert a == b
