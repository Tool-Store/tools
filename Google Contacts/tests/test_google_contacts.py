import datetime as dt

import pytest

import google_contacts
from contact_filters import ContactFilter
from google_contacts import GooglePeopleClient, PeopleApiError


class FakeResponse:
    def __init__(self, status_code=200, body=None, headers=None):
        self.status_code = status_code
        self._body = body if body is not None else {}
        self.headers = headers or {}
        self.text = str(self._body)
        self.content = b"{}" if body is not None else b""

    @property
    def ok(self):
        return 200 <= self.status_code < 300

    def json(self):
        return self._body


class FakeSession:
    """Returns queued responses in order and records every request."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []
        self.headers = {}

    def request(self, method, url, **kwargs):
        self.calls.append({"method": method, "url": url, "auth": self.headers.get("Authorization"), **kwargs})
        return self.responses.pop(0)


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(google_contacts.time, "sleep", lambda seconds: None)


def _client(*responses, refresh_token=None):
    client = GooglePeopleClient("token-1", refresh_token=refresh_token)
    client.session = FakeSession(*responses)
    client._set_token("token-1")
    return client


# ------------------------
# Request handling
# ------------------------
def test_expired_token_is_refreshed_once_and_request_retried():
    client = _client(FakeResponse(401), FakeResponse(200, {"resourceName": "people/c1"}), refresh_token=lambda: "token-2")
    assert client.get_contact("people/c1") == {"resourceName": "people/c1"}
    assert [call["auth"] for call in client.session.calls] == ["Bearer token-1", "Bearer token-2"]


def test_second_401_is_reported_with_reconnect_hint():
    client = _client(FakeResponse(401), FakeResponse(401), refresh_token=lambda: "token-2")
    with pytest.raises(PeopleApiError, match="re-connect") as error:
        client.get_contact("people/c1")
    assert error.value.status_code == 401


def test_rate_limit_is_retried_then_succeeds():
    client = _client(FakeResponse(429, headers={"Retry-After": "1"}), FakeResponse(200, {"ok": True}))
    assert client.get_contact("people/c1") == {"ok": True}


def test_rate_limit_that_persists_raises_with_status_429():
    client = _client(*[FakeResponse(429) for _ in range(google_contacts.MAX_RETRIES + 1)])
    with pytest.raises(PeopleApiError) as error:
        client.get_contact("people/c1")
    assert error.value.status_code == 429


# ------------------------
# Search, create, update
# ------------------------
def test_search_warms_up_cache_and_caps_page_size_at_30():
    client = _client(FakeResponse(200, {}), FakeResponse(200, {"results": []}))
    client.search_contacts("  jane ", page_size=200)
    warmup, search = client.session.calls
    assert warmup["params"]["query"] == ""
    assert search["params"]["query"] == "jane"
    assert search["params"]["pageSize"] == 30
    assert "pageToken" not in search["params"]


def test_search_requires_query():
    with pytest.raises(ValueError):
        _client().search_contacts("   ")


def test_create_requires_at_least_one_field():
    with pytest.raises(ValueError, match="at least one"):
        _client().create_contact(photo_url="https://x.com/a.jpg")


def test_create_reports_bad_birthday_clearly():
    with pytest.raises(ValueError, match="Birthday"):
        _client().create_contact(given_name="Jane", birthday="15/08/1990")


def test_create_returns_photo_error_instead_of_hiding_it(monkeypatch):
    client = _client(FakeResponse(200, {"resourceName": "people/c1"}))

    def failing_photo(resource_name, photo_url):
        raise ValueError("Only public https:// links are allowed.")

    monkeypatch.setattr(client, "update_contact_photo", failing_photo)
    created = client.create_contact(given_name="Jane", photo_url="http://x.com/a.jpg")
    assert created["resourceName"] == "people/c1"
    assert "https" in created["photo_error"]


def test_update_phone_replaces_primary_and_keeps_other_numbers():
    current = {
        "etag": "e1",
        "phoneNumbers": [{"value": "111", "type": "mobile", "metadata": {}}, {"value": "222", "type": "work"}],
    }
    client = _client(FakeResponse(200, current), FakeResponse(200, {"updated": True}))
    client.update_contact("people/c1", phone="999")
    patch = client.session.calls[1]
    assert patch["params"] == {"updatePersonFields": "phoneNumbers"}
    assert patch["json"]["phoneNumbers"] == [{"value": "999"}, {"value": "222", "type": "work"}]


def test_update_name_keeps_the_part_not_given():
    current = {"etag": "e1", "names": [{"givenName": "Jane", "familyName": "Doe"}]}
    client = _client(FakeResponse(200, current), FakeResponse(200, {}))
    client.update_contact("people/c1", family_name="Smith")
    assert client.session.calls[1]["json"]["names"] == [{"givenName": "Jane", "familyName": "Smith"}]


def test_update_photo_uses_patch_and_returns_fresh_contact(monkeypatch):
    monkeypatch.setattr(google_contacts, "fetch_public_url", lambda url, max_bytes: b"img")
    client = _client(
        FakeResponse(200, {"etag": "e1"}),
        FakeResponse(200, {}),
        FakeResponse(200, {"photos": [{"url": "new"}]}),
    )
    updated = client.update_contact("people/c1", photo_url="https://x.com/a.jpg")
    assert client.session.calls[1]["method"] == "PATCH"
    assert client.session.calls[1]["url"].endswith(":updateContactPhoto")
    assert updated == {"photos": [{"url": "new"}]}


# ------------------------
# Listing and birthdays
# ------------------------
def test_list_contacts_validates_sort_and_requests_metadata():
    client = _client(FakeResponse(200, {"connections": []}))
    client.list_contacts(sort_by="last_modified")
    params = client.session.calls[0]["params"]
    assert params["sortOrder"] == "LAST_MODIFIED_DESCENDING"
    assert "metadata" in params["personFields"]
    with pytest.raises(ValueError):
        client.list_contacts(sort_by="created")


def test_list_all_connections_follows_every_page():
    client = _client(
        FakeResponse(200, {"connections": [{"id": 1}], "nextPageToken": "p2"}),
        FakeResponse(200, {"connections": [{"id": 2}]}),
    )
    assert list(client.list_all_connections()) == [{"id": 1}, {"id": 2}]
    assert client.session.calls[1]["params"]["pageToken"] == "p2"


def test_birthdays_on_matches_month_day_and_skips_text_birthdays():
    people = [
        {"id": "match", "birthdays": [{"date": {"year": 1990, "month": 12, "day": 18}}]},
        {"id": "leap", "birthdays": [{"date": {"month": 2, "day": 29}}]},
        {"id": "text", "birthdays": [{"text": "18 Dec"}]},
        {"id": "none"},
    ]
    client = _client(FakeResponse(200, {"connections": people}), FakeResponse(200, {"connections": people}))
    assert [p["id"] for p in client.birthdays_on(dt.date(2026, 12, 18))] == ["match"]
    assert [p["id"] for p in client.birthdays_on(dt.date(2027, 2, 28))] == ["leap"]


# ------------------------
# Filters, labels, birthdays, writes
# ------------------------
def _updated(update_time, **fields):
    return {"metadata": {"sources": [{"type": "CONTACT", "updateTime": update_time}]}, **fields}


def test_find_contacts_filters_every_page_and_requests_filter_fields():
    page_1 = [_updated("2026-12-01T10:00:00Z", id="acme", organizations=[{"name": "Acme Ltd"}])]
    page_2 = [_updated("2026-12-01T11:00:00Z", id="other", organizations=[{"name": "Globex"}])]
    client = _client(
        FakeResponse(200, {"connections": page_1, "nextPageToken": "p2"}),
        FakeResponse(200, {"connections": page_2}),
    )
    assert [p["id"] for p in client.find_contacts(ContactFilter(company="acme"))] == ["acme"]
    fields = client.session.calls[0]["params"]["personFields"]
    assert {"metadata", "addresses", "memberships", "organizations"} <= set(fields.split(","))


def test_find_contacts_turns_a_label_name_into_its_group():
    groups = {"contactGroups": [{"resourceName": "contactGroups/abc", "name": "Family", "formattedName": "Family"}]}
    people = [
        {"id": "in", "memberships": [{"contactGroupMembership": {"contactGroupResourceName": "contactGroups/abc"}}]},
        {"id": "out", "memberships": []},
    ]
    client = _client(FakeResponse(200, groups), FakeResponse(200, {"connections": people}))
    assert [p["id"] for p in client.find_contacts(ContactFilter(label="family"))] == ["in"]


def test_unknown_label_lists_the_labels_that_exist():
    client = _client(FakeResponse(200, {"contactGroups": [{"resourceName": "contactGroups/a", "name": "Work"}]}))
    with pytest.raises(ValueError, match="No label named 'Gym'. Labels: Work"):
        client.find_contacts(ContactFilter(label="Gym"))


def test_nearest_updated_after_returns_the_soonest_later_contacts():
    utc = dt.timezone.utc
    people = [
        _updated("2026-12-05T00:00:00Z", id="dec5"),
        _updated("2026-12-03T00:00:00Z", id="dec3"),
        _updated("2026-11-30T00:00:00Z", id="before"),
    ]
    client = _client(FakeResponse(200, {"connections": people}))
    day = ContactFilter(updated_start=dt.datetime(2026, 12, 1, tzinfo=utc), updated_end=dt.datetime(2026, 12, 2, tzinfo=utc))
    assert [p["id"] for p in client.nearest_updated_after(day)] == ["dec3", "dec5"]


def test_get_contact_with_labels_names_each_label():
    contact = {"memberships": [{"contactGroupMembership": {"contactGroupResourceName": "contactGroups/myContacts"}}]}
    groups = {
        "contactGroups": [{"resourceName": "contactGroups/myContacts", "name": "myContacts", "formattedName": "My Contacts"}]
    }
    client = _client(FakeResponse(200, contact), FakeResponse(200, groups))
    assert client.get_contact_with_labels("people/c1")["labels"] == ["My Contacts"]
    assert "addresses" in client.session.calls[0]["params"]["personFields"]


def test_upcoming_birthdays_are_sorted_and_named():
    people = [
        {"resourceName": "people/b", "names": [{"givenName": "Bea"}], "birthdays": [{"date": {"month": 12, "day": 25}}]},
        {
            "resourceName": "people/a",
            "names": [{"givenName": "Al"}],
            "birthdays": [{"date": {"year": 2000, "month": 12, "day": 20}}],
        },
    ]
    client = _client(FakeResponse(200, {"connections": people}))
    hits = client.upcoming_birthdays(dt.date(2026, 12, 18), dt.date(2026, 12, 31))
    assert [(hit["name"], hit["date"], hit.get("age")) for hit in hits] == [("Al", "2026-12-20", 26), ("Bea", "2026-12-25", None)]


def test_create_contact_takes_company_title_address_and_several_emails():
    client = _client(FakeResponse(200, {"resourceName": "people/c1"}))
    client.create_contact(
        given_name="Jane",
        email="a@x.com",
        emails=["b@x.com"],
        company="Acme",
        job_title="Lead",
        address="1 Main St, Pune",
    )
    body = client.session.calls[0]["json"]
    assert body["emailAddresses"] == [{"value": "a@x.com"}, {"value": "b@x.com"}]
    assert body["organizations"] == [{"name": "Acme", "title": "Lead"}]
    assert body["addresses"] == [{"formattedValue": "1 Main St, Pune"}]


def test_create_contacts_uses_one_batch_call_and_reports_bad_entries():
    client = _client(FakeResponse(200, {"createdPeople": [{"person": {"resourceName": "people/c1"}}]}))
    result = client.create_contacts([{"given_name": "Jane"}, {"birthday": "15/08/1990"}, {"nickname": "J"}])
    assert result["created"] == 1
    assert [failure["contact"] for failure in result["failed"]] == [2, 3]
    assert "Unknown contact field" in result["failed"][1]["error"]
    assert client.session.calls[0]["url"].endswith("people:batchCreateContacts")
    assert len(client.session.calls[0]["json"]["contacts"]) == 1


def test_create_contacts_checks_the_batch_size():
    with pytest.raises(ValueError, match="at least one"):
        _client().create_contacts([])
    with pytest.raises(ValueError, match="At most 200"):
        _client().create_contacts([{"given_name": "x"}] * 201)


def test_update_add_email_keeps_existing_emails():
    current = {"etag": "e1", "emailAddresses": [{"value": "a@x.com", "type": "home"}]}
    client = _client(FakeResponse(200, current), FakeResponse(200, {}))
    client.update_contact("people/c1", add_email="b@x.com")
    assert client.session.calls[1]["json"]["emailAddresses"] == [{"value": "a@x.com", "type": "home"}, {"value": "b@x.com"}]


def test_update_company_keeps_the_current_title():
    current = {"etag": "e1", "organizations": [{"name": "Old Co", "title": "Lead", "metadata": {}}]}
    client = _client(FakeResponse(200, current), FakeResponse(200, {}))
    client.update_contact("people/c1", company="New Co")
    patch = client.session.calls[1]
    assert patch["json"]["organizations"] == [{"name": "New Co", "title": "Lead"}]
    assert patch["params"] == {"updatePersonFields": "organizations"}


def test_remove_photo_deletes_it_and_returns_fresh_contact():
    client = _client(FakeResponse(200, {"etag": "e1"}), FakeResponse(200, {}), FakeResponse(200, {"photos": []}))
    assert client.update_contact("people/c1", remove_photo=True) == {"photos": []}
    assert client.session.calls[1]["method"] == "DELETE"
    assert client.session.calls[1]["url"].endswith(":deleteContactPhoto")


def test_photo_url_and_remove_photo_together_are_refused():
    with pytest.raises(ValueError, match="not both"):
        _client().update_contact("people/c1", photo_url="https://x.com/a.jpg", remove_photo=True)


# ------------------------
# Duplicates, merge, bulk delete
# ------------------------
def _batch(*people):
    return FakeResponse(200, {"responses": [{"requestedResourceName": p["resourceName"], "person": p} for p in people]})


AVA_1 = {"resourceName": "people/1", "etag": "e1", "names": [{"displayName": "Ava Chen"}], "emailAddresses": [{"value": "ava@gmail.com"}]}
AVA_2 = {"resourceName": "people/2", "etag": "e2", "names": [{"displayName": "Ava Chen"}], "phoneNumbers": [{"value": "+919898765434"}]}


def test_find_duplicates_reads_every_contact():
    client = _client(FakeResponse(200, {"connections": [AVA_1, AVA_2]}))
    [group] = client.find_duplicates()
    assert group["matched_on"] == ["name: ava chen"]


def test_delete_contacts_without_confirm_only_previews():
    client = _client(_batch(AVA_1, AVA_2))
    answer = client.delete_contacts(["people/1", "people/2", "people/1"])
    assert answer["confirmed"] is False and answer["count"] == 2
    assert [call["method"] for call in client.session.calls] == ["GET"]
    assert client.session.calls[0]["params"]["resourceNames"] == ["people/1", "people/2"]


def test_delete_contacts_with_confirm_uses_one_batch_delete():
    client = _client(_batch(AVA_1, AVA_2), FakeResponse(200))
    assert client.delete_contacts(["people/1", "people/2"], confirm=True)["deleted"] == 2
    delete = client.session.calls[1]
    assert delete["url"].endswith("people:batchDeleteContacts")
    assert delete["json"] == {"resourceNames": ["people/1", "people/2"]}


def test_missing_contact_stops_before_anything_is_deleted():
    client = _client(FakeResponse(200, {"responses": [{"requestedResourceName": "people/1", "person": AVA_1}, {"requestedResourceName": "people/9"}]}))
    with pytest.raises(ValueError, match="not found: people/9"):
        client.delete_contacts(["people/1", "people/9"], confirm=True)
    assert len(client.session.calls) == 1


def test_merge_without_confirm_shows_the_merged_contact_and_changes_nothing():
    client = _client(_batch(AVA_1, AVA_2))
    answer = client.merge_contacts("people/1", ["people/2"])
    assert answer["confirmed"] is False
    assert answer["merged_contact"]["phones"] == ["+919898765434"]
    assert [c["resource_name"] for c in answer["will_delete"]] == ["people/2"]
    assert len(client.session.calls) == 1


def test_merge_with_confirm_updates_keep_then_deletes_the_rest():
    merged = {**AVA_1, "phoneNumbers": [{"value": "+919898765434"}]}
    client = _client(_batch(AVA_1, AVA_2), FakeResponse(200, merged), FakeResponse(200))
    answer = client.merge_contacts("people/1", ["people/2"], confirm=True)
    update, delete = client.session.calls[1:]
    assert update["params"] == {"updatePersonFields": "phoneNumbers"}
    assert update["json"] == {"etag": "e1", "phoneNumbers": [{"value": "+919898765434"}]}
    assert delete["json"] == {"resourceNames": ["people/2"]}
    assert answer["merged"] is True and answer["deleted"] == ["people/2"]
    assert answer["contact"]["phones"] == ["+919898765434"]


def test_merge_checks_its_inputs():
    with pytest.raises(ValueError, match="at least one"):
        _client().merge_contacts("people/1", [])
    with pytest.raises(ValueError, match="cannot also be in merge"):
        _client().merge_contacts("people/1", ["people/1"])
    with pytest.raises(ValueError, match="at most 10"):
        _client().merge_contacts("people/1", [f"people/x{i}" for i in range(11)])


# ------------------------
# Labels and Other contacts
# ------------------------
FAMILY = {"contactGroups": [{"resourceName": "contactGroups/fam", "name": "Family", "groupType": "USER_CONTACT_GROUP", "memberCount": 2}]}


def test_list_labels_shows_only_the_users_own_labels():
    groups = {"contactGroups": FAMILY["contactGroups"] + [{"resourceName": "contactGroups/starred", "name": "starred", "groupType": "SYSTEM_CONTACT_GROUP"}]}
    client = _client(FakeResponse(200, groups))
    assert client.list_labels() == [{"resource_name": "contactGroups/fam", "name": "Family", "contacts": 2}]


def test_create_label_posts_its_name():
    client = _client(FakeResponse(200, {"resourceName": "contactGroups/new"}))
    client.manage_label("create", " Gym ")
    assert client.session.calls[0]["json"] == {"contactGroup": {"name": "Gym"}}


def test_rename_label_sends_its_etag_and_new_name():
    client = _client(FakeResponse(200, FAMILY), FakeResponse(200, {"etag": "g1"}), FakeResponse(200, {"name": "Relatives"}))
    client.manage_label("rename", "family", "Relatives")
    rename = client.session.calls[2]
    assert rename["method"] == "PUT" and rename["url"].endswith("contactGroups/fam")
    assert rename["json"] == {"contactGroup": {"etag": "g1", "name": "Relatives"}, "updateGroupFields": "name"}


def test_delete_label_keeps_contacts():
    client = _client(FakeResponse(200, FAMILY), FakeResponse(200))
    assert "contacts were kept" in client.manage_label("delete", "Family")["note"]
    assert "params" not in client.session.calls[1]


def test_manage_label_checks_its_inputs():
    with pytest.raises(ValueError, match="action must be"):
        _client().manage_label("move", "Family")
    with pytest.raises(ValueError, match="new_name is required"):
        _client(FakeResponse(200, FAMILY)).manage_label("rename", "Family")


def test_update_label_members_counts_only_what_google_changed():
    result = {"notFoundResourceNames": ["people/9"]}
    client = _client(FakeResponse(200, FAMILY), FakeResponse(200, result))
    answer = client.update_label_members("Family", add=["people/1", "people/9"], remove=["people/2"])
    assert (answer["added"], answer["removed"], answer["notFoundResourceNames"]) == (1, 1, ["people/9"])
    assert client.session.calls[1]["url"].endswith("contactGroups/fam/members:modify")
    with pytest.raises(ValueError, match="add or remove"):
        _client().update_label_members("Family")


def test_search_other_contacts_warms_up_and_reads_name_email_phone():
    client = _client(FakeResponse(200), FakeResponse(200, {"results": []}))
    client.search_other_contacts("ava")
    assert client.session.calls[1]["url"].endswith("otherContacts:search")
    assert client.session.calls[1]["params"]["readMask"] == "emailAddresses,names,phoneNumbers"


def test_list_other_contacts_pages():
    client = _client(FakeResponse(200, {"otherContacts": [], "nextPageToken": "p2"}))
    assert client.list_other_contacts(50, "p1")["nextPageToken"] == "p2"
    assert client.session.calls[0]["params"]["pageToken"] == "p1"


def test_save_other_contact_copies_name_email_phone():
    client = _client(FakeResponse(200, {"resourceName": "people/c5"}))
    assert client.save_other_contact("otherContacts/c5") == {"resourceName": "people/c5"}
    assert client.session.calls[0]["json"] == {"copyMask": "names,emailAddresses,phoneNumbers"}
    with pytest.raises(ValueError, match="must be an Other contact"):
        _client().save_other_contact("people/c5")


def test_missing_permission_tells_the_user_to_reconnect():
    with pytest.raises(PeopleApiError, match="re-connect your Google account"):
        _client(FakeResponse(403)).list_other_contacts()
