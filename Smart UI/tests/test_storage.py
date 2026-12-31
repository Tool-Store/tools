import json

import httpx
import pytest

from recipe import Recipe
from storage import AppStore
from toolstore_client import ToolStoreClient, ToolStoreError


@pytest.fixture(autouse=True)
def signed_in(monkeypatch):
    monkeypatch.setenv("TOOLSTORE_JWT", "asha-token")


def _store(reply) -> tuple[AppStore, list[httpx.Request]]:
    sent = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return reply(request) if callable(reply) else reply

    return AppStore(ToolStoreClient("https://api.example/v1/", transport=httpx.MockTransport(answer))), sent


def _saved(recipe: Recipe) -> dict:
    return {
        "app_id": "a1",
        "recipe": recipe.model_dump(mode="json"),
        "values": {},
        "responses": [{"id": "r1", "answers": {"name": "Ravi", "seats": 2}, "submitted_at": "2026-12-31T12:00:00Z"}],
        "response_count": 1,
        "is_shared": False,
        "shows_entries": False,
    }


def test_an_app_is_sent_with_the_users_sign_in_and_read_back(poker):
    recipe = Recipe(**poker)
    store, sent = _store(httpx.Response(200, json=_saved(recipe)))
    app = store.create_app(recipe)
    assert app.recipe == recipe
    assert app.responses[0].answers == {"name": "Ravi", "seats": 2}
    assert str(sent[0].url) == "https://api.example/v1/smart-ui/apps"
    assert sent[0].headers["authorization"] == "Bearer asha-token"
    assert json.loads(sent[0].content)["recipe"]["title"] == "Poker Night"


@pytest.mark.parametrize("app_id", ["../../tool-user-data", "a/b", "", "a?b=1", "é"])
def test_an_id_cannot_point_to_another_address(app_id):
    store, sent = _store(httpx.Response(200, json={}))
    with pytest.raises(ToolStoreError, match="doesn't exist"):
        store.get_app(app_id)
    assert sent == []


def test_a_visitor_copy_is_read_without_checking_it_as_a_full_app():
    one_tab = {"title": "Poker", "blocks": [{"type": "tabs", "tabs": [{"label": "Join", "blocks": []}]}]}
    shared = {"recipe": one_tab, "formulas": {}, "responses": [], "response_count": 0, "shows_entries": False}
    store, sent = _store(httpx.Response(200, json=shared))
    assert store.get_shared_app("token").recipe == one_tab
    assert "authorization" not in sent[0].headers
