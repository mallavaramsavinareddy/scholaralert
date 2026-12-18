"""Add is_auto_generated flag to scholarship_eligibility_rules to preserve custom admin rules.

Revision ID: 0003_rule_source_flag
Revises: 0002_otp_lockout
Create Date: 2026-12-18
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0003_rule_source_flag"
down_revision: Union[str, None] = "0002_otp_lockout"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "scholarship_eligibility_rules",
        sa.Column("is_auto_generated", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )


def downgrade() -> None:
    op.drop_column("scholarship_eligibility_rules", "is_auto_generated")
