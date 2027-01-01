"""Analyses wait their turn: together they can pass the pilot server's memory."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from original.routers import students_scoring


def test_two_analyses_never_run_together():
    running, most, guard = 0, 0, threading.Lock()
    pause = threading.Event()

    def analyse(n):
        nonlocal running, most
        with guard:
            running += 1
            most = max(most, running)
        pause.wait(0.02)
        with guard:
            running -= 1
        return n

    with ThreadPoolExecutor(6) as pool:
        done = list(pool.map(lambda n: students_scoring._in_turn(analyse, n), range(6)))
    assert (done, most) == (list(range(6)), 1)


def test_an_analysis_that_fails_lets_the_next_one_in():
    def broken():
        raise ValueError("no")

    with pytest.raises(ValueError):
        students_scoring._in_turn(broken)
    assert students_scoring._in_turn(lambda: "next") == "next"
