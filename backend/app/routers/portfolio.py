from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.deps import get_current_user
from app.core.market_hours import IST
from app.database import get_db
from app.models.position import Position
from app.models.snapshot import Snapshot
from app.models.user import User

router = APIRouter()


def value_position(position, price):
    if price is None:
        return {"market_value": None, "profit_loss": None, "return_pct": None}
    value = price * position.shares
    gain = value - position.invested
    return {
        "market_value": round(value, 2),
        "profit_loss": round(gain, 2),
        "return_pct": round(100 * gain / position.invested, 2),
    }


@router.get("/")
async def get_portfolio(
    response: Response,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    response.headers["Cache-Control"] = "private, no-store"
    if user.email == settings.demo_user_email:
        return {"demo": True, "positions": []}

    positions = (await db.scalars(
        select(Position).where(Position.user_id == user.id).order_by(Position.symbol)
    )).all()
    if not positions:
        return {"demo": False, "positions": []}

    now = datetime.now(timezone.utc)
    today = now.astimezone(IST).date()
    first_day = today - timedelta(days=89)
    market_day = func.date(func.timezone("Asia/Kolkata", Snapshot.observed_at))
    symbols = [position.symbol for position in positions]
    usable = (
        Snapshot.symbol.in_(symbols),
        Snapshot.observed_at <= now,
        Snapshot.price > 0,
    )
    latest = (await db.scalars(
        select(Snapshot).where(*usable).distinct(Snapshot.symbol).order_by(
            Snapshot.symbol, Snapshot.observed_at.desc(), Snapshot.id.desc()
        )
    )).all()
    daily = (await db.scalars(
        select(Snapshot).where(*usable, market_day >= first_day)
        .distinct(Snapshot.symbol, market_day)
        .order_by(Snapshot.symbol, market_day, Snapshot.observed_at.desc(), Snapshot.id.desc())
    )).all()
    latest_by_symbol = {quote.symbol: quote for quote in latest}
    daily_by_symbol = {}
    for quote in daily:
        daily_by_symbol.setdefault(quote.symbol, []).append(quote)

    result = []
    for position in positions:
        tracked_day = position.created_at.astimezone(IST).date()
        quote = latest_by_symbol.get(position.symbol)
        points = []
        for daily_quote in daily_by_symbol.get(position.symbol, []):
            day = daily_quote.observed_at.astimezone(IST).date()
            if day >= tracked_day:
                points.append({"date": day, **value_position(position, daily_quote.price)})
        result.append({
            "symbol": position.symbol,
            "invested": position.invested,
            "shares": position.shares,
            "tracked_since": tracked_day,
            "quote_at": quote.observed_at if quote else None,
            "quote_conflict": quote.conflict_flag if quote else False,
            **value_position(position, quote.price if quote else None),
            "history": points,
        })

    priced = [item for item in result if item["market_value"] is not None]
    return {
        "demo": False,
        "positions": result,
        "total_invested": sum((position.invested for position in positions), Decimal(0)),
        "priced_count": len(priced),
        "market_value": sum(item["market_value"] for item in priced) if priced else None,
        "profit_loss": sum(item["profit_loss"] for item in priced) if priced else None,
    }


@router.delete("/{symbol}", status_code=204)
async def remove_position(
    symbol: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if user.email == settings.demo_user_email:
        raise HTTPException(status_code=404, detail="Holding not found")
    result = await db.execute(
        delete(Position)
        .where(Position.user_id == user.id, Position.symbol == symbol.upper())
        .returning(Position.symbol)
    )
    if result.scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="Holding not found")
    await db.commit()
