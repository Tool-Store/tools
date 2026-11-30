import pytest
from mcp.server.fastmcp.exceptions import ToolError
from starlette.datastructures import QueryParams

from constants import Shop
from server import create_server, handle_oauth_callback

pytestmark = pytest.mark.anyio


class FakeSessions:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls: list[tuple[str, str]] = []

    async def finish_login(self, state: str, code: str) -> Shop:
        self.calls.append((state, code))
        if self.error:
            raise self.error
        return Shop.INSTAMART


async def test_server_registers_all_tools() -> None:
    names = {tool.name for tool in await create_server().list_tools()}
    assert names == {
        "connect_shop",
        "connection_status",
        "disconnect_shop",
        "list_addresses",
        "set_delivery_address",
        "search_products",
        "get_cart",
        "add_to_cart",
        "remove_from_cart",
        "preview_order",
        "place_order",
        "list_orders",
        "compare_prices",
        "add_to_watch_list",
        "remove_from_watch_list",
        "list_watch_list",
        "check_watch_list",
        "get_settings",
        "update_settings",
    }


async def test_negative_order_limit_is_rejected() -> None:
    with pytest.raises(ToolError, match="can't be negative"):
        await create_server().call_tool("update_settings", {"max_order_value": -5})


async def test_callback_success_page_names_the_shop() -> None:
    sessions = FakeSessions()
    response = await handle_oauth_callback(sessions, QueryParams("code=c1&state=s1"))
    assert response.status_code == 200
    assert b"Instamart is connected" in response.body
    assert sessions.calls == [("s1", "c1")]


async def test_callback_shows_the_shop_error() -> None:
    response = await handle_oauth_callback(FakeSessions(), QueryParams("error=access_denied"))
    assert response.status_code == 400
    assert b"access_denied" in response.body


async def test_callback_without_code_is_rejected() -> None:
    sessions = FakeSessions()
    response = await handle_oauth_callback(sessions, QueryParams("state=s1"))
    assert response.status_code == 400
    assert sessions.calls == []


async def test_callback_explains_expired_links_safely() -> None:
    sessions = FakeSessions(ValueError("This login link has expired <b>"))
    response = await handle_oauth_callback(sessions, QueryParams("code=c1&state=s1"))
    assert response.status_code == 400
    assert b"&lt;b&gt;" in response.body
