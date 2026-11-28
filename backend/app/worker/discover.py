from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, union
from app.models.position import Position
from app.models.watchlist import WatchlistItem


async def get_active_symbols(db: AsyncSession) -> list[str]:
    """
    Dynamically discover all symbols in active user watchlists.
    Replaces any hardcoded symbol lists.
    """
    result = await db.execute(
        union(select(WatchlistItem.symbol), select(Position.symbol))
    )
    return [row[0] for row in result.all()]
