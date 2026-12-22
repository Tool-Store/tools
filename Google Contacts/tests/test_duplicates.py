from duplicates import duplicate_groups, merged_fields


def _person(resource, name=None, emails=(), phones=(), **fields):
    person = {"resourceName": resource, **fields}
    if name:
        person["names"] = [{"displayName": name}]
    person["emailAddresses"] = [{"value": email} for email in emails]
    person["phoneNumbers"] = [{"value": phone} for phone in phones]
    return person


def _resources(group):
    return [contact["resource_name"] for contact in group["contacts"]]


def test_same_name_with_different_details_is_a_duplicate():
    people = [
        _person("people/1", "Ava Chen", emails=["ava@gmail.com"], phones=["+918967564534"]),
        _person("people/2", "ava  chen", phones=["+919898765434"]),
        _person("people/3", "Aarav Sharma"),
    ]
    [group] = duplicate_groups(people)
    assert _resources(group) == ["people/1", "people/2"]
    assert group["matched_on"] == ["name: ava chen"]


def test_shared_email_or_phone_links_contacts_with_different_names():
    people = [
        _person("people/1", "Jane", emails=["J@x.com"]),
        _person("people/2", "Jane Work", emails=["j@x.com"], phones=["09876543210"]),
        _person("people/3", "JD", phones=["+91 98765 43210"]),
    ]
    [group] = duplicate_groups(people)
    assert _resources(group) == ["people/1", "people/2", "people/3"]
    assert group["matched_on"] == ["email: j@x.com", "phone: 9876543210"]


def test_no_duplicates_and_empty_contacts_give_no_groups():
    assert duplicate_groups([_person("people/1", "A"), _person("people/2", "B"), _person("people/3"), _person("people/4")]) == []


def test_merge_adds_only_new_details_and_keeps_existing_ones():
    keep = _person("people/1", "Ava Chen", emails=["ava@gmail.com"], phones=["+918967564534"])
    keep["emailAddresses"][0]["metadata"] = {"primary": True}
    other = _person(
        "people/2",
        "Ava C",
        emails=["AVA@gmail.com", "ava@work.com"],
        phones=["+919898765434"],
        organizations=[{"name": "Acme", "title": "Lead"}],
        memberships=[{"contactGroupMembership": {"contactGroupId": "abc", "contactGroupResourceName": "contactGroups/abc"}}],
    )
    changes = merged_fields(keep, [other])
    assert changes["emailAddresses"] == [{"value": "ava@gmail.com"}, {"value": "ava@work.com"}]
    assert changes["phoneNumbers"] == [{"value": "+918967564534"}, {"value": "+919898765434"}]
    assert changes["organizations"] == [{"name": "Acme", "title": "Lead"}]
    assert changes["memberships"] == [{"contactGroupMembership": {"contactGroupResourceName": "contactGroups/abc"}}]
    assert "names" not in changes


def test_merge_fills_missing_name_birthday_and_joins_notes():
    keep = _person("people/1", biographies=[{"value": "Met at work"}])
    other = _person(
        "people/2",
        "Ava Chen",
        birthdays=[{"date": {"month": 8, "day": 15}}],
        biographies=[{"value": "Met at work"}, {"value": "Likes tea"}],
    )
    changes = merged_fields(keep, [other])
    assert changes["names"] == [{"displayName": "Ava Chen"}]
    assert changes["birthdays"] == [{"date": {"month": 8, "day": 15}}]
    assert changes["biographies"] == [{"value": "Met at work\n\nLikes tea"}]


def test_merge_of_identical_contacts_changes_nothing():
    keep = _person("people/1", "Ava", emails=["a@x.com"])
    assert merged_fields(keep, [_person("people/2", "Ava", emails=["a@x.com"])]) == {}
