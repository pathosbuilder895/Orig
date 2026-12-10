"""The indented-block rule in preprocess must run in linear time.

Before 2026-12-09 ``_INDENT_BLOCK`` read each indented line as
``[^\\n]*\\S[^\\n]*``, which can split a line at every non-space character, so
a run of indented lines followed by an unindented one backtracked for
minutes (each extra indented line multiplied the time: 4 lines 0.65 s,
6 lines over a minute): one pasted paper could hold the single scoring
worker. The line is now ``[^\\S\\n]*\\S[^\\n]*``, the
same set of strings with one way to match it.
"""

import re
import time

from original.features import preprocess as pp

_OLD = re.compile(
    r"(?:\A|(?<=\n\n))(?:    |\t)[^\n]*\S[^\n]*"
    r"(?:\n(?:    |\t)[^\n]*\S[^\n]*)+(?=\n[ \t]*\n|[ \t\n]*\Z)"
)


def _outline(lines: int) -> str:
    row = "    a b c d e f g h i j k l m n o p q r s t u v w x y z"
    return "Intro.\n\n" + "\n".join(row for _ in range(lines)) + "\nnot indented\n"


def test_long_indented_run_is_fast():
    text = _outline(400)
    start = time.perf_counter()
    list(pp._INDENT_BLOCK.finditer(text))
    pp.preprocess(text)
    assert time.perf_counter() - start < 5.0


def test_same_matches_as_before_on_small_texts():
    samples = [
        "Intro.\n\n    one line\n    two line\n\nAfter.",
        "\tA\n\tB\n",
        "    only one indented line\n\nprose",
        "Intro.\n\n    a\n    b\nnot indented\n\n    c\n    d\n",
        "    \n    x\n    y\n\n",
        _outline(3),
    ]
    for text in samples:
        assert [m.span() for m in pp._INDENT_BLOCK.finditer(text)] == [
            m.span() for m in _OLD.finditer(text)
        ], text
