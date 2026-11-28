from datetime import date, datetime, time, timezone

import pytest

from app.config import Settings
from app.core import market_hours


@pytest.mark.parametrize(("timestamp", "expected"), [
    ("2026-11-24T06:00:00+00:00", False),
    ("2026-01-15T06:00:00+00:00", False),
    ("2026-03-03T06:00:00+00:00", False),
    ("2026-02-01T06:00:00+00:00", True),
    ("2026-03-17T06:00:00+00:00", True),
    ("2026-11-08T08:49:00+00:00", False),
    ("2026-11-08T08:50:00+00:00", True),
    ("2026-11-08T10:00:00+00:00", False),
    ("2026-11-29T06:00:00+00:00", False),
    ("2026-11-30T03:45:00+00:00", True),
    ("2026-11-30T10:00:00+00:00", False),
])
def test_market_calendar(timestamp, expected):
    assert market_hours.is_market_open(datetime.fromisoformat(timestamp)) is expected


def test_unlisted_year_accepts_closures_and_special_sessions(monkeypatch):
    holiday = date(2027, 1, 4)
    special = date(2027, 1, 9)
    monkeypatch.setattr(market_hours, "settings", Settings(
        nse_extra_holidays={holiday},
        nse_special_sessions={special: (time(13), time(14))},
    ))
    assert market_hours.market_schedule(holiday) is None
    assert market_hours.market_schedule(special) == (time(13), time(14))
    assert market_hours.market_schedule(date(2027, 1, 5)) == market_hours.REGULAR_SESSION
    assert market_hours.is_market_open(datetime(2027, 1, 9, 7, 30, tzinfo=timezone.utc))
