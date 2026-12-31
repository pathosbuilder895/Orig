"""bluebook_marked_papers: a teacher's hand-marked pages for one paper

Additive only: one new table, nothing existing is altered. One row per
submission: a PDF of that student's own pages with the teacher's pen marks,
cut out of the marked class PDF. Shown to the student only after results are
released, never read by scoring, deleted with the student's data.

Revision ID: e6b2d8f4a1c7
Revises: d7f1b3a9c2e4
Create Date: 2026-12-31
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "e6b2d8f4a1c7"
down_revision: str | None = "d7f1b3a9c2e4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "bluebook_marked_papers",
        sa.Column("submission_id", sa.Text(), nullable=False),
        sa.Column("exam_id", sa.Text(), nullable=True),
        sa.Column("tenant_id", sa.Text(), nullable=True),
        sa.Column("student_id", sa.Text(), nullable=False),
        sa.Column("page_count", sa.Integer(), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("pdf", sa.LargeBinary(), nullable=False),
        sa.Column("uploaded_by", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("submission_id", name=op.f("pk_bluebook_marked_papers")),
    )
    op.create_index(
        op.f("ix_bluebook_marked_papers_student_id"), "bluebook_marked_papers", ["student_id"]
    )
    op.create_index(
        op.f("ix_bluebook_marked_papers_tenant_id"), "bluebook_marked_papers", ["tenant_id"]
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_bluebook_marked_papers_tenant_id"), table_name="bluebook_marked_papers")
    op.drop_index(op.f("ix_bluebook_marked_papers_student_id"), table_name="bluebook_marked_papers")
    op.drop_table("bluebook_marked_papers")
