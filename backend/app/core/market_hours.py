"""NSE capital market continuous trading sessions in Asia/Kolkata."""
from datetime import date, datetime, time

import pytz

from app.config import settings

IST = pytz.timezone("Asia/Kolkata")
REGULAR_SESSION = (time(9, 15), time(15, 30))

# NSE/CMTR/71775 and the January 15 amendment NSE/CMTR/72260.
NSE_HOLIDAYS = {
    2026: {
        date(2026, 1, 15), date(2026, 1, 26), date(2026, 3, 3),
        date(2026, 3, 26), date(2026, 3, 31), date(2026, 4, 3),
        date(2026, 4, 14), date(2026, 5, 1), date(2026, 5, 28),
        date(2026, 6, 26), date(2026, 9, 14), date(2026, 10, 2),
        date(2026, 10, 20), date(2026, 11, 10), date(2026, 11, 24),
        date(2026, 12, 25),
    },
}
# NSE/CMTR/72349 (Budget) and NSE/CMTR/76941 (Muhurat).
NSE_SPECIAL_SESSIONS = {
    date(2026, 2, 1): REGULAR_SESSION,
    date(2026, 11, 8): (time(14, 20), time(15, 30)),
}


def market_schedule(day: date) -> tuple[time, time] | None:
    if day in settings.nse_special_sessions:
        return settings.nse_special_sessions[day]
    if day in settings.nse_extra_holidays:
        return None
    if day in NSE_SPECIAL_SESSIONS:
        return NSE_SPECIAL_SESSIONS[day]
    if day.weekday() >= 5 or day in NSE_HOLIDAYS.get(day.year, ()):
        return None
    return REGULAR_SESSION


def is_market_open(now: datetime | None = None) -> bool:
    local = datetime.now(IST) if now is None else now.astimezone(IST)
    session = market_schedule(local.date())
    return session is not None and session[0] <= local.time() < session[1]
