"""milestone b rfq quote table

Revision ID: e7a1b2c3d4f5
Revises: d4e8a9c01f22
Create Date: 2026-12-15 13:20:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "e7a1b2c3d4f5"
down_revision: Union[str, Sequence[str], None] = "d4e8a9c01f22"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "pu_rfq_quote",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("req_line_id", sa.Integer(), sa.ForeignKey("pu_requisition_line.id", ondelete="CASCADE"), nullable=False),
        sa.Column("supplier_id", sa.Integer(), sa.ForeignKey("md_supplier.id"), nullable=False),
        sa.Column("quoted_price", sa.Numeric(16, 4), nullable=False, server_default="0"),
        sa.Column("lead_days", sa.Integer(), nullable=False, server_default="7"),
        sa.Column("status", sa.String(length=12), nullable=False, server_default="QUOTED"),
        sa.Column("remark", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_pu_rfq_quote_req_line_id", "pu_rfq_quote", ["req_line_id"])


def downgrade() -> None:
    op.drop_index("ix_pu_rfq_quote_req_line_id", table_name="pu_rfq_quote")
    op.drop_table("pu_rfq_quote")
