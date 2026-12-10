"""The rules-version stamp stored with a measurement made under versioned
rules: the splitter's (``features/matter.py`` ``RULES_VERSION``) and the
paragraph rule's (``features/paragraphs.py`` ``RULES_VERSION``).

A stored measurement (``BaselineSample.extra_vectors`` with its stamps in
``extra_vector_rules``, a teacher's ``choice_vectors`` with ``choice_rules``)
is current only when every rule set its measurement id uses
(``feature_flags.MEASUREMENTS``: the splitter bit, the paragraph bit) is at
today's version. One that is not is served as missing and refilled by
``scripts/backfill_measurements.py``.

Stamp format, per measurement id:

* splitter only ("matter", "fs2+matter"): the splitter version as an int,
  ``1``, exactly as stored before the paragraph rule was versioned;
* paragraph rule only ("para", "fs2+para"): ``"p1"``;
* both ("matter+para", "fs2+matter+para"): ``"m1.p1"``.

An int read on an id with the paragraph bit (written before the paragraph
rule was versioned) is that id's splitter version, its paragraph version
unstamped. Unstamped parts are taken as each module's
``UNSTAMPED_RULES_VERSION``. Ids with neither bit ("v1", "fs2") carry no stamp.

``FEATURE_SET=3`` ids ("fs3", "fs3+matter", "fs3+para", "fs3+matter+para")
also use the text rules (``features/text_rules.py`` ``RULES_VERSION``) and
the fs3 bounds (``features/norm_v3.py``, the 0-1 scale every stored value is
on), so their stamp always leads with ``"t<version>"`` (``"t2"`` since
2026-12-10) and the first 8 hex digits of ``norm_v3.bounds_digest()`` as
``"b<hex>"``, then the parts above: ``"t2.b<hex>"``, ``"t2.b<hex>.m1"``,
``"t2.b<hex>.p1"``, ``"t2.b<hex>.m1.p1"``. Those ids did not exist before the text rules were
versioned, so an fs3 measurement with no text version is never current; one
with no bounds digest, or another one, is not current either (regenerating
``original/data/norm_bounds_fs3.json`` with different bounds makes every
stored fs3 measurement stale, to be measured again by the backfill).

Ids with the quote bit (``QUOTE_STRIP_ENABLED``: "quote", "matter+quote",
"fs3+para+quote", ...) also use the quote rule (``features/quotes.py``
``RULES_VERSION``): their stamp is always a string ending in
``"q<version>"``: ``"q1"``, ``"m2.q1"``, ``"p1.q1"``, ``"m2.p1.q1"``,
``"t2.b<hex>.q1"``, ``"t2.b<hex>.m2.p1.q1"``. Those ids did not exist before
the quote rule was versioned, so one with no quote version is never current.
"""

from __future__ import annotations

import re

from . import matter as _matter
from . import paragraphs as _paragraphs
from . import quotes as _quotes
from . import text_rules as _text

_STAMP = re.compile(r"(?:m([1-9]\d{0,8})\.)?p([1-9]\d{0,8})")
_QUOTE_STAMP = re.compile(r"(?:m([1-9]\d{0,8})\.)?(?:p([1-9]\d{0,8})\.)?q([1-9]\d{0,8})")
_TEXT_STAMP = re.compile(
    r"t([1-9]\d{0,8})(?:\.b([0-9a-f]{8}))?(?:\.m([1-9]\d{0,8}))?(?:\.p([1-9]\d{0,8}))?"
    r"(?:\.q([1-9]\d{0,8}))?"
)
#: Hex digits of ``norm_v3.bounds_digest()`` kept in an fs3 stamp.
BOUNDS_DIGITS = 8


def bounds_tag() -> str:
    """The fs3 bounds part of today's stamp (``norm_v3.bounds_digest``)."""
    from .norm_v3 import bounds_digest

    return bounds_digest()[:BOUNDS_DIGITS]


def _bits(measurement: str) -> tuple[bool, bool]:
    from . import feature_flags as _ff

    key = _ff.MEASUREMENTS.get(measurement, (1, False, False))
    return bool(key[1]), bool(key[2])


def _quote_bit(measurement: str) -> bool:
    from . import feature_flags as _ff

    key = _ff.MEASUREMENTS.get(measurement, (1, False, False, False))
    return len(key) > 3 and bool(key[3])


def _text_bit(measurement: str) -> bool:
    from . import feature_flags as _ff

    return _ff.MEASUREMENTS.get(measurement, (1, False, False))[0] >= 3


def uses_rules(measurement: str) -> bool:
    """Does ``measurement`` use a versioned rule set (splitter, paragraphs or
    the FEATURE_SET=3 text rules, the quote rule)?"""
    return any(_bits(measurement)) or _text_bit(measurement) or _quote_bit(measurement)


def stamp(measurement: str) -> int | str | None:
    """Today's stamp for ``measurement`` (None: it uses no versioned rules)."""
    matter_on, para_on = _bits(measurement)
    if _text_bit(measurement):
        parts = [f"t{_text.RULES_VERSION}", f"b{bounds_tag()}"]
        if matter_on:
            parts.append(f"m{_matter.RULES_VERSION}")
        if para_on:
            parts.append(f"p{_paragraphs.RULES_VERSION}")
        if _quote_bit(measurement):
            parts.append(f"q{_quotes.RULES_VERSION}")
        return ".".join(parts)
    if _quote_bit(measurement):
        parts = [f"m{_matter.RULES_VERSION}"] if matter_on else []
        if para_on:
            parts.append(f"p{_paragraphs.RULES_VERSION}")
        parts.append(f"q{_quotes.RULES_VERSION}")
        return ".".join(parts)
    if not para_on:
        return _matter.RULES_VERSION if matter_on else None
    para = f"p{_paragraphs.RULES_VERSION}"
    return f"m{_matter.RULES_VERSION}.{para}" if matter_on else para


def parse(raw: object) -> dict[str, int | str] | None:
    """A stored stamp's versions (``{"m": .., "p": ..}``, parts it does not
    name left out; an fs3 stamp's bounds digest as ``"b"``, a hex string),
    or None when it is not a stamp."""
    if isinstance(raw, int) and not isinstance(raw, bool):
        return {"m": raw}
    if isinstance(raw, str) and raw.startswith("t"):
        found = _TEXT_STAMP.fullmatch(raw)
        if not found:
            return None
        return {
            key: value if key == "b" else int(value)
            for key, value in zip("tbmpq", found.groups(), strict=True)
            if value is not None
        }
    if isinstance(raw, str) and _QUOTE_STAMP.fullmatch(raw):
        return {
            key: int(value)
            for key, value in zip("mpq", _QUOTE_STAMP.fullmatch(raw).groups(), strict=True)
            if value is not None
        }
    if isinstance(raw, str):
        found = _STAMP.fullmatch(raw)
        if found:
            out = {"p": int(found.group(2))}
            if found.group(1):
                out["m"] = int(found.group(1))
            return out
    return None


def current(measurement: str, raw: object) -> bool:
    """A stored ``measurement`` with this stamp (None: unstamped) was made
    under every rule set it uses as they are now. A version other than
    today's (older, or newer from a rolled-back deploy) and a stamp that is
    not one are not."""
    versions = {} if raw is None else parse(raw)
    if versions is None:
        return False
    matter_on, para_on = _bits(measurement)
    if _text_bit(measurement) and (
        versions.get("t") != _text.RULES_VERSION or versions.get("b") != bounds_tag()
    ):
        return False
    if _quote_bit(measurement) and versions.get("q") != _quotes.RULES_VERSION:
        return False
    if matter_on and _matter.RULES_VERSION != versions.get("m", _matter.UNSTAMPED_RULES_VERSION):
        return False
    return not para_on or _paragraphs.RULES_VERSION == versions.get(
        "p", _paragraphs.UNSTAMPED_RULES_VERSION
    )
