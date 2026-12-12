"""add per-scope skill allow-lists to agent_presets

``allowed_skills`` now covers global skills only; project and extra skill
directories get their own allow-lists. NULL means every skill of that scope.

Revision ID: 20261212_scoped_allowed_skills
Revises: 20261013_http_traces_count
Create Date: 2026-12-12
"""

import sqlalchemy as sa
from alembic import op


revision = "20261212_scoped_allowed_skills"
down_revision = "20261013_http_traces_count"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("agent_presets") as batch_op:
        batch_op.add_column(sa.Column("allowed_project_skills", sa.JSON(), nullable=True))
        batch_op.add_column(sa.Column("allowed_extra_skills", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("agent_presets") as batch_op:
        batch_op.drop_column("allowed_extra_skills")
        batch_op.drop_column("allowed_project_skills")
