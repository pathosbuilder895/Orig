"""Every place that installs the spaCy model installs the pinned version.

``python -m spacy download en_core_web_sm`` takes whatever version is current,
which changes measured habits with no code change. The version is the one the
committed score snapshots were made with.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.config.test_flag_byte_identity import EN_CORE_WEB_SM_VERSION

REPO_ROOT = Path(__file__).resolve().parents[1]
WHEEL = (
    "https://github.com/explosion/spacy-models/releases/download/"
    f"en_core_web_sm-{EN_CORE_WEB_SM_VERSION}/"
    f"en_core_web_sm-{EN_CORE_WEB_SM_VERSION}-py3-none-any.whl"
)
# render.yaml is left out on purpose: merging a change to it redeploys the
# pilot by itself, so its pin ships as its own pull request. Add it here then.
INSTALLERS = [
    *sorted((REPO_ROOT / ".github" / "workflows").glob("*.yml")),
    REPO_ROOT / "Dockerfile.demo",
    REPO_ROOT / "start.sh",
]


@pytest.mark.parametrize("path", INSTALLERS, ids=lambda p: p.name)
def test_installs_only_the_pinned_model(path):
    code = [ln for ln in path.read_text().splitlines() if not ln.lstrip().startswith("#")]
    assert not [ln for ln in code if "spacy download" in ln]
    installs = [ln for ln in code if "spacy-models/releases" in ln]
    assert installs, f"{path.name} no longer installs the model; drop it from INSTALLERS"
    assert all(WHEEL in ln for ln in installs), installs
