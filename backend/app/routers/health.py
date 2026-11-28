import asyncio
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Response
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError

from app.core.market_hours import IST, NSE_HOLIDAYS, is_market_open, market_schedule
from app.database import AsyncSessionLocal
from app.models.snapshot import Snapshot

router = APIRouter()


@router.get("/")
async def health():
    now = datetime.now(IST)
    session = market_schedule(now.date())
    return {
        "status": "ok",
        "market_open": is_market_open(now),
        "market_session_ist": [t.strftime("%H:%M") for t in session] if session else None,
        "market_calendar_published": now.year in NSE_HOLIDAYS,
    }


@router.get("/ready")
async def ready(response: Response):
    async def check_database():
        async with AsyncSessionLocal() as db:
            await db.execute(text("SELECT 1 FROM positions LIMIT 1"))
            recent = await db.execute(
                select(Snapshot.observed_at, Snapshot.fetched_at)
                .where(
                    Snapshot.fetched_at >= datetime.now(timezone.utc) - timedelta(days=7),
                    Snapshot.observed_at.is_not(None),
                )
                .order_by(Snapshot.fetched_at.desc())
                .limit(1)
            )
            return recent.first()

    try:
        quote = await asyncio.wait_for(check_database(), timeout=3)
    except (SQLAlchemyError, asyncio.TimeoutError, OSError):
        response.status_code = 503
        return {"status": "unavailable", "database": "unavailable"}
    return {
        "status": "ok",
        "database": "ok",
        "last_quote_observed_at": quote.observed_at if quote else None,
        "last_quote_collected_at": quote.fetched_at if quote else None,
    }
