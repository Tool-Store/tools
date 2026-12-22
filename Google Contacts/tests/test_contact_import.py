from types import SimpleNamespace

from contact_files import read_vcards
from contact_import import import_vcards
from google_contacts import PeopleApiError


class FakeClient:
    """Stands in for GooglePeopleClient; `fail_on` maps a given name to the HTTP status to fail with."""

    def __init__(self, existing=None, fail_on=None):
        self.existing = existing or []
        self.fail_on = fail_on or {}
        self.created = []

    def list_all_connections(self):
        return iter(self.existing)

    def create_person(self, person, photo_url=None):
        name = person.get("names", [{}])[0].get("givenName")
        if name in self.fail_on:
            raise PeopleApiError("createContact", SimpleNamespace(status_code=self.fail_on[name], text="error"))
        self.created.append(person)
        return {"resourceName": f"people/c{len(self.created)}"}


def _cards(*bodies):
    return read_vcards("".join(f"BEGIN:VCARD\nVERSION:3.0\n{body}\nEND:VCARD\n" for body in bodies))


def test_creates_cards_and_reports_counts():
    client = FakeClient()
    summary = import_vcards(client, _cards("FN:A\nEMAIL:a@x.com", "FN:B\nTEL:123"))
    assert summary["created"] == 2
    assert summary["resource_names"] == ["people/c1", "people/c2"]
    assert summary["failed"] == [] and summary["stopped_early"] is None


def test_skips_contacts_that_already_exist_or_repeat_in_the_file():
    existing = [{"emailAddresses": [{"value": "A@X.com"}]}, {"phoneNumbers": [{"value": "+91 98765 43210"}]}]
    client = FakeClient(existing=existing)
    cards = _cards("FN:A\nEMAIL:a@x.com", "FN:B\nTEL:09876543210", "FN:C\nEMAIL:c@x.com", "FN:C2\nEMAIL:c@x.com")
    summary = import_vcards(client, cards)
    assert summary["created"] == 1
    assert summary["skipped_duplicates"] == 3


def test_bad_card_is_reported_and_the_rest_still_import():
    summary = import_vcards(FakeClient(), _cards("FN:A\nBDAY:not-a-date", "FN:B\nEMAIL:b@x.com"))
    assert summary["created"] == 1
    assert summary["failed"][0]["card"] == 1 and "Birthday" in summary["failed"][0]["error"]


def test_google_error_on_one_card_does_not_stop_the_import():
    summary = import_vcards(FakeClient(fail_on={"A": 400}), _cards("FN:A", "FN:B"))
    assert summary["created"] == 1
    assert summary["failed"][0]["card"] == 1


def test_rate_limit_stops_cleanly_and_says_how_to_continue():
    summary = import_vcards(FakeClient(fail_on={"B": 429}), _cards("FN:A", "FN:B", "FN:C"))
    assert summary["created"] == 1
    assert "card 2" in summary["stopped_early"]
    assert summary["failed"] == []


def test_limit_caps_the_number_of_cards():
    assert import_vcards(FakeClient(), _cards("FN:A", "FN:B", "FN:C"), limit=2)["created"] == 2

