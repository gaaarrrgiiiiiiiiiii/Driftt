"""Correct market events dated by collection time."""

from alembic import op

revision = "005_event_observation_dates"
down_revision = "004_event_access"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        WITH matched AS (
            SELECT DISTINCT ON (e.seq)
                e.seq, e.symbol, e.event_type, s.observed_at,
                DATE(s.observed_at AT TIME ZONE 'Asia/Kolkata') AS observed_day
            FROM events e
            JOIN snapshots s ON s.symbol = e.symbol
                AND s.fetched_at = e.occurred_at AND s.price = e.price_at_event
            WHERE e.watchlist_id IS NULL
                AND e.data_fresh IS FALSE
                AND s.observed_at < s.fetched_at
                AND DATE(s.observed_at AT TIME ZONE 'Asia/Kolkata') <
                    DATE(s.fetched_at AT TIME ZONE 'Asia/Kolkata')
            ORDER BY e.seq, s.observed_at DESC, s.id DESC
        ), ranked AS (
            SELECT *, ROW_NUMBER() OVER (
                PARTITION BY symbol, event_type, observed_day ORDER BY seq
            ) AS daily_rank
            FROM matched
        )
        UPDATE events e
        SET occurred_at = r.observed_at
        FROM ranked r
        WHERE e.seq = r.seq AND r.daily_rank = 1
            AND NOT EXISTS (
                SELECT 1 FROM events existing
                WHERE existing.watchlist_id IS NULL
                    AND existing.symbol = r.symbol AND existing.event_type = r.event_type
                    AND DATE(existing.occurred_at AT TIME ZONE 'Asia/Kolkata') = r.observed_day
            )
    """)


def downgrade() -> None:
    # This data correction leaves the schema and recorded observations unchanged.
    pass
