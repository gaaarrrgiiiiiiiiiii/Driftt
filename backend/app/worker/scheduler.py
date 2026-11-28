from datetime import datetime, timezone

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import delete
from app.config import settings
from app.database import AsyncSessionLocal
from app.models.cursor import DEFAULT_SESSION, SeenCursor
from app.worker.ingestion import run_ingestion

scheduler = AsyncIOScheduler(timezone="Asia/Kolkata")


async def _scheduled_daily_summary() -> None:
    from datetime import timedelta
    from app.worker.daily_summary import generate_daily_summary
    ist = timezone(timedelta(hours=5, minutes=30))
    today = datetime.now(ist).date()
    await generate_daily_summary(today)
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=settings.jwt_expire_minutes)
    async with AsyncSessionLocal() as db:
        await db.execute(delete(SeenCursor).where(
            SeenCursor.session_id != DEFAULT_SESSION, SeenCursor.seen_at < cutoff
        ))
        await db.commit()


async def start_scheduler() -> None:
    scheduler.add_job(
        run_ingestion, "interval", seconds=60, id="ingestion",
        max_instances=1, coalesce=True, next_run_time=datetime.now(timezone.utc),
    )
    # Cron-triggered at 15:35 IST (5 min after market close)
    scheduler.add_job(_scheduled_daily_summary, "cron", hour=15, minute=35, id="daily_summary",
                      max_instances=1, coalesce=True)
    scheduler.start()


async def stop_scheduler() -> None:
    scheduler.shutdown(wait=False)
