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
from app.models.watchlist import Watchlist, WatchlistItem

router = APIRouter()

# Shares, fictional entry price, and four fictional daily prices per ticker.
DEMO_HOLDINGS = {
    "HDFCBANK.NS": (20, 1000, (995, 1012, 1008, 1025)),
    "INFY.NS": (12, 1500, (1510, 1480, 1465, 1475)),
    "IRCTC.NS": (15, 800, (810, 795, 829, 840)),
    "RELIANCE.NS": (10, 1400, (1380, 1435, 1445, 1475)),
    "TCS.NS": (8, 3000, (2990, 2970, 3015, 3030)),
    "ZOMATO.NS": (40, 300, (305, 293, 298, 290)),
}
DEMO_DATES = ("2026-09-01", "2026-09-02", "2026-09-03", "2026-09-04")


def value_position(invested, shares, price):
    if price is None:
        return {"market_value": None, "profit_loss": None, "return_pct": None}
    value = price * shares
    gain = value - invested
    return {
        "market_value": round(value, 2),
        "profit_loss": round(gain, 2),
        "return_pct": round(100 * gain / invested, 2),
    }


def portfolio_totals(positions):
    priced = [position for position in positions if position["market_value"] is not None]
    return {
        "total_invested": sum(position["invested"] for position in positions),
        "priced_count": len(priced),
        "market_value": sum(position["market_value"] for position in priced) if priced else None,
        "profit_loss": sum(position["profit_loss"] for position in priced) if priced else None,
    }


async def get_demo_portfolio(db, user_id):
    symbols = await db.scalars(
        select(WatchlistItem.symbol).join(Watchlist)
        .where(Watchlist.user_id == user_id, WatchlistItem.symbol.in_(DEMO_HOLDINGS))
        .distinct().order_by(WatchlistItem.symbol)
    )
    positions = []
    for symbol in symbols:
        shares, entry_price, prices = DEMO_HOLDINGS[symbol]
        invested = shares * Decimal(entry_price)
        history = [
            {"date": day, **value_position(invested, shares, Decimal(price))}
            for day, price in zip(DEMO_DATES, prices)
        ]
        positions.append({
            "symbol": symbol,
            "invested": invested,
            "shares": shares,
            **value_position(invested, shares, Decimal(prices[-1])),
            "history": history,
        })
    return {"demo": True, "positions": positions, **portfolio_totals(positions)}


@router.get("/")
async def get_portfolio(
    response: Response,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    response.headers["Cache-Control"] = "private, no-store"
    if user.email == settings.demo_user_email:
        return await get_demo_portfolio(db, user.id)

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
                points.append({
                    "date": day,
                    **value_position(position.invested, position.shares, daily_quote.price),
                })
        result.append({
            "symbol": position.symbol,
            "invested": position.invested,
            "shares": position.shares,
            "tracked_since": tracked_day,
            "quote_at": quote.observed_at if quote else None,
            "quote_conflict": quote.conflict_flag if quote else False,
            **value_position(position.invested, position.shares, quote.price if quote else None),
            "history": points,
        })

    return {"demo": False, "positions": result, **portfolio_totals(result)}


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
