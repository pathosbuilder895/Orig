"""teacher_verdicts: a teacher's own call on one analysis

Additive only: one new table, nothing existing is altered. One row per analysis
(full scoped student id + submission id): the teacher's choice on Writing State
("looks_fine" or "conversation"), what they found after a conversation, and the
tool's reading as the server logged it at scoring time. No paper text and no
free-text note. Never shown to students and never read by scoring. Deleted with
the student's data.

Revision ID: d7f1b3a9c2e4
Revises: b9d3f1a7c5e2
Create Date: 2026-12-10
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "d7f1b3a9c2e4"
down_revision: str | None = "b9d3f1a7c5e2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "teacher_verdicts",
        sa.Column("verdict_key", sa.Text(), nullable=False),
        sa.Column("student_id", sa.Text(), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=True),
        sa.Column("submission_id", sa.Text(), nullable=False),
        sa.Column("choice", sa.Text(), nullable=False),
        sa.Column("outcome", sa.Text(), nullable=True),
        sa.Column("shown_action", sa.Text(), nullable=True),
        sa.Column("tool_action", sa.Text(), nullable=True),
        sa.Column("tool_deviation", sa.Float(), nullable=True),
        sa.Column("baseline_papers", sa.Integer(), nullable=True),
        sa.Column("collections_submission", sa.Text(), nullable=True),
        sa.Column("teacher_id", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("verdict_key", name=op.f("pk_teacher_verdicts")),
    )
    op.create_index(op.f("ix_teacher_verdicts_student_id"), "teacher_verdicts", ["student_id"])
    op.create_index(op.f("ix_teacher_verdicts_tenant_id"), "teacher_verdicts", ["tenant_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_teacher_verdicts_tenant_id"), table_name="teacher_verdicts")
    op.drop_index(op.f("ix_teacher_verdicts_student_id"), table_name="teacher_verdicts")
    op.drop_table("teacher_verdicts")
