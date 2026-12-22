"""Turn the user's date and timezone inputs into dates and times."""

import datetime as dt
from typing import Optional, Tuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_BIRTHDAY_DAYS = 30
MAX_BIRTHDAY_DAYS = 366


def zone(timezone_name: Optional[str]) -> ZoneInfo:
    try:
        return ZoneInfo(timezone_name or "UTC")
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"Unknown timezone '{timezone_name}'. Use an IANA name such as 'Asia/Kolkata'.") from exc


def today_in(timezone_name: Optional[str]) -> dt.date:
    return dt.datetime.now(zone(timezone_name)).date()


def parse_day(field: str, value: Optional[str]) -> Optional[dt.date]:
    if not value:
        return None
    try:
        return dt.date.fromisoformat(value.strip())
    except ValueError as exc:
        raise ValueError(f"{field} must be a date like 2026-12-01, got '{value}'.") from exc


def updated_range(
    updated_from: Optional[str],
    updated_to: Optional[str],
    timezone_name: Optional[str],
) -> Tuple[Optional[dt.datetime], Optional[dt.datetime]]:
    """Turn inclusive user dates into [start, end) times in the user's timezone."""
    tz = zone(timezone_name)
    first_day, last_day = parse_day("updated_from", updated_from), parse_day("updated_to", updated_to)
    if first_day and last_day and first_day > last_day:
        raise ValueError("updated_from must be on or before updated_to.")
    start = dt.datetime.combine(first_day, dt.time.min, tz) if first_day else None
    end = dt.datetime.combine(last_day + dt.timedelta(days=1), dt.time.min, tz) if last_day else None
    return start, end


def birthday_window(
    from_date: Optional[str],
    to_date: Optional[str],
    timezone_name: Optional[str],
) -> Tuple[dt.date, dt.date]:
    """Inclusive date range for a birthday lookup: from today in the user's timezone, 30 days by default."""
    start = parse_day("from_date", from_date) or today_in(timezone_name)
    end = parse_day("to_date", to_date) or start + dt.timedelta(days=DEFAULT_BIRTHDAY_DAYS)
    if end < start:
        raise ValueError("to_date must be on or after from_date.")
    if (end - start).days > MAX_BIRTHDAY_DAYS:
        raise ValueError(f"The date range can be at most {MAX_BIRTHDAY_DAYS} days.")
    return start, end
