import logging
from decimal import Decimal
from typing import Literal, Optional
from uuid import UUID
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete
from sqlalchemy.dialects.postgresql import insert
from pydantic import BaseModel, Field, field_validator, model_validator
from app.config import settings
from app.database import AsyncSessionLocal, get_db
from app.core.deps import get_current_user, get_owned_watchlist_id
from app.core.symbols import provider_symbol
from app.models.user import User
from app.models.watchlist import Watchlist, WatchlistItem
from app.models.baseline import Baseline
from app.models.event import Event
from app.models.position import Position
from app.worker.yahoo import fetch_yahoo_history, build_baseline_from_history

router = APIRouter()
logger = logging.getLogger(__name__)


class WatchlistCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class PositionInput(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    shares: Decimal | None = Field(default=None, gt=0, max_digits=14, decimal_places=6)
    average_price: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=4)

    @model_validator(mode="after")
    def check_basis(self):
        if (self.shares is None) == (self.average_price is None):
            raise ValueError("Enter either shares held or average purchase price")
        return self

    def share_count(self):
        return self.shares if self.shares is not None else self.amount / self.average_price


class WatchlistItemCreate(BaseModel):
    symbol: str = Field(pattern=r"^[A-Z0-9][A-Z0-9&-]{0,29}\.NS$")
    thesis_type: Literal["price_level", "pct_move", "monitoring"] | None = None
    thesis_value: Optional[float] = Field(default=None, allow_inf_nan=False)
    thesis_entry: Optional[float] = Field(default=None, gt=0, allow_inf_nan=False)
    investment: PositionInput | None = None

    @field_validator("symbol", mode="before")
    @classmethod
    def normalize_symbol(cls, value):
        if isinstance(value, str):
            value = value.strip().upper()
            return value if "." in value else f"{value}.NS"
        return value

    @model_validator(mode="after")
    def check_thesis(self):
        if self.thesis_type == "price_level" and (self.thesis_value is None or self.thesis_value <= 0):
            raise ValueError("Enter a positive target price")
        if self.thesis_type == "pct_move" and (not self.thesis_value or self.thesis_entry is None):
            raise ValueError("Enter a nonzero percentage and a positive entry price")
        return self


def require_personal_account(user: User = Depends(get_current_user)):
    if user.email == settings.demo_user_email:
        raise HTTPException(status_code=403, detail="Use a personal account to edit watchlists")
    return user


async def backfill_baseline(symbol: str):
    try:
        async with AsyncSessionLocal() as db:
            if await db.get(Baseline, symbol) is not None:
                return
            history = await fetch_yahoo_history(provider_symbol(symbol), days=30)
            if history:
                baseline = build_baseline_from_history(symbol, history)
                values = {column.name: getattr(baseline, column.name) for column in Baseline.__table__.columns}
                await db.execute(insert(Baseline).values(**values).on_conflict_do_nothing())
                await db.commit()
    except Exception:
        logger.exception("baseline backfill failed for %s", symbol)


@router.get("/")
async def list_watchlists(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(Watchlist).where(Watchlist.user_id == user.id)
    )
    watchlists = result.scalars().all()
    return [{"id": str(w.id), "name": w.name} for w in watchlists]


@router.post("/")
async def create_watchlist(
    req: WatchlistCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_personal_account),
):
    wl = Watchlist(user_id=user.id, name=req.name)
    db.add(wl)
    await db.commit()
    await db.refresh(wl)
    return {"id": str(wl.id), "name": wl.name}


@router.get("/{watchlist_id}/items")
async def list_items(
    db: AsyncSession = Depends(get_db),
    watchlist_id: UUID = Depends(get_owned_watchlist_id),
):
    result = await db.execute(
        select(WatchlistItem).where(WatchlistItem.watchlist_id == watchlist_id)
    )
    items = result.scalars().all()
    return [
        {
            "id": str(i.id), "symbol": i.symbol,
            "thesis_type": i.thesis_type, "thesis_value": float(i.thesis_value) if i.thesis_value else None,
            "thesis_entry": float(i.thesis_entry) if i.thesis_entry else None,
        }
        for i in items
    ]


@router.post("/{watchlist_id}/items")
async def add_item(
    req: WatchlistItemCreate,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    watchlist_id: UUID = Depends(get_owned_watchlist_id),
    user: User = Depends(require_personal_account),
):
    item_id = await db.scalar(insert(WatchlistItem).values(
        watchlist_id=watchlist_id,
        symbol=req.symbol,
        thesis_type=req.thesis_type,
        thesis_value=req.thesis_value,
        thesis_entry=req.thesis_entry,
    ).on_conflict_do_nothing(index_elements=["watchlist_id", "symbol"]).returning(WatchlistItem.id))
    if req.investment:
        position = await db.scalar(insert(Position).values(
            user_id=user.id, symbol=req.symbol, invested=req.investment.amount,
            shares=req.investment.share_count(),
        ).on_conflict_do_nothing().returning(Position.symbol))
        if position is None:
            raise HTTPException(status_code=409, detail="A holding already exists for this ticker")
    elif item_id is None:
        raise HTTPException(status_code=409, detail="Symbol already in watchlist")

    if item_id is None:
        item_id = await db.scalar(select(WatchlistItem.id).where(
            WatchlistItem.watchlist_id == watchlist_id, WatchlistItem.symbol == req.symbol
        ))
    await db.commit()
    background_tasks.add_task(backfill_baseline, req.symbol)
    return {"id": str(item_id), "symbol": req.symbol}


@router.delete("/{watchlist_id}/items/{item_id}", dependencies=[Depends(require_personal_account)])
async def remove_item(
    item_id: UUID,
    db: AsyncSession = Depends(get_db),
    watchlist_id: UUID = Depends(get_owned_watchlist_id),
):
    result = await db.execute(
        delete(WatchlistItem)
        .where(WatchlistItem.id == item_id, WatchlistItem.watchlist_id == watchlist_id)
        .returning(WatchlistItem.id)
    )
    if result.scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="Watchlist item not found")
    await db.commit()
    return {"status": "deleted"}


@router.get("/{watchlist_id}/sparklines")
async def get_watchlist_sparklines(
    range: str = "all",
    db: AsyncSession = Depends(get_db),
    watchlist_id: UUID = Depends(get_owned_watchlist_id),
):
    from datetime import datetime, timezone, timedelta
    from sqlalchemy import and_

    # Date filter matching the feed's range options
    now_utc = datetime.now(timezone.utc)
    ist = timezone(timedelta(hours=5, minutes=30))
    now_ist = datetime.now(ist)

    if range == "today":
        start_of_day_ist = datetime(now_ist.year, now_ist.month, now_ist.day, tzinfo=ist)
        range_start = start_of_day_ist.astimezone(timezone.utc)
    elif range == "week":
        range_start = now_utc - timedelta(days=7)
    elif range == "month":
        range_start = now_utc - timedelta(days=30)
    else:  # 'all' — full historical trend from seed data
        range_start = None

    items_result = await db.execute(
        select(WatchlistItem.symbol).where(WatchlistItem.watchlist_id == watchlist_id)
    )
    symbols = [r[0] for r in items_result.all()]
    if not symbols:
        return {}

    sparklines = {}
    for sym in symbols:
        filters = [Event.symbol == sym, Event.visible_to_watchlist(watchlist_id)]
        if range_start:
            filters.append(Event.occurred_at >= range_start)
        res = await db.execute(
            select(Event.materiality_score, Event.occurred_at)
            .where(and_(*filters))
            .order_by(Event.occurred_at.desc())
            .limit(50)  # up to 50 points per symbol for the chart
        )
        rows = res.all()
        # Return in chronological order (oldest to newest) for line chart
        sparklines[sym] = [
            {"score": float(r[0]), "occurred_at": r[1].isoformat()}
            for r in reversed(rows)
        ]

    return sparklines
