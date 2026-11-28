from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_owned_watchlist_id
from app.database import get_db
from app.models.event import Event
from app.models.watchlist import WatchlistItem
from app.routers.feed import event_to_dict

router = APIRouter()
PAGE_SIZE = 200


@router.get("/{watchlist_id}")
async def replay_events(
    from_seq: int = Query(0, ge=0, le=2**63 - 1),
    to_seq: int | None = Query(None, ge=0, le=2**63 - 1),
    latest: bool = Query(False),
    db: AsyncSession = Depends(get_db),
    watchlist_id: UUID = Depends(get_owned_watchlist_id),
):
    """Return a chronological page and a cursor for the requested direction."""
    symbols = select(WatchlistItem.symbol).where(WatchlistItem.watchlist_id == watchlist_id)
    query = select(Event).where(
        Event.symbol.in_(symbols), Event.visible_to_watchlist(watchlist_id), Event.seq >= from_seq
    )
    if to_seq is not None:
        query = query.where(Event.seq <= to_seq)

    order = Event.seq.desc() if latest else Event.seq.asc()
    rows = (await db.scalars(query.order_by(order).limit(PAGE_SIZE + 1))).all()
    page = list(rows[:PAGE_SIZE])
    has_more = len(rows) > PAGE_SIZE
    if latest:
        page.reverse()

    return {
        "events": [event_to_dict(event, missing_baseline=float(event.price_at_event)) for event in page],
        "next_from_seq": rows[PAGE_SIZE].seq if has_more and not latest else None,
        "next_to_seq": rows[PAGE_SIZE].seq if has_more and latest else None,
    }
