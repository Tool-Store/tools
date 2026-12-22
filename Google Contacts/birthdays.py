"""Birthday parsing, formatting and matching for People API contacts."""

import calendar
import datetime as dt
import re
from typing import Any, Dict, List, Optional, Tuple

# Accepts 1990-08-15, 19900815, --08-15 and --0815; a trailing time part is dropped first.
_BIRTHDAY_PATTERN = re.compile(r"^(?:(\d{4})|-)-?(\d{2})-?(\d{2})$")
_LEAP_YEAR = 2000


def parse_birthday(raw: str) -> Tuple[Optional[int], int, int]:
    """Parse a birthday string into (year or None, month, day).

    Raises ValueError with a clear message when the text is not a real date.
    """
    text = str(raw or "").strip().split("T", 1)[0]
    match = _BIRTHDAY_PATTERN.match(text)
    if not match:
        raise ValueError(f"Birthday '{raw}' is not valid. Use YYYY-MM-DD, or --MM-DD when the year is unknown.")
    year = int(match.group(1)) if match.group(1) else None
    month, day = int(match.group(2)), int(match.group(3))
    try:
        dt.date(year or _LEAP_YEAR, month, day)
    except ValueError as exc:
        raise ValueError(f"Birthday '{raw}' is not a real date: {exc}.") from exc
    return year, month, day


def birthday_body(raw: str) -> Dict[str, Any]:
    """Build the People API `birthdays` entry for a birthday string."""
    year, month, day = parse_birthday(raw)
    date: Dict[str, int] = {"month": month, "day": day}
    if year is not None:
        date["year"] = year
    return {"date": date}


def format_birthday(person: Dict[str, Any]) -> str:
    """Return the contact's birthday as YYYY-MM-DD or --MM-DD, its free text, or ''."""
    entries = person.get("birthdays") or []
    if not entries:
        return ""
    date = entries[0].get("date") or {}
    month, day, year = date.get("month"), date.get("day"), date.get("year")
    if month and day:
        return f"{year:04d}-{month:02d}-{day:02d}" if year else f"--{month:02d}-{day:02d}"
    return str(entries[0].get("text") or "")


def birthdays_between(person: Dict[str, Any], start: dt.date, end: dt.date) -> List[Dict[str, Any]]:
    """Every birthday entry of the contact that falls between start and end (inclusive).

    Each hit has the date it falls on, the stored birthday, and the age turned when the year is known.
    Feb 29 birthdays fall on Feb 28 in non-leap years.
    """
    hits = []
    for entry in person.get("birthdays") or []:
        date = entry.get("date") or {}
        month, day, year = date.get("month"), date.get("day"), date.get("year")
        if not (month and day):
            continue
        for occurrence_year in range(start.year, end.year + 1):
            occurrence = _occurrence(occurrence_year, month, day)
            if start <= occurrence <= end:
                hit: Dict[str, Any] = {"date": occurrence.isoformat(), "birthday": format_birthday({"birthdays": [entry]})}
                if year:
                    hit["age"] = occurrence_year - year
                hits.append(hit)
    return hits


def _occurrence(year: int, month: int, day: int) -> dt.date:
    if (month, day) == (2, 29) and not calendar.isleap(year):
        return dt.date(year, 2, 28)
    return dt.date(year, month, day)
