from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.deps import get_current_user
from app.database import Base, get_db
from app.models.cursor import SeenCursor
from app.models.event import Event
from app.models.user import User
from app.models.watchlist import Watchlist, WatchlistItem
from app.routers import feed, replay, stats, watchlist


@pytest.fixture
def access_app():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(
        engine, tables=[
            User.__table__, Watchlist.__table__, WatchlistItem.__table__, SeenCursor.__table__, Event.__table__,
        ]
    )
    with Session(engine, expire_on_commit=False) as session:
        user = User(id=uuid4(), email="one@example.test", name="One", hashed_password="unused")
        other = User(id=uuid4(), email="two@example.test", name="Two", hashed_password="unused")
        own = Watchlist(id=uuid4(), user_id=user.id, name="Owned")
        foreign = Watchlist(id=uuid4(), user_id=other.id, name="Other")
        own_item = WatchlistItem(id=uuid4(), watchlist_id=own.id, symbol="OWN.NS")
        foreign_item = WatchlistItem(id=uuid4(), watchlist_id=foreign.id, symbol="OTHER.NS")
        session.add_all([user, other, own, foreign, own_item, foreign_item])
        session.commit()

        class TestDatabase:
            async def execute(self, statement):
                return session.execute(statement)

            async def scalars(self, statement):
                return session.scalars(statement)

            async def scalar(self, statement):
                return session.scalar(statement)

            async def get(self, model, key):
                return session.get(model, key)

            def add(self, model):
                session.add(model)

            async def rollback(self):
                session.rollback()

            async def commit(self):
                session.commit()

        async def database():
            return TestDatabase()

        async def current_user():
            return user

        app = FastAPI()
        app.include_router(watchlist.router, prefix="/watchlist")
        app.include_router(feed.router, prefix="/feed")
        app.include_router(replay.router, prefix="/replay")
        app.include_router(stats.router, prefix="/stats")
        app.dependency_overrides[get_db] = database
        app.dependency_overrides[get_current_user] = current_user
        yield app, own, foreign, own_item, foreign_item, session
    engine.dispose()


@pytest.mark.parametrize(
    ("method", "route"),
    [
        ("GET", "/watchlist/{id}/items"),
        ("POST", "/watchlist/{id}/items"),
        ("DELETE", "/watchlist/{id}/items/{item}"),
        ("GET", "/watchlist/{id}/sparklines"),
        ("GET", "/feed/{id}"),
        ("POST", "/feed/{id}/seen"),
        ("POST", "/feed/{id}/reset-seen"),
        ("POST", "/feed/{id}/sync-real"),
        ("GET", "/feed/{id}/summary"),
        ("GET", "/replay/{id}"),
        ("GET", "/stats/event-types?watchlist_id={id}"),
        ("GET", "/stats/most-active?watchlist_id={id}"),
    ],
)
async def test_watchlist_routes_require_ownership(access_app, method, route):
    app, _, foreign, _, foreign_item, _ = access_app
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.request(
            method, route.format(id=foreign.id, item=foreign_item.id), json={"symbol": "NEW.NS", "through_seq": 1}
        )
    assert response.status_code == 404
    assert response.json() == {"detail": "Watchlist not found"}


async def test_delete_is_scoped_to_the_owners_selected_watchlist(access_app):
    app, own, _, own_item, foreign_item, session = access_app
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        listing = await client.get(f"/watchlist/{own.id}/items")
        missing = await client.get(f"/watchlist/{uuid4()}/items")
        invalid = await client.get("/watchlist/invalid/items")
        foreign_delete = await client.delete(f"/watchlist/{own.id}/items/{foreign_item.id}")
        own_delete = await client.delete(f"/watchlist/{own.id}/items/{own_item.id}")
    assert [item["symbol"] for item in listing.json()] == ["OWN.NS"]
    assert missing.status_code == 404
    assert invalid.status_code == 422
    assert foreign_delete.status_code == 404
    assert own_delete.json() == {"status": "deleted"}
    assert session.get(WatchlistItem, foreign_item.id) is not None
    assert session.get(WatchlistItem, own_item.id) is None



def add_event(session, seq, *, occurred_at=None, symbol="OWN.NS", score=60):
    session.add(Event(
        seq=seq, symbol=symbol, event_type="price_spike", materiality_score=score,
        price_at_event=100, occurred_at=occurred_at or datetime.now(timezone.utc),
    ))


async def test_catch_up_acknowledges_fetched_window_and_preserves_new_events(access_app):
    app, own, _, _, _, session = access_app
    old_date = datetime.now(timezone.utc) - timedelta(days=31)
    for seq in range(1, 56):
        add_event(session, seq)
    add_event(session, 56, occurred_at=old_date)
    add_event(session, 57, symbol="OTHER.NS")
    session.commit()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        route = f"/feed/{own.id}"
        assert (await client.post(f"{route}/reset-seen")).status_code == 200
        snapshot = (await client.get(route, params={"range": "month"})).json()
        assert len(snapshot["events"]) == 50
        assert snapshot["last_seq"] == 55
        assert snapshot["unseen_count"] == 56
        assert snapshot["seen_through_seq"] == 56

        add_event(session, 58)
        session.commit()
        assert (await client.post(f"{route}/seen")).status_code == 422
        for cutoff in (snapshot["seen_through_seq"], 40, snapshot["seen_through_seq"]):
            response = await client.post(f"{route}/seen", json={"through_seq": cutoff})
            assert response.json() == {"last_seen_seq": 56}

        next_snapshot = (await client.get(route)).json()
        assert next_snapshot["unseen_count"] == 1
        assert [event["seq"] for event in next_snapshot["events"]] == [58]

        assert (await client.post(f"{route}/reset-seen")).json() == {"last_seen_seq": 0}
        assert (await client.get(route)).json()["unseen_count"] == 57


async def test_first_feed_initializes_cursor_at_existing_history(access_app):
    app, own, _, _, _, session = access_app
    add_event(session, 1)
    session.commit()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get(f"/feed/{own.id}")
    assert response.json() == {
        "last_seq": 1, "seen_through_seq": 1, "events": [], "unseen_count": 0,
    }


async def test_replay_pages_in_both_directions_with_gaps(access_app):
    app, own, _, _, _, session = access_app
    for seq in range(2, 411, 2):
        add_event(session, seq)
    add_event(session, 411, symbol="OTHER.NS")
    session.commit()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        route = f"/replay/{own.id}"
        first = (await client.get(route)).json()
        tail = (await client.get(route, params={"from_seq": first["next_from_seq"]})).json()
        latest = (await client.get(route, params={"latest": True})).json()
        earlier = (await client.get(route, params={"latest": True, "to_seq": latest["next_to_seq"]})).json()
        bounded = (await client.get(route, params={"from_seq": 10, "to_seq": 14})).json()
        assert (await client.get(route, params={"from_seq": -1})).status_code == 422

    expected = list(range(2, 411, 2))
    assert [row["seq"] for row in first["events"] + tail["events"]] == expected
    assert [row["seq"] for row in earlier["events"] + latest["events"]] == expected
    assert [row["seq"] for row in bounded["events"]] == [10, 12, 14]
    assert first["next_from_seq"] == 402
    assert latest["next_to_seq"] == 10
    assert tail["next_from_seq"] is None
    assert earlier["next_to_seq"] is None


@pytest.mark.parametrize(
    ("outcomes", "status", "synced", "failed"),
    [
        ([], "empty", [], []),
        ([True, True], "synced", ["OWN.NS", "SECOND.NS"], []),
        ([True, False], "partial", ["OWN.NS"], ["SECOND.NS"]),
        ([False, RuntimeError("provider failed")], "failed", [], ["OWN.NS", "SECOND.NS"]),
    ],
)
async def test_manual_sync_reports_symbol_outcomes(access_app, monkeypatch, outcomes, status, synced, failed):
    from app.worker import ingestion

    app, own, _, own_item, _, session = access_app
    symbols = {}
    if outcomes:
        session.add(WatchlistItem(watchlist_id=own.id, symbol="SECOND.NS"))
        symbols = dict(zip(("OWN.NS", "SECOND.NS"), outcomes))
    else:
        session.delete(own_item)
    session.commit()

    async def ingest(symbol):
        result = symbols[symbol]
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(ingestion, "ingest_symbol", ingest)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(f"/feed/{own.id}/sync-real")
    assert response.json() == {
        "status": status, "symbols": list(symbols), "synced_symbols": synced, "failed_symbols": failed,
    }
