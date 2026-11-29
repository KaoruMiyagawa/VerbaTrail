"""Persist adaptive study decisions and execution evidence."""
import sqlalchemy as sa
from alembic import op

revision = "0020_adaptive_study"
down_revision = "0019_cross_skill_reviews"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "adaptive_study_decisions",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("learner_id", sa.String(64), nullable=False),
        sa.Column("request_key", sa.String(64), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("minutes", sa.Integer(), nullable=False),
        sa.Column("allow_model", sa.Boolean(), nullable=False),
        sa.Column("state", sa.String(24), nullable=False),
        sa.Column("mode", sa.String(16), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("candidates", sa.JSON(), nullable=False),
        sa.Column("selected_id", sa.String(64)),
        sa.Column("action_id", sa.String(64)),
        sa.Column("execution", sa.JSON()),
        sa.Column("result", sa.JSON()),
        sa.Column("model_audit", sa.JSON(), nullable=False),
        sa.Column("charged_tokens", sa.Integer(), nullable=False),
        sa.UniqueConstraint("learner_id", "request_key", name="uq_adaptive_study_request"),
        sa.UniqueConstraint("learner_id", "ordinal", name="uq_adaptive_study_ordinal"),
    )
    op.create_index("ix_adaptive_study_decisions_learner_id", "adaptive_study_decisions", ["learner_id"])


def downgrade() -> None:
    op.drop_index("ix_adaptive_study_decisions_learner_id", table_name="adaptive_study_decisions")
    op.drop_table("adaptive_study_decisions")
