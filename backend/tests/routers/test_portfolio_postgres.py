import os
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import select

from app.config import settings

from app.database import AsyncSessionLocal, engine
from app.main import app
from app.models.baseline import Baseline
from app.models.event import Event
from app.models.snapshot import Snapshot
from app.routers import watchlist
from app.worker import ingestion

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(os.environ.get("DRAFT_TEST_POSTGRES") != "1", reason="requires migrated test PostgreSQL"),
]


async def register(client):
    response = await client.post("/auth/register", json={
        "email": f"{uuid4().hex}@example.org", "name": "QA User", "password": "a-test-password",
    })
    assert response.status_code == 200, response.text
    headers = {"Authorization": "Bearer " + response.json()["access_token"]}
    response = await client.get("/watchlist/", headers=headers)
    return headers, response.json()[0]["id"]


async def test_portfolio_values_private_holdings_and_deduplicates(monkeypatch):
    monkeypatch.setattr(watchlist, "backfill_baseline", AsyncMock())
    symbol = f"QA{uuid4().hex[:12].upper()}.NS"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        try:
            headers, list_id = await register(client)
            other, _ = await register(client)
            assert (await client.get("/health/ready")).json()["database"] == "ok"
            assert (await client.post("/summaries/generate")).status_code == 403
            assert (await client.post("/admin/summaries/generate")).status_code == 403
            monkeypatch.setattr(settings, "admin_api_token", SecretStr("test-admin-token"))
            summary = await client.post("/admin/summaries/generate?date=2026-01-01", headers={
                "X-Admin-Token": "test-admin-token",
            })
            assert summary.status_code == 200 and summary.json()["status"] == "generated"

            add_url = f"/watchlist/{list_id}/items"
            payload = {"symbol": symbol.lower().removesuffix(".ns"), "investment": {"amount": "1000", "average_price": "100"}}
            invalid = {**payload, "investment": {"amount": "1000", "average_price": "100", "shares": "10"}}
            assert (await client.post(add_url, headers=headers, json=invalid)).status_code == 422
            created = await client.post(add_url, headers=headers, json=payload)
            assert created.status_code == 200, created.text
            assert created.json()["symbol"] == symbol
            assert (await client.post(add_url, headers=headers, json=payload)).status_code == 409
            missing = (await client.get("/portfolio/", headers=headers)).json()
            assert missing["positions"][0]["profit_loss"] is None
            assert missing["positions"][0]["history"] == []
            assert (await client.get("/portfolio/", headers=other)).json()["positions"] == []
            assert (await client.delete(f"/portfolio/{symbol}", headers=other)).status_code == 404

            stamp = datetime.now(timezone.utc)
            async with AsyncSessionLocal() as db:
                db.add_all([
                    Snapshot(symbol=symbol, source="yahoo", price=120, fetched_at=stamp, observed_at=stamp),
                    Snapshot(symbol=symbol, source="yahoo", price=9999, fetched_at=stamp),
                ])
                await db.commit()
            response = await client.get("/portfolio/", headers=headers)
            assert "no-store" in response.headers["cache-control"]
            position = response.json()["positions"][0]
            assert (position["market_value"], position["profit_loss"], position["return_pct"]) == (1200, 200, 20)
            assert [day["profit_loss"] for day in position["history"]] == [200]
            quote = (await client.get(f"/quotes/{symbol}", headers=headers)).json()
            assert quote["price"] == 120
            assert quote["observed_at"]
            item_id = created.json()["id"]
            assert (await client.delete(f"{add_url}/{item_id}", headers=headers)).status_code == 200
            assert (await client.get("/portfolio/", headers=headers)).json()["positions"]
            assert (await client.delete(f"/portfolio/{symbol}", headers=headers)).status_code == 204
        finally:
            await engine.dispose()


async def test_selected_provider_and_thesis_events_stay_scoped(monkeypatch):
    monkeypatch.setattr(watchlist, "backfill_baseline", AsyncMock())
    monkeypatch.setattr(ingestion, "redis_client", AsyncMock())
    stamp = datetime.now(timezone.utc)
    symbol = f"QA{uuid4().hex[:12].upper()}.NS"
    monkeypatch.setattr(ingestion.yahoo, "fetch_quote", AsyncMock(return_value={
        "price": 114, "volume": 1111, "data_age_seconds": 120, "fetched_at": stamp,
    }))
    monkeypatch.setattr(ingestion.nse, "fetch_quote", AsyncMock(return_value={
        "price": 110, "volume": 2222, "data_age_seconds": 0, "fetched_at": stamp,
    }))

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        try:
            owner, owner_list = await register(client)
            other, other_list = await register(client)
            for headers, list_id, body in [
                (owner, owner_list, {"symbol": symbol, "thesis_type": "price_level", "thesis_value": 105}),
                (other, other_list, {"symbol": symbol}),
            ]:
                response = await client.post(f"/watchlist/{list_id}/items", headers=headers, json=body)
                assert response.status_code == 200, response.text

            async with AsyncSessionLocal() as db:
                db.add(Baseline(symbol=symbol, last_close=100, stddev_return=0.02))
                await db.commit()
            assert await ingestion.ingest_symbol(symbol)
            quote = (await client.get(f"/quotes/{symbol}", headers=owner)).json()
            assert quote["price"] == 110 and quote["conflict"]
            assert datetime.fromisoformat(quote["observed_at"]) == stamp
            for headers, list_id, expected in [(owner, owner_list, True), (other, other_list, False)]:
                replay = (await client.get(f"/replay/{list_id}", headers=headers)).json()["events"]
                assert any(item["event_type"] == "thesis_crossed" for item in replay) == expected
                stats = (await client.get("/stats/event-types?range=all", headers=headers)).json()
                assert any(item["event_type"] == "thesis_crossed" for item in stats) == expected

            ingestion.yahoo.fetch_quote.return_value = {"price": "invalid", "fetched_at": stamp}
            ingestion.nse.fetch_quote.side_effect = TimeoutError("fixture timeout")
            assert not await ingestion.ingest_symbol(symbol)
            ingestion.yahoo.fetch_quote.return_value = {
                "price": 112, "volume": 1000, "data_age_seconds": 0, "fetched_at": datetime.now(timezone.utc),
            }
            assert await ingestion.ingest_symbol(symbol)
            quote = (await client.get(f"/quotes/{symbol}", headers=owner)).json()
            assert quote["price"] == 112 and not quote["conflict"]

            assert await ingestion.ingest_symbol("ZOMATO.NS")
            ingestion.yahoo.fetch_quote.assert_awaited_with("ETERNAL.NS")
            ingestion.nse.fetch_quote.assert_awaited_with("ETERNAL.NS")
            renamed = (await client.get("/quotes/ZOMATO.NS", headers=owner)).json()
            assert renamed["symbol"] == "ZOMATO.NS" and renamed["price"] == 112

            stale_symbol = f"QA{uuid4().hex[:12].upper()}.NS"
            async with AsyncSessionLocal() as db:
                db.add(Baseline(symbol=stale_symbol, last_close=100, stddev_return=0.02))
                await db.commit()
            ingestion.yahoo.fetch_quote.return_value = {
                "price": 150, "volume": 1000, "data_age_seconds": 86400,
                "fetched_at": stamp,
            }
            assert await ingestion.ingest_symbol(stale_symbol)
            async with AsyncSessionLocal() as db:
                saved = await db.scalar(select(Snapshot).where(Snapshot.symbol == stale_symbol))
                assert saved.observed_at == stamp - timedelta(days=1)
                assert await db.scalar(select(Event).where(Event.symbol == stale_symbol)) is None
        finally:
            await engine.dispose()


async def test_demo_sessions_keep_independent_seen_cursors():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        try:
            from app.models.user import User
            from app.models.watchlist import Watchlist, WatchlistItem
            tokens = []
            for _ in range(2):
                response = await client.post("/auth/demo-login")
                assert response.status_code == 200, response.text
                tokens.append({"Authorization": "Bearer " + response.json()["access_token"]})
            assert tokens[0] != tokens[1]
            async with AsyncSessionLocal() as db:
                user_id = await db.scalar(select(User.id).where(User.email == settings.demo_user_email))
                demo = Watchlist(user_id=user_id, name="Demo test")
                db.add(demo)
                await db.flush()
                db.add_all([
                    WatchlistItem(watchlist_id=demo.id, symbol=symbol)
                    for symbol in ("DEMOQA.NS", "HDFCBANK.NS", "IRCTC.NS", "RELIANCE.NS")
                ])
                db.add(Event(
                    symbol="DEMOQA.NS", watchlist_id=demo.id, event_type="price_spike",
                    price_at_event=120, materiality_score=90, occurred_at=datetime.now(timezone.utc),
                ))
                await db.commit()
            url = f"/feed/{demo.id}"
            first = (await client.get(url, headers=tokens[0])).json()
            assert first["unseen_count"] == 1
            result = await client.post(f"{url}/seen", headers=tokens[0], json={"through_seq": first["seen_through_seq"]})
            assert result.status_code == 200, result.text
            assert (await client.get(url, headers=tokens[0])).json()["unseen_count"] == 0
            assert (await client.get(url, headers=tokens[1])).json()["unseen_count"] == 1
            assert (await client.post("/watchlist/", headers=tokens[0], json={"name": "Shared edit"})).status_code == 403
            portfolio = (await client.get("/portfolio/", headers=tokens[0])).json()
            assert portfolio == (await client.get("/portfolio/", headers=tokens[1])).json()
            assert portfolio["demo"] is True
            holdings = {item["symbol"]: item for item in portfolio["positions"]}
            assert {"HDFCBANK.NS", "IRCTC.NS", "RELIANCE.NS"} <= holdings.keys()
            assert "DEMOQA.NS" not in holdings
            assert holdings["IRCTC.NS"]["history"][-1]["profit_loss"] == 600
            assert portfolio["total_invested"] == sum(item["invested"] for item in holdings.values())
            assert portfolio["profit_loss"] == sum(item["profit_loss"] for item in holdings.values())
        finally:
            await engine.dispose()
