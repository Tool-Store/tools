import datetime as dt

import pytest

from birthdays import birthday_body, birthdays_between, format_birthday, parse_birthday


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("1990-08-15", (1990, 8, 15)),
        ("19900815", (1990, 8, 15)),
        ("--08-15", (None, 8, 15)),
        ("--0815", (None, 8, 15)),
        ("1990-08-15T00:00:00Z", (1990, 8, 15)),
        (" 1990-08-15 ", (1990, 8, 15)),
        ("--02-29", (None, 2, 29)),
    ],
)
def test_parse_birthday_accepts_common_formats(raw, expected):
    assert parse_birthday(raw) == expected


@pytest.mark.parametrize("raw", ["15/08/1990", "Aug 15", "", "1990-13-01", "1990-02-30", "2001-02-29"])
def test_parse_birthday_rejects_invalid_dates_with_clear_message(raw):
    with pytest.raises(ValueError, match="Birthday"):
        parse_birthday(raw)


def test_birthday_body_omits_unknown_year():
    assert birthday_body("--08-15") == {"date": {"month": 8, "day": 15}}
    assert birthday_body("1990-08-15") == {"date": {"month": 8, "day": 15, "year": 1990}}


@pytest.mark.parametrize(
    "person, expected",
    [
        ({"birthdays": [{"date": {"year": 1990, "month": 8, "day": 15}}]}, "1990-08-15"),
        ({"birthdays": [{"date": {"month": 8, "day": 15}}]}, "--08-15"),
        ({"birthdays": [{"text": "15 Aug"}]}, "15 Aug"),
        ({"birthdays": [{"date": {"year": 1990}}]}, ""),
        ({}, ""),
    ],
)
def test_format_birthday_handles_dates_text_and_missing(person, expected):
    assert format_birthday(person) == expected


def _person(*dates):
    return {"birthdays": [{"date": date} for date in dates]}


def test_birthdays_between_returns_date_and_age_when_year_is_known():
    hits = birthdays_between(_person({"year": 1990, "month": 12, "day": 20}), dt.date(2026, 12, 18), dt.date(2026, 12, 31))
    assert hits == [{"date": "2026-12-20", "birthday": "1990-12-20", "age": 36}]


def test_birthdays_between_has_no_age_without_year_and_spans_new_year():
    hits = birthdays_between(_person({"month": 1, "day": 2}), dt.date(2026, 12, 25), dt.date(2027, 1, 5))
    assert hits == [{"date": "2027-01-02", "birthday": "--01-02"}]


def test_birthdays_between_checks_every_birthday_entry():
    person = _person({"month": 3, "day": 1}, {"month": 12, "day": 19})
    hits = birthdays_between(person, dt.date(2026, 12, 18), dt.date(2026, 12, 31))
    assert [hit["date"] for hit in hits] == ["2026-12-19"]


def test_feb_29_birthdays_fall_on_feb_28_in_non_leap_years():
    person = _person({"month": 2, "day": 29})
    assert birthdays_between(person, dt.date(2027, 2, 28), dt.date(2027, 2, 28))[0]["date"] == "2027-02-28"
    assert birthdays_between(person, dt.date(2028, 2, 28), dt.date(2028, 2, 28)) == []
    assert birthdays_between(person, dt.date(2028, 2, 29), dt.date(2028, 2, 29))[0]["date"] == "2028-02-29"


def test_birthdays_between_skips_text_only_and_missing_birthdays():
    assert birthdays_between({"birthdays": [{"text": "15 Aug"}]}, dt.date(2026, 1, 1), dt.date(2026, 12, 31)) == []
    assert birthdays_between({}, dt.date(2026, 1, 1), dt.date(2026, 12, 31)) == []
