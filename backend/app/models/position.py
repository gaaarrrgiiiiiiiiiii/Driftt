from sqlalchemy import CheckConstraint, Column, DateTime, ForeignKey, Numeric, String, func
from sqlalchemy.dialects.postgresql import UUID

from app.database import Base


class Position(Base):
    __tablename__ = "positions"
    __table_args__ = (
        CheckConstraint("invested > 0 AND shares > 0", name="ck_positions_positive"),
    )

    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    symbol = Column(String, primary_key=True, index=True)
    invested = Column(Numeric(16, 2), nullable=False)
    shares = Column(Numeric(28, 12), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
