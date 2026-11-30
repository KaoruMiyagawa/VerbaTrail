"""Persist daily plan preferences, history and linked execution time."""
import sqlalchemy as sa
from alembic import op

revision = "0021_daily_study"
down_revision = "0020_adaptive_study"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("study_plan_preferences",
        sa.Column("learner_id", sa.String(64), primary_key=True),
        sa.Column("daily_minutes", sa.Integer(), nullable=False),
        sa.Column("preferred_skills", sa.JSON(), nullable=False),
        sa.Column("utc_offset_minutes", sa.Integer(), nullable=False),
        sa.Column("allow_model", sa.Boolean(), nullable=False))
    op.create_table("daily_study_plans",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("learner_id", sa.String(64), nullable=False),
        sa.Column("day", sa.String(10), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False))
    op.create_index("ix_daily_study_plan_learner_day", "daily_study_plans", ["learner_id", "day", "id"])
    op.create_table("daily_study_tasks",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("learner_id", sa.String(64), nullable=False),
        sa.Column("plan_id", sa.Integer(), sa.ForeignKey("daily_study_plans.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("candidate_id", sa.String(64), nullable=False),
        sa.Column("decision_id", sa.String(64), sa.ForeignKey("adaptive_study_decisions.id", ondelete="RESTRICT"), unique=True),
        sa.Column("candidate", sa.JSON(), nullable=False),
        sa.Column("assignment", sa.JSON()),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("time_by_day", sa.JSON(), nullable=False),
        sa.Column("started_day", sa.String(10), nullable=False),
        sa.Column("finished_day", sa.String(10)),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("result", sa.JSON()),
        sa.UniqueConstraint("learner_id", "candidate_id", name="uq_daily_task_learner_candidate"))
    op.create_index("ix_daily_study_tasks_learner_id", "daily_study_tasks", ["learner_id"])


def downgrade():
    op.drop_table("daily_study_tasks")
    op.drop_table("daily_study_plans")
    op.drop_table("study_plan_preferences")
