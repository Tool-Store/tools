import json
from datetime import date

import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from constants import UI_MIME_TYPE, UI_RESOURCE_URI
from server import create_server
from storage import AppSummary


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def server(store):
    return create_server(store, "https://smart.example")


@pytest.mark.anyio
async def test_only_the_tools_that_show_an_app_point_to_the_ui(server):
    async with create_connected_server_and_client_session(server) as client:
        tools = (await client.list_tools()).tools
        page = (await client.read_resource(UI_RESOURCE_URI)).contents[0]
    showing = {tool.name for tool in tools if tool.meta and tool.meta["ui"].get("resourceUri") == UI_RESOURCE_URI}
    assert showing == {"create_app", "update_app", "open_app"}
    assert page.mimeType == UI_MIME_TYPE
    assert '<div id="root">' in page.text


@pytest.mark.anyio
async def test_an_app_works_from_creation_to_deletion(server, poker):
    async with create_connected_server_and_client_session(server) as client:
        created = await client.call_tool("create_app", poker)
        app_id = created.structuredContent["app_id"]
        saved = await client.call_tool("submit_response", {"app_id": app_id, "answers": {"name": "Ravi", "seats": "2"}})
        listed = await client.call_tool("list_my_apps", {})
        reset = await client.call_tool("reset_app", {"app_id": app_id})
        deleted = await client.call_tool("delete_app", {"app_id": app_id})
        missing = await client.call_tool("open_app", {"app_id": app_id})
    assert saved.structuredContent["responses"][0]["answers"] == {"name": "Ravi", "seats": 2}
    assert app_id in listed.content[0].text
    assert reset.structuredContent["responses"] == []
    assert "Deleted 'Poker Night'" in deleted.content[0].text
    assert missing.isError


@pytest.mark.anyio
async def test_broken_rules_come_back_as_plain_messages(server, poker):
    poker["blocks"].append({"type": "text", "text": "{price}"})
    async with create_connected_server_and_client_session(server) as client:
        result = await client.call_tool("create_app", poker)
    assert result.isError
    assert result.content[0].text == "Formula 'price': 'price' is not an input id or a variable."


@pytest.mark.anyio
async def test_the_recipe_shown_by_open_app_can_be_changed_and_sent_back(server, poker):
    async with create_connected_server_and_client_session(server) as client:
        app_id = (await client.call_tool("create_app", poker)).structuredContent["app_id"]
        shown = (await client.call_tool("open_app", {"app_id": app_id})).content[0].text
        recipe = json.loads(shown.split("needed only for update_app: ")[1])
        recipe["blocks"].insert(1, {"type": "input", "id": "email", "label": "Email", "input_type": "email"})
        changed = await client.call_tool("update_app", {"app_id": app_id, "recipe": recipe})
        broken = await client.call_tool("update_app", {"app_id": app_id, "recipe": {"title": "X", "blocks": [{"type": "input"}]}})
    assert changed.structuredContent["recipe"]["blocks"][1]["id"] == "email"
    assert broken.isError
    assert "blocks.0.input.label: Field required." in broken.content[0].text


@pytest.mark.anyio
async def test_the_owner_is_emailed_only_when_asked(server, store, poker):
    async with create_connected_server_and_client_session(server) as client:
        app_id = (await client.call_tool("create_app", poker)).structuredContent["app_id"]
        await client.call_tool("share_app", {"app_id": app_id})
        assert store.emails_owner is False
        await client.call_tool("share_app", {"app_id": app_id, "email_me": True})
        assert store.emails_owner is True


@pytest.mark.anyio
async def test_the_app_list_says_when_an_unused_app_goes(server, store, monkeypatch):
    unused = AppSummary(app_id="a1", title="Poker", removal_date=date(2027, 2, 5))
    monkeypatch.setattr(store, "list_apps", lambda: [unused])
    async with create_connected_server_and_client_session(server) as client:
        listed = await client.call_tool("list_my_apps", {})
    assert "removed on 05 February 2027" in listed.content[0].text
