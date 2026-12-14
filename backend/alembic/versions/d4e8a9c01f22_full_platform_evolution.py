"""v1.2 to v3.0 full platform evolution schema

Revision ID: d4e8a9c01f22
Revises: c9f4e2a17b88
Create Date: 2026-12-14 22:55:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "d4e8a9c01f22"
down_revision: Union[str, Sequence[str], None] = "c9f4e2a17b88"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("md_material") as b:
        b.add_column(sa.Column("ext_json", sa.Text(), nullable=False, server_default="{}"))
    with op.batch_alter_table("md_bom_line") as b:
        b.add_column(sa.Column("stage", sa.String(length=40), nullable=False, server_default=""))
    with op.batch_alter_table("so_order") as b:
        b.add_column(sa.Column("ext_json", sa.Text(), nullable=False, server_default="{}"))
    with op.batch_alter_table("mf_work_order") as b:
        b.add_column(sa.Column("ext_json", sa.Text(), nullable=False, server_default="{}"))
    with op.batch_alter_table("inv_txn") as b:
        b.add_column(sa.Column("erp_sync_status", sa.String(length=12), nullable=False, server_default="PENDING"))
        b.add_column(sa.Column("erp_voucher_no", sa.String(length=40), nullable=False, server_default=""))
        b.add_column(sa.Column("erp_synced_at", sa.DateTime(), nullable=True))

    op.create_table(
        "dl_machine_serial",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("sn_code", sa.String(length=50), nullable=False, unique=True),
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("so_order.id"), nullable=False),
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("md_material.id"), nullable=False),
        sa.Column("customer", sa.String(length=100), nullable=False, server_default=""),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="IN_STOCK"),
        sa.Column("manufactured_date", sa.Date(), nullable=False),
        sa.Column("warranty_until", sa.Date(), nullable=True),
        sa.Column("genealogy_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("remark", sa.String(length=300), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_dl_machine_serial_sn_code", "dl_machine_serial", ["sn_code"], unique=True)
    op.create_index("ix_dl_machine_serial_order_id", "dl_machine_serial", ["order_id"])

    op.create_table(
        "sys_custom_field",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("entity_type", sa.String(length=20), nullable=False),
        sa.Column("field_key", sa.String(length=40), nullable=False),
        sa.Column("field_label", sa.String(length=60), nullable=False),
        sa.Column("field_type", sa.String(length=16), nullable=False, server_default="TEXT"),
        sa.Column("options", sa.String(length=300), nullable=False, server_default=""),
        sa.Column("required", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("entity_type", "field_key"),
    )
    op.create_index("ix_sys_custom_field_entity_type", "sys_custom_field", ["entity_type"])


def downgrade() -> None:
    op.drop_index("ix_sys_custom_field_entity_type", table_name="sys_custom_field")
    op.drop_table("sys_custom_field")
    op.drop_index("ix_dl_machine_serial_order_id", table_name="dl_machine_serial")
    op.drop_index("ix_dl_machine_serial_sn_code", table_name="dl_machine_serial")
    op.drop_table("dl_machine_serial")
    with op.batch_alter_table("inv_txn") as b:
        b.drop_column("erp_synced_at")
        b.drop_column("erp_voucher_no")
        b.drop_column("erp_sync_status")
    with op.batch_alter_table("mf_work_order") as b:
        b.drop_column("ext_json")
    with op.batch_alter_table("so_order") as b:
        b.drop_column("ext_json")
    with op.batch_alter_table("md_bom_line") as b:
        b.drop_column("stage")
    with op.batch_alter_table("md_material") as b:
        b.drop_column("ext_json")
