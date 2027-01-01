"""next time: one goal carried to the student's next paper

Additive only: three nullable columns on ``bluebook_submissions``, each a small
JSON object with one writer. ``next_goal`` is the goal a teacher leaves with a
marked paper, ``goal_tried`` the stretch of a later paper its student chose,
``goal_answer`` the teacher's yes / partly / not yet. The sealed text is never
written. On the submission row, so deletion and the off-box backup cover them.

Revision ID: b6e4d2a8c1f7
Revises: d7f1b3a9c2e4
Create Date: 2027-01-01
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "b6e4d2a8c1f7"
down_revision: str | None = "d7f1b3a9c2e4"
branch_labels = None
depends_on = None

_COLUMNS = ("next_goal", "goal_tried", "goal_answer")


def upgrade() -> None:
    for col in _COLUMNS:
        op.add_column("bluebook_submissions", sa.Column(col, sa.Text(), nullable=True))


def downgrade() -> None:
    for col in reversed(_COLUMNS):
        op.drop_column("bluebook_submissions", col)
