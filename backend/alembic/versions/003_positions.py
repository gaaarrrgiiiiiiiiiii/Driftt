"""Track private positions and reliable quote observation times."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "003_positions"
down_revision = "002_daily_summaries"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "positions",
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("symbol", sa.String(), primary_key=True),
        sa.Column("invested", sa.Numeric(16, 2), nullable=False),
        sa.Column("shares", sa.Numeric(28, 12), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("invested > 0 AND shares > 0", name="ck_positions_positive"),
    )
    op.create_index("ix_positions_symbol", "positions", ["symbol"])
    op.add_column("snapshots", sa.Column("observed_at", sa.DateTime(timezone=True)))
    op.create_index("ix_snapshots_symbol_observed_at", "snapshots", ["symbol", "observed_at"])


def downgrade():
    op.drop_index("ix_snapshots_symbol_observed_at", table_name="snapshots")
    op.drop_column("snapshots", "observed_at")
    op.drop_table("positions")
