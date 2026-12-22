import datetime as dt

from contact_answers import DATE_FIELD, FILTERED_REPLY_MAX, birthdays_answer, filtered_answer, search_answer


def test_search_answer_counts_and_warns_when_the_cap_may_cut_the_list():
    full = search_answer({"results": [{"person": {}}] * 30}, 30)
    assert full["matched"] == 30 and "may be cut off" in full["note"]
    partial = search_answer({"results": [{"person": {}}]}, 30)
    assert partial["matched"] == 1 and "note" not in partial


def test_search_answer_says_when_nothing_matched():
    answer = search_answer({}, 30)
    assert answer["matched"] == 0 and answer["results"] == []
    assert answer["note"].startswith("No contacts matched")


def test_filtered_answer_names_the_date_field_for_date_questions():
    answer = filtered_answer([{"resourceName": "people/1"}], {"updated_from": "2026-12-01"}, uses_dates=True)
    assert answer["matched"] == 1 and answer["date_field"] == DATE_FIELD
    assert "latest edit date" in answer["note"]


def test_filtered_answer_offers_nearest_contacts_when_the_day_had_none():
    answer = filtered_answer([], {"updated_from": "2026-12-01"}, uses_dates=True, nearest_after=[{"resourceName": "people/2"}])
    assert answer["matched"] == 0 and answer["nearest_after"][0]["resource_name"] == "people/2"
    assert "soonest after" in answer["note"]
    none_later = filtered_answer([], {}, uses_dates=True, nearest_after=[])
    assert "none were updated after" in none_later["note"]


def test_filtered_answer_without_dates_has_no_date_field():
    answer = filtered_answer([], {"has_email": False}, uses_dates=False)
    assert "date_field" not in answer
    assert answer["note"] == "No contacts matched these filters."


def test_birthdays_answer_counts_and_says_when_there_are_none():
    answer = birthdays_answer([], dt.date(2026, 12, 18), dt.date(2026, 12, 24), "Asia/Kolkata")
    assert answer["matched"] == 0 and answer["note"] == "No birthdays in this date range."
    assert answer["timezone"] == "Asia/Kolkata" and answer["from_date"] == "2026-12-18"


def test_filtered_answer_returns_short_contacts():
    person = {"resourceName": "people/1", "names": [{"displayName": "Ava"}], "addresses": [{"formattedValue": "Pune"}], "metadata": {}}
    [contact] = filtered_answer([person], {"city": "Pune"}, uses_dates=False)["contacts"]
    assert contact["resource_name"] == "people/1" and contact["name"] == "Ava"
    assert "metadata" not in contact and "addresses" not in contact


def test_filtered_answer_caps_the_list_and_keeps_the_true_count():
    people = [{"resourceName": f"people/{n}"} for n in range(FILTERED_REPLY_MAX + 5)]
    answer = filtered_answer(people, {"updated_from": "2026-12-01"}, uses_dates=True)
    assert answer["matched"] == FILTERED_REPLY_MAX + 5
    assert len(answer["contacts"]) == FILTERED_REPLY_MAX
    assert answer["note"].startswith(f"Showing {FILTERED_REPLY_MAX} of {FILTERED_REPLY_MAX + 5}")
    assert "latest edit date" in answer["note"]
