"""Pin independent review materials and preserve cross-skill lineage."""
import sqlalchemy as sa
from alembic import op

revision = "0019_cross_skill_reviews"
down_revision = "0018_listening_tutorial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "skill_reviews",
        sa.Column("review_id", sa.String(64), sa.ForeignKey("review_items.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("learner_id", sa.String(64), nullable=False),
        sa.Column("skill", sa.String(16), nullable=False),
        sa.Column("competency", sa.String(128), nullable=False),
        sa.Column("cause", sa.String(256), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("occasion_id", sa.String(64), nullable=False),
        sa.Column("origin_refs", sa.JSON(), nullable=False),
        sa.Column("previous_review_id", sa.String(64), sa.ForeignKey("review_items.id", ondelete="RESTRICT")),
        sa.Column("material_key", sa.String(128)),
        sa.Column("material", sa.JSON()),
        sa.Column("response", sa.JSON()),
        sa.Column("remediation_answer", sa.Text()),
        sa.Column("remediation_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("learner_id", "material_key", name="uq_skill_review_exposure"),
    )


def downgrade() -> None:
    op.drop_table("skill_reviews")
