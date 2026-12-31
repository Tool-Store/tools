import pytest

from apps import AppService
from recipe import Recipe
from sharing import ShareService
from toolstore_client import ToolStoreError


@pytest.fixture
def apps(store) -> AppService:
    return AppService(store)


@pytest.fixture
def shares(store) -> ShareService:
    return ShareService(store, "https://smart.example/")


def _share(shares, app_id, *, shows_entries=False) -> str:
    link = shares.share(app_id, shows_entries=shows_entries).share_link
    assert link.startswith("https://smart.example/apps/")
    return link.rsplit("/", 1)[1]


def test_a_visitor_adds_entries_that_only_the_owner_sees(shares, apps, poker):
    poker["blocks"] += [{"type": "text", "text": "{count('seats', 2)} took two seats"}, {"type": "entries", "title": "Players"}]
    app_id = apps.create(Recipe(**poker, variables={"step": 1})).app_id
    apps.submit(app_id, {"name": "Secret Sam", "seats": 1})
    apps.save_values(app_id, {"step": 7})
    token = _share(shares, app_id)

    seen = shares.submit(token, {"name": "Ravi", "seats": 2})
    assert not seen["can_manage"] and not seen["shows_entries"]
    assert "Secret Sam" not in str(seen) and "Ravi" not in str(seen)
    assert seen["values"] == {}
    assert [block["type"] for block in seen["recipe"]["blocks"]] == ["text", "input", "input", "input", "button"]
    assert [entry.answers["name"] for entry in apps.open(app_id).responses] == ["Secret Sam", "Ravi"]


def test_visitors_see_entries_when_the_owner_allows_it(shares, apps, poker):
    app_id = apps.create(Recipe(**poker)).app_id
    token = _share(shares, app_id, shows_entries=True)
    assert shares.submit(token, {"name": "Ravi", "seats": 2})["responses"][0]["answers"]["name"] == "Ravi"


def test_a_stopped_link_no_longer_opens_the_app(shares, apps, poker):
    app_id = apps.create(Recipe(**poker)).app_id
    token = _share(shares, app_id)
    assert apps.open(app_id).is_shared
    assert shares.stop(app_id).is_shared is False
    with pytest.raises(ToolStoreError):
        shares.open(token)


def test_a_private_link_closes_if_the_app_later_depends_on_entries(shares, apps, poker):
    app_id = apps.create(Recipe(**poker)).app_id
    token = _share(shares, app_id)
    poker["blocks"][-1]["disabled_if"] = "total('seats') > 5"
    apps.update(app_id, Recipe(**poker))
    with pytest.raises(ToolStoreError):
        shares.open(token)


def test_a_form_with_a_limit_can_be_shared_privately(shares, apps, poker):
    poker["blocks"][-1]["disabled_if"] = "count() >= 12"
    token = _share(shares, apps.create(Recipe(**poker)).app_id)
    seen = shares.submit(token, {"name": "Ravi", "seats": 2})
    assert seen["responses"] == []
    assert seen["entry_count"] == 1


def test_without_a_local_address_the_link_opens_on_the_website(store, apps, poker):
    app_id = apps.create(Recipe(**poker)).app_id
    assert ShareService(store).share(app_id, shows_entries=False).share_link.startswith("https://website.example/apps/")


def test_a_change_to_a_shared_app_reaches_its_visitors(shares, apps, poker):
    app_id = apps.create(Recipe(**poker)).app_id
    token = _share(shares, app_id)
    apps.update(app_id, Recipe(**{**poker, "title": "Chess Night"}))
    assert shares.open(token)["recipe"]["title"] == "Chess Night"
