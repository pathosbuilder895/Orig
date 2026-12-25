"""The language model's version is fixed wherever it is installed.

``python -m spacy download`` takes whatever version is newest that day. A new
version can tag words differently, and every count that reads those tags would
change without a line of our code changing.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

_UNPINNED = re.compile(r"spacy(?:[\"',\s]+)download|spacy\.cli\.download")


def _install_files() -> list[Path]:
    """Everything that builds or starts a server or a CI job."""
    found = [ROOT / "render.yaml", ROOT / "Makefile"]
    for pattern in (
        "*.sh",
        "Dockerfile*",
        "requirements*.txt",
        "scripts/*.sh",
        "deploy/**/*",
        ".github/**/*.yml",
        ".github/**/*.yaml",
    ):
        found += [p for p in ROOT.glob(pattern) if p.is_file()]
    return found


def _installs_unpinned(text: str) -> bool:
    lines = (line for line in text.splitlines() if not line.lstrip().startswith("#"))
    return any(_UNPINNED.search(line) for line in lines)


def test_no_file_installs_an_unpinned_language_model():
    unpinned = {
        str(p.relative_to(ROOT)) for p in _install_files() if _installs_unpinned(p.read_text())
    }
    assert unpinned == set()


@pytest.mark.parametrize(
    "line,unpinned",
    [
        ("run: python -m spacy download en_core_web_sm", True),
        ('RUN ["python", "-m", "spacy", "download", "en_core_web_sm"]', True),
        ("# python -m spacy download resolves whatever is newest", False),
        ("pip install https://x/en_core_web_sm-3.8.0-py3-none-any.whl", False),
    ],
)
def test_the_scan_can_tell(line, unpinned):
    assert _installs_unpinned(line) is unpinned
