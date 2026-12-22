import datetime as dt

import pytest

from person_fields import (
    contact_summary,
    display_name,
    identity_keys,
    last_updated,
    merged_organization,
    person_body,
    phone_key,
    updated_list,
    values,
)


def test_person_body_builds_every_supported_field():
    body = person_body(
        {
            "given_name": "Jane",
            "email": "a@x.com",
            "emails": ["b@x.com", " "],
            "phones": ["111"],
            "birthday": "--08-15",
            "note": "Met at work",
            "company": "Acme",
            "address": "Pune",
        }
    )
    assert body["names"] == [{"givenName": "Jane", "familyName": ""}]
    assert body["emailAddresses"] == [{"value": "a@x.com"}, {"value": "b@x.com"}]
    assert body["phoneNumbers"] == [{"value": "111"}]
    assert body["birthdays"] == [{"date": {"month": 8, "day": 15}}]
    assert body["organizations"] == [{"name": "Acme"}]
    assert body["addresses"] == [{"formattedValue": "Pune"}]


def test_person_body_refuses_unknown_fields_and_empty_contacts():
    with pytest.raises(ValueError, match="Unknown contact field"):
        person_body({"nickname": "J"})
    with pytest.raises(ValueError, match="at least one"):
        person_body({})


def test_updated_list_replaces_primary_and_or_adds():
    entries = [{"value": "1", "type": "mobile", "metadata": {}}, {"value": "2"}]
    assert updated_list(entries, replace="9") == [{"value": "9"}, {"value": "2"}]
    assert updated_list(entries, add="3") == [{"value": "1", "type": "mobile"}, {"value": "2"}, {"value": "3"}]
    assert updated_list(None, add="3") == [{"value": "3"}]


def test_merged_organization_keeps_parts_not_given():
    assert merged_organization({"name": "Old", "title": "Lead"}, "New", None) == {"name": "New", "title": "Lead"}
    assert merged_organization({}, None, "Manager") == {"title": "Manager"}


def test_display_name_falls_back_to_display_and_unstructured_names():
    assert display_name({"names": [{"givenName": "Jane", "familyName": "Doe"}]}) == "Jane Doe"
    assert display_name({"names": [{"displayName": "Dr. X"}]}) == "Dr. X"
    assert display_name({}) == ""


def test_values_skips_blank_entries():
    assert values({"emailAddresses": [{"value": " a@x.com "}, {"value": ""}, {}]}, "emailAddresses") == ["a@x.com"]


def test_last_updated_reads_the_contact_source_only():
    person = {"metadata": {"sources": [{"type": "CONTACT", "updateTime": "2026-12-01T05:00:00.123Z"}]}}
    assert last_updated(person) == dt.datetime(2026, 12, 1, 5, 0, 0, 123000, tzinfo=dt.timezone.utc)
    profile_only = {"metadata": {"sources": [{"type": "PROFILE", "updateTime": "2026-12-01T05:00:00Z"}]}}
    assert last_updated(profile_only) is None
    assert last_updated({}) is None


def test_identity_keys_use_name_only_when_there_is_no_email_or_phone():
    assert identity_keys({"names": [{"givenName": "Jane", "familyName": "Doe"}]}) == {("name", "jane doe")}
    keys = identity_keys({"names": [{"givenName": "Jane"}], "emailAddresses": [{"value": "J@x.com"}]})
    assert keys == {("email", "j@x.com")}
    assert identity_keys({}) == set()


def test_identity_keys_with_name_always_add_the_name():
    person = {"names": [{"givenName": "Ava ", "familyName": " Chen"}], "phoneNumbers": [{"value": "+91 98676 45340"}]}
    assert identity_keys(person, with_name=True) == {("phone", "9867645340"), ("name", "ava chen")}


def test_phone_key_matches_country_code_and_leading_zero():
    assert phone_key("+91 98765 43210") == phone_key("09876543210") == "9876543210"


def test_text_sent_for_emails_or_phones_is_one_value_not_letters():
    body = person_body({"given_name": "Ab", "emails": "ab@x.io", "phones": "111"})
    assert body["emailAddresses"] == [{"value": "ab@x.io"}]
    assert body["phoneNumbers"] == [{"value": "111"}]


def test_emails_that_are_not_text_or_a_list_are_refused():
    with pytest.raises(ValueError, match="emails must be a list"):
        person_body({"emails": {"a": "b"}})


def test_contact_summary_lists_the_main_details():
    person = {
        "resourceName": "people/1",
        "names": [{"displayName": "Ava"}],
        "emailAddresses": [{"value": "a@x.com"}],
        "organizations": [{"name": "Acme"}, {"title": "only title"}],
    }
    assert contact_summary(person) == {
        "resource_name": "people/1",
        "name": "Ava",
        "emails": ["a@x.com"],
        "phones": [],
        "companies": ["Acme"],
        "last_updated": None,
    }
