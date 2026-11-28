"""
Main ingestion loop. Called by APScheduler every 60s.
Flow:
1. Symbol discovery from active watchlists
2. Ingest symbol with independent session (no shared state)
3. Fetch both sources (Yahoo + NSE), compute real ages, reconcile
4. Write immutable Snapshot
5. Session-level Welford update only on IST trading-date change
6. Score and store event with deduplication & in-place update for live events
7. Fire-and-forget LLM explanation follow-up
"""
import asyncio
import logging
import math
from datetime import datetime, timezone, timedelta
from sqlalchemy import func, select
import pytz

from app.database import AsyncSessionLocal
from app.models.snapshot import Snapshot
from app.models.baseline import Baseline
from app.models.event import Event
from app.models.watchlist import WatchlistItem
from app.engine import welford, scorer, thesis as thesis_engine, reconcile as rec_engine
from app.engine.explain import generate_explanation
from app.worker import yahoo, nse
from app.worker.discover import get_active_symbols
from app.core.market_hours import is_market_open
from app.core.symbols import provider_symbol
from app.config import settings
import redis.asyncio as aioredis
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)
redis_client = aioredis.from_url(settings.redis_url, socket_connect_timeout=1, socket_timeout=1)
IST = pytz.timezone("Asia/Kolkata")
STALE_THRESHOLD_SECONDS = 300
SYMBOL_LOCK_NAMESPACE = 7319842
EVENT_APPEND_LOCK = 7319843
INGESTION_RUN_LOCK = 7319844


def ist_trading_date():
    return datetime.now(IST).date()


def usable_quote(candidate):
    if not isinstance(candidate, dict):
        return None
    price = candidate.get("price")
    stamp = candidate.get("fetched_at")
    if (
        isinstance(price, (int, float)) and not isinstance(price, bool)
        and math.isfinite(price) and price > 0
        and isinstance(stamp, datetime) and stamp.utcoffset() is not None
    ):
        return candidate
    return None


async def score_and_store_event(
    db,
    symbol: str,
    result: rec_engine.ReconcileResult,
    prev_close: float,
    baseline: Baseline,
    fetched_at: datetime,
    data_age_seconds: int | None,
    volume: int,
    watchlist_id=None,
) -> int | None:
    """
    Dedup at write time (prevents event spam):
    Computes materiality for a market event or a single triggered watchlist.
    Reuses the event of the same type from that IST trading day, updating
       materiality for active events less than 30 minutes old.
    Otherwise adds a new Event row and returns its sequence.
    """
    thesis_just_crossed = watchlist_id is not None
    price_return = (float(result.price) - float(prev_close)) / float(prev_close) if prev_close > 0 else 0.0
    stddev = float(baseline.stddev_return or 0.0)
    is_stale = data_age_seconds is None or data_age_seconds > STALE_THRESHOLD_SECONDS

    breakdown = scorer.compute(
        price_return=price_return,
        stddev_return=stddev,
        current_volume=volume if not is_market_open() else 0,
        mean_volume=int(baseline.mean_volume or 1),
        thesis_crossed=thesis_just_crossed,
        is_conflict=result.conflict,
        is_stale=is_stale,
    )

    if breakdown.materiality_score < 15:
        return None

    # The unique index allows one event per symbol, event type and IST day.
    day_start = fetched_at.astimezone(IST).replace(hour=0, minute=0, second=0, microsecond=0)
    existing = await db.scalar(
        select(Event).where(
            Event.symbol == symbol,
            Event.watchlist_id == watchlist_id,
            Event.event_type == breakdown.event_type,
            Event.occurred_at >= day_start,
            Event.occurred_at < day_start + timedelta(days=1),
        )
    )
    if existing is not None:
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=30)
        if existing.occurred_at >= cutoff and not thesis_just_crossed:
            existing.materiality_score = max(float(existing.materiality_score), breakdown.materiality_score)
            existing.updated_at = datetime.now(timezone.utc)
        return None

    # Keep live event sequence allocation and commit in the same order so
    # an earlier sequence cannot become visible after a later catch-up cutoff.
    await db.execute(select(func.pg_advisory_xact_lock(EVENT_APPEND_LOCK)))
    new_event = Event(
        symbol=symbol,
        watchlist_id=watchlist_id,
        event_type=breakdown.event_type,
        materiality_score=breakdown.materiality_score,
        z_score=breakdown.z_score,
        volume_ratio=breakdown.volume_ratio,
        price_at_event=result.price,
        price_baseline=prev_close,
        occurred_at=fetched_at,
        data_fresh=not is_stale,
        source_conflict=result.conflict,
        yahoo_price=result.yahoo_price if result.conflict else None,
        nse_price=result.nse_price if result.conflict else None,
        divergence_pct=result.divergence_pct if result.conflict else None,
        preferred_source=result.preferred_source if result.conflict else None,
    )
    db.add(new_event)
    await db.flush()
    return new_event.seq


async def ingest_symbol(symbol: str) -> bool:
    """
    Ingest a single symbol with its own isolated async session.
    Returns whether a quote was stored successfully.
    """
    async with AsyncSessionLocal() as db:
        try:
            # 1. Fetch concurrently from both sources
            quote_symbol = provider_symbol(symbol)
            yahoo_result, nse_result = await asyncio.gather(
                yahoo.fetch_quote(quote_symbol),
                nse.fetch_quote(quote_symbol),
                return_exceptions=True,
            )
            for provider, result in (("Yahoo", yahoo_result), ("NSE", nse_result)):
                if isinstance(result, asyncio.CancelledError):
                    raise result
                if isinstance(result, Exception):
                    logger.warning("%s quote failed for %s", provider, symbol, exc_info=result)
            yahoo_data = usable_quote(yahoo_result)
            nse_data = usable_quote(nse_result)

            if not yahoo_data and not nse_data:
                return False  # Neither source supplied a quote.

            # 2. Reconcile both sources
            result = rec_engine.reconcile(
                yahoo_price=float(yahoo_data["price"]) if yahoo_data else None,
                yahoo_age_s=yahoo_data.get("data_age_seconds") if yahoo_data else None,
                nse_price=float(nse_data["price"]) if nse_data else None,
                nse_age_s=nse_data.get("data_age_seconds") if nse_data else None,
            )

            primary = nse_data if result.preferred_source == "nse" else yahoo_data
            data_age = result.data_age_seconds
            fetched_at = primary["fetched_at"]
            observed_at = fetched_at - timedelta(seconds=max(0, data_age)) if data_age is not None else None

            # Scheduled and manual sync can overlap for the same symbol.
            await db.execute(select(func.pg_advisory_xact_lock(SYMBOL_LOCK_NAMESPACE, func.hashtext(symbol))))
            previous_observation = await db.scalar(select(Snapshot.observed_at).where(
                Snapshot.symbol == symbol, Snapshot.observed_at.is_not(None)
            ).order_by(Snapshot.observed_at.desc()).limit(1))

            # Get or initialize baseline under the symbol lock.
            baseline = await db.get(Baseline, symbol)
            if not baseline:
                baseline = Baseline(symbol=symbol)
                db.add(baseline)
                await db.flush()

            prev_close = float(baseline.last_close) if baseline.last_close else None

            # 5. Write immutable snapshot
            vol = int(primary.get("volume") or 0)

            db.add(Snapshot(
                symbol=symbol,
                source=result.preferred_source or ("yahoo" if yahoo_data else "nse"),
                price=result.price,
                volume=vol,
                fetched_at=fetched_at,
                observed_at=observed_at,
                data_age_seconds=data_age,
                conflict_flag=result.conflict,
                market_open=is_market_open(),
            ))

            if observed_at is None or (previous_observation is not None and observed_at <= previous_observation):
                await db.commit()
                return True

            # 6. Session-level Welford update only on IST trading-date change
            today = ist_trading_date()
            if prev_close is not None and observed_at.astimezone(IST).date() == today and baseline.last_session_date != today:
                ret = (float(result.price) - float(prev_close)) / float(prev_close)
                ws = welford.from_db(baseline.session_count, baseline.mean_return, baseline.m2_return)
                ws = welford.update(ws, ret)
                baseline.session_count = ws.count
                baseline.mean_return = ws.mean
                baseline.m2_return = ws.m2
                baseline.stddev_return = ws.stddev
                baseline.last_session_date = today

                # Volume update EOD
                if not is_market_open():
                    n = ws.count
                    baseline.mean_volume = int(
                        (float(baseline.mean_volume or 0) * (n - 1) + vol) / n
                    )

            baseline.last_close = result.price
            db.add(baseline)

            created_event_seqs = []
            if prev_close is not None:
                inputs = dict(
                    db=db,
                    symbol=symbol,
                    result=result,
                    prev_close=prev_close,
                    baseline=baseline,
                    fetched_at=fetched_at,
                    data_age_seconds=data_age,
                    volume=vol,
                )
                created_event_seqs.append(await score_and_store_event(**inputs))
                if observed_at and observed_at.astimezone(IST).date() == today:
                    items = await db.scalars(select(WatchlistItem).where(
                        WatchlistItem.symbol == symbol, WatchlistItem.thesis_value.is_not(None)
                    ))
                    for item in items:
                        if thesis_engine.is_thesis_crossed(
                            float(result.price), prev_close, item.thesis_type,
                            float(item.thesis_value),
                            float(item.thesis_entry) if item.thesis_entry else None,
                        ):
                            created_event_seqs.append(await score_and_store_event(
                                **inputs, watchlist_id=item.watchlist_id
                            ))

            await db.commit()

            # Cache only committed quotes. Redis failure can degrade fast reads
            # without changing whether the snapshot was saved.
            try:
                await redis_client.setex(
                    f"quote:{symbol}", 60,
                    f"{result.price}|{int(result.conflict)}|{data_age or 0}",
                )
            except RedisError:
                logger.warning("could not cache quote for %s", symbol, exc_info=True)

            # 7. Follow-up: Fire-and-forget LLM explanation
            if settings.enable_llm:
                for seq in filter(None, created_event_seqs):
                    asyncio.create_task(generate_explanation(seq))
            return True

        except Exception:
            await db.rollback()
            logger.exception("ingestion failed: %s", symbol)
            return False


async def run_ingestion(force: bool = False) -> None:
    """Called by APScheduler every 60s during market hours, or on-demand with force=True."""
    if not force and not is_market_open():
        return

    async with AsyncSessionLocal() as db:
        # The lock stays held until all symbol tasks finish. Each of those
        # tasks opens its own session, so API workers can share one poll run.
        locked = await db.scalar(select(func.pg_try_advisory_xact_lock(INGESTION_RUN_LOCK)))
        if not locked:
            return
        symbols = await get_active_symbols(db)
        slots = asyncio.Semaphore(8)

        async def collect(symbol):
            async with slots:
                return await ingest_symbol(symbol)

        results = await asyncio.gather(*(collect(symbol) for symbol in symbols), return_exceptions=True)
        for symbol, result in zip(symbols, results):
            if isinstance(result, Exception):
                logger.error("scheduled ingestion failed for %s", symbol, exc_info=result)
        if symbols:
            logger.info(
                "scheduled ingestion stored quotes for %d/%d symbols",
                sum(result is True for result in results), len(symbols),
            )
