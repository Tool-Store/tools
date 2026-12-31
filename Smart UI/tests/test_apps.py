import pytest

from apps import AppService
from recipe import Recipe


@pytest.fixture
def apps(store) -> AppService:
    return AppService(store)


def test_an_app_keeps_its_responses_until_it_is_reset(apps, poker):
    app_id = apps.create(Recipe(**poker)).app_id
    apps.submit(app_id, {"name": "Ravi", "seats": 2})
    assert [response.answers["name"] for response in apps.open(app_id).responses] == ["Ravi"]
    assert apps.reset(app_id).responses == []
    assert apps.open(app_id).recipe.title == "Poker Night"


def test_text_version_lists_every_answer(apps, poker):
    app_id = apps.create(Recipe(**poker)).app_id
    text = apps.submit(app_id, {"name": "Ravi", "seats": 2}).as_text()
    assert "Players: 1" in text
    assert "Your name: Ravi, Seats: 2" in text


def test_an_entry_can_be_changed_and_removed(apps, poker):
    app_id = apps.create(Recipe(**poker)).app_id
    apps.submit(app_id, {"name": "Ravi", "seats": 2, "note": "Late"})
    entry_id = apps.submit(app_id, {"name": "Mia", "seats": 1}).responses[0].id

    changed = apps.update_response(app_id, entry_id, {"seats": 3, "note": ""})
    assert changed.responses[0].answers == {"name": "Ravi", "seats": 3}
    with pytest.raises(ValueError, match="4 or less"):
        apps.update_response(app_id, entry_id, {"seats": 9})

    assert [response.answers["name"] for response in apps.remove_response(app_id, entry_id).responses] == ["Mia"]
    with pytest.raises(ValueError, match="no longer there"):
        apps.update_response(app_id, entry_id, {"seats": 1})


def test_changing_an_app_keeps_its_entries(apps, poker):
    app_id = apps.create(Recipe(**poker)).app_id
    apps.submit(app_id, {"name": "Ravi", "seats": 2})
    without_seats = {**poker, "blocks": [block for block in poker["blocks"] if block.get("id") != "seats"]}
    assert apps.update(app_id, Recipe(**without_seats)).responses[0].answers == {"name": "Ravi"}
    assert apps.update(app_id, Recipe(**poker)).responses[0].answers == {"name": "Ravi", "seats": 2}


def test_values_are_remembered_until_reset(apps, poker):
    app_id = apps.create(Recipe(**poker, variables={"step": 1})).app_id
    apps.save_values(app_id, {"step": 3})
    assert apps.open(app_id).values == {"step": 3}
    assert apps.reset(app_id).values == {}
