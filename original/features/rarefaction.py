"""How many different things turn up among a few drawn at random.

Counting the different words in a whole paper says more about its length than
its writer: every long paper comes back to "The" and to "says". Drawing the
same small number from every paper keeps short and long ones comparable
(rarefaction, Hurlbert 1971). Used under FEATURE_SET=3 by
``sentence_opener_variety`` (tier 2) and ``signal_verb_entropy`` (tier 16).
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Sequence


def expected_different_share(items: Sequence[str], k: int) -> float:
    """Expected number of different values among ``k`` of ``items`` drawn at
    random, divided by ``k``: 1.0 when all differ, 1/k when all are the same.
    A value that occurs c times among n is missed by the draw with chance
    C(n - c, k) / C(n, k). Needs ``k`` items or more."""
    n = len(items)
    draws = math.comb(n, k)
    return sum(1 - math.comb(n - c, k) / draws for c in Counter(items).values()) / k
