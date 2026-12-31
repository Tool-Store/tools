import pytest
from starlette.testclient import TestClient

from constants import MAX_ENTRY_BYTES
from recipe import Recipe
from server import create_server
from sharing import ShareService


@pytest.fixture
def path(store, poker) -> str:
    return ShareService(store, "").share(store.create_app(Recipe(**poker)).app_id, shows_entries=False).share_link


@pytest.fixture
def web(store) -> TestClient:
    return TestClient(create_server(store, "https://smart.example").streamable_http_app())


def test_a_visitor_opens_the_page_and_adds_an_entry(web, store, path):
    page = web.get(path)
    assert '<div id="root">' in page.text
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    app = web.get(f"{path}/data").json()
    assert app["recipe"]["title"] == "Poker Night" and app["can_manage"] is False
    assert web.post(f"{path}/entries", json={"name": "Ravi", "seats": 2}).status_code == 200
    assert store.get_app(store.list_apps()[0].app_id).responses[0].answers == {"name": "Ravi", "seats": 2}


@pytest.mark.parametrize("body", [b"", b"[]", b"not json"])
def test_bad_entries_are_refused(web, path, body):
    response = web.post(f"{path}/entries", content=body)
    assert response.status_code == 400
    assert response.json()["message"]


def test_huge_entries_and_unknown_links_are_refused(web, path):
    assert web.post(f"{path}/entries", content=b"x" * (MAX_ENTRY_BYTES + 1)).status_code == 413
    assert web.get("/apps/made-up/data").status_code == 404
    assert web.post("/apps/made-up/entries", json={"name": "Ravi"}).status_code == 404
