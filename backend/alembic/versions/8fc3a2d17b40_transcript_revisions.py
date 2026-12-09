"""add transcript revision history

Revision ID: 8fc3a2d17b40
Revises: 651ace2e9ae2
Create Date: 2026-12-09 12:13:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "8fc3a2d17b40"
down_revision: Union[str, None] = "651ace2e9ae2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "meetings",
        sa.Column("current_transcript_revision", sa.Integer(), server_default="0", nullable=False),
    )
    op.create_table(
        "transcript_revisions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("meeting_id", sa.String(length=36), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("segments", sa.JSON(), nullable=False),
        sa.Column("edited_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["edited_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["meeting_id"], ["meetings.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("meeting_id", "version"),
    )
    op.create_index(
        op.f("ix_transcript_revisions_meeting_id"),
        "transcript_revisions",
        ["meeting_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_transcript_revisions_meeting_id"), table_name="transcript_revisions")
    op.drop_table("transcript_revisions")
    op.drop_column("meetings", "current_transcript_revision")
