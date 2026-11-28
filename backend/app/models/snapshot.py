from sqlalchemy import Column, BigInteger, String, Numeric, Boolean, DateTime, Integer, Index
from app.database import Base


class Snapshot(Base):
    """
    Append-only raw quote log. Never UPDATE or DELETE rows.
    Every ingestion tick writes a new row.
    """
    __tablename__ = "snapshots"
    __table_args__ = (Index("ix_snapshots_symbol_observed_at", "symbol", "observed_at"),)

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    symbol = Column(String, nullable=False, index=True)
    source = Column(String, nullable=False)            # 'yahoo' | 'nse'
    price = Column(Numeric, nullable=False)
    volume = Column(BigInteger, nullable=True)
    fetched_at = Column(DateTime(timezone=True), nullable=False, index=True)
    observed_at = Column(DateTime(timezone=True))
    market_open = Column(Boolean, default=True)
    data_age_seconds = Column(Integer, nullable=True)
    conflict_flag = Column(Boolean, default=False)
