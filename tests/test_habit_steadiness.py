"""The side-by-side page's habit order comes from the committed study, unedited."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _builder():
    spec = importlib.util.spec_from_file_location("build_habit_steadiness", ROOT / "scripts" / "build_habit_steadiness.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_committed_file_matches_the_study():
    mod = _builder()
    assert mod.TARGET.read_text(encoding="utf-8") == mod.build(), "run scripts/build_habit_steadiness.py"


def test_every_study_feature_is_a_real_feature_code():
    from original.constants import ALL_FEATURE_CODES

    import csv

    mod = _builder()
    with mod.SOURCE.open(encoding="utf-8") as fh:
        codes = {r["feature_code"] for r in csv.DictReader(fh)}
    assert codes and codes <= set(ALL_FEATURE_CODES)
