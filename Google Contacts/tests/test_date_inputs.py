import datetime as dt

import pytest

from date_inputs import birthday_window, parse_day, today_in, updated_range


def test_today_in_uses_the_users_timezone():
    assert isinstance(today_in("Asia/Kolkata"), dt.date)
    assert today_in(None) == dt.datetime.now(dt.timezone.utc).date()


def test_unknown_timezone_is_refused():
    with pytest.raises(ValueError, match="Unknown timezone"):
        today_in("Mars/Base")


def test_parse_day_names_the_field_on_bad_input():
    assert parse_day("from_date", None) is None
    with pytest.raises(ValueError, match="from_date must be a date"):
        parse_day("from_date", "Dec 1")


def test_updated_range_covers_the_whole_day_in_the_users_timezone():
    start, end = updated_range("2026-12-01", "2026-12-01", "Asia/Kolkata")
    assert start.isoformat() == "2026-12-01T00:00:00+05:30"
    assert end.isoformat() == "2026-12-02T00:00:00+05:30"


def test_updated_range_allows_open_ends_and_checks_order():
    assert updated_range("2026-12-01", None, None)[1] is None
    assert updated_range(None, "2026-12-01", None)[0] is None
    with pytest.raises(ValueError, match="on or before"):
        updated_range("2026-12-02", "2026-12-01", None)


def test_birthday_window_defaults_to_30_days_and_checks_range():
    start, end = birthday_window("2026-12-01", None, None)
    assert (start, end) == (dt.date(2026, 12, 1), dt.date(2026, 12, 31))
    with pytest.raises(ValueError, match="on or after"):
        birthday_window("2026-12-02", "2026-12-01", None)
    with pytest.raises(ValueError, match="at most 366"):
        birthday_window("2026-01-01", "2027-06-01", None)
