"""Compare the source and list counters with this folder's ``key.json``.

    PYTHONPATH=. .venv/bin/python -m validation.habit_answer_key.cited_blind2.run

The same comparison as ``cited_blind.run``, on the second blind set.
"""

import json
from pathlib import Path

from validation.habit_answer_key.cited_blind import run

HERE = Path(__file__).parent
KEYS = json.loads((HERE / "key.json").read_text())

if __name__ == "__main__":
    run.main(HERE)
