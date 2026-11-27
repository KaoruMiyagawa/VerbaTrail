"""Add candidate semantic feedback without rewriting formal Writing records."""

import sqlalchemy as sa
from alembic import op

revision = "0017_writing_evaluation"
down_revision = "0016_writing_transfer"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "assessment_writing_evaluations",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("submission_id", sa.String(64), sa.ForeignKey("assessment_writing_submissions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("stage", sa.String(16), nullable=False),
        sa.Column("source_sha256", sa.String(64), nullable=False),
        sa.Column("reserved_tokens", sa.Integer(), nullable=False),
        sa.Column("recover_after", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("failure", sa.String(40)),
        sa.Column("result", sa.JSON()),
        sa.Column("model_call_id", sa.String(64), sa.ForeignKey("model_calls.id", ondelete="RESTRICT")),
        sa.UniqueConstraint("submission_id", "stage", name="uq_writing_evaluation_stage"),
        sa.UniqueConstraint("model_call_id", name="uq_writing_evaluation_model_call"),
        sa.CheckConstraint("stage IN ('revision', 'transfer')", name="ck_writing_evaluation_stage"),
        sa.CheckConstraint("reserved_tokens > 0", name="ck_writing_evaluation_reservation"),
        sa.CheckConstraint("completed_at IS NOT NULL OR (result IS NULL AND failure IS NULL AND model_call_id IS NULL)",
                           name="ck_writing_evaluation_pending"),
        sa.CheckConstraint("completed_at IS NULL OR ((result IS NULL) != (failure IS NULL))",
                           name="ck_writing_evaluation_final"),
    )


def downgrade() -> None:
    op.drop_table("assessment_writing_evaluations")
