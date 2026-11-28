from sqlalchemy import Column, BigInteger, String, Numeric, Boolean, DateTime, Text, ForeignKey, and_, or_
from sqlalchemy.dialects.postgresql import UUID
from app.database import Base


class Event(Base):
    """
    Append-only scored change events.
    Daily deduplication applies separately to market events and watchlist events.
    """
    __tablename__ = "events"

    seq = Column(BigInteger, primary_key=True, autoincrement=True)
    symbol = Column(String, nullable=False, index=True)
    watchlist_id = Column(UUID(as_uuid=True), ForeignKey("watchlists.id", ondelete="CASCADE"))
    event_type = Column(String, nullable=False)
    # 'price_spike' | 'volume_surge' | 'volatility_breakout' | 'thesis_crossed'

    materiality_score = Column(Numeric, nullable=False)
    z_score = Column(Numeric, nullable=True)
    volume_ratio = Column(Numeric, nullable=True)
    price_at_event = Column(Numeric, nullable=False)
    price_baseline = Column(Numeric, nullable=True)
    explanation = Column(Text, nullable=True)          # optional LLM one-liner

    occurred_at = Column(DateTime(timezone=True), nullable=False, index=True)
    updated_at = Column(DateTime(timezone=True), nullable=True)
    data_fresh = Column(Boolean, default=True)
    source_conflict = Column(Boolean, default=False)

    # Bug 3 fix: conflict prices stored on the event row so UI can show both
    # values without a separate join. NULL when sources agreed.
    yahoo_price = Column(Numeric, nullable=True)
    nse_price = Column(Numeric, nullable=True)
    divergence_pct = Column(Numeric, nullable=True)
    preferred_source = Column(String, nullable=True)   # 'yahoo' | 'nse'

    @classmethod
    def shared_market_event(cls):
        return and_(cls.watchlist_id.is_(None), cls.event_type != "thesis_crossed")

    @classmethod
    def visible_to_watchlist(cls, watchlist_id):
        return or_(cls.shared_market_event(), cls.watchlist_id == watchlist_id)
