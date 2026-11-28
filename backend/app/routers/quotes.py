from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user
from app.database import get_db
from app.models.snapshot import Snapshot

router = APIRouter()


@router.get("/{symbol}", dependencies=[Depends(get_current_user)])
async def get_quote(symbol: str, db: AsyncSession = Depends(get_db)):
    symbol = symbol.upper().removesuffix(".NS") + ".NS"
    quote = await db.scalar(
        select(Snapshot).where(Snapshot.symbol == symbol)
        .order_by(Snapshot.observed_at.desc().nulls_last(), Snapshot.fetched_at.desc(), Snapshot.id.desc())
        .limit(1)
    )
    observed_at = quote.observed_at if quote else None
    return {
        "symbol": symbol,
        "price": quote.price if quote else None,
        "conflict": quote.conflict_flag if quote else False,
        "observed_at": observed_at,
        "data_age_seconds": max(0, int((datetime.now(timezone.utc) - observed_at).total_seconds()))
        if observed_at else None,
    }
