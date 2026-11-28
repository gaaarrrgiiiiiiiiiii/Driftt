"""Scope thesis events and demo cursors."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "004_event_access"
down_revision = "003_positions"
branch_labels = None
depends_on = None

DEFAULT_SESSION = "00000000-0000-0000-0000-00000000000a"
DAY = "DATE(occurred_at AT TIME ZONE 'Asia/Kolkata')"


def upgrade():
    op.add_column("events", sa.Column(
        "watchlist_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("watchlists.id", ondelete="CASCADE")
    ))
    op.execute("DROP INDEX ix_events_symbol_type_day")
    op.execute(f"CREATE UNIQUE INDEX ix_events_symbol_type_day ON events (symbol, event_type, {DAY}) WHERE watchlist_id IS NULL")
    op.execute(f"CREATE UNIQUE INDEX ix_events_watchlist_symbol_type_day ON events (watchlist_id, symbol, event_type, {DAY}) WHERE watchlist_id IS NOT NULL")
    op.add_column("seen_cursors", sa.Column(
        "session_id", postgresql.UUID(as_uuid=True), nullable=False, server_default=DEFAULT_SESSION
    ))
    op.drop_constraint("seen_cursors_pkey", "seen_cursors", type_="primary")
    op.create_primary_key("seen_cursors_pkey", "seen_cursors", ["user_id", "watchlist_id", "session_id"])


def downgrade():
    op.execute(f"DELETE FROM seen_cursors WHERE session_id <> '{DEFAULT_SESSION}'")
    op.drop_constraint("seen_cursors_pkey", "seen_cursors", type_="primary")
    op.create_primary_key("seen_cursors_pkey", "seen_cursors", ["user_id", "watchlist_id"])
    op.drop_column("seen_cursors", "session_id")
    op.execute("DELETE FROM events WHERE watchlist_id IS NOT NULL")
    op.execute("DROP INDEX ix_events_watchlist_symbol_type_day")
    op.execute("DROP INDEX ix_events_symbol_type_day")
    op.drop_column("events", "watchlist_id")
    op.execute(f"CREATE UNIQUE INDEX ix_events_symbol_type_day ON events (symbol, event_type, {DAY})")
