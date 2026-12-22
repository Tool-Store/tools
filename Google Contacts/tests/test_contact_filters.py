import datetime as dt

from contact_filters import ContactFilter, contact_filter_from_inputs

UTC = dt.timezone.utc
JANE = {
    "names": [{"givenName": "Jane"}],
    "emailAddresses": [{"value": "jane@acme.com"}],
    "organizations": [{"name": "Acme Ltd", "title": "Sales Manager"}],
    "addresses": [{"formattedValue": "12 MG Road, Pune"}],
    "memberships": [{"contactGroupMembership": {"contactGroupResourceName": "contactGroups/work"}}],
    "metadata": {"sources": [{"type": "CONTACT", "updateTime": "2026-12-01T10:00:00Z"}]},
}
NO_DETAILS = {"phoneNumbers": [{"value": "111"}]}


def test_empty_filter_matches_everyone():
    assert ContactFilter().is_empty()
    assert ContactFilter().matches(JANE) and ContactFilter().matches(NO_DETAILS)


def test_presence_filters_match_missing_and_present_fields():
    assert ContactFilter(has_email=False).matches(NO_DETAILS)
    assert not ContactFilter(has_email=False).matches(JANE)
    assert ContactFilter(has_name=False).matches(NO_DETAILS)
    assert ContactFilter(has_phone=True).matches(NO_DETAILS)


def test_text_filters_match_part_of_the_value_ignoring_case():
    assert ContactFilter(company="acme", title="manager", city="pune").matches(JANE)
    assert not ContactFilter(company="Globex").matches(JANE)
    assert not ContactFilter(city="Pune").matches(NO_DETAILS)


def test_label_filter_uses_the_group_resource_name():
    assert ContactFilter(label="contactGroups/work").matches(JANE)
    assert not ContactFilter(label="contactGroups/family").matches(JANE)


def test_date_filter_uses_last_updated_and_skips_contacts_without_it():
    day = ContactFilter(updated_start=dt.datetime(2026, 12, 1, tzinfo=UTC), updated_end=dt.datetime(2026, 12, 2, tzinfo=UTC))
    assert day.matches(JANE)
    assert not day.matches(NO_DETAILS)
    assert not ContactFilter(updated_start=dt.datetime(2026, 12, 2, tzinfo=UTC)).matches(JANE)


def test_filter_from_inputs_reports_only_what_was_applied():
    contact_filter, applied = contact_filter_from_inputs(updated_from="2026-12-01", updated_to="2026-12-01", company=" Acme ", city="")
    assert applied == {"updated_from": "2026-12-01", "updated_to": "2026-12-01", "timezone": "UTC", "company": "Acme"}
    assert contact_filter.uses_dates() and contact_filter.city is None


def test_filter_from_inputs_without_values_is_empty():
    contact_filter, applied = contact_filter_from_inputs(timezone="Asia/Kolkata")
    assert contact_filter.is_empty() and applied == {}
