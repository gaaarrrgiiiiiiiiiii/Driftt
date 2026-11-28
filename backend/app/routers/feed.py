from datetime import datetime, timedelta, timezone
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from app.config import settings
from app.database import get_db
from app.core.deps import get_current_user, get_owned_watchlist_id, seen_session
from app.models.event import Event
from app.models.cursor import SeenCursor
from app.models.watchlist import Watchlist, WatchlistItem
from app.models.user import User
from app.engine.scorer import SENSITIVITY_THRESHOLDS

router = APIRouter()
FEED_LIMIT = 50


def event_to_dict(e: Event, *, missing_baseline: float = 0) -> dict:
    return {
        "seq": e.seq,
        "symbol": e.symbol,
        "event_type": e.event_type,
        "materiality_score": float(e.materiality_score),
        "z_score": float(e.z_score or 0),
        "volume_ratio": float(e.volume_ratio or 0),
        "price_at_event": float(e.price_at_event),
        "price_baseline": float(e.price_baseline or missing_baseline),
        "occurred_at": e.occurred_at.isoformat(),
        "data_fresh": e.data_fresh,
        "source_conflict": e.source_conflict,
        "explanation": e.explanation,
        # Bug 3 fix: conflict prices from event row — no join needed
        "yahoo_price": float(e.yahoo_price) if e.yahoo_price else None,
        "nse_price": float(e.nse_price) if e.nse_price else None,
        "divergence_pct": float(e.divergence_pct) if e.divergence_pct else None,
        "preferred_source": e.preferred_source,
    }


class MarkSeenRequest(BaseModel):
    through_seq: int = Field(ge=0, le=2**63 - 1)


def _watchlist_symbols(watchlist_id: UUID):
    return select(WatchlistItem.symbol).where(WatchlistItem.watchlist_id == watchlist_id)


def _range_start(range_name: str | None) -> datetime | None:
    now = datetime.now(timezone.utc)
    if range_name == "today":
        ist = timezone(timedelta(hours=5, minutes=30))
        midnight = now.astimezone(ist).replace(hour=0, minute=0, second=0, microsecond=0)
        return midnight.astimezone(timezone.utc)
    if range_name == "week":
        return now - timedelta(days=7)
    if range_name == "month":
        return now - timedelta(days=30)
    return None


async def _locked_cursor(db: AsyncSession, user_id: UUID, watchlist_id: UUID, session_id: UUID):
    # Lock the parent so cursor creation, acknowledgment and reset share a lock,
    # including when there is no cursor row yet.
    result = await db.execute(
        select(Watchlist.id)
        .where(Watchlist.id == watchlist_id, Watchlist.user_id == user_id)
        .with_for_update()
    )
    if result.scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="Watchlist not found")
    return await db.get(SeenCursor, (user_id, watchlist_id, session_id))


@router.get("/{watchlist_id}")
async def get_feed(
    sensitivity: str = Query("balanced"),
    range: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    watchlist_id: UUID = Depends(get_owned_watchlist_id),
    user: User = Depends(get_current_user),
    session_id: UUID = Depends(seen_session),
):
    symbols = _watchlist_symbols(watchlist_id)
    if not (await db.execute(symbols.limit(1))).first():
        return {"events": [], "last_seq": 0, "unseen_count": 0, "seen_through_seq": 0}

    scope = Event.visible_to_watchlist(watchlist_id)
    cursor = await db.get(SeenCursor, (user.id, watchlist_id, session_id))
    if cursor is None:
        cursor = await _locked_cursor(db, user.id, watchlist_id, session_id)
        if cursor is None:
            initial_seq = 0
            if user.email != settings.demo_user_email:
                initial_seq = await db.scalar(
                    select(func.max(Event.seq)).where(Event.symbol.in_(symbols), scope)
                ) or 0
            cursor = SeenCursor(user_id=user.id, watchlist_id=watchlist_id, session_id=session_id, last_seen_seq=initial_seq)
            db.add(cursor)
        await db.commit()

    last_seq = cursor.last_seen_seq
    threshold = SENSITIVITY_THRESHOLDS.get(sensitivity, 35)
    unseen = (
        Event.symbol.in_(symbols),
        scope,
        Event.seq > last_seq,
        Event.materiality_score >= threshold,
    )
    result = await db.execute(select(func.count(), func.max(Event.seq)).where(*unseen))
    unseen_count, cutoff = result.one()
    if cutoff is None:
        return {"events": [], "last_seq": last_seq, "unseen_count": 0, "seen_through_seq": last_seq}

    conditions = [*unseen, Event.seq <= cutoff]
    start = _range_start(range)
    if start is not None:
        conditions.append(Event.occurred_at >= start)

    events = (await db.scalars(
        select(Event)
        .where(*conditions)
        .order_by(Event.materiality_score.desc(), Event.seq.desc())
        .limit(FEED_LIMIT)
    )).all()

    return {
        "events": [event_to_dict(event) for event in events],
        "last_seq": max((event.seq for event in events), default=last_seq),
        "unseen_count": unseen_count,
        "seen_through_seq": cutoff,
    }


@router.post("/{watchlist_id}/seen")
async def mark_seen(
    request: MarkSeenRequest,
    db: AsyncSession = Depends(get_db),
    watchlist_id: UUID = Depends(get_owned_watchlist_id),
    user: User = Depends(get_current_user),
    session_id: UUID = Depends(seen_session),
):
    """Acknowledge the catch-up window returned by a previous feed request."""
    cursor = await _locked_cursor(db, user.id, watchlist_id, session_id)
    cutoff = await db.scalar(
        select(func.max(Event.seq)).where(
            Event.symbol.in_(_watchlist_symbols(watchlist_id)),
            Event.visible_to_watchlist(watchlist_id),
            Event.seq <= request.through_seq,
        )
    ) or 0
    if cursor is None:
        cursor = SeenCursor(user_id=user.id, watchlist_id=watchlist_id, session_id=session_id, last_seen_seq=cutoff)
        db.add(cursor)
    else:
        cursor.last_seen_seq = max(cursor.last_seen_seq, cutoff)
    await db.commit()
    return {"last_seen_seq": cursor.last_seen_seq}


@router.post("/{watchlist_id}/reset-seen")
async def reset_seen(
    db: AsyncSession = Depends(get_db),
    watchlist_id: UUID = Depends(get_owned_watchlist_id),
    user: User = Depends(get_current_user),
    session_id: UUID = Depends(seen_session),
):
    """Reset the cursor so earlier events can be reviewed again."""
    cursor = await _locked_cursor(db, user.id, watchlist_id, session_id)
    if cursor is None:
        db.add(SeenCursor(user_id=user.id, watchlist_id=watchlist_id, session_id=session_id, last_seen_seq=0))
    else:
        cursor.last_seen_seq = 0
    await db.commit()
    return {"last_seen_seq": 0}


@router.post("/{watchlist_id}/sync-real")
async def sync_real_data(
    db: AsyncSession = Depends(get_db),
    watchlist_id: UUID = Depends(get_owned_watchlist_id),
):
    """Fetch quotes and report which symbols were successfully stored."""
    import asyncio
    from app.worker.ingestion import ingest_symbol

    symbols = list(await db.scalars(_watchlist_symbols(watchlist_id).order_by(WatchlistItem.symbol)))
    await db.rollback()  # Release the request's connection before ingestion opens its own sessions.
    slots = asyncio.Semaphore(8)

    async def sync_symbol(symbol):
        async with slots:
            return await ingest_symbol(symbol)

    results = await asyncio.gather(*(sync_symbol(symbol) for symbol in symbols), return_exceptions=True)
    synced = [symbol for symbol, result in zip(symbols, results) if result is True]
    failed = [symbol for symbol, result in zip(symbols, results) if result is not True]

    status = "empty"
    if failed:
        status = "partial" if synced else "failed"
    elif synced:
        status = "synced"
    return {"status": status, "symbols": symbols, "synced_symbols": synced, "failed_symbols": failed}


@router.get("/{watchlist_id}/summary")
async def get_watchlist_summary(
    db: AsyncSession = Depends(get_db),
    watchlist_id: UUID = Depends(get_owned_watchlist_id),
):
    """Generate an AI executive market brief across the active watchlist events."""
    items_result = await db.execute(
        select(WatchlistItem.symbol).where(WatchlistItem.watchlist_id == watchlist_id)
    )
    symbols = [r[0] for r in items_result.all()]
    if not symbols:
        return {"summary": "No symbols currently monitored in this watchlist."}

    events_result = await db.execute(
        select(Event)
        .where(Event.symbol.in_(symbols), Event.visible_to_watchlist(watchlist_id))
        .order_by(Event.occurred_at.desc())
        .limit(10)
    )
    events = events_result.scalars().all()
    if not events:
        return {"summary": "All watched symbols are operating within normal baseline variance. No material anomalies detected."}

    from app.engine.explain import call_llm
    prompt = (
        "You are a concise financial risk analyst. Write a 2-sentence executive summary of the following recent watchlist events for an investor. "
        "Highlight significant percentage changes and thesis triggers. Be direct, professional, and omit fluff.\n\n"
    )
    for e in events[:5]:
        baseline = float(e.price_baseline) if e.price_baseline else float(e.price_at_event)
        pct = ((float(e.price_at_event) - baseline) / baseline) * 100 if baseline > 0 else 0
        prompt += f"- {e.symbol}: {e.event_type}, price ₹{float(e.price_at_event):,.2f} ({pct:+.2f}%), z-score {e.z_score}\n"

    try:
        summary_text = await call_llm(prompt)
        if not summary_text:
            top = events[0]
            summary_text = f"Top mover {top.symbol.replace('.NS', '')} shifted to ₹{float(top.price_at_event):,.2f} triggered by {top.event_type.replace('_', ' ')}. Total {len(events)} material events recorded across your portfolio."
        return {"summary": summary_text}
    except Exception:
        return {"summary": f"{len(events)} material events recorded across your portfolio. All systems actively monitoring."}
