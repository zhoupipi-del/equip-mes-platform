"""platform routing operations table

Revision ID: c9f4e2a17b88
Revises: b6a91f8c2d44
Create Date: 2026-12-14 22:10:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "c9f4e2a17b88"
down_revision: Union[str, Sequence[str], None] = "b6a91f8c2d44"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "mf_work_order_op",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("work_order_id", sa.Integer(), sa.ForeignKey("mf_work_order.id", ondelete="CASCADE"), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("op_code", sa.String(length=30), nullable=False, server_default=""),
        sa.Column("op_name", sa.String(length=80), nullable=False),
        sa.Column("workstation", sa.String(length=60), nullable=False, server_default=""),
        sa.Column("std_hours", sa.Numeric(16, 4), nullable=False, server_default="0"),
        sa.Column("actual_hours", sa.Numeric(16, 4), nullable=False, server_default="0"),
        sa.Column("done_qty", sa.Numeric(16, 4), nullable=False, server_default="0"),
        sa.Column("status", sa.String(length=12), nullable=False, server_default="PENDING"),
        sa.Column("worker", sa.String(length=50), nullable=False, server_default=""),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("remark", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_mf_work_order_op_work_order_id", "mf_work_order_op", ["work_order_id"])


def downgrade() -> None:
    op.drop_index("ix_mf_work_order_op_work_order_id", table_name="mf_work_order_op")
    op.drop_table("mf_work_order_op")
