from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest

from app.worker import ingestion, scheduler


async def test_ingestion_is_scheduled_immediately_at_startup(monkeypatch):
    mocked = Mock()
    monkeypatch.setattr(scheduler, "scheduler", mocked)
    before = datetime.now(timezone.utc)

    await scheduler.start_scheduler()

    initial_run = mocked.add_job.call_args_list[0]
    assert initial_run.args[0] is ingestion.run_ingestion
    assert initial_run.kwargs["seconds"] == 60
    assert before <= initial_run.kwargs["next_run_time"] <= datetime.now(timezone.utc)
    mocked.start.assert_called_once()


async def test_scheduler_skips_collection_when_market_is_closed(monkeypatch):
    sessions = Mock()
    monkeypatch.setattr(ingestion, "is_market_open", lambda: False)
    monkeypatch.setattr(ingestion, "AsyncSessionLocal", sessions)

    await ingestion.run_ingestion()

    sessions.assert_not_called()


@pytest.mark.parametrize("lock_acquired", [False, True])
async def test_scheduler_polls_only_when_it_owns_the_shared_lock(monkeypatch, lock_acquired):
    monkeypatch.setattr(ingestion, "is_market_open", lambda: True)
    transaction = MagicMock()
    transaction.scalar = AsyncMock(return_value=lock_acquired)
    session = MagicMock()
    session.__aenter__.return_value = transaction
    monkeypatch.setattr(ingestion, "AsyncSessionLocal", Mock(return_value=session))
    discover = AsyncMock(return_value=["ONE.NS", "TWO.NS"])
    store = AsyncMock(return_value=True)
    monkeypatch.setattr(ingestion, "get_active_symbols", discover)
    monkeypatch.setattr(ingestion, "ingest_symbol", store)

    await ingestion.run_ingestion()

    transaction.scalar.assert_awaited_once()
    if lock_acquired:
        discover.assert_awaited_once_with(transaction)
        assert {call.args[0] for call in store.await_args_list} == {"ONE.NS", "TWO.NS"}
    else:
        discover.assert_not_awaited()
        store.assert_not_awaited()
